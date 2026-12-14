"""Made-up data with the same shape as a live install, for `plumb ui --demo`: a tour of the product,
or an offline fallback. The page shows a clear DEMO banner. Actions play out over a few seconds."""
from __future__ import annotations

import copy
import json
import random
import threading
import time

from .. import view
from ..scenarios import SCENARIOS


def _now() -> int:
    return int(time.time() * 1000)


SG = "sg-0a91c4e2f7d3b6a10"
BUCKET = "payments-api-artifacts-4417-ap-south-1"
PARAM = "/payments-api/rate-limit-rps"
VPC = "vpc-0d4b2a19e6c8f7310"
RES = [("Vpc", VPC, "AWS::EC2::VPC"), ("ApiSecurityGroup", SG, "AWS::EC2::SecurityGroup"),
       ("ArtifactBucket", BUCKET, "AWS::S3::Bucket"), ("RateLimitParameter", PARAM, "AWS::SSM::Parameter")]
LOGICAL = {p: l for l, p, _ in RES}
TYPE = {p: t for _, p, t in RES}

SSH = json.dumps({"CidrIp": "0.0.0.0/0", "FromPort": 22, "IpProtocol": "tcp", "ToPort": 22})
CHANGES = {  # scenario -> (resource, event, differences, rule, severity, action, fix message)
    "open-ssh": (SG, "AuthorizeSecurityGroupIngress",
                 [{"PropertyPath": "/SecurityGroupIngress/1", "DifferenceType": "ADD", "ExpectedValue": "", "ActualValue": SSH}],
                 "net.ingress", "critical", "auto_revert", "revoked ingress tcp/22 from 0.0.0.0/0"),
    "public-bucket": (BUCKET, "DeleteBucketPublicAccessBlock",
                      [{"PropertyPath": "/PublicAccessBlockConfiguration", "DifferenceType": "REMOVE",
                        "ExpectedValue": json.dumps({"BlockPublicAcls": True, "BlockPublicPolicy": True}), "ActualValue": ""}],
                      "s3.public-access", "critical", "auto_revert", "restored public access block"),
    "versioning-off": (BUCKET, "PutBucketVersioning",
                       [{"PropertyPath": "/VersioningConfiguration/Status", "DifferenceType": "NOT_EQUAL",
                         "ExpectedValue": "Enabled", "ActualValue": "Suspended"}],
                       "s3.versioning", "high", "auto_revert", "restored versioning=Enabled"),
    "rate-limit": (PARAM, "PutParameter",
                   [{"PropertyPath": "/Value", "DifferenceType": "NOT_EQUAL", "ExpectedValue": "250", "ActualValue": "100000"}],
                   "config.runtime-value", "medium", "approve", "restored value '100000' -> '250'"),
    "untag": (VPC, "DeleteTags",
              [{"PropertyPath": "/Tags/1", "DifferenceType": "REMOVE",
                "ExpectedValue": json.dumps({"Key": "cost-center", "Value": "cc-1042"}), "ActualValue": ""}],
              "hygiene.tags", "low", "notify", "cloudcontrol patched Tags"),
}
WHY = {"net.ingress": "Network exposure. An unplanned open port is exploitable within minutes.",
       "s3.public-access": "A bucket that can be made public is the most common cloud data leak.",
       "s3.versioning": "Without versioning, release artifacts cannot be recovered after an overwrite or delete.",
       "config.runtime-value": "Runtime config may have been hot-fixed on purpose during an incident, so a person decides.",
       "hygiene.tags": "Ownership/cost tags matter for billing and on-call, but are not a security risk."}


class Demo:
    demo = True

    def __init__(self):
        self.lock = threading.Lock()
        self.on = True
        self.items: dict[str, dict] = {}
        self.exempt: list[dict] = []
        rnd = random.Random(7)
        for k in range(9):  # history, for the numbers
            sc = rnd.choice(["open-ssh", "open-ssh", "public-bucket", "versioning-off"])
            self._incident(sc, ago_s=3600 * (3 + k * 14) + rnd.randint(0, 900), actor=rnd.choice(["Admin/rohan", "Admin/priya", "Dev/aman"]),
                           notice=rnd.randint(4, 9), fix=rnd.randint(6, 12), finish=True)
        self._incident("open-ssh", ago_s=42 * 60, actor="Admin/rohan", notice=5, fix=8, finish=True)
        self._incident("rate-limit", ago_s=7 * 60, actor="Admin/priya", notice=5)
        self._incident("untag", ago_s=3 * 60, actor="Dev/aman", notice=6)

    def _incident(self, sc, ago_s=0, actor="you", notice=5, fix=8, finish=False):
        rid, event, diffs, rule, sev, action, fixmsg = CHANGES[sc]
        changed = _now() - ago_s * 1000
        det = changed + notice * 1000
        iid = time.strftime("%Y%m%d-%H%M%S", time.gmtime(det / 1000)) + "-" + "%04x" % random.randrange(65536)
        i = {"id": iid, "kind": "drift", "source": "cloudtrail", "stack": "payments-api", "logical_id": LOGICAL[rid],
             "physical_id": rid, "resource_type": TYPE[rid], "drift_status": "MODIFIED", "differences": diffs,
             "severity": sev, "action": action, "rule_id": rule, "why": WHY[rule], "actor": actor,
             "event_name": event, "changed_at": changed, "detected_at": det, "mttd_ms": notice * 1000,
             "status": "DETECTED", "timeline": []}
        tl = i["timeline"]
        tl.append({"t": det, "stage": "detect", "msg": f"MODIFIED {TYPE[rid]} {LOGICAL[rid]} by {actor} ({event}) via cloudtrail"})
        tl.append({"t": det + 400, "stage": "decide", "msg": f"Policy {rule}: {sev} -> {action}. {WHY[rule]}"})
        if action == "approve":
            i["status"] = "AWAITING_APPROVAL"
        elif action == "notify":
            i["status"] = "NOTIFIED"
        elif finish:
            tl.append({"t": changed + (fix - 2) * 1000, "stage": "act", "msg": fixmsg})
            tl.append({"t": changed + fix * 1000, "stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."})
            i.update(status="RESOLVED", resolved_by="policy", resolved_at=changed + fix * 1000, mttr_ms=fix * 1000)
        self.items[iid] = i
        return i

    # ── same interface as aws.Plumb (used by the server) ──
    def overview(self):
        with self.lock:
            inc = [i for i in self.items.values() if i["status"] != "HIDDEN"]
        open_ids = {i["physical_id"] for i in inc if i["status"] in ("AWAITING_APPROVAL", "NOTIFIED", "DRY_RUN", "DETECTED", "REMEDIATING")}
        stack = {"name": "payments-api", "status": "UPDATE_COMPLETE", "drift": "DRIFTED" if open_ids else "IN_SYNC",
                 "checked_at": _now() - 5 * 60_000, "example": True,
                 "resources": [{"name": n, "id": p, "type": t, "drift": "MODIFIED" if p in open_ids else "IN_SYNC"} for n, p, t in RES]}
        rules = [{"name": "plumb-restricted-ssh", "label": "No SSH open to the internet", "ok": True, "broken": 0},
                 {"name": "plumb-s3-public-access", "label": "Buckets block public access", "ok": True, "broken": 0},
                 {"name": "plumb-s3-versioning", "label": "Buckets keep versions", "ok": True, "broken": 0},
                 {"name": "plumb-required-tags", "label": "Resources have owner and cost-center tags",
                  "ok": VPC not in open_ids, "broken": int(VPC in open_ids)}]
        return {"demo": True, "account": "123456789012", "region": "ap-south-1", "me": "you", "autofix": self.on,
                "stacks": [stack], "rules": rules, "policy": view.policy(), "stats": view.stats(inc),
                "last_check": _now() - 5 * 60_000, "exemptions": self.exempt, "example": "payments-api", "dashboard": None}

    def incidents(self, limit=300):
        with self.lock:
            live = [i for i in self.items.values() if i["status"] != "HIDDEN"]
            return [view.decorate(copy.deepcopy(i)) for i in sorted(live, key=lambda i: -i["detected_at"])][:limit]

    def incident(self, ref):
        return view.find(self.incidents(), ref)

    def _later(self, iid, steps):
        def run():
            for delay, fn in steps:
                time.sleep(delay)
                with self.lock:
                    fn(self.items[iid])
        threading.Thread(target=run, daemon=True).start()

    def undo(self, ref):
        iid = self.incident(ref)["id"]
        with self.lock:
            i = self.items[iid]
            i["timeline"].append({"t": _now(), "stage": "decide", "msg": "Revert approved by you."})
            i["status"] = "REMEDIATING"
        fixmsg = next(v[6] for v in CHANGES.values() if v[3] == i["rule_id"])
        self._later(iid, [(1.5, lambda i: i["timeline"].append({"t": _now(), "stage": "act", "msg": fixmsg})),
                          (1.5, lambda i: (i["timeline"].append({"t": _now(), "stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."}),
                                           i.update(status="RESOLVED", resolved_by="human:you", resolved_at=_now(), mttr_ms=_now() - i["changed_at"])))])
        return self.incident(iid)

    def keep(self, ref, hours=72):
        iid = self.incident(ref)["id"]
        with self.lock:
            i = self.items[iid]
            i.update(status="ACCEPTED", resolved_by="human:you", resolved_at=_now())
            i["timeline"].append({"t": _now(), "stage": "decide", "msg": f"Accepted by you. Exempt for {hours}h; update the template in Git before then."})
            self.exempt.append({"resource": i["physical_id"], "expires_at": int(time.time()) + hours * 3600, "reason": "kept on purpose", "by": "you"})
        return self.incident(iid)

    def check(self, stacks=None, wait=True):
        time.sleep(1.5)
        return {"stacks": [{"stack": "payments-api", "status": self.overview()["stacks"][0]["drift"], "drifted": 0}]}

    def set_autofix(self, on):
        self.on = bool(on)
        return self.on

    def try_(self, scenario):
        if scenario not in CHANGES:
            raise KeyError(f"demo supports: {', '.join(CHANGES)}")
        with self.lock:
            i = self._incident(scenario, ago_s=0, actor="you", notice=5)
            i["detected_at"] = _now() + 5000  # it appears ~5s from now, like the real thing
            i["timeline"] = []
            iid = i["id"]
            i["status"] = "HIDDEN"
        rid, event, diffs, rule, sev, action, fixmsg = CHANGES[scenario]

        def appear(i):
            i["status"] = "DETECTED"
            i["detected_at"] = _now()
            i["timeline"].append({"t": _now(), "stage": "detect", "msg": f"MODIFIED {TYPE[rid]} by you ({event})"})
            i["timeline"].append({"t": _now(), "stage": "decide", "msg": f"Policy {rule}: {sev} -> {action}. {WHY[rule]}"})
            if action == "approve":
                i["status"] = "AWAITING_APPROVAL"
            elif action == "notify":
                i["status"] = "NOTIFIED"
            elif not self.on:
                i["status"] = "DRY_RUN"
            else:
                i["status"] = "REMEDIATING"

        def act(i):
            if i["status"] == "REMEDIATING":
                i["timeline"].append({"t": _now(), "stage": "act", "msg": fixmsg})

        def verify(i):
            if i["status"] == "REMEDIATING":
                i["timeline"].append({"t": _now(), "stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."})
                i.update(status="RESOLVED", resolved_by="policy", resolved_at=_now(), mttr_ms=_now() - i["changed_at"])
        self._later(iid, [(5, appear), (1.5, act), (1.5, verify)])
        return {"resource": rid, "what": SCENARIOS[scenario][0]}
