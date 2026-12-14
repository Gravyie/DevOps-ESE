"""`plumb try`: make a realistic by-hand change to the EXAMPLE stack, then follow what Plumb does.

The change uses YOUR credentials, exactly like someone clicking in the AWS console. Plumb is not
told about it: it has to notice through CloudTrail, like it would in real life.
"""
from __future__ import annotations

import time
import uuid

SCENARIOS = {
    "open-ssh": ("Open port 22 (SSH) to the whole internet on the example security group",
                 "Risky, so Plumb should undo it by itself within seconds."),
    "public-bucket": ("Turn off the example bucket's public-access protection",
                      "Risky, so Plumb should undo it by itself."),
    "versioning-off": ("Turn off versioning on the example bucket",
                       "Risky, so Plumb should undo it by itself."),
    "rate-limit": ("Change the example rate-limit setting from 250 to 100000",
                   "Could be an on-purpose hot-fix, so Plumb should ask you (plumb undo / plumb keep)."),
    "untag": ("Remove the cost-center tag from the example VPC",
              "Low risk, so Plumb should only report it."),
    "rogue-sg": ("Create a new security group with SSH open, outside any stack",
                 "No stack to compare with, so AWS Config's safety rule catches it and an AWS runbook fixes it (a few minutes)."),
}


def target(o: dict, name: str) -> str:
    return {"open-ssh": o["SecurityGroupId"], "public-bucket": o["BucketName"], "versioning-off": o["BucketName"],
            "rate-limit": o["RateLimitParameterName"], "untag": o["VpcId"], "rogue-sg": ""}[name]


def run(session, outputs: dict, name: str) -> str:
    """Make the change. Returns the id of the resource that was changed."""
    ec2, s3, ssm = session.client("ec2"), session.client("s3"), session.client("ssm")
    o = outputs
    if name == "open-ssh":
        try:
            ec2.authorize_security_group_ingress(GroupId=o["SecurityGroupId"], IpPermissions=[{
                "IpProtocol": "tcp", "FromPort": 22, "ToPort": 22,
                "IpRanges": [{"CidrIp": "0.0.0.0/0", "Description": "debugging, will remove later"}]}])
        except ec2.exceptions.ClientError as e:
            if "Duplicate" not in str(e):
                raise
    elif name == "public-bucket":
        s3.delete_public_access_block(Bucket=o["BucketName"])
    elif name == "versioning-off":
        s3.put_bucket_versioning(Bucket=o["BucketName"], VersioningConfiguration={"Status": "Suspended"})
    elif name == "rate-limit":
        ssm.put_parameter(Name=o["RateLimitParameterName"], Value="100000", Overwrite=True)
    elif name == "untag":
        ec2.delete_tags(Resources=[o["VpcId"]], Tags=[{"Key": "cost-center"}])
    elif name == "rogue-sg":
        tags = [{"Key": "Name", "Value": "clickops-debug"}, {"Key": "plumb:governed", "Value": "true"},
                {"Key": "plumb:try", "Value": "true"}, {"Key": "owner", "Value": "team-payments"},
                {"Key": "cost-center", "Value": "cc-1042"}]
        gid = ec2.create_security_group(
            GroupName=f"clickops-debug-{uuid.uuid4().hex[:6]}", Description="created by hand in the console",
            VpcId=o["VpcId"], TagSpecifications=[{"ResourceType": "security-group", "Tags": tags}])["GroupId"]
        ec2.authorize_security_group_ingress(GroupId=gid, IpPermissions=[{
            "IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}])
        return gid
    else:
        raise KeyError(name)
    return target(o, name)


def cleanup(session) -> list[str]:
    """Security groups made by `plumb try rogue-sg` are not in any stack; delete them before uninstalling
    (a VPC cannot be deleted while they exist)."""
    ec2 = session.client("ec2")
    gone = []
    for key in ("plumb:try", "plumb:chaos"):
        for g in ec2.describe_security_groups(Filters=[{"Name": f"tag:{key}", "Values": ["true"]}])["SecurityGroups"]:
            ec2.delete_security_group(GroupId=g["GroupId"])
            gone.append(g["GroupId"])
    return gone


def follow(plumb, resource_id: str, since_ms: int, timeout_s: int = 150, tick=None):
    """Yield the incident for this resource each time it changes, until it settles or time runs out."""
    seen, deadline = None, time.time() + timeout_s
    while time.time() < deadline:
        hits = [i for i in plumb.incidents(60) if i.get("physical_id") == resource_id and i["detected_at"] >= since_ms
                and i["state"] != "internal"]
        if hits:
            i = hits[0]  # newest first
            key = (i["status"], len(i.get("timeline", [])))
            if key != seen:
                seen = key
                yield i
            if i["state"] not in ("working",):
                return
        elif tick:
            tick()
        time.sleep(3)
