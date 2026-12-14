# Troubleshooting

**I changed something and Plumb didn't notice.**
On a brand-new install, CloudTrail can take 5-10 minutes before it delivers events to EventBridge. Run `plumb check` to compare right now. If it still never notices after that, check that the stack is watched (`plumb status` lists it) and that the API you used is in `src/plumb/watched_events.json`. The 6-hourly full check catches everything eventually.

**`plumb status` says "Needs attention: Plumb could not fix it".**
Run `plumb show <id>`. The reason is in plain words, for example "its AWS role is not allowed to call ec2:RevokeSecurityGroupIngress on this resource". Usually the resource is missing the `plumb:governed` tag. That happens when it is not in a watched stack, or the resource type does not support tags. Fix the cause, then `plumb undo <id>`.

**"Plumb stopped fixing it because it keeps being changed back."**
The circuit breaker opened: the resource needed fixing more than 3 times in 10 minutes. Find who or what is changing it; `plumb show <id>` lists the identity from CloudTrail. Then `plumb undo <id>`.

**`plumb setup` says Terraform is not installed.**
Install Terraform 1.6+ (`brew install hashicorp/tap/terraform`) and run it again.

**`plumb setup` fails because a Config recorder or trail already exists.**
`setup` detects these on the first run and reuses them. If you added one later, edit `~/.plumb/deployments/<account>-<region>/infra/terraform.tfvars.json` (`create_config_recorder` / `create_trail` to `false`) and run `plumb setup` again.

**`plumb setup` hangs.**
Terraform is waiting on AWS, usually a dropped network connection. Press Ctrl-C, delete `~/.plumb/deployments/<account>-<region>/infra/.terraform.tfstate.lock.info` if it is left behind, and run `plumb setup` again. It is safe to re-run.

**The web view says "Cannot load data".**
Your AWS credentials expired or point to another account. Check `aws sts get-caller-identity`, then restart `plumb ui`.

**I want to see what Plumb would do without letting it act.**
`plumb autofix off`. Plumb still records everything and says "Auto-fix is off, so Plumb only recorded this".

**I want to remove Plumb from one stack only.**
`plumb unwatch <stack>`.

**How do I know nothing is left after uninstalling?**
`plumb uninstall` searches the account for anything named `plumb-*` (Lambda, DynamoDB, Config, CloudTrail, EventBridge, alarms, logs, buckets, SNS, IAM roles, the example stack) and exits with an error if it finds anything.
