# Architecture

![Plumb on AWS, with the official AWS service icons](diagrams/05-aws-architecture.png)

The AWS view above is drawn in code with the official AWS icons (`docs/diagrams/aws_architecture.py`, using the [diagrams](https://diagrams.mingrammer.com) library). The logical view below explains the same system step by step:

![Plumb architecture](diagrams/01-architecture.svg)

The diagrams are drawn in code (`docs/diagrams/generate.py`) as editable [Excalidraw](https://excalidraw.com) files: [architecture](diagrams/01-architecture.excalidraw), [control loop](diagrams/02-control-loop.excalidraw), [drift vs compliance](diagrams/03-drift-vs-compliance.excalidraw), [sequence](diagrams/04-sequence-open-ssh.excalidraw).

## Two parts

| Part | Runs where | Code |
|---|---|---|
| **The engine** | In your AWS account: two Lambda functions, triggered by events | `src/plumb/` |
| **The tool** | On your laptop: the `plumb` command and the web view | `src/plumb_cli/` |

The tool never changes infrastructure directly. Undo, keep and check are sent to the engine's Lambda, so they go through the same locks, rules and audit log as automatic fixes.

## AWS services, and why each one is needed

| Service | What Plumb uses it for | Without it |
|---|---|---|
| **CloudFormation** | The template in Git is the "truth". Drift detection compares it with what is live. | No way to know what "correct" is |
| **CloudTrail** | Records every API call: who changed what, when, from where | No way to notice changes quickly, or say who made them |
| **EventBridge** | Delivers the relevant CloudTrail calls and Config findings to Lambda; runs the 6-hourly full check | Polling, and slow detection |
| **Lambda** (Python, boto3) | The engine: a drift responder and a compliance responder, each with its own IAM role | |
| **AWS Config** | 4 safety rules (no open SSH, buckets block public access, buckets keep versions, required tags), for resources **outside** any stack | Hand-made resources would go unchecked |
| **Systems Manager** | Automation runbooks (AWS-owned) fix those hand-made resources; Parameter Store holds the auto-fix switch | |
| **SNS** | Email alerts | |
| **S3** | CloudTrail logs and Config snapshots (7-day lifecycle) | |
| **IAM** | One role per job, writes fenced by the watch tag, GitHub OIDC for CD | |
| **DynamoDB** | The incident record, locks, circuit-breaker counters, "keep" exemptions (on-demand, TTL) | |
| **CloudWatch** | Metrics (time to notice, time to fix, fixes, failures), a dashboard, 3 alarms | |

## The engine's code

| File | Job |
|---|---|
| `events.py` | Turns a CloudTrail event into "who changed which resource"; the loop guard |
| `drift.py` | The loop: lock, compare, decide, fix, check, record; the full check |
| `policy.py` + `remediation_policy.json` | Rules: which change gets which action |
| `reverters.py` | The smallest fix per resource type; Cloud Control fallback |
| `compliance.py` | AWS Config findings: defer to the drift loop, or start an SSM runbook |
| `ledger.py` | DynamoDB: incidents, timeline, locks, circuit breaker, exemptions |
| `explain.py` | Plain-English sentences used by the CLI, the web view and emails |
| `notify.py` | SNS emails, CloudWatch metrics (embedded metric format) |

## The tool's code

| File | Job |
|---|---|
| `cli.py` | The `plumb` command |
| `installer.py` | `plumb setup` / `uninstall`: Terraform, run from `~/.plumb/deployments/…` |
| `aws.py` | Reads the engine's data; sends actions to its Lambda |
| `scenarios.py` | `plumb try` |
| `console/` | The local web view (standard-library HTTP server + plain JavaScript) |

## Infrastructure as code

Everything Plumb needs is in `infra/` (Terraform): about 50 resources, applied by `plumb setup` and destroyed by `plumb uninstall`. The Terraform files are shipped inside the Python package, so installing from pipx needs no git checkout. The example stack (`workload/payments-api.yaml`) is a CloudFormation template, checked in CI by `cfn-lint` and by a **cfn-guard** policy (`policies/workload.guard`). A deliberately bad template (`workload/examples/bad-open-ssh.yaml`) must *fail* that policy, or CI fails.

## CI/CD

- **CI** (`.github/workflows/ci.yml`, every push and PR): unit tests, `terraform fmt`/`validate`, `cfn-lint`, the cfn-guard gate with its negative test, a package build that checks the Terraform files are inside the wheel, and a secret scan.
- **CD** (`.github/workflows/cd.yml`, when the example template changes on `main`): policy gate → **a person approves** the `production` environment → GitHub gets short-lived AWS credentials through OIDC → change set preview → deploy through a CloudFormation service role → drift detection must say `IN_SYNC`, or the run fails.
- **Docs**: CI builds the website from `site/` + `docs/` and fails on any broken link. View it locally with `make serve-site`.

That pipeline is the *legitimate* way to change the stack. Any other change is drift.

## Decisions (ADRs)

- [ADR-0001](adr/0001-event-driven-drift-detection.md): React to events within seconds, and keep a scheduled full check as a safety net
- [ADR-0002](adr/0002-single-writer.md): One writer per resource
- [ADR-0003](adr/0003-terraform-local-state.md): Local Terraform state, so uninstall leaves nothing
- [ADR-0004](adr/0004-targeted-revert.md): Targeted fixes, not redeploys
- [ADR-0005](adr/0005-local-console.md): A local web view instead of a hosted dashboard
- [ADR-0006](adr/0006-cli-and-watch-tag.md): A CLI, and the watch tag as the permission boundary
