# plumb

**Keep your AWS CloudFormation stacks matching Git.**
When someone changes a resource by hand (in the console, with the CLI, from a script), Plumb notices within seconds and compares it with Git. Then it does one of three things, depending on your rules: **undoes risky changes by itself**, **asks you** about changes that might be on purpose, or **tells you** about harmless ones.

**[Docs](docs/getting-started.md)** · [Getting started](docs/getting-started.md) · [How it works](docs/how-it-works.md) · [Commands](docs/commands.md)

```text
$ plumb try open-ssh
05:35:10  You: Open port 22 (SSH) to the whole internet on the example security group.
05:35:12  Plumb: Noticed the change and compared it with Git.
05:35:12  Plumb: Rule net.ingress: risky, so undo automatically.
05:35:13  Plumb: Removed the extra rule (tcp/22 from 0.0.0.0/0).
05:35:13  Plumb: Checked again: it matches Git.

✓ Fixed  Plumb put it back 3s after the change, and checked that it matches Git.
```

<img src="docs/evidence/ui.png" alt="plumb ui" width="900">

## Install

You need an AWS account, Terraform ≥ 1.6, Python ≥ 3.10 and pipx.

```bash
pipx install git+https://github.com/Gravyie/DevOps-ESE
plumb setup --region ap-south-1 --example    # ~3 min; shows the Terraform plan and asks first
plumb try open-ssh                            # break the example stack, watch Plumb fix it
plumb watch my-stack                          # protect one of your own stacks
plumb uninstall                               # remove everything, and check nothing is left
```

## Use

```bash
plumb status            # does everything match Git? does anything need me?
plumb history           # what changed, who changed it, what Plumb did
plumb show 56d5         # one change: Git vs live, the rule, every step
plumb undo 56d5         # put it back the way Git says
plumb keep 56d5         # it was on purpose: Plumb waits 72h while you update Git
plumb check             # compare everything with Git right now
plumb autofix off       # only record and report, never change anything
plumb ui                # the same, in a local web view
```

## What it does with each change

The rules are a file in Git ([`remediation_policy.json`](src/plumb/remediation_policy.json)); change them with a pull request.

| Change | Plumb |
|---|---|
| A security group lets new traffic in or out | Undoes it automatically |
| A bucket's public-access protection or versioning is turned off | Undoes it automatically |
| A setting's value (SSM parameter) is changed | Asks you: it may be an on-purpose hot-fix |
| Tags are changed | Tells you |
| A resource is deleted by hand | Tells you (redeploy from Git) |
| A resource in **no** stack breaks a safety rule (e.g. a hand-made security group with SSH open) | AWS Config flags it, and an AWS runbook fixes it |

## How it works

![architecture](docs/diagrams/01-architecture.svg)

1. **Notice.** CloudTrail records every API call, and EventBridge passes the relevant ones to Plumb's Lambda within seconds. A full comparison every 6 hours is the safety net.
2. **Compare.** CloudFormation drift detection on that one resource: expected (Git) vs actual (live).
3. **Decide.** The rules file picks: undo, ask, or tell.
4. **Fix.** The smallest change that restores Git's version (one firewall rule, not the whole group).
5. **Check.** CloudFormation is asked again. It's only "fixed" when CloudFormation says it matches Git.

Measured on a live account: noticed in **4-8 s**, undone and confirmed **3-9 s** after the change ([evidence](docs/evidence/live-run-2026-12-14.md)).

Built with CloudFormation, CloudTrail, EventBridge, Lambda (Python/boto3), AWS Config, Systems Manager, SNS, S3, DynamoDB, CloudWatch and IAM. Everything is deployed by Terraform (`infra/`) and removed by `plumb uninstall`. Details: [Architecture](docs/architecture.md) · [Safety](docs/safety.md) · [Cost](docs/cost.md) · [Decisions](docs/adr).

## Develop

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest          # no AWS needed
make serve-site           # the website + docs on http://127.0.0.1:8000
make help                 # lint, policy gate, demo
```

CI runs the tests, `terraform validate`, `cfn-lint`, a cfn-guard policy gate (with a negative test), a package build check and a secret scan. CD deploys the example stack through GitHub OIDC with a required approval, then checks for drift.

---

Built for IT317E DevOps Engineering, **UC10: Drift Detection & Automated Compliance Remediation**. Reviewers: see [docs/uc10.md](docs/uc10.md).
