# ADR-0006: Ship Plumb as a CLI, and make the watch tag the permission boundary

**Status:** accepted

## Context
The first version was a set of Terraform files, a Makefile and a demo console, all hard-wired to one example stack (`payments-api`). It worked, but nobody else could use it: you had to clone the repo, edit tfvars, and the IAM policy only allowed fixes on resources named after that one stack. That is a demo, not a tool.

## Decision
1. **One installable command.** `pipx install git+https://github.com/Gravyie/DevOps-ESE` gives `plumb`. The Terraform files ship inside the package; `plumb setup` copies them to `~/.plumb/deployments/<account>-<region>/`, detects what the account already has (Config recorder, CloudTrail trail, GitHub OIDC provider), shows the plan and asks before applying. `plumb uninstall` destroys and verifies.
2. **Convention over configuration.** Every resource name follows `plumb-*`, so the CLI finds an install from the region alone. A teammate needs only AWS credentials, not the Terraform state.
3. **Opt in per stack with a tag.** `plumb watch <stack>` tags the stack `plumb:governed=true`. CloudFormation copies the tag onto the stack's resources, and Plumb's IAM role may only change resources carrying it (`aws:ResourceTag` condition). Watching a stack *is* granting permission; `plumb unwatch` revokes it. S3 cannot be fenced by tag in IAM, so for buckets the role is limited to protective settings, and the code checks the stack tag.
4. **Plain words everywhere.** Incidents are described by `explain.py` ("Port 22 (SSH) was opened to the whole internet", "Plumb put it back 3s after the change") in the CLI, the web view and emails, instead of internal states (`AWAITING_APPROVAL`, `DEFERRED`).
5. **The example stack is optional** (`plumb setup --example`), tagged `plumb:example=true` so `plumb try` can find it.

## Consequences
- Proven on a stack Plumb had never seen: created with plain `aws cloudformation deploy`, `plumb watch`, opened RDP by hand → undone in 5s; a feature-flag change waited for a person; `plumb keep`; `plumb unwatch`.
- Running it for real found two bugs the unit tests could not: a missing security-group statement after the IAM rewrite, and Cloud Control permissions written with the wrong service prefix (`cloudcontrol:` instead of `cloudformation:`), plus AWS's reserved `aws:*` tags blocking tag reverts. All fixed and covered by tests where possible.
- Migrating the existing install needed only `moved` blocks in Terraform: 0 resources recreated.
