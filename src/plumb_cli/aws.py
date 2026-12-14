"""Talk to an installed Plumb with YOUR AWS credentials.

Reads come straight from AWS (the ledger table, CloudFormation, AWS Config). Actions that change
infrastructure (undo, keep, check) are sent to Plumb's own Lambda, so they go through the same
locks, rules and audit log as automatic fixes. The UI and the CLI never bypass Plumb.
"""
from __future__ import annotations

import json

from plumb.ledger import Ledger

from . import settings, view


class NotInstalled(Exception):
    pass


class Plumb:
    demo = False

    def __init__(self, region: str | None = None, prefix: str = settings.PREFIX):
        import boto3
        from botocore.config import Config
        self.region = settings.region(region)
        if not self.region:
            raise NotInstalled("No AWS region. Pass --region, or run `plumb setup` first.")
        self.n = settings.Names(prefix)
        s = boto3.session.Session(region_name=self.region)
        self.session = s
        self.cfn, self.cfg, self.ssm = s.client("cloudformation"), s.client("config"), s.client("ssm")
        # a full check can take a few minutes: allow the Lambda that long
        self.lam = s.client("lambda", config=Config(read_timeout=330, retries={"max_attempts": 0}))
        self.ledger = Ledger(s.resource("dynamodb").Table(self.n.ledger))
        ident = s.client("sts").get_caller_identity()
        self.account = ident["Account"]
        self.me = "root" if ident["Arn"].endswith(":root") else ident["Arn"].split(":", 5)[-1].replace("assumed-role/", "")

    def installed(self) -> bool:
        try:
            self.lam.get_function(FunctionName=self.n.drift_fn)
            return True
        except Exception:
            return False

    # ── reads ──────────────────────────────────────────────────────────────
    def autofix(self) -> bool:
        return self.ssm.get_parameter(Name=self.n.mode_param)["Parameter"]["Value"] == "enforce"

    def watched(self, with_resources: bool = True) -> list[dict]:
        out = []
        for page in self.cfn.get_paginator("describe_stacks").paginate():
            for st in page["Stacks"]:
                tags = {t["Key"]: t["Value"] for t in st.get("Tags", [])}
                if tags.get(settings.TAG) != "true" or st["StackStatus"].startswith("DELETE"):
                    continue
                d = st.get("DriftInformation", {})
                item = {"name": st["StackName"], "status": st["StackStatus"],
                        "drift": d.get("StackDriftStatus", "NOT_CHECKED"),
                        "checked_at": int(d["LastCheckTimestamp"].timestamp() * 1000) if d.get("LastCheckTimestamp") else None,
                        "example": tags.get(settings.EXAMPLE_TAG) == "true",
                        "outputs": {o["OutputKey"]: o["OutputValue"] for o in st.get("Outputs", [])}}
                if with_resources:
                    res = self.cfn.describe_stack_resources(StackName=st["StackName"])["StackResources"]
                    item["resources"] = [{"name": r["LogicalResourceId"], "id": r.get("PhysicalResourceId"),
                                          "type": r["ResourceType"],
                                          "drift": r.get("DriftInformation", {}).get("StackResourceDriftStatus", "NOT_CHECKED")}
                                         for r in res]
                out.append(item)
        return out

    def example(self) -> dict | None:
        return next((s for s in self.watched(with_resources=False) if s["example"]), None)

    def rules(self) -> list[dict]:
        labels = {"restricted-ssh": "No SSH open to the internet", "s3-public-access": "Buckets block public access",
                  "s3-versioning": "Buckets keep versions", "required-tags": "Resources have owner and cost-center tags"}
        names = [r["ConfigRuleName"] for r in self.cfg.describe_config_rules()["ConfigRules"]
                 if r["ConfigRuleName"].startswith(self.n.rule_prefix)]
        if not names:
            return []
        res = self.cfg.describe_compliance_by_config_rule(ConfigRuleNames=names)["ComplianceByConfigRules"]
        by = {r["ConfigRuleName"]: r["Compliance"] for r in res}
        return [{"name": n, "label": labels.get(n[len(self.n.rule_prefix):], n),
                 "ok": by.get(n, {}).get("ComplianceType") != "NON_COMPLIANT",
                 "broken": by.get(n, {}).get("ComplianceContributorCount", {}).get("CappedCount", 0)} for n in names]

    def incidents(self, limit: int = 300) -> list[dict]:
        return [view.decorate(i) for i in self.ledger.list(limit)]

    def incident(self, ref: str) -> dict:
        return view.find(self.incidents(), ref)

    def overview(self) -> dict:
        inc = self.incidents()
        stacks = self.watched()
        return {"demo": False, "account": self.account, "region": self.region, "me": self.me,
                "autofix": self.autofix(), "stacks": stacks, "rules": self.rules(),
                "policy": view.policy(), "stats": view.stats(inc),
                "last_check": (self.ledger.get_meta("last-sweep") or {}).get("at"),
                "exemptions": self.ledger.exemptions(),
                "example": next((s["name"] for s in stacks if s["example"]), None),
                "dashboard": f"https://{self.region}.console.aws.amazon.com/cloudwatch/home?region={self.region}#dashboards:name={self.n.dashboard}"}

    # ── actions (all go through Plumb's Lambda) ─────────────────────────────
    def _invoke(self, payload: dict, wait: bool = True) -> dict:
        r = self.lam.invoke(FunctionName=self.n.drift_fn, Payload=json.dumps(payload).encode(),
                            InvocationType="RequestResponse" if wait else "Event")
        data = json.loads(r["Payload"].read() or b"{}") if wait else {}
        if r.get("FunctionError"):
            raise RuntimeError(data.get("errorMessage", "Plumb's Lambda returned an error"))
        return data

    def undo(self, ref: str) -> dict:
        i = self.incident(ref)
        self._invoke({"plumb_action": "revert", "incident_id": i["id"], "by": self.me})
        return self.incident(i["id"])

    def keep(self, ref: str, hours: int = 72) -> dict:
        i = self.incident(ref)
        self._invoke({"plumb_action": "accept", "incident_id": i["id"], "by": self.me, "hours": hours})
        return self.incident(i["id"])

    def check(self, stacks: list[str] | None = None, wait: bool = True) -> dict:
        payload = {"plumb_action": "sweep"}
        if stacks:
            payload["stacks"] = stacks
        return self._invoke(payload, wait=wait)

    def set_autofix(self, on: bool) -> bool:
        self.ssm.put_parameter(Name=self.n.mode_param, Value="enforce" if on else "dry-run", Overwrite=True)
        return on

    def watch(self, stack: str, on: bool = True) -> str:
        """Opt a stack in (or out) by tagging it. CloudFormation copies stack tags onto every resource,
        and Plumb's IAM role may only change resources that carry the tag."""
        st = self.cfn.describe_stacks(StackName=stack)["Stacks"][0]
        tags = [t for t in st.get("Tags", []) if t["Key"] != settings.TAG]
        if on:
            tags.append({"Key": settings.TAG, "Value": "true"})
        params = [{"ParameterKey": p["ParameterKey"], "UsePreviousValue": True} for p in st.get("Parameters", [])]
        try:
            self.cfn.update_stack(StackName=stack, UsePreviousTemplate=True, Parameters=params, Tags=tags,
                                  Capabilities=["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM", "CAPABILITY_AUTO_EXPAND"])
        except self.cfn.exceptions.ClientError as e:
            if "No updates are to be performed" in str(e):
                return "unchanged"
            raise
        self.cfn.get_waiter("stack_update_complete").wait(StackName=stack, WaiterConfig={"Delay": 5, "MaxAttempts": 120})
        return "updated"

    def try_(self, scenario: str) -> dict:
        from . import scenarios
        ex = self.example()
        if not ex:
            raise RuntimeError("There is no example stack. Create one with: plumb setup --example")
        rid = scenarios.run(self.session, ex["outputs"], scenario)
        return {"resource": rid, "what": scenarios.SCENARIOS[scenario][0]}
