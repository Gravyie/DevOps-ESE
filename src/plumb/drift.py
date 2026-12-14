"""The drift control loop: sense -> decide -> act -> verify -> record.

    resource changed (CloudTrail) ─┐
    full scan (schedule / manual) ─┴─> process()
         1. lock the resource             (no two runs fight over one resource)
         2. ask CloudFormation for drift   (template in Git vs live, per resource)
         3. open or update an incident     (dedupe: one open incident per resource)
         4. policy decides                 (auto_revert / approve / notify)
         5. guards: exemption, dry-run mode, circuit breaker
         6. revert, then VERIFY with a fresh drift check (closed loop, max 2 rounds)
         7. record timeline + MTTD/MTTR, notify, emit metrics
"""
from __future__ import annotations

import json
import time
from typing import Any

from .events import ChangeEvent
from .ledger import now_ms
from .notify import metric, publish
from .policy import Decision, decide, top_level_properties
from .reverters import revert


class NotFound(Exception):
    pass


# CloudFormation helpers

def resolve(deps, physical_id: str) -> dict | None:
    """Which stack (if any) owns this live resource? CloudFormation can look it up by physical id."""
    try:
        rs = deps.client("cloudformation").describe_stack_resources(PhysicalResourceId=physical_id)["StackResources"]
    except Exception:
        return None
    r = next((r for r in rs if r.get("PhysicalResourceId") == physical_id), None)
    if not r:
        return None
    return {"stack": r["StackName"], "logical_id": r["LogicalResourceId"], "resource_type": r["ResourceType"]}


def is_governed(deps, stack: str) -> bool:
    """Opt-in blast radius: Plumb only acts on stacks tagged plumb:governed=true."""
    try:
        st = deps.client("cloudformation").describe_stacks(StackName=stack)["Stacks"][0]
    except Exception:
        return False
    return any(t["Key"] == deps.settings.governed_tag and t["Value"] == "true" for t in st.get("Tags", []))


def detect(deps, stack: str, logical_id: str) -> dict:
    """Synchronous single-resource drift check: returns expected vs actual properties."""
    return deps.client("cloudformation").detect_stack_resource_drift(
        StackName=stack, LogicalResourceId=logical_id)["StackResourceDrift"]


def _slim(diffs: list[dict]) -> list[dict]:
    return [{k: (str(d.get(k, ""))[:2000]) for k in ("PropertyPath", "ExpectedValue", "ActualValue", "DifferenceType")}
            for d in diffs or []]


def _summary(diffs: list[dict]) -> str:
    return "; ".join(f"{d.get('DifferenceType')} {d.get('PropertyPath')}" for d in diffs[:6]) or "no property detail"


# main loop

def process(deps, *, stack: str, logical_id: str, physical_id: str, resource_type: str,
            source: str, change: ChangeEvent | None = None, drift: dict | None = None) -> dict | None:
    L, s = deps.ledger, deps.settings
    if not _acquire(L, physical_id):
        print(f"lock busy for {physical_id}, another run owns it")
        return None
    try:
        drift = drift or detect(deps, stack, logical_id)
        status = drift["StackResourceDriftStatus"]
        open_iid = L.open_for(physical_id)

        if status in ("IN_SYNC", "NOT_CHECKED"):
            if open_iid:
                _resolve(deps, open_iid, by="external", note="Resource is back IN_SYNC (fixed outside Plumb).")
            return None

        diffs = drift.get("PropertyDifferences") or []
        decision = decide(resource_type, status, diffs)
        fields: dict[str, Any] = dict(
            kind="drift", source=source, stack=stack, logical_id=logical_id, physical_id=physical_id,
            resource_type=resource_type, drift_status=status, differences=_slim(diffs),
            expected=(drift.get("ExpectedProperties") or "")[:8000],
            actual=(drift.get("ActualProperties") or "")[:8000],
            severity=decision.severity, action=decision.action, rule_id=decision.rule_id,
            why=decision.why, properties=decision.properties,
        )
        if change:
            fields.update(actor=change.actor, actor_arn=change.actor_arn, event_name=change.event_name,
                          changed_at=change.changed_at_ms or None, source_ip=change.source_ip,
                          cloudtrail_event_id=change.event_id)

        if open_iid:
            prev = L.get(open_iid) or {}
            iid = open_iid
            waiting = prev.get("status") in ("NOTIFIED", "AWAITING_APPROVAL", "DRY_RUN", "ESCALATED")
            if waiting and prev.get("differences") == fields["differences"]:
                # Same drift, already waiting on a human. Do not re-notify every scan (alert fatigue).
                L.log(iid, "detect", f"Still drifted, unchanged ({source}). Waiting on {prev.get('status')}.")
                return L.get(iid)
            L.update(open_iid, **{k: v for k, v in fields.items() if k != "kind"})
            L.log(iid, "detect", f"Drift changed again ({source}): {_summary(diffs)}")
        else:
            inc = L.create(status="DETECTED", **fields)
            iid = inc["id"]
            L.set_open(physical_id, iid)
            who = f" by {change.actor} ({change.event_name})" if change else ""
            L.log(iid, "detect", f"{status} {resource_type} {logical_id}{who} via {source}: {_summary(diffs)}")
            metric("DriftDetected")
            if change and change.changed_at_ms:
                mttd = max(0, inc["detected_at"] - change.changed_at_ms)
                L.update(iid, mttd_ms=mttd)
                metric("MTTD", mttd, "Milliseconds")

        _route(deps, iid, decision, drift, stack, logical_id, physical_id, resource_type)
        return L.get(iid)
    finally:
        L.release(physical_id)


def _route(deps, iid, decision: Decision, drift, stack, logical_id, physical_id, resource_type):
    L = deps.ledger
    L.log(iid, "decide", f"Policy {decision.rule_id}: {decision.severity} -> {decision.action}. {decision.why}")

    ex = L.exemption(physical_id)
    if ex:
        L.update(iid, status="EXEMPT")
        L.clear_open(physical_id)
        L.log(iid, "decide", f"Exempt until {time.strftime('%Y-%m-%d %H:%M', time.gmtime(ex['expires_at']))} UTC "
                             f"({ex.get('reason')}, by {ex.get('by')}). No action.")
        return

    if decision.action == "auto_revert":
        if deps.mode() == "dry-run":
            L.update(iid, status="DRY_RUN")
            L.log(iid, "decide", "Dry-run mode: would auto-revert, but taking no action.")
            _notify(deps, iid, "Drift detected (dry-run, not reverted)")
            return
        apply_revert(deps, iid, drift, stack, logical_id, physical_id, resource_type, by="policy")
    elif decision.action == "approve":
        L.update(iid, status="AWAITING_APPROVAL")
        L.log(iid, "decide", "Waiting for a human: Revert to Git, or Accept and codify.")
        _notify(deps, iid, "Drift needs approval")
    else:
        L.update(iid, status="NOTIFIED")
        L.log(iid, "notify", "Owner notified. The fix belongs in Git (update the template), not the console.")
        _notify(deps, iid, "Drift detected (notify only)")


def apply_revert(deps, iid, drift, stack, logical_id, physical_id, resource_type, by: str) -> None:
    L, s = deps.ledger, deps.settings
    n = L.bump(physical_id, s.breaker_window_s)
    if n > s.breaker_limit:
        L.update(iid, status="ESCALATED")
        L.log(iid, "decide", f"Circuit breaker open: {n} remediations in {s.breaker_window_s // 60} min. "
                             "Something keeps changing this resource back. Stopping and paging a human.")
        metric("Escalations")
        _notify(deps, iid, "Circuit breaker tripped, human needed")
        return

    L.update(iid, status="REMEDIATING")
    for rnd in (1, 2):  # converge: revert, verify, and retry once if another change raced us
        props = top_level_properties(drift.get("PropertyDifferences") or [])
        try:
            for action in revert(deps.client, resource_type, physical_id, props, drift):
                L.log(iid, "act", action)
        except Exception as e:  # noqa: BLE001 (we record every failure in the ledger)
            L.update(iid, status="FAILED", error=str(e)[:500])
            L.log(iid, "error", f"Revert failed: {e}")
            metric("RemediationFailed")
            _notify(deps, iid, "Revert FAILED")
            return
        drift = _verify(deps, stack, logical_id)
        if drift["StackResourceDriftStatus"] == "IN_SYNC":
            _resolve(deps, iid, by=by, note=f"Verified: CloudFormation reports IN_SYNC (round {rnd}).")
            metric("AutoRemediated" if by == "policy" else "ManualRemediated")
            return
        L.log(iid, "verify", f"Still {drift['StackResourceDriftStatus']} after round {rnd}: "
                             f"{_summary(drift.get('PropertyDifferences') or [])}")

    L.update(iid, status="FAILED", error="did not converge after 2 rounds")
    metric("RemediationFailed")
    _notify(deps, iid, "Revert did not converge")


def _verify(deps, stack, logical_id) -> dict:
    drift = {}
    for _ in range(4):  # eventual consistency: give the API a few seconds to reflect our change
        drift = detect(deps, stack, logical_id)
        if drift["StackResourceDriftStatus"] == "IN_SYNC":
            return drift
        time.sleep(3)
    return drift


def _resolve(deps, iid, by: str, note: str) -> None:
    L = deps.ledger
    inc = L.get(iid) or {}
    now = now_ms()
    L.log(iid, "verify", note)
    if inc.get("changed_at"):
        # MTTR = change (CloudTrail eventTime) -> verified IN_SYNC. Only honest when we know the change time.
        mttr = max(0, now - int(inc["changed_at"]))
        L.update(iid, status="RESOLVED", resolved_at=now, resolved_by=by, mttr_ms=mttr)
        metric("MTTR", mttr, "Milliseconds")
    else:
        # Found by the scan: change time unknown. Record detection -> fixed, kept separate from MTTR.
        L.update(iid, status="RESOLVED", resolved_at=now, resolved_by=by,
                 fix_ms=max(0, now - int(inc.get("detected_at", now))))
    if inc.get("physical_id"):
        L.clear_open(inc["physical_id"])
    _notify(deps, iid, "Drift reverted" if by != "external" else "Drift cleared")


def _notify(deps, iid, headline):
    inc = deps.ledger.get(iid) or {}
    try:
        publish(deps.client("sns"), deps.settings.topic_arn, inc, headline)
    except Exception as e:  # notification failure must never break remediation
        print(f"notify failed: {e}")


def _acquire(L, key, wait_s: int = 30) -> bool:
    """Bounded wait: a console edit often fires 2+ API calls (revoke + authorize) within
    seconds. The second run waits, then sees the final state with a fresh drift check."""
    deadline = time.time() + wait_s
    while True:
        if L.acquire(key):
            return True
        if time.time() > deadline:
            return False
        time.sleep(2)


# human actions (from the console)

def manual_revert(deps, iid: str, approved_by: str) -> dict:
    L = deps.ledger
    inc = L.get(iid)
    if not inc:
        raise NotFound(iid)
    pid = inc["physical_id"]
    if not _acquire(L, pid):
        raise RuntimeError("resource is locked by another run, try again")
    try:
        L.log(iid, "decide", f"Revert approved by {approved_by}.")
        drift = detect(deps, inc["stack"], inc["logical_id"])
        if drift["StackResourceDriftStatus"] == "IN_SYNC":
            _resolve(deps, iid, by=f"human:{approved_by}", note="Already IN_SYNC, nothing to revert.")
        else:
            apply_revert(deps, iid, drift, inc["stack"], inc["logical_id"], pid, inc["resource_type"],
                         by=f"human:{approved_by}")
    finally:
        L.release(pid)
    return L.get(iid)


def accept(deps, iid: str, accepted_by: str, hours: int = 72) -> dict:
    """Accept the live value as intended. Plumb stops flagging it for `hours`. During that
    window the team must update the template in Git, or the next scan flags it again."""
    L = deps.ledger
    inc = L.get(iid)
    if not inc:
        raise NotFound(iid)
    L.exempt(inc["physical_id"], hours, reason=f"accepted drift {iid}, must be codified in Git", by=accepted_by)
    L.update(iid, status="ACCEPTED", resolved_at=now_ms(), resolved_by=f"human:{accepted_by}")
    L.clear_open(inc["physical_id"])
    L.log(iid, "decide", f"Accepted by {accepted_by}. Exempt for {hours}h; update the template in Git before then.")
    return L.get(iid)


# full scan (safety net)

def sweep(deps, only: list[str] | None = None) -> dict:
    """Event-driven detection is fast but can miss changes (an API we don't watch,
    a dropped event). The scheduled full scan guarantees eventual detection."""
    cfn = deps.client("cloudformation")
    stacks = []
    for page in cfn.get_paginator("describe_stacks").paginate():
        for st in page["Stacks"]:
            if st["StackStatus"].startswith("DELETE"):
                continue
            if only and st["StackName"] not in only:
                continue
            if any(t["Key"] == deps.settings.governed_tag and t["Value"] == "true" for t in st.get("Tags", [])):
                stacks.append(st["StackName"])

    report = []
    for name in stacks:
        det = cfn.detect_stack_drift(StackName=name)["StackDriftDetectionId"]
        for _ in range(45):
            st = cfn.describe_stack_drift_detection_status(StackDriftDetectionId=det)
            if st["DetectionStatus"] != "DETECTION_IN_PROGRESS":
                break
            time.sleep(2)
        drifts = cfn.describe_stack_resource_drifts(
            StackName=name, StackResourceDriftStatusFilters=["MODIFIED", "DELETED"])["StackResourceDrifts"]
        for d in drifts:
            process(deps, stack=name, logical_id=d["LogicalResourceId"], physical_id=d["PhysicalResourceId"],
                    resource_type=d["ResourceType"], source="scheduled-scan", drift=d)
        report.append({"stack": name, "status": st.get("StackDriftStatus", "UNKNOWN"), "drifted": len(drifts)})
    if not only:
        deps.ledger.put_meta("last-sweep", at=now_ms(), stacks=report)
    metric("ScansCompleted")
    return {"stacks": report}


def from_cloudtrail(deps, change: ChangeEvent) -> list[dict]:
    out = []
    for rid in change.resource_ids:
        ref = resolve(deps, rid)
        if not ref:
            print(json.dumps({"skip": rid, "reason": "not managed by CloudFormation (Config covers it)"}))
            continue
        if not is_governed(deps, ref["stack"]):
            print(json.dumps({"skip": rid, "reason": f"stack {ref['stack']} not opted in"}))
            continue
        inc = process(deps, physical_id=rid, source="cloudtrail", change=change, **ref)
        if inc:
            out.append(inc)
    return out
