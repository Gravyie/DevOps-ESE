# plumb

**Plumb detects drift and compliance violations in AWS infrastructure and fixes them. Every fix is verified, and every incident is recorded with measured detection and restore times.**

> A wall is *plumb* when it is perfectly vertical, and a builder checks it with a plumb line.
> Infrastructure is plumb when what is running matches what is declared in Git.

IT317E DevOps Engineering · **UC10: Drift Detection & Automated Compliance Remediation** (Units 2, 5 · CO2, CO5)

---

## The problem

Engineers change resources by hand in the AWS console: "just open port 22 for a minute", "bump the rate limit to stop the outage", "make the bucket public so the vendor can download". Every one of these changes:

1. **breaks the contract with Git.** The next deploy silently undoes it, or worse, conflicts with it;
2. **often breaks security.** An internet-facing SSH port or a public bucket is the classic cloud breach;
3. **is invisible.** Nobody knows who changed what, when, or whether it was fixed.

CloudFormation can *detect* drift, but only when someone thinks to run it, and it never fixes anything. AWS Config can *flag* unsafe settings, but it does not know what your code says. Plumb joins them into one closed control loop.

## What Plumb does

| | |
|---|---|
| **Sense** | Every mutating API call on governed resources (CloudTrail → EventBridge) triggers a drift check of *that one resource*, within minutes. A scheduled full scan is the safety net. AWS Config evaluates 4 managed rules continuously. |
| **Decide** | `remediation_policy.json` (policy as data) maps each drifted property to a severity and an action: **auto-revert**, **needs approval**, or **notify**. |
| **Act** | Targeted, minimal reverts (revoke *only* the rogue rule), with a generic Cloud Control API fallback. Click-ops resources that belong to no stack are fixed by **SSM Automation** runbooks. |
| **Verify** | After acting, Plumb runs drift detection again. An incident is resolved only when CloudFormation says `IN_SYNC` (Config says `COMPLIANT` for compliance incidents). If the revert didn't hold, it retries once, then raises an alarm. |
| **Record** | Every step goes into a DynamoDB ledger timeline. MTTD and MTTR are measured, not estimated, and published as CloudWatch metrics. SNS emails the owner. |

Safety rails that a real tool needs: a **per-resource lock**, a **loop guard** (Plumb ignores its own API calls), a **circuit breaker** (stops after 3 reverts in 10 min and pages a human), **exemptions with expiry**, a **dry-run switch**, and **opt-in scope** via the `plumb:governed=true` tag.

## Architecture

![architecture](docs/diagrams/01-architecture.svg)

| Diagram | What it explains |
|---|---|
| [01-architecture](docs/diagrams/01-architecture.excalidraw) | Components, data flow, who calls whom |
| [02-control-loop](docs/diagrams/02-control-loop.excalidraw) | sense → decide → act → verify, every guard and state |
| [03-drift-vs-compliance](docs/diagrams/03-drift-vs-compliance.excalidraw) | Why both checks are needed, and why each resource has a *single writer* |
| [04-sequence-open-ssh](docs/diagrams/04-sequence-open-ssh.excalidraw) | Timeline of one real incident, API call by API call |

The `.excalidraw` files are the editable sources: open them at [excalidraw.com](https://excalidraw.com). They are generated from code by `python docs/diagrams/generate.py` (diagrams as code), and the SVG previews by `preview.py`.

### Key design decisions ([docs/adr](docs/adr))

- **Event-driven *and* scheduled.** CloudTrail events give speed; the 6-hourly full scan guarantees eventual detection if an event is missed. ([ADR-0001](docs/adr/0001-event-driven-drift-detection.md))
- **Single writer per resource.** If Config+SSM and the drift loop both "fix" the same security group toward different targets, they fight forever. Stack-owned resources are written only by the drift loop. ([ADR-0002](docs/adr/0002-single-writer.md))
- **Re-deploying does not fix drift.** CloudFormation compares the template with its *last deploy*, not with live state, so an unchanged template is a no-op. Plumb reverts explicitly. ([ADR-0004](docs/adr/0004-targeted-revert.md))
- **Everything is destroyable.** Local Terraform state and `force_destroy` buckets mean one `make down` removes everything, verified by a script. ([ADR-0003](docs/adr/0003-terraform-local-state.md))

## AWS services, and why each is here

| Service | Job in Plumb |
|---|---|
| **CloudFormation** | Declares the governed workload; its drift-detection API is the source of truth for "does live match Git" |
| **CloudTrail** | Records *who* changed *what*; feeds EventBridge |
| **EventBridge** | Routes 3 event streams: API calls, Config compliance changes, the scan schedule |
| **Lambda** (Python, boto3) | Two responders, each with its own least-privilege role |
| **AWS Config** | 4 managed rules: restricted SSH, S3 public access, S3 versioning, required tags |
| **Systems Manager** | Automation runbooks fix click-ops resources; Parameter Store holds the runtime mode switch |
| **SNS** | Notifications for incidents and alarms |
| **S3** | Config snapshots, CloudTrail logs, and the workload's artifact bucket |
| **IAM** | 6 purpose-specific roles; writes are fenced by tag or name prefix; GitHub OIDC (no keys) |
| **DynamoDB** | Incident ledger, locks, circuit breaker, exemptions (on-demand, TTL) |
| **CloudWatch** | EMF metrics (MTTD/MTTR p50/p95), a dashboard, 3 alarms |

## Repository layout

```
infra/          Terraform: the whole platform + the governed stack (one apply, one destroy)
workload/       payments-api.yaml (the governed CloudFormation template) + a bad example for CI
policies/       workload.guard (cfn-guard policy-as-code, shift-left)
src/plumb/      Lambda package: events, drift, policy, reverters, compliance, ledger, notify
console/        Local operator console (stdlib HTTP server + vanilla JS)
tools/          plumbctl: inject drift, run campaigns, write the MTTD/MTTR report
tests/          24 unit/integration tests with in-memory AWS fakes (no account needed)
docs/           diagrams, ADRs, demo script, cost estimate, evidence/
scripts/        verify_teardown.sh
```

## Run it

**Prerequisites:** Terraform ≥ 1.6, Python ≥ 3.10 with `boto3`, AWS CLI v2 with credentials for a sandbox account, and region `ap-south-1` (change it in `infra/terraform.tfvars`).

```bash
make setup         # .venv with boto3, pytest, cfn-lint
cp infra/terraform.tfvars.example infra/terraform.tfvars   # optional: set notification_email
make test          # 24 tests, no AWS needed
make up            # ~3 min: deploys the platform + the governed payments-api stack
make console       # http://127.0.0.1:8710
make inject SCENARIO=open-ssh       # behave like an engineer in the console…
                                    # …and watch Plumb catch it, revert it, verify it
make campaign      # 6 random injections → docs/evidence/report-*.md with MTTD/MTTR
make down          # destroys EVERYTHING, then proves it (scripts/verify_teardown.sh)
```

No AWS available (no network, or the account is already torn down)? `make demo` runs the same console on simulated data, labelled **DEMO DATA**.

| Scenario (`make inject SCENARIO=…`) | Path | Expected |
|---|---|---|
| `open-ssh` | drift | auto-reverted, verified `IN_SYNC` |
| `public-bucket` | drift | auto-reverted |
| `suspend-versioning` | drift | auto-reverted |
| `rate-limit` | drift | **needs approval**: revert or accept in the console |
| `untag` | drift + Config `required-tags` | notify only (fix it in Git) |
| `rogue-sg` | Config + SSM Automation | runbook closes SSH on a resource that belongs to no stack |

## CI/CD

- **`ci.yml`** runs on every push and PR, with no AWS credentials. It runs the unit tests, `terraform fmt` and `validate`, `cfn-lint`, a cfn-guard policy gate with a **negative test** (CI fails if the deliberately bad template *passes*), and a scan for AWS keys across the whole git history.
- **`cd.yml`** runs when `workload/` changes on `main`. It re-checks the cfn-guard policy gate, waits for the `production` environment approval, gets short-lived credentials through **GitHub OIDC** (no stored keys), previews the change set, deploys through a CloudFormation **service role**, and then runs drift detection to verify the result is `IN_SYNC`.
- This is the only legitimate way to change the workload. Any other change is drift, and Plumb reverts it. **Rollback** means reverting the commit, which redeploys the previous template.

To enable CD, set these repo variables after `make up`: `PLUMB_DEPLOY_ENABLED=true`, `PLUMB_DEPLOY_ROLE_ARN` and `PLUMB_CFN_EXEC_ROLE_ARN` (both from `terraform output`). Also create a `production` environment with a required reviewer.

## Security

- No access keys anywhere. Lambdas use execution roles, and CI uses OIDC scoped to `repo:Gravyie/DevOps-ESE:environment:production`.
- Least privilege. Write permissions require `aws:ResourceTag/plumb:governed=true` (EC2) or a stack-specific name prefix (S3, SSM). The CD role can only pass the CloudFormation service role, and can only touch the one stack.
- Encryption: DynamoDB SSE, S3 default encryption, and a CloudTrail bucket that denies non-TLS access, with log file validation on.
- The console binds to `127.0.0.1` only and refuses cross-origin POSTs. All of its actions go through the drift responder, so they are locked, policy-checked and audited.

## Cost

Idle cost is about **$0**: no EC2, NAT gateways or always-on compute. Detail and pricing assumptions are in [docs/cost.md](docs/cost.md). A full demo day costs **under $1**. `make down` then `scripts/verify_teardown.sh` prove nothing billable remains.

## Team and workflow

| Member | Owns |
|---|---|
| **A: Platform & delivery** | `infra/`, `workload/`, `policies/`, CI/CD workflows, teardown |
| **B: Detection & observability** | CloudTrail/EventBridge/Config wiring, `events.py`, `compliance.py`, dashboard and alarms |
| **C: Remediation engine & tooling** | `drift.py`, `reverters.py`, `policy.py`, `ledger.py`, console, `plumbctl`, tests |

Branching: `main` is protected and deployable. Work happens on `feat/*` and `fix/*` branches, merges go through PRs, and `ci` must be green to merge.

See [docs/demo-script.md](docs/demo-script.md) for the presentation flow and viva preparation.
