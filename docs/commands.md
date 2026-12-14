# Commands

Every command accepts `--region` (default: the region from `plumb setup`, else your AWS config). Plumb uses your normal AWS credentials (`AWS_PROFILE` and so on).

Incident ids look like `20261214-053549-56d5`. The **last 4 characters** shown in lists are enough: `plumb undo 56d5`.

## Install and remove

| Command | What it does |
|---|---|
| `plumb setup` | Installs Plumb in the current account and region with Terraform. Shows the plan and asks first. Run it again to update. |
| `plumb setup --example` | Also creates the example stack `payments-api` to try things on. |
| `plumb setup --email you@x.com` | Sends alerts to that address. |
| `plumb setup --autofix off` | Starts in report-only mode. |
| `plumb setup --github-repo owner/repo` | Lets that repo's GitHub Actions deploy the example stack (OIDC, no keys). |
| `plumb uninstall` | Removes everything Plumb created, then checks nothing is left. |

Terraform files and state for each install live in `~/.plumb/deployments/<account>-<region>/`.

## Every day

| Command | What it does |
|---|---|
| `plumb status` | Are the watched stacks matching Git? Does anything need you? |
| `plumb history [-n 30]` | Recent changes: what, where, who, and what Plumb did. |
| `plumb show <id>` | One change in detail: Git vs live, the rule, every step, timings. |
| `plumb undo <id>` | Put the resource back the way Git says (then confirm). |
| `plumb keep <id> [--hours 72]` | Keep a change on purpose; Plumb ignores the resource while you update Git. |
| `plumb check [stack]` | Compare with Git right now (full CloudFormation drift detection). |
| `plumb autofix on\|off` | Undo risky changes automatically, or only record and report. |
| `plumb watch <stack>` | Start protecting a CloudFormation stack (tags it `plumb:governed=true`). |
| `plumb unwatch <stack>` | Stop protecting it (removes the tag, and with it Plumb's permission). |
| `plumb ui` | The web view on `http://127.0.0.1:8710`. `--demo` for made-up data. |
| `plumb report` | A Markdown table of recent changes with detection and fix times. |

## Trying it out

`plumb try` with no argument lists the scenarios. Each one makes a by-hand change to the **example stack** and follows Plumb's response:

| Scenario | The change | Expected |
|---|---|---|
| `open-ssh` | Opens port 22 to the whole internet | Undone automatically within seconds |
| `public-bucket` | Turns off the bucket's public-access protection | Undone automatically |
| `versioning-off` | Turns off bucket versioning | Undone automatically |
| `rate-limit` | Changes a setting from 250 to 100000 | Plumb asks you (undo / keep) |
| `untag` | Removes the cost-center tag from the VPC | Reported only |
| `rogue-sg` | Creates a new security group with SSH open, outside any stack | AWS Config + an AWS runbook fix it (a few minutes) |

## For contributors

```bash
git clone https://github.com/Gravyie/DevOps-ESE && cd DevOps-ESE
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest            # unit tests, no AWS needed
make help                   # lint, policy gate, docs site
```
