"""Compliance path: AWS Config rule violations -> SSM Automation runbooks.

Drift and compliance answer different questions:
    drift       "does live match Git?"     -> restore the DECLARED state
    compliance  "is live safe?"            -> enforce an INVARIANT (no open SSH, ...)

Single writer per resource. If two controllers fix the same resource toward
different targets, they fight forever (like two thermostats in one room).
Example: a template that declares SSH open (it slipped past CI). If SSM revoked the
rule, the live state would differ from Git, the drift loop would re-add it,
Config would flag it again, and so on. So:
    resource owned by a governed stack -> the drift loop owns it; Config only records.
                                          A template-level violation must be fixed in Git.
    resource NOT owned by any stack    -> Config + SSM Automation fix it (click-ops resources).
"""
from __future__ import annotations

from .drift import is_governed, resolve
from .ledger import now_ms
from .notify import metric, publish


def handle(deps, detail: dict) -> dict | None:
    L, s = deps.ledger, deps.settings
    rule = detail.get("configRuleName", "")
    rid = detail.get("resourceId", "")
    rtype = detail.get("resourceType", "")
    new = (detail.get("newEvaluationResult") or {}).get("complianceType")
    key = f"{rule}#{rid}"
    cfg = s.compliance_map.get(rule)
    if not cfg:
        return None

    if new == "COMPLIANT":
        iid = L.open_for(key)
        if not iid:
            return None
        inc = L.get(iid) or {}
        now = now_ms()
        mttr = max(0, now - int(inc.get("detected_at", now)))
        L.update(iid, status="RESOLVED", resolved_at=now, mttr_ms=mttr,
                 resolved_by=inc.get("resolved_by") or "config-reevaluation")
        L.log(iid, "verify", f"AWS Config re-evaluated {rule}: COMPLIANT.")
        L.clear_open(key)
        metric("ComplianceResolved")
        metric("MTTR", mttr, "Milliseconds")
        return L.get(iid)

    if new != "NON_COMPLIANT":
        return None  # NOT_APPLICABLE / INSUFFICIENT_DATA

    existing = L.open_for(key)
    if existing:
        prev = L.get(existing) or {}
        if prev.get("status") != "FAILED":
            return None  # already tracking this violation
        L.log(existing, "decide", "Retrying: a new evaluation arrived for a FAILED remediation.")
        L.update(existing, status="SUPERSEDED")
        L.clear_open(key)

    inc = L.create(kind="compliance", source="aws-config", status="DETECTED", rule_name=rule,
                   physical_id=rid, resource_type=rtype, severity=cfg.get("severity", "medium"),
                   action=cfg.get("action", "notify"), rule_id=rule, why=cfg.get("why", ""),
                   annotation=(detail.get("newEvaluationResult") or {}).get("annotation"))
    iid = inc["id"]
    L.set_open(key, iid)
    L.log(iid, "detect", f"AWS Config: {rtype} {rid} is NON_COMPLIANT with {rule}.")
    metric("ComplianceViolations")

    owner = resolve(deps, rid)
    if owner and is_governed(deps, owner["stack"]):
        linked = L.open_for(rid)
        L.update(iid, status="DEFERRED", stack=owner["stack"], logical_id=owner["logical_id"],
                 linked_incident=linked)
        L.log(iid, "decide", f"Owned by governed stack {owner['stack']}: the drift loop is the single writer. "
                             "If this persists after drift is IN_SYNC, the template itself violates the rule: fix it in Git.")
        return L.get(iid)

    if cfg.get("action") != "auto_remediate" or not cfg.get("document"):
        L.update(iid, status="NOTIFIED")
        L.log(iid, "notify", "Notify-only rule. Owner notified.")
        _notify(deps, iid, f"Config violation: {rule}")
        return L.get(iid)

    if L.exemption(rid):
        L.update(iid, status="EXEMPT")
        L.log(iid, "decide", "Resource has an active exemption. No action.")
        return L.get(iid)

    if deps.mode() == "dry-run":
        L.update(iid, status="DRY_RUN")
        L.log(iid, "decide", f"Dry-run: would run SSM Automation {cfg['document']}.")
        _notify(deps, iid, f"Config violation (dry-run): {rule}")
        return L.get(iid)

    n = L.bump(rid, s.breaker_window_s)
    if n > s.breaker_limit:
        L.update(iid, status="ESCALATED")
        L.log(iid, "decide", f"Circuit breaker open ({n} remediations). Paging a human.")
        metric("Escalations")
        _notify(deps, iid, "Circuit breaker tripped")
        return L.get(iid)

    params = {cfg["param"]: [rid], "AutomationAssumeRole": [s.automation_role_arn]}
    for k, v in (cfg.get("extra") or {}).items():
        params[k] = v if isinstance(v, list) else [v]
    try:
        ex = deps.client("ssm").start_automation_execution(DocumentName=cfg["document"], Parameters=params)
    except Exception as e:  # noqa: BLE001
        L.update(iid, status="FAILED", error=str(e)[:500])
        L.log(iid, "error", f"Could not start SSM Automation: {e}")
        metric("RemediationFailed")
        _notify(deps, iid, "Remediation FAILED")
        return L.get(iid)
    L.update(iid, status="REMEDIATING", resolved_by="ssm-automation",
             ssm_execution_id=ex["AutomationExecutionId"], ssm_document=cfg["document"])
    L.log(iid, "act", f"Started SSM Automation {cfg['document']} ({ex['AutomationExecutionId']}). "
                      "Resolution is confirmed when Config re-evaluates to COMPLIANT.")
    metric("AutoRemediated")
    _notify(deps, iid, f"Auto-remediating {rule}")
    return L.get(iid)


def _notify(deps, iid, headline):
    try:
        publish(deps.client("sns"), deps.settings.topic_arn, deps.ledger.get(iid) or {}, headline)
    except Exception as e:
        print(f"notify failed: {e}")
