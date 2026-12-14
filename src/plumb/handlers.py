"""Lambda entry points. There are two functions, so each IAM role holds only what its job needs:

  drift_handler       CloudTrail change events, the scheduled scan, and console actions
  compliance_handler  AWS Config compliance-change events
"""
from __future__ import annotations

import json

from . import compliance, drift
from .events import ignore_reason, parse
from .settings import Deps, Settings

_DEPS: Deps | None = None


def _deps() -> Deps:
    global _DEPS  # reused across warm invocations (clients and the mode cache)
    if _DEPS is None:
        _DEPS = Deps(Settings.from_env())
    return _DEPS


def drift_handler(event, context=None):
    deps = _deps()
    action = event.get("plumb_action")
    if action == "sweep" or event.get("detail-type") == "Scheduled Event":
        return drift.sweep(deps, event.get("stacks"))
    if action == "revert":
        return drift.manual_revert(deps, event["incident_id"], event.get("by", "console"))
    if action == "accept":
        return drift.accept(deps, event["incident_id"], event.get("by", "console"), int(event.get("hours", 72)))
    if action == "exempt":
        deps.ledger.exempt(event["physical_id"], int(event.get("hours", 24)), event.get("reason", "maintenance"),
                           event.get("by", "console"))
        return {"ok": True}

    if event.get("detail-type") == "AWS API Call via CloudTrail":
        change = parse(event)
        if not change:
            return {"ignored": "not a watched API call"}
        reason = ignore_reason(change, deps.settings.ignore_roles)
        if reason:
            print(json.dumps({"ignored": change.event_name, "reason": reason}))
            return {"ignored": reason}
        return {"incidents": [i["id"] for i in drift.from_cloudtrail(deps, change)]}

    return {"ignored": "unknown event"}


def compliance_handler(event, context=None):
    inc = compliance.handle(_deps(), event.get("detail") or {})
    return {"incident": inc["id"] if inc else None}
