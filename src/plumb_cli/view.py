"""Turn raw ledger incidents into what people read. Shared by the CLI and the web UI."""
from __future__ import annotations

import json
import time
from pathlib import Path

from plumb import explain

POLICY_FILE = Path(explain.__file__).with_name("remediation_policy.json")


def policy() -> list[dict]:
    return explain.policy_rows(json.loads(POLICY_FILE.read_text()))


def short(iid: str) -> str:
    return iid.rsplit("-", 1)[-1]


def ago(ms: int | None) -> str:
    if not ms:
        return "never"
    s = int(time.time() - ms / 1000)
    if s < 45:
        return "just now"
    if s < 3600:
        return f"{max(1, s // 60)} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def _diff_rows(i: dict) -> list[dict]:
    rows = []
    for d in i.get("differences") or []:
        # CloudFormation reports "null" for a value that does not exist on that side
        exp, act = ((v if v != "null" else "") for v in (d.get("ExpectedValue") or "", d.get("ActualValue") or ""))
        if i.get("resource_type") == "AWS::EC2::SecurityGroup" and "Ingress" in d.get("PropertyPath", ""):
            exp, act = _rule(exp), _rule(act)
        elif d.get("PropertyPath", "").startswith("/Tags"):
            exp, act = _tag(exp), _tag(act)
        rows.append({"path": d.get("PropertyPath", ""), "git": exp or "(not there)", "live": act or "(not there)"})
    return rows


def _tag(v: str) -> str:
    try:
        t = json.loads(v)
        return f"{t['Key']} = {t['Value']}"
    except (TypeError, ValueError, KeyError):
        return v


def _rule(v: str) -> str:
    try:
        r = json.loads(v)
    except (TypeError, ValueError):
        return v
    if not isinstance(r, dict):
        return v
    return f"{explain.port_phrase(r)} from {explain.source_phrase(r)} ({r.get('CidrIp') or r.get('CidrIpv6') or ''})".replace(" ()", "")


def decorate(i: dict) -> dict:
    """Add the plain-English fields the UI and CLI show."""
    st = explain.state(i)
    return {**i,
            "short": short(i["id"]),
            "what": explain.what(i),
            "where": explain.where(i),
            "who": explain.who(i),
            "outcome": explain.outcome(i),
            "state": st,
            "state_label": explain.LABEL[st],
            "can_undo": i.get("kind") == "drift" and i.get("status") in ("AWAITING_APPROVAL", "NOTIFIED", "DRY_RUN", "ESCALATED", "FAILED"),
            "can_keep": i.get("kind") == "drift" and i.get("status") in ("AWAITING_APPROVAL", "NOTIFIED", "DRY_RUN", "ESCALATED"),
            "diff": _diff_rows(i),
            "steps": [{"t": t.get("t"), "text": explain.step(t), "raw": t.get("msg")} for t in i.get("timeline", [])]}


def visible(incidents: list[dict]) -> list[dict]:
    """Hide internal book-keeping records (a Config finding handed to the drift loop, a retry)."""
    return [i for i in incidents if explain.state(i) != "internal"]


def stats(incidents: list[dict]) -> dict:
    week = [i for i in incidents if time.time() * 1000 - i.get("detected_at", 0) < 7 * 86_400_000]
    auto = [i for i in week if i.get("status") == "RESOLVED"
            and i.get("resolved_by") in ("policy", "ssm-automation", "config-reevaluation")]
    times = sorted(i["mttr_ms"] for i in incidents if i.get("mttr_ms") is not None and i.get("status") == "RESOLVED"
                   and i.get("resolved_by") == "policy")
    detect = sorted(i["mttd_ms"] for i in incidents if i.get("mttd_ms") is not None)
    med = lambda v: v[len(v) // 2] if v else None  # noqa: E731
    return {"changes_7d": len(visible(week)), "auto_fixed_7d": len(auto),
            "median_fix_ms": med(times), "median_notice_ms": med(detect)}


def find(incidents: list[dict], ref: str) -> dict:
    """Accept a full id, or its last 4 characters as shown in lists."""
    hits = [i for i in incidents if i["id"] == ref or i["id"].endswith("-" + ref) or short(i["id"]) == ref]
    if not hits:
        raise LookupError(f"No incident '{ref}'. See `plumb history`.")
    if len(hits) > 1:
        raise LookupError(f"'{ref}' matches {len(hits)} incidents; use the full id.")
    return hits[0]
