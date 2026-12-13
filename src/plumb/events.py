"""SENSE: turn a CloudTrail 'AWS API Call' event into a ChangeEvent.

CloudTrail records every mutating API call: console clicks, CLI and SDK alike.
EventBridge delivers the calls we subscribe to (infra/events.tf), usually within
a few minutes. A daily drift scan can take up to 24 hours, so this is much faster.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# API calls that can change the resource types Plumb governs. One file is the single source
# of truth: Terraform builds the EventBridge pattern from it (infra/events.tf).
WATCHED: dict[str, set[str]] = {
    src: set(names) for src, names in json.loads(Path(__file__).with_name("watched_events.json").read_text()).items()
}


@dataclass
class ChangeEvent:
    event_id: str
    event_source: str
    event_name: str
    resource_ids: list[str]
    actor_arn: str
    actor: str
    changed_at_ms: int
    source_ip: str = ""
    user_agent: str = ""
    invoked_by: str = ""


def _ids(source: str, name: str, rp: dict[str, Any]) -> list[str]:
    rp = rp or {}
    if source == "ec2.amazonaws.com":
        if name in ("CreateTags", "DeleteTags"):
            items = (rp.get("resourcesSet") or {}).get("items") or []
            return [i["resourceId"] for i in items if i.get("resourceId")]
        if name == "ModifySecurityGroupRules":
            req = rp.get("ModifySecurityGroupRulesRequest") or rp
            gid = req.get("GroupId") or req.get("groupId")
            return [gid] if gid else []
        return [rp["groupId"]] if rp.get("groupId") else []
    if source == "s3.amazonaws.com":
        return [rp["bucketName"]] if rp.get("bucketName") else []
    if source == "ssm.amazonaws.com":
        rid = rp.get("name") or rp.get("resourceId")
        if not rid:
            return []
        # SSM tag APIs use the name without a leading slash; CloudFormation uses it with one.
        return [rid if rid.startswith("/") or name in ("PutParameter", "DeleteParameter") else "/" + rid]
    return []


def short_actor(arn: str) -> str:
    """'arn:aws:sts::1:assumed-role/Admin/alice' -> 'Admin/alice'; 'arn:aws:iam::1:user/bob' -> 'user/bob'."""
    if not arn:
        return "unknown"
    tail = arn.split(":", 5)[-1]
    if tail.startswith("assumed-role/"):
        return tail[len("assumed-role/"):]
    return tail


def parse(event: dict[str, Any]) -> ChangeEvent | None:
    d = event.get("detail") or {}
    source, name = d.get("eventSource", ""), d.get("eventName", "")
    if name not in WATCHED.get(source, set()):
        return None
    if d.get("errorCode"):  # the call failed, so nothing changed
        return None
    ids = _ids(source, name, d.get("requestParameters") or {})
    if not ids:
        return None
    ui = d.get("userIdentity") or {}
    arn = ui.get("arn", "")
    try:
        ts = int(datetime.fromisoformat(d["eventTime"].replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        ts = 0
    return ChangeEvent(
        event_id=d.get("eventID", ""),
        event_source=source,
        event_name=name,
        resource_ids=ids,
        actor_arn=arn,
        actor=short_actor(arn) if ui.get("type") != "Root" else "root",
        changed_at_ms=ts,
        source_ip=d.get("sourceIPAddress", ""),
        user_agent=d.get("userAgent", ""),
        invoked_by=ui.get("invokedBy", "") or "",
    )


def ignore_reason(change: ChangeEvent, ignore_roles: list[str]) -> str | None:
    """Loop guard. Plumb's own fixes and CloudFormation deploys also show up in CloudTrail.
    Without this check, every fix would trigger another detection run."""
    if change.invoked_by == "cloudformation.amazonaws.com" or change.user_agent == "cloudformation.amazonaws.com":
        return "change made by CloudFormation itself (a legitimate deploy)"
    for role in ignore_roles:
        if f":assumed-role/{role}/" in change.actor_arn:
            return f"change made by Plumb ({role}) (loop guard)"
    return None
