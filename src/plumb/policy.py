"""DECIDE: map a drift (which properties changed) to a severity and an action.

Actions:
  auto_revert  Plumb restores the declared state immediately.
  approve      Plumb records the incident and waits for a human to click Revert (or Accept).
  notify       Record and notify only. The right fix is a change in Git.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

SEVERITY = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_POLICY_PATH = Path(__file__).with_name("remediation_policy.json")


@dataclass
class Decision:
    action: str
    severity: str
    rule_id: str
    why: str
    properties: list[str] = field(default_factory=list)


def load_policy(path: Path = _POLICY_PATH) -> dict:
    return json.loads(path.read_text())


def top_level_properties(differences: list[dict]) -> list[str]:
    """'/SecurityGroupIngress/1/CidrIp' -> 'SecurityGroupIngress' (deduplicated, order kept)."""
    out: list[str] = []
    for d in differences or []:
        parts = [p for p in d.get("PropertyPath", "").split("/") if p]
        if parts and parts[0] not in out:
            out.append(parts[0])
    return out


def _match(rule: dict, resource_type: str, prop: str) -> bool:
    return rule["resource_type"] in ("*", resource_type) and rule["property"] == prop


def decide(resource_type: str, drift_status: str, differences: list[dict], policy: dict | None = None) -> Decision:
    policy = policy or load_policy()
    props = top_level_properties(differences)
    if drift_status == "DELETED":
        r = policy["deleted"]
        return Decision(r["action"], r["severity"], r["id"], r["why"], props)

    best = None
    for prop in props:
        rule = next((r for r in policy["rules"] if _match(r, resource_type, prop)), policy["default"])
        if best is None or SEVERITY[rule["severity"]] > SEVERITY[best["severity"]]:
            best = rule
    best = best or policy["default"]
    return Decision(best["action"], best["severity"], best["id"], best["why"], props)
