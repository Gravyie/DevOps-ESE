"""ACT: put a drifted resource back to the state declared in the CloudFormation template.

Two strategies:
  1. Specialised reverters for types whose semantics we know (security groups,
     S3, SSM parameters). They make the smallest possible change, for example
     revoking only the one rogue rule instead of rewriting the whole group.
  2. A generic fallback through the AWS Cloud Control API, which can update
     (almost) any CloudFormation resource type from a JSON Patch.

Why not just redeploy the stack? CloudFormation compares the template with its
own record of the last deploy, not with what is live. An unchanged template
returns "No updates are to be performed" and the drift stays. Re-applying the
template does not fix drift, so an explicit revert is needed.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

_PROTO = {"6": "tcp", "17": "udp", "1": "icmp", "58": "icmpv6", "-1": "-1", "all": "-1"}


# Security groups

def _rule_key(rule: dict[str, Any]) -> tuple:
    proto = _PROTO.get(str(rule.get("IpProtocol", "")).lower(), str(rule.get("IpProtocol", "")).lower())
    ports = (None, None) if proto == "-1" else (int(rule.get("FromPort", -1)), int(rule.get("ToPort", -1)))
    return (
        proto, *ports,
        rule.get("CidrIp"), rule.get("CidrIpv6"),
        rule.get("SourceSecurityGroupId"), rule.get("SourcePrefixListId"),
    )


def _to_permission(key: tuple) -> dict[str, Any]:
    proto, frm, to, cidr4, cidr6, sg, pl = key
    perm: dict[str, Any] = {"IpProtocol": proto}
    if proto != "-1":
        perm.update(FromPort=frm, ToPort=to)
    if cidr4:
        perm["IpRanges"] = [{"CidrIp": cidr4}]
    if cidr6:
        perm["Ipv6Ranges"] = [{"CidrIpv6": cidr6}]
    if sg:
        perm["UserIdGroupPairs"] = [{"GroupId": sg}]
    if pl:
        perm["PrefixListIds"] = [{"PrefixListId": pl}]
    return perm


def sg_rule_diff(expected: list[dict], actual: list[dict]) -> tuple[list[tuple], list[tuple]]:
    """Return (rules to revoke, rules to authorize). Descriptions are ignored on purpose:
    a rule is defined by protocol, ports and source."""
    exp = {_rule_key(r) for r in expected or []}
    act = {_rule_key(r) for r in actual or []}
    return sorted(act - exp, key=str), sorted(exp - act, key=str)


def _revert_sg(clients, physical_id: str, prop: str, expected: dict, actual: dict) -> list[str]:
    if prop not in ("SecurityGroupIngress", "SecurityGroupEgress"):
        raise NotImplementedError(prop)  # e.g. Tags -> Cloud Control fallback
    ec2 = clients("ec2")
    direction = "ingress" if prop == "SecurityGroupIngress" else "egress"
    revoke, authorize = sg_rule_diff(expected.get(prop, []), actual.get(prop, []))
    done = []
    for key in revoke:
        fn = ec2.revoke_security_group_ingress if direction == "ingress" else ec2.revoke_security_group_egress
        fn(GroupId=physical_id, IpPermissions=[_to_permission(key)])
        done.append(f"revoked {direction} {_describe(key)}")
    for key in authorize:
        fn = ec2.authorize_security_group_ingress if direction == "ingress" else ec2.authorize_security_group_egress
        fn(GroupId=physical_id, IpPermissions=[_to_permission(key)])
        done.append(f"restored {direction} {_describe(key)}")
    return done


def _describe(key: tuple) -> str:
    proto, frm, to, cidr4, cidr6, sg, pl = key
    ports = "all" if proto == "-1" else (str(frm) if frm == to else f"{frm}-{to}")
    return f"{proto}/{ports} from {cidr4 or cidr6 or sg or pl}"


# S3

def _revert_s3(clients, physical_id: str, prop: str, expected: dict, actual: dict) -> list[str]:
    s3 = clients("s3")
    if prop == "PublicAccessBlockConfiguration":
        want = expected.get(prop) or {}
        cfg = {k: bool(want.get(k, False)) for k in
               ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}
        s3.put_public_access_block(Bucket=physical_id, PublicAccessBlockConfiguration=cfg)
        return [f"restored public access block {cfg}"]
    if prop == "VersioningConfiguration":
        status = (expected.get(prop) or {}).get("Status", "Enabled")
        s3.put_bucket_versioning(Bucket=physical_id, VersioningConfiguration={"Status": status})
        return [f"restored versioning={status}"]
    raise NotImplementedError(prop)


# SSM Parameter

def _revert_ssm(clients, physical_id: str, prop: str, expected: dict, actual: dict) -> list[str]:
    if prop != "Value":
        raise NotImplementedError(prop)
    clients("ssm").put_parameter(Name=physical_id, Value=str(expected["Value"]), Overwrite=True)
    return [f"restored value {actual.get('Value')!r} -> {expected['Value']!r}"]


SPECIALISED: dict[str, Callable] = {
    "AWS::EC2::SecurityGroup": _revert_sg,
    "AWS::S3::Bucket": _revert_s3,
    "AWS::SSM::Parameter": _revert_ssm,
}


# Generic fallback: Cloud Control API

def keep_system_tags(declared: list[dict], live: list[dict]) -> list[dict]:
    return list(declared) + [t for t in live if str(t.get("Key", "")).startswith("aws:")]


def cloudcontrol_patch(props: list[str], expected: dict) -> list[dict]:
    """JSON Patch (RFC 6902) setting each property back to its declared value."""
    patch = []
    for p in props:
        if p in expected:
            patch.append({"op": "add", "path": f"/{p}", "value": expected[p]})  # 'add' replaces if present
        else:
            patch.append({"op": "remove", "path": f"/{p}"})
    return patch


def _revert_cloudcontrol(clients, resource_type: str, physical_id: str, props: list[str], expected: dict) -> list[str]:
    cc = clients("cloudcontrol")
    if "Tags" in props:
        # AWS keeps its own aws:* tags (e.g. aws:cloudformation:stack-name) on the resource. They are not in
        # the template, and nobody may remove them, so carry them over from the live resource.
        desc = cc.get_resource(TypeName=resource_type, Identifier=physical_id).get("ResourceDescription") or {}
        live = json.loads(desc.get("Properties") or "{}")
        expected = {**expected, "Tags": keep_system_tags(expected.get("Tags") or [], live.get("Tags") or [])}
    patch = cloudcontrol_patch(props, expected)
    token = cc.update_resource(TypeName=resource_type, Identifier=physical_id,
                               PatchDocument=json.dumps(patch))["ProgressEvent"]["RequestToken"]
    for _ in range(30):
        ev = cc.get_resource_request_status(RequestToken=token)["ProgressEvent"]
        if ev["OperationStatus"] == "SUCCESS":
            return [f"cloudcontrol patched {', '.join(props)}"]
        if ev["OperationStatus"] in ("FAILED", "CANCEL_COMPLETE"):
            raise RuntimeError(f"Cloud Control failed: {ev.get('StatusMessage')}")
        time.sleep(2)
    raise TimeoutError("Cloud Control update did not finish in 60s")


def revert(clients, resource_type: str, physical_id: str, props: list[str], drift: dict) -> list[str]:
    """Revert every drifted top-level property. Returns human-readable actions taken."""
    expected = json.loads(drift.get("ExpectedProperties") or "{}")
    actual = json.loads(drift.get("ActualProperties") or "{}")
    actions: list[str] = []
    leftovers: list[str] = []
    fn = SPECIALISED.get(resource_type)
    for prop in props:
        if fn is None:
            leftovers.append(prop)
            continue
        try:
            actions += fn(clients, physical_id, prop, expected, actual)
        except NotImplementedError:
            leftovers.append(prop)
    if leftovers:
        actions += _revert_cloudcontrol(clients, resource_type, physical_id, leftovers, expected)
    return actions
