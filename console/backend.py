"""Data sources for the Plumb console.

AwsBackend   reads the live system (DynamoDB ledger, CloudFormation, AWS Config) with
             YOUR credentials, and sends actions to the drift-responder Lambda, so every
             change still goes through the single writer, its locks and its audit log.
DemoBackend  a self-contained simulation with the same shape, for rehearsing and as a
             fallback when there is no network. The UI labels it clearly as DEMO DATA.
"""
from __future__ import annotations

import copy
import json
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _pct(values, q):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    k = max(0, min(len(values) - 1, round(q * (len(values) - 1))))
    return values[k]


def kpis(incidents: list[dict]) -> dict:
    now = time.time() * 1000
    day = [i for i in incidents if now - i.get("detected_at", 0) < 86_400_000]
    open_states = {"DETECTED", "REMEDIATING", "AWAITING_APPROVAL", "DRY_RUN", "DEFERRED", "NOTIFIED", "ESCALATED", "FAILED"}
    mttd = [i.get("mttd_ms") for i in incidents if i.get("mttd_ms") is not None]
    mttr = [i.get("mttr_ms") for i in incidents if i.get("mttr_ms") is not None and i.get("status") == "RESOLVED"]
    loop = {"sense": 0, "decide": 0, "act": 0, "verify": 0}
    for i in day:
        for t in i.get("timeline", []):
            st = {"detect": "sense", "notify": "decide", "error": "act"}.get(t["stage"], t["stage"])
            if st in loop:
                loop[st] += 1
    return {
        "open": sum(1 for i in incidents if i.get("status") in open_states),
        "needs_human": sum(1 for i in incidents if i.get("status") in {"AWAITING_APPROVAL", "ESCALATED", "FAILED"}),
        "restored_24h": sum(1 for i in day if i.get("status") == "RESOLVED"),
        "auto_24h": sum(1 for i in day if i.get("status") == "RESOLVED" and i.get("resolved_by") in ("policy", "ssm-automation", "config-reevaluation")),
        "detected_24h": len(day),
        "mttd_p50": _pct(mttd, 0.5), "mttr_p50": _pct(mttr, 0.5), "mttr_p95": _pct(mttr, 0.95),
        "samples": len(mttr),
        "loop": loop,
    }


# Live AWS

class AwsBackend:
    demo = False

    def __init__(self):
        import boto3
        out = subprocess.run(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"],
                             capture_output=True, text=True, check=True)
        o = {k: v["value"] for k, v in json.loads(out.stdout).items()}
        self.o = o
        self.sess = boto3.session.Session(region_name=o["region"])
        from plumb.ledger import Ledger
        self.ledger = Ledger(self.sess.resource("dynamodb").Table(o["ledger_table"]))
        self.cfn, self.cfg = self.sess.client("cloudformation"), self.sess.client("config")
        self.ssm, self.lam = self.sess.client("ssm"), self.sess.client("lambda")
        ident = self.sess.client("sts").get_caller_identity()
        self.account, self.me = ident["Account"], ident["Arn"].split(":", 5)[-1]

    def _stacks(self):
        out = []
        for name in [self.o["workload_stack"]]:
            st = self.cfn.describe_stacks(StackName=name)["Stacks"][0]
            res = self.cfn.describe_stack_resources(StackName=name)["StackResources"]
            out.append({
                "name": name, "status": st["StackStatus"],
                "drift": st.get("DriftInformation", {}).get("StackDriftStatus", "NOT_CHECKED"),
                "checked_at": _ts(st.get("DriftInformation", {}).get("LastCheckTimestamp")),
                "resources": [{"logical_id": r["LogicalResourceId"], "physical_id": r.get("PhysicalResourceId"),
                               "type": r["ResourceType"],
                               "drift": r.get("DriftInformation", {}).get("StackResourceDriftStatus", "NOT_CHECKED")}
                              for r in res],
            })
        return out

    def _rules(self):
        names = self.o["config_rules"]
        res = self.cfg.describe_compliance_by_config_rule(ConfigRuleNames=names)["ComplianceByConfigRules"]
        by = {r["ConfigRuleName"]: r["Compliance"] for r in res}
        return [{"name": n, "compliance": by.get(n, {}).get("ComplianceType", "INSUFFICIENT_DATA"),
                 "noncompliant": by.get(n, {}).get("ComplianceContributorCount", {}).get("CappedCount", 0)}
                for n in names]

    def overview(self):
        incidents = self.ledger.list(300)
        mode = self.ssm.get_parameter(Name=self.o["mode_param"])["Parameter"]["Value"]
        return {"demo": False, "account": self.account, "region": self.o["region"], "me": self.me, "mode": mode,
                "stacks": self._stacks(), "rules": self._rules(), "kpis": kpis(incidents),
                "last_sweep": self.ledger.get_meta("last-sweep"), "exemptions": self.ledger.exemptions(),
                "dashboard_url": self.o.get("dashboard_url")}

    def incidents(self):
        return self.ledger.list(300)

    def incident(self, iid):
        return self.ledger.get(iid)

    def _invoke(self, payload, wait=True):
        r = self.lam.invoke(FunctionName=self.o["drift_function"], Payload=json.dumps(payload).encode(),
                            InvocationType="RequestResponse" if wait else "Event")
        body = r["Payload"].read() if wait else b"{}"
        data = json.loads(body or b"{}")
        if r.get("FunctionError"):
            raise RuntimeError(data.get("errorMessage", "lambda error"))
        return data

    def act(self, iid, action, **kw):
        return self._invoke({"plumb_action": action, "incident_id": iid, "by": self.me, **kw})

    def exempt(self, physical_id, hours, reason):
        return self._invoke({"plumb_action": "exempt", "physical_id": physical_id, "hours": hours,
                             "reason": reason, "by": self.me})

    def sweep(self):
        return self._invoke({"plumb_action": "sweep"}, wait=False)

    def set_mode(self, mode):
        self.ssm.put_parameter(Name=self.o["mode_param"], Value=mode, Overwrite=True)
        return {"mode": mode}


def _ts(dt):
    return int(dt.timestamp() * 1000) if dt else None


# Demo

def _now():
    return int(time.time() * 1000)


SG_EXPECTED = [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "CidrIp": "0.0.0.0/0", "Description": "public HTTPS"}]


class DemoBackend:
    """Same interface, in-memory. Actions play out over a few seconds so the UI is realistic."""
    demo = True

    def __init__(self):
        self.lock = threading.Lock()
        self.mode = "enforce"
        self.exempts: list[dict] = []
        self.items: dict[str, dict] = {}
        self._seed()

    def _mk(self, ago_s, **f):
        t = _now() - ago_s * 1000
        iid = time.strftime("%Y%m%d-%H%M%S", time.gmtime(t / 1000)) + "-" + "%04x" % random.randrange(65536)
        base = {"id": iid, "type": "incident", "detected_at": t, "timeline": [], "stack": "payments-api"}
        base.update(f)
        for tl in base["timeline"]:
            tl["t"] = t + tl.pop("dt", 0) * 1000
        self.items[iid] = base
        return base

    def _seed(self):
        rnd = random.Random(7)
        # history for the metrics
        for k in range(14):
            ago = 3600 * (2 + k * 5) + rnd.randint(0, 900)
            mttd = rnd.randint(55, 170) * 1000
            mttr = mttd + rnd.randint(6, 25) * 1000
            kind = rnd.choice(["sg", "sg", "s3", "ver"])
            port = rnd.choice([22, 22, 3389, 5432])
            spec = {"sg": ("AWS::EC2::SecurityGroup", "ApiSecurityGroup", "sg-0a91c4e2f7d3b6a10", "/SecurityGroupIngress/1", "net.ingress", "critical", f"revoked ingress tcp/{port} from 0.0.0.0/0"),
                    "s3": ("AWS::S3::Bucket", "ArtifactBucket", "payments-api-artifacts-4417-ap-south-1", "/PublicAccessBlockConfiguration/BlockPublicPolicy", "s3.public-access", "critical", "restored public access block"),
                    "ver": ("AWS::S3::Bucket", "ArtifactBucket", "payments-api-artifacts-4417-ap-south-1", "/VersioningConfiguration/Status", "s3.versioning", "high", "restored versioning=Enabled")}[kind]
            self._mk(ago, kind="drift", source="cloudtrail", status="RESOLVED", resource_type=spec[0], logical_id=spec[1],
                     physical_id=spec[2], severity=spec[5], action="auto_revert", rule_id=spec[4], why="",
                     actor=rnd.choice(["Admin/rohan", "Admin/priya", "Dev/aman"]), event_name="console",
                     differences=[{"PropertyPath": spec[3], "DifferenceType": "ADD" if kind == "sg" else "NOT_EQUAL",
                                   "ExpectedValue": {"sg": "", "s3": "true", "ver": "Enabled"}[kind],
                                   "ActualValue": {"sg": json.dumps({"CidrIp": "0.0.0.0/0", "FromPort": port, "IpProtocol": "tcp", "ToPort": port}),
                                                   "s3": "false", "ver": "Suspended"}[kind]}],
                     changed_at=_now() - ago * 1000 - mttd, mttd_ms=mttd, mttr_ms=mttr, resolved_by="policy",
                     resolved_at=_now() - ago * 1000 + (mttr - mttd),
                     timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED via cloudtrail"},
                               {"dt": 1, "stage": "decide", "msg": f"Policy {spec[4]}: auto_revert"},
                               {"dt": 3, "stage": "act", "msg": spec[6]},
                               {"dt": 9, "stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."}])

        # the interesting, recent ones
        self._mk(60 * 42, kind="drift", source="cloudtrail", status="RESOLVED", resource_type="AWS::EC2::SecurityGroup",
                 logical_id="ApiSecurityGroup", physical_id="sg-0a91c4e2f7d3b6a10", severity="critical", action="auto_revert",
                 rule_id="net.ingress", why="Network exposure. An unplanned open port is exploitable within minutes, and there is no good reason for a console change here.",
                 actor="Admin/rohan", actor_arn="arn:aws:sts::4417:assumed-role/Admin/rohan", event_name="AuthorizeSecurityGroupIngress",
                 source_ip="49.36.112.8", changed_at=_now() - 42 * 60_000 - 97_000, mttd_ms=97_000, mttr_ms=109_000, resolved_by="policy",
                 resolved_at=_now() - 42 * 60_000 + 12_000,
                 expected=json.dumps({"GroupDescription": "payments-api ingress (HTTPS only)", "SecurityGroupIngress": SG_EXPECTED}),
                 actual=json.dumps({"GroupDescription": "payments-api ingress (HTTPS only)", "SecurityGroupIngress": SG_EXPECTED + [{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": "0.0.0.0/0", "Description": "debug"}]}),
                 differences=[{"PropertyPath": "/SecurityGroupIngress/1", "DifferenceType": "ADD", "ExpectedValue": "",
                               "ActualValue": json.dumps({"CidrIp": "0.0.0.0/0", "Description": "debug", "FromPort": 22, "IpProtocol": "tcp", "ToPort": 22})}],
                 timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED AWS::EC2::SecurityGroup ApiSecurityGroup by Admin/rohan (AuthorizeSecurityGroupIngress) via cloudtrail: ADD /SecurityGroupIngress/1"},
                           {"dt": 1, "stage": "decide", "msg": "Policy net.ingress: critical -> auto_revert. Network exposure."},
                           {"dt": 3, "stage": "act", "msg": "revoked ingress tcp/22 from 0.0.0.0/0"},
                           {"dt": 12, "stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."}])
        self._mk(60 * 41, kind="compliance", source="aws-config", status="RESOLVED", resource_type="AWS::EC2::SecurityGroup",
                 physical_id="sg-0a91c4e2f7d3b6a10", rule_name="plumb-restricted-ssh", rule_id="plumb-restricted-ssh", severity="critical",
                 action="auto_remediate", why="SSH open to the internet on a security group.", mttr_ms=64_000, resolved_by="config-reevaluation",
                 timeline=[{"dt": 0, "stage": "detect", "msg": "AWS Config: AWS::EC2::SecurityGroup sg-0a91c4e2f7d3b6a10 is NON_COMPLIANT with plumb-restricted-ssh."},
                           {"dt": 1, "stage": "decide", "msg": "Owned by governed stack payments-api: the drift loop is the single writer. If this persists after drift is IN_SYNC, the template itself violates the rule: fix it in Git."},
                           {"dt": 64, "stage": "verify", "msg": "AWS Config re-evaluated plumb-restricted-ssh: COMPLIANT."}])
        self._mk(60 * 18, kind="compliance", source="aws-config", status="RESOLVED", resource_type="AWS::EC2::SecurityGroup",
                 physical_id="sg-07c2e55d1b0f4a9e3", rule_name="plumb-restricted-ssh", rule_id="plumb-restricted-ssh", severity="critical",
                 action="auto_remediate", why="SSH open to the internet on a security group.", mttr_ms=151_000, resolved_by="ssm-automation",
                 ssm_document="AWS-DisablePublicAccessForSecurityGroup", ssm_execution_id="5e2c7a1d-93b4-4f0e-a1c2-7d9e8f6b3a21",
                 timeline=[{"dt": 0, "stage": "detect", "msg": "AWS Config: AWS::EC2::SecurityGroup sg-07c2e55d1b0f4a9e3 is NON_COMPLIANT with plumb-restricted-ssh."},
                           {"dt": 1, "stage": "act", "msg": "Started SSM Automation AWS-DisablePublicAccessForSecurityGroup (5e2c7a1d-…). Resolution is confirmed when Config re-evaluates to COMPLIANT."},
                           {"dt": 151, "stage": "verify", "msg": "AWS Config re-evaluated plumb-restricted-ssh: COMPLIANT."}])
        self._mk(60 * 7, kind="drift", source="cloudtrail", status="AWAITING_APPROVAL", resource_type="AWS::SSM::Parameter",
                 logical_id="RateLimitParameter", physical_id="/payments-api/rate-limit-rps", severity="medium", action="approve",
                 rule_id="config.runtime-value", why="Runtime config may have been hot-fixed on purpose during an incident. Reverting blindly could restart the outage, so a human decides: revert, or commit the new value to Git.",
                 actor="Admin/priya", actor_arn="arn:aws:sts::4417:assumed-role/Admin/priya", event_name="PutParameter", source_ip="103.21.44.90",
                 changed_at=_now() - 7 * 60_000 - 81_000, mttd_ms=81_000,
                 expected=json.dumps({"Name": "/payments-api/rate-limit-rps", "Type": "String", "Value": "250"}),
                 actual=json.dumps({"Name": "/payments-api/rate-limit-rps", "Type": "String", "Value": "100000"}),
                 differences=[{"PropertyPath": "/Value", "DifferenceType": "NOT_EQUAL", "ExpectedValue": "250", "ActualValue": "100000"}],
                 timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED AWS::SSM::Parameter RateLimitParameter by Admin/priya (PutParameter) via cloudtrail: NOT_EQUAL /Value"},
                           {"dt": 1, "stage": "decide", "msg": "Policy config.runtime-value: medium -> approve."},
                           {"dt": 1, "stage": "decide", "msg": "Waiting for a human: Revert to Git, or Accept and codify."}])
        self._mk(60 * 3, kind="drift", source="cloudtrail", status="NOTIFIED", resource_type="AWS::EC2::VPC", logical_id="Vpc",
                 physical_id="vpc-0d4b2a19e6c8f7310", severity="low", action="notify", rule_id="hygiene.tags",
                 why="Ownership/cost tags matter for billing and on-call, but are not a security risk. Notify the owner.",
                 actor="Dev/aman", event_name="DeleteTags", changed_at=_now() - 3 * 60_000 - 112_000, mttd_ms=112_000,
                 differences=[{"PropertyPath": "/Tags/1", "DifferenceType": "REMOVE", "ExpectedValue": json.dumps({"Key": "cost-center", "Value": "cc-1042"}), "ActualValue": ""}],
                 timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED AWS::EC2::VPC Vpc by Dev/aman (DeleteTags) via cloudtrail: REMOVE /Tags/1"},
                           {"dt": 1, "stage": "decide", "msg": "Policy hygiene.tags: low -> notify."},
                           {"dt": 1, "stage": "notify", "msg": "Owner notified. The fix belongs in Git (update the template), not the console."}])
        self._mk(3600 * 30, kind="drift", source="cloudtrail", status="ESCALATED", resource_type="AWS::EC2::SecurityGroup",
                 logical_id="ApiSecurityGroup", physical_id="sg-0a91c4e2f7d3b6a10", severity="critical", action="auto_revert",
                 rule_id="net.ingress", why="Network exposure.", actor="ci/legacy-ansible", event_name="AuthorizeSecurityGroupIngress",
                 differences=[{"PropertyPath": "/SecurityGroupIngress/1", "DifferenceType": "ADD", "ExpectedValue": "", "ActualValue": json.dumps({"CidrIp": "10.0.0.0/8", "FromPort": 8080, "IpProtocol": "tcp", "ToPort": 8080})}],
                 timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED by ci/legacy-ansible (AuthorizeSecurityGroupIngress)"},
                           {"dt": 1, "stage": "act", "msg": "revoked ingress tcp/8080 from 10.0.0.0/8 (4th time in 10 min)"},
                           {"dt": 2, "stage": "decide", "msg": "Circuit breaker open: 4 remediations in 10 min. Something keeps changing this resource back. Stopping and paging a human."}])

    # interface
    def overview(self):
        with self.lock:
            inc = list(self.items.values())
            drifted = {i["physical_id"] for i in inc if i["kind"] == "drift" and i["status"] in ("AWAITING_APPROVAL", "NOTIFIED", "REMEDIATING", "DRY_RUN")}
        res = [("Vpc", "vpc-0d4b2a19e6c8f7310", "AWS::EC2::VPC"), ("ApiSecurityGroup", "sg-0a91c4e2f7d3b6a10", "AWS::EC2::SecurityGroup"),
               ("ArtifactBucket", "payments-api-artifacts-4417-ap-south-1", "AWS::S3::Bucket"),
               ("RateLimitParameter", "/payments-api/rate-limit-rps", "AWS::SSM::Parameter")]
        stack = {"name": "payments-api", "status": "UPDATE_COMPLETE", "drift": "DRIFTED" if drifted else "IN_SYNC",
                 "checked_at": _now() - 95_000,
                 "resources": [{"logical_id": l, "physical_id": p, "type": t, "drift": "MODIFIED" if p in drifted else "IN_SYNC"} for l, p, t in res]}
        rules = [{"name": "plumb-restricted-ssh", "compliance": "COMPLIANT", "noncompliant": 0},
                 {"name": "plumb-s3-public-access", "compliance": "COMPLIANT", "noncompliant": 0},
                 {"name": "plumb-s3-versioning", "compliance": "COMPLIANT", "noncompliant": 0},
                 {"name": "plumb-required-tags", "compliance": "NON_COMPLIANT" if "vpc-0d4b2a19e6c8f7310" in drifted else "COMPLIANT",
                  "noncompliant": 1 if "vpc-0d4b2a19e6c8f7310" in drifted else 0}]
        return {"demo": True, "account": "441700000000", "region": "ap-south-1", "me": "Admin/you", "mode": self.mode,
                "stacks": [stack], "rules": rules, "kpis": kpis(inc),
                "last_sweep": {"at": _now() - 2 * 3600_000, "stacks": [{"stack": "payments-api", "status": stack["drift"], "drifted": len(drifted)}]},
                "exemptions": self.exempts, "dashboard_url": None}

    def incidents(self):
        with self.lock:
            return sorted(copy.deepcopy(list(self.items.values())), key=lambda i: i["detected_at"], reverse=True)

    def incident(self, iid):
        with self.lock:
            return copy.deepcopy(self.items.get(iid))

    def _log(self, i, stage, msg):
        i["timeline"].append({"t": _now(), "stage": stage, "msg": msg})

    def act(self, iid, action, **kw):
        with self.lock:
            i = self.items[iid]
            if action == "revert":
                self._log(i, "decide", "Revert approved by Admin/you.")
                i["status"] = "REMEDIATING"
                threading.Timer(2.5, self._finish_revert, [iid]).start()
            elif action == "accept":
                i["status"], i["resolved_by"] = "ACCEPTED", "human:Admin/you"
                self.exempts.append({"resource": i["physical_id"], "expires_at": int(time.time()) + 72 * 3600,
                                     "reason": f"accepted drift {iid}, must be codified in Git", "by": "Admin/you"})
                self._log(i, "decide", "Accepted by Admin/you. Exempt for 72h; update the template in Git before then.")
            return copy.deepcopy(i)

    def _finish_revert(self, iid):
        with self.lock:
            i = self.items[iid]
            d = (i.get("differences") or [{}])[0]
            self._log(i, "act", f"restored value {d.get('ActualValue')!r} -> {d.get('ExpectedValue')!r}" if i["resource_type"] == "AWS::SSM::Parameter" else "cloudcontrol patched Tags")
        time.sleep(2)
        with self.lock:
            now = _now()
            i["status"], i["resolved_by"], i["resolved_at"] = "RESOLVED", "human:Admin/you", now
            i["mttr_ms"] = now - (i.get("changed_at") or i["detected_at"])
            self._log(i, "verify", "Verified: CloudFormation reports IN_SYNC (round 1).")

    def exempt(self, physical_id, hours, reason):
        with self.lock:
            self.exempts.append({"resource": physical_id, "expires_at": int(time.time()) + hours * 3600, "reason": reason, "by": "Admin/you"})
        return {"ok": True}

    def sweep(self):
        return {"queued": True}

    def set_mode(self, mode):
        self.mode = mode
        return {"mode": mode}

    # demo-only: simulate a console change arriving through the pipeline
    def simulate(self, scenario="open-ssh"):
        i = self._mk(0, kind="drift", source="cloudtrail", status="DETECTED", resource_type="AWS::S3::Bucket",
                     logical_id="ArtifactBucket", physical_id="payments-api-artifacts-4417-ap-south-1", severity="critical",
                     action="auto_revert", rule_id="s3.public-access",
                     why="A bucket that can be made public is the most common cloud data leak.", actor="Admin/you",
                     event_name="DeleteBucketPublicAccessBlock", changed_at=_now() - 88_000, mttd_ms=88_000,
                     differences=[{"PropertyPath": "/PublicAccessBlockConfiguration", "DifferenceType": "REMOVE",
                                   "ExpectedValue": json.dumps({"BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}),
                                   "ActualValue": ""}],
                     timeline=[{"dt": 0, "stage": "detect", "msg": "MODIFIED AWS::S3::Bucket ArtifactBucket by Admin/you (DeleteBucketPublicAccessBlock) via cloudtrail: REMOVE /PublicAccessBlockConfiguration"}])
        iid = i["id"]

        def run():
            steps = [(1.2, "decide", "Policy s3.public-access: critical -> auto_revert. A bucket that can be made public is the most common cloud data leak.", "REMEDIATING"),
                     (1.5, "act", "restored public access block {'BlockPublicAcls': True, 'IgnorePublicAcls': True, 'BlockPublicPolicy': True, 'RestrictPublicBuckets': True}", None),
                     (3.0, "verify", "Verified: CloudFormation reports IN_SYNC (round 1).", "RESOLVED")]
            for delay, stage, msg, status in steps:
                time.sleep(delay)
                with self.lock:
                    if self.mode == "dry-run" and stage != "decide":
                        i["status"] = "DRY_RUN"
                        self._log(i, "decide", "Dry-run mode: would auto-revert, but taking no action.")
                        return
                    self._log(i, stage, msg)
                    if status:
                        i["status"] = status
                    if status == "RESOLVED":
                        i["resolved_at"], i["resolved_by"] = _now(), "policy"
                        i["mttr_ms"] = _now() - i["changed_at"]
        threading.Thread(target=run, daemon=True).start()
        return {"id": iid}


__all__ = ["AwsBackend", "DemoBackend", "kpis"]
