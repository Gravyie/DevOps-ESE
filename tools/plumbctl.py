#!/usr/bin/env python3
"""plumbctl: operator CLI. Injects realistic drift, cleans up, and measures how Plumb performs.

    python tools/plumbctl.py inject open-ssh        # one console-style change
    python tools/plumbctl.py campaign --rounds 6    # repeated injections, then a MTTD/MTTR report
    python tools/plumbctl.py report                 # write docs/evidence/report-*.md from the ledger
    python tools/plumbctl.py cleanup                # remove anything chaos created outside Terraform
    python tools/plumbctl.py sweep                  # trigger a full drift scan now

Every injection uses YOUR credentials, exactly like an engineer clicking in the console.
That is the point: Plumb must notice it through CloudTrail, not because we told it.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SCENARIOS = {
    "open-ssh": "Open SSH (22) to 0.0.0.0/0 on the API security group           → drift: auto-revert",
    "public-bucket": "Delete the artifact bucket's public access block                → drift: auto-revert",
    "suspend-versioning": "Suspend versioning on the artifact bucket                      → drift: auto-revert",
    "rate-limit": "Hot-fix the rate limit 250 → 100000 in SSM                    → drift: needs approval",
    "untag": "Delete the cost-center tag from the VPC                         → drift: notify only",
    "rogue-sg": "Create a click-ops security group with SSH open (not in any stack) → Config + SSM runbook",
}
AUTO = ["open-ssh", "public-bucket", "suspend-versioning"]


def tf_outputs() -> dict:
    out = subprocess.run(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit("terraform outputs not found. Run `make up` first.")
    return {k: v["value"] for k, v in json.loads(out.stdout).items()}


class Ctx:
    def __init__(self):
        import boto3
        self.o = tf_outputs()
        self.w = self.o["workload_outputs"]
        self.s = boto3.session.Session(region_name=self.o["region"])
        self.ec2, self.s3, self.ssm = self.s.client("ec2"), self.s.client("s3"), self.s.client("ssm")


def say(msg):
    print(f"  {datetime.now():%H:%M:%S}  {msg}", flush=True)


def inject(c: Ctx, name: str) -> None:
    sg, bucket, vpc, param = c.w["SecurityGroupId"], c.w["BucketName"], c.w["VpcId"], c.w["RateLimitParameterName"]
    if name == "open-ssh":
        try:
            c.ec2.authorize_security_group_ingress(GroupId=sg, IpPermissions=[{
                "IpProtocol": "tcp", "FromPort": 22, "ToPort": 22,
                "IpRanges": [{"CidrIp": "0.0.0.0/0", "Description": "debugging, will remove later"}]}])
        except c.ec2.exceptions.ClientError as e:
            if "Duplicate" not in str(e):
                raise
    elif name == "public-bucket":
        c.s3.delete_public_access_block(Bucket=bucket)
    elif name == "suspend-versioning":
        c.s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Suspended"})
    elif name == "rate-limit":
        c.ssm.put_parameter(Name=param, Value="100000", Overwrite=True)
    elif name == "untag":
        c.ec2.delete_tags(Resources=[vpc], Tags=[{"Key": "cost-center"}])
    elif name == "rogue-sg":
        tags = [{"Key": "Name", "Value": "clickops-debug"}, {"Key": "plumb:governed", "Value": "true"},
                {"Key": "plumb:chaos", "Value": "true"}, {"Key": "owner", "Value": "team-payments"},
                {"Key": "cost-center", "Value": "cc-1042"}]
        gid = c.ec2.create_security_group(
            GroupName=f"clickops-debug-{uuid.uuid4().hex[:6]}", Description="created by hand in the console",
            VpcId=vpc, TagSpecifications=[{"ResourceType": "security-group", "Tags": tags}])["GroupId"]
        c.ec2.authorize_security_group_ingress(GroupId=gid, IpPermissions=[{
            "IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}])
        say(f"created {gid} (cleanup: plumbctl cleanup)")
    else:
        sys.exit(f"unknown scenario {name}. Choose: {', '.join(SCENARIOS)}")
    say(f"injected {name}: {SCENARIOS[name].rsplit('→', 1)[0].strip()}")


def cleanup(c: Ctx) -> None:
    """Chaos-created security groups are NOT in Terraform state, so remove them before `terraform destroy`
    (otherwise the VPC cannot be deleted)."""
    sgs = c.ec2.describe_security_groups(Filters=[{"Name": "tag:plumb:chaos", "Values": ["true"]}])["SecurityGroups"]
    for g in sgs:
        c.ec2.delete_security_group(GroupId=g["GroupId"])
        say(f"deleted {g['GroupId']} ({g['GroupName']})")
    if not sgs:
        say("nothing to clean up")


def pct(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    return vals[max(0, min(len(vals) - 1, round(q * (len(vals) - 1))))]


def fmt(ms):
    return "-" if ms is None else (f"{ms / 1000:.0f}s" if ms < 60_000 else f"{ms // 60000}m {ms % 60000 // 1000:02d}s")


def report(c: Ctx, since_ms: int = 0) -> Path:
    from plumb.ledger import Ledger
    led = Ledger(c.s.resource("dynamodb").Table(c.o["ledger_table"]))
    items = [i for i in led.list(1000) if i["detected_at"] >= since_ms]
    groups: dict[str, list] = {}
    for i in items:
        groups.setdefault(f"{i.get('kind')} · {i.get('rule_id')}", []).append(i)
    lines = [f"# Plumb measured results: {datetime.now():%Y-%m-%d %H:%M}", "",
             f"Region `{c.o['region']}` · {len(items)} incidents · source: DynamoDB ledger `{c.o['ledger_table']}`.",
             "MTTD = CloudTrail eventTime → incident created. MTTR = change → verified IN_SYNC / COMPLIANT.", "",
             "| Path · policy rule | n | restored | MTTD p50 | MTTD p95 | MTTR p50 | MTTR p95 |",
             "|---|---|---|---|---|---|---|"]
    for k, v in sorted(groups.items()):
        res = [i for i in v if i.get("status") == "RESOLVED"]
        d = [i.get("mttd_ms") for i in v]
        r = [i.get("mttr_ms") for i in res]
        lines.append(f"| {k} | {len(v)} | {len(res)} | {fmt(pct(d, .5))} | {fmt(pct(d, .95))} | {fmt(pct(r, .5))} | {fmt(pct(r, .95))} |")
    lines += ["", "## Incidents", "", "| id | status | resource | changed by | MTTD | MTTR |", "|---|---|---|---|---|---|"]
    for i in items:
        lines.append(f"| `{i['id']}` | {i.get('status')} | {i.get('resource_type')} `{i.get('physical_id')}` | "
                     f"{i.get('actor') or i.get('source')} | {fmt(i.get('mttd_ms'))} | {fmt(i.get('mttr_ms'))} |")
    out = ROOT / "docs" / "evidence" / f"report-{datetime.now():%Y%m%d-%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    say(f"wrote {out.relative_to(ROOT)}")
    print("\n".join(lines[5:5 + 2 + len(groups)]))
    return out


def sweep(c: Ctx) -> None:
    c.s.client("lambda").invoke(FunctionName=c.o["drift_function"], InvocationType="Event",
                                Payload=json.dumps({"plumb_action": "sweep"}).encode())
    say("full scan started (results appear as incidents in the console)")


def campaign(c: Ctx, rounds: int, gap: int) -> None:
    start = int(time.time() * 1000)
    say(f"campaign: {rounds} injections, {gap}s apart. Watch the console.")
    for n in range(rounds):
        inject(c, random.choice(AUTO))
        if n < rounds - 1:
            time.sleep(gap)
    say("waiting 4 min for the last detections to land …")
    time.sleep(240)
    report(c, since_ms=start)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inject")
    p.add_argument("scenario", choices=list(SCENARIOS))
    sub.add_parser("cleanup")
    sub.add_parser("report")
    sub.add_parser("sweep")
    sub.add_parser("scenarios")
    p = sub.add_parser("campaign")
    p.add_argument("--rounds", type=int, default=6)
    p.add_argument("--gap", type=int, default=150, help="seconds between injections")
    a = ap.parse_args()

    if a.cmd == "scenarios":
        for k, v in SCENARIOS.items():
            print(f"  {k:<20} {v}")
        return
    c = Ctx()
    {"inject": lambda: inject(c, a.scenario), "cleanup": lambda: cleanup(c), "report": lambda: report(c),
     "sweep": lambda: sweep(c), "campaign": lambda: campaign(c, a.rounds, a.gap)}[a.cmd]()


if __name__ == "__main__":
    main()
