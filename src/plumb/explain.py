"""Plain-English descriptions of incidents.

Every surface (CLI, console, email) describes incidents with these functions, so a change reads
the same everywhere:

    what(i)     "Port 22 (SSH) was opened to the whole internet"
    where(i)    "ApiSecurityGroup in stack payments-api"
    outcome(i)  "Plumb closed it 6s later."
    state(i)    "fixed" | "needs-you" | "reported" | "working" | "off" | "problem" | "kept"
"""
from __future__ import annotations

import json
from typing import Any

PORTS = {22: "SSH", 3389: "Remote Desktop", 3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis",
         27017: "MongoDB", 9200: "Elasticsearch", 80: "HTTP", 443: "HTTPS", 8080: "HTTP-alt"}

NOUN = {"AWS::EC2::SecurityGroup": "firewall (security group)", "AWS::S3::Bucket": "bucket",
        "AWS::SSM::Parameter": "setting (SSM parameter)", "AWS::EC2::VPC": "network (VPC)"}

# Config rules, for resources that belong to no stack
RULES = {
    "restricted-ssh": "SSH is open to the whole internet on a security group that is not in any stack",
    "s3-public-access": "A bucket that is not in any stack has public-access protection turned off",
    "s3-versioning": "A bucket that is not in any stack has versioning turned off",
    "required-tags": "A resource is missing its owner / cost-center tags",
}

# Statuses grouped into what a person actually needs to know
STATE = {
    "RESOLVED": "fixed", "AWAITING_APPROVAL": "needs-you", "NOTIFIED": "reported",
    "DETECTED": "working", "REMEDIATING": "working", "DRY_RUN": "off",
    "ESCALATED": "problem", "FAILED": "problem", "ACCEPTED": "kept", "EXEMPT": "kept",
    "DEFERRED": "internal", "SUPERSEDED": "internal",
}
LABEL = {"fixed": "Fixed", "needs-you": "Needs you", "reported": "Reported", "working": "Fixing…",
         "off": "Not fixed (auto-fix off)", "problem": "Needs attention", "kept": "Kept", "internal": "Handled"}


def _json(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if v else None
    except (TypeError, ValueError):
        return None


def duration(ms: int | float | None) -> str:
    if ms is None:
        return "-"
    s = int(ms) // 1000
    if s < 60:
        return f"{max(s, 1)}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    if s < 86400:
        return f"{s // 3600}h {s % 3600 // 60:02d}m"
    return f"{s // 86400}d"


def port_phrase(rule: dict) -> str:
    lo, hi = rule.get("FromPort"), rule.get("ToPort")
    proto = str(rule.get("IpProtocol", "tcp"))
    if proto in ("-1", "all"):
        return "All traffic"
    if lo is None:
        return "A port"
    lo, hi = int(lo), int(hi if hi is not None else lo)
    if lo != hi:
        return f"Ports {lo}-{hi}"
    name = PORTS.get(lo)
    return f"Port {lo} ({name})" if name else f"Port {lo}"


def source_phrase(rule: dict) -> str:
    cidr = rule.get("CidrIp") or rule.get("CidrIpv6") or ""
    if cidr in ("0.0.0.0/0", "::/0"):
        return "the whole internet"
    if rule.get("SourceSecurityGroupId"):
        return f"security group {rule['SourceSecurityGroupId']}"
    return cidr or "a new source"


def _sg(diffs: list[dict]) -> str:
    adds = [d for d in diffs if d.get("DifferenceType") == "ADD" and "Ingress" in d.get("PropertyPath", "")]
    if adds:
        r = _json(adds[0].get("ActualValue")) or {}
        more = f" (+{len(adds) - 1} more)" if len(adds) > 1 else ""
        return f"{port_phrase(r)} was opened to {source_phrase(r)}{more}"
    if any(d.get("DifferenceType") == "REMOVE" and "Ingress" in d.get("PropertyPath", "") for d in diffs):
        return "An allowed inbound rule was removed"
    if any("Egress" in d.get("PropertyPath", "") for d in diffs):
        return "Outbound firewall rules were changed"
    return "Firewall rules were changed"


def _s3(diffs: list[dict]) -> str:
    paths = " ".join(d.get("PropertyPath", "") for d in diffs)
    if "PublicAccessBlock" in paths:
        removed = any(d.get("DifferenceType") == "REMOVE" for d in diffs) or any(
            str(d.get("ActualValue")).lower() == "false" for d in diffs)
        return "Public-access protection was turned off" if removed else "Public-access protection was changed"
    if "Versioning" in paths:
        actual = next((d.get("ActualValue") for d in diffs if "Versioning" in d.get("PropertyPath", "")), "")
        return "Versioning was turned off" if str(actual) in ("Suspended", "") else "Versioning was changed"
    if "Encryption" in paths:
        return "Encryption settings were changed"
    return ""


def _tags(diffs: list[dict]) -> str:
    removed = [(_json(d.get("ExpectedValue")) or {}).get("Key") for d in diffs if d.get("DifferenceType") == "REMOVE"]
    added = [(_json(d.get("ActualValue")) or {}).get("Key") for d in diffs if d.get("DifferenceType") == "ADD"]
    removed, added = [k for k in removed if k], [k for k in added if k]
    if removed and not added:
        return f"Tag {', '.join(removed)} was removed"
    if added and not removed:
        return f"Tag {', '.join(added)} was added"
    return "Tags were changed"


def what(i: dict) -> str:
    """One sentence: what changed, in words a person uses."""
    if i.get("kind") == "compliance":
        rule = str(i.get("rule_name") or i.get("rule_id") or "")
        for k, v in RULES.items():
            if rule.endswith(k):
                return v
        return f"AWS Config rule {rule} was broken"
    diffs = i.get("differences") or []
    rtype = i.get("resource_type", "")
    if i.get("drift_status") == "DELETED":
        return f"The {NOUN.get(rtype, 'resource')} was deleted outside CloudFormation"
    paths = [d.get("PropertyPath", "") for d in diffs]
    if paths and all(p.startswith("/Tags") for p in paths):
        return _tags(diffs)
    if rtype == "AWS::EC2::SecurityGroup":
        return _sg(diffs)
    if rtype == "AWS::S3::Bucket" and _s3(diffs):
        return _s3(diffs)
    if rtype == "AWS::SSM::Parameter":
        d = next((d for d in diffs if d.get("PropertyPath") == "/Value"), None)
        if d:
            return f"Value was changed from {d.get('ExpectedValue')} to {d.get('ActualValue')}"
    props = sorted({p.strip("/").split("/")[0] for p in paths if p})
    return f"{', '.join(props) or 'Settings'} changed" if props else "It no longer matches Git"


def where(i: dict) -> str:
    name = i.get("logical_id") or i.get("physical_id") or "a resource"
    return f"{name} in stack {i['stack']}" if i.get("stack") and i.get("kind") != "compliance" else str(i.get("physical_id") or name)


def who(i: dict) -> str:
    a = i.get("actor")
    if a:
        return a
    return {"scheduled-scan": "found by the regular check", "aws-config": "found by AWS Config"}.get(i.get("source", ""), "unknown")


def state(i: dict) -> str:
    if i.get("kind") == "compliance" and i.get("stack"):
        return "internal"  # AWS Config's echo of a change the stack's drift check already handles
    return STATE.get(i.get("status", ""), "working")


def outcome(i: dict) -> str:
    """One sentence: what happened about it, and what (if anything) the reader should do."""
    s, by = i.get("status"), str(i.get("resolved_by") or "")
    took = i.get("mttr_ms") if i.get("mttr_ms") is not None else i.get("fix_ms")
    if s == "RESOLVED":
        if by.startswith("human:"):
            return f"Put back to match Git after {by[6:]} approved it."
        if by == "external":
            return "Someone changed it back by hand. It matches Git again."
        if by == "ssm-automation":
            return f"Plumb ran an AWS fix-it runbook. AWS Config confirmed it is safe ({duration(took)})."
        if by == "config-reevaluation":
            return "AWS Config confirmed it is safe again."
        if i.get("source") == "scheduled-scan":  # no CloudTrail event, so the time of the change is unknown
            return f"Plumb put it back {duration(took)} after finding it, and checked that it matches Git."
        return f"Plumb put it back {duration(took)} after the change, and checked that it matches Git."
    if s == "AWAITING_APPROVAL":
        return "Plumb did not touch it, because this kind of change is sometimes on purpose. Undo it, or keep it and update Git."
    if s == "NOTIFIED":
        return "Low risk, so Plumb only reported it. Update the template in Git, or undo it."
    if s == "DRY_RUN":
        return "Auto-fix is off, so Plumb only recorded this. Undo it now, or turn auto-fix on."
    if s == "ESCALATED":
        return "Plumb stopped fixing it because it keeps being changed back. Find out who or what is changing it."
    if s == "FAILED":
        return f"Plumb could not fix it: {short_error(i.get('error'))}"
    if s == "ACCEPTED":
        return f"Kept on purpose by {by[6:] if by.startswith('human:') else 'a person'}. Update Git within 72 hours, or Plumb flags it again."
    if s == "EXEMPT":
        return "Ignored: this resource is temporarily exempt."
    if s == "DEFERRED":
        return "Handled by the drift check for its stack."
    if s == "SUPERSEDED":
        return "Retried in a newer incident."
    return "Plumb is working on it…"


def short_error(err: str | None) -> str:
    """AWS errors are long; keep the part a person needs."""
    import re
    err = str(err or "unknown error")
    m = re.search(r"not authorized to perform: ([\w:]+)", err)
    if m:
        return f"its AWS role is not allowed to call {m.group(1)} on this resource. Check the IAM policy in infra/iam.tf."
    err = re.sub(r"^An error occurred \((\w+)\) when calling the (\w+) operation: ", r"\2 failed (\1): ", err)
    return err if len(err) <= 160 else err[:157] + "…"


def step(t: dict) -> str:
    """Translate a timeline entry into a short plain sentence."""
    msg, stage = t.get("msg", ""), t.get("stage", "")
    if stage == "detect" and msg.startswith(("MODIFIED", "DELETED")):
        return "Noticed the change and compared it with Git."
    if stage == "detect" and msg.startswith("AWS Config"):
        return "AWS Config flagged it."
    if stage == "decide" and msg.startswith("Policy "):
        rule = msg.split(":")[0][7:]
        action = msg.split("->")[1].split(".")[0].strip() if "->" in msg else ""
        return {"auto_revert": f"Rule {rule}: risky, so undo automatically.",
                "approve": f"Rule {rule}: could be on purpose, so ask a person.",
                "notify": f"Rule {rule}: low risk, so only report it."}.get(action, msg)
    if msg.startswith("Waiting for a human"):
        return "Waiting for you: undo it, or keep it and update Git."
    if msg.startswith("Owner notified"):
        return "Reported it. The lasting fix is to update the template in Git."
    if stage == "error" or msg.startswith("Revert failed"):
        return "Could not undo it: " + short_error(msg.split(": ", 1)[-1])
    if stage == "act":
        import re
        m = re.match(r"revoked ingress (\S+) from (\S+)", msg)
        if m:
            return f"Removed the extra rule ({m.group(1)} from {m.group(2)})."
        if msg.startswith("restored public access block"):
            return "Turned public-access protection back on."
        if msg.startswith("restored versioning="):
            return "Turned versioning back on."
        m = re.match(r"restored value '(.*)' -> '(.*)'", msg)
        if m:
            return f"Set the value back from {m.group(1)} to {m.group(2)}."
        m = re.match(r"cloudcontrol patched (.+)", msg)
        if m:
            return f"Put {m.group(1)} back to match Git."
        return msg[0].upper() + msg[1:] + ("." if not msg.endswith(".") else "")
    if stage == "verify" and "IN_SYNC" in msg:
        return "Checked again: it matches Git."
    if stage == "verify" and "COMPLIANT" in msg:
        return "AWS Config checked again: it is safe."
    return msg


def policy_rows(policy: dict) -> list[dict]:
    """The remediation policy as a table a person can read."""
    action = {"auto_revert": "Undo automatically", "approve": "Ask you first", "notify": "Tell you"}
    rows = [{"what": r.get("label") or f"{r['resource_type']} {r['property']}", "severity": r["severity"],
             "action": action.get(r["action"], r["action"]), "why": r["why"]} for r in policy.get("rules", [])]
    d = policy.get("deleted")
    if d:
        rows.append({"what": "A resource was deleted by hand", "severity": d["severity"],
                     "action": action.get(d["action"], d["action"]), "why": d["why"]})
    df = policy.get("default")
    if df:
        rows.append({"what": "Anything else", "severity": df["severity"],
                     "action": action.get(df["action"], df["action"]), "why": df["why"]})
    return rows
