"""`plumb setup` / `plumb uninstall`: deploy Plumb into an AWS account with Terraform, and remove it.

The Terraform code ships inside this package. Each install gets its own folder:

    ~/.plumb/deployments/<account>-<region>/
        infra/       Terraform files (copied from the package) + terraform.tfstate
        src/plumb/   the Lambda code that gets zipped and uploaded
        workload/    the example stack's CloudFormation template

State is local on purpose: one `plumb uninstall` removes everything, with no state bucket left
behind. A team would move it to an S3 backend (docs/adr/0003-terraform-local-state.md).
"""
from __future__ import annotations

import importlib.util

import json
import shutil
import subprocess
from pathlib import Path

import plumb

from . import scenarios, settings

TF_KEEP = {"terraform.tfstate", "terraform.tfstate.backup", "terraform.tfvars.json", ".terraform.lock.hcl"}


class SetupError(Exception):
    pass


def bundle() -> Path:
    """Where infra/ and workload/ are: the repo in a source checkout, else the copy shipped in the wheel."""
    repo = Path(__file__).resolve().parents[2]
    if (repo / "infra" / "versions.tf").exists():
        return repo
    # The wheel ships them as a data folder next to the code (plumb_bundle/), not inside plumb_cli,
    # so they can never shadow the package itself.
    spec = importlib.util.find_spec("plumb_bundle")
    for loc in (spec.submodule_search_locations or []) if spec else []:
        if (Path(loc) / "infra" / "versions.tf").exists():
            return Path(loc)
    raise SetupError("Cannot find Plumb's Terraform files. Reinstall: pipx install --force git+https://github.com/Gravyie/DevOps-ESE")


def workdir(account: str, region: str) -> Path:
    return settings.HOME / "deployments" / f"{account}-{region}"


def stage(work: Path) -> None:
    src = bundle()
    infra = work / "infra"
    infra.mkdir(parents=True, exist_ok=True)
    for f in infra.glob("*.tf"):
        f.unlink()
    for f in (src / "infra").glob("*.tf"):
        shutil.copy2(f, infra / f.name)
    shutil.copytree(src / "workload", work / "workload", dirs_exist_ok=True)
    lam = work / "src" / "plumb"
    shutil.rmtree(lam, ignore_errors=True)
    shutil.copytree(Path(plumb.__file__).parent, lam, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def detect(session, prefix: str) -> dict:
    """AWS allows only one Config recorder per region and one GitHub OIDC provider per account,
    and a second CloudTrail trail costs money. Reuse what the account already has."""
    found = {}
    cfg = session.client("config")
    others = [r["name"] for r in cfg.describe_configuration_recorders()["ConfigurationRecorders"]
              if r["name"] != f"{prefix}-recorder"]
    found["create_config_recorder"] = not others
    trails = [t for t in session.client("cloudtrail").describe_trails()["trailList"]
              if t["Name"] != f"{prefix}-trail" and (t.get("IsMultiRegionTrail") or t.get("HomeRegion") == session.region_name)]
    found["create_trail"] = not trails
    providers = session.client("iam").list_open_id_connect_providers()["OpenIDConnectProviderList"]
    found["create_github_oidc_provider"] = not any("token.actions.githubusercontent.com" in p["Arn"] for p in providers)
    notes = []
    if others:
        notes.append(f"This region already has an AWS Config recorder ({others[0]}); Plumb will use it.")
    if trails:
        notes.append(f"This account already has a CloudTrail trail ({trails[0]['Name']}); Plumb will use it.")
    return {"vars": found, "notes": notes}


def _tf(work: Path, *args: str, show=None) -> str:
    """Run terraform in the install folder. `show` filters which lines are echoed while it runs."""
    proc = subprocess.Popen(["terraform", f"-chdir={work / 'infra'}", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    lines = []
    for line in proc.stdout:
        lines.append(line)
        if show and show(line):
            print("    " + line.rstrip())
    if proc.wait() != 0:
        tail = "".join(lines[-40:])
        raise SetupError(f"terraform {args[0]} failed:\n{tail}")
    return "".join(lines)


def _progress(line: str) -> bool:
    return any(k in line for k in ("Creation complete", "Modifications complete", "Destruction complete",
                                   "Apply complete", "Destroy complete", "Error"))


def setup(session, *, email=None, example=None, autofix=None, github_repo=None, confirm=None) -> dict:
    if not shutil.which("terraform"):
        raise SetupError("Terraform is not installed. Install it first: https://developer.hashicorp.com/terraform/install "
                         "(macOS: brew install hashicorp/tap/terraform)")
    account = session.client("sts").get_caller_identity()["Account"]
    region = session.region_name
    work = workdir(account, region)
    varfile = work / "infra" / "terraform.tfvars.json"
    first = not varfile.exists()
    tfvars = json.loads(varfile.read_text()) if not first else {"region": region}
    notes = []
    if first:
        d = detect(session, settings.PREFIX)
        tfvars.update(d["vars"])
        notes = d["notes"]
    if email is not None:
        tfvars["notification_email"] = email
    if example is not None:
        tfvars["example_stack"] = example
    if autofix is not None:
        tfvars["initial_mode"] = "enforce" if autofix else "dry-run"
    if github_repo is not None:
        tfvars["github_repo"] = github_repo
    stage(work)
    varfile.write_text(json.dumps(tfvars, indent=2) + "\n")

    _tf(work, "init", "-input=false", "-no-color")
    plan = _tf(work, "plan", "-input=false", "-no-color", "-out=tfplan")
    summary = next((ln.strip() for ln in plan.splitlines() if ln.startswith(("Plan:", "No changes."))), "")
    info = {"account": account, "region": region, "workdir": str(work), "summary": summary, "notes": notes,
            "first": first, "vars": tfvars}
    if confirm and not confirm(info):
        return {**info, "applied": False}
    if not summary.startswith("No changes"):
        _tf(work, "apply", "-input=false", "-no-color", "tfplan", show=_progress)
    settings.save(region=region, account=account)
    return {**info, "applied": True}


def uninstall(session, confirm=None) -> dict:
    account = session.client("sts").get_caller_identity()["Account"]
    work = workdir(account, session.region_name)
    if not (work / "infra" / "terraform.tfstate").exists():
        raise SetupError(f"No Plumb install from this computer in {account}/{session.region_name} ({work}).")
    info = {"account": account, "region": session.region_name, "workdir": str(work)}
    if confirm and not confirm(info):
        return {**info, "removed": False}
    info["cleaned"] = scenarios.cleanup(session)
    stage(work)  # make sure the Terraform files match the state, then destroy
    _tf(work, "init", "-input=false", "-no-color")
    _tf(work, "destroy", "-auto-approve", "-input=false", "-no-color", show=_progress)
    info["leftovers"] = leftovers(session)
    info["removed"] = True
    return info


def leftovers(session, prefix: str = settings.PREFIX) -> list[str]:
    """Prove nothing billable is left: look for anything named after Plumb."""
    p = f"{prefix}-"
    out = []

    def add(label, names):
        out.extend(f"{label}: {n}" for n in names)

    lam = session.client("lambda")
    add("Lambda", [f["FunctionName"] for pg in lam.get_paginator("list_functions").paginate()
                   for f in pg["Functions"] if f["FunctionName"].startswith(p)])
    add("DynamoDB", [t for t in session.client("dynamodb").list_tables()["TableNames"] if t.startswith(p)])
    cfg = session.client("config")
    add("Config recorder", [r["name"] for r in cfg.describe_configuration_recorders()["ConfigurationRecorders"] if r["name"].startswith(p)])
    add("Config rule", [r["ConfigRuleName"] for r in cfg.describe_config_rules()["ConfigRules"] if r["ConfigRuleName"].startswith(p)])
    add("CloudTrail", [t["Name"] for t in session.client("cloudtrail").describe_trails()["trailList"] if t["Name"].startswith(p)])
    add("EventBridge rule", [r["Name"] for r in session.client("events").list_rules(NamePrefix=p)["Rules"]])
    add("Alarm", [a["AlarmName"] for a in session.client("cloudwatch").describe_alarms(AlarmNamePrefix=p)["MetricAlarms"]])
    add("Log group", [g["logGroupName"] for g in session.client("logs").describe_log_groups(logGroupNamePrefix=f"/aws/lambda/{p}")["logGroups"]])
    add("S3 bucket", [b["Name"] for b in session.client("s3").list_buckets()["Buckets"] if b["Name"].startswith(p)])
    add("SNS topic", [t["TopicArn"] for t in session.client("sns").list_topics()["Topics"] if f":{p}alerts" in t["TopicArn"]])
    add("IAM role", [r["RoleName"] for pg in session.client("iam").get_paginator("list_roles").paginate()
                     for r in pg["Roles"] if r["RoleName"].startswith(p)])
    cfn = session.client("cloudformation")
    for pg in cfn.get_paginator("describe_stacks").paginate():
        for st in pg["Stacks"]:
            if any(t["Key"] == settings.EXAMPLE_TAG for t in st.get("Tags", [])):
                out.append(f"Example stack: {st['StackName']}")
    return out
