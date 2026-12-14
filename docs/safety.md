# Safety: what stops Plumb from doing damage

A tool that changes production infrastructure by itself must be harder to misuse than the problem it solves. These are the guard rails, and where each one lives in the code.

## It only touches what you opted in

Plumb acts only on stacks tagged `plumb:governed=true` (`plumb watch`). The tag is not just a filter in code. **It is the permission**: Plumb's AWS role may only change security groups, VPCs and parameters that carry the tag (an IAM condition on `aws:ResourceTag/plumb:governed`). CloudFormation copies stack tags onto the stack's resources, so watching a stack grants exactly that stack. `plumb unwatch` takes the permission away again.

*Exception, stated honestly:* S3 bucket permissions cannot be restricted by tag in IAM. For buckets, the code checks the stack's tag before acting, and the role can only switch **protective** settings back on (public-access block, versioning) and fix tags. It cannot read objects, delete anything, or make a bucket public.

## It never fights your deploys

Changes made **by CloudFormation itself** (your pipeline deploying a new template) are legitimate and are ignored. So are Plumb's own fixes: without that "loop guard", every fix would show up in CloudTrail as a new change and trigger another fix. Code: `events.ignore_reason`.

## One fix at a time per resource

A console edit often fires two or three API calls within seconds. Plumb takes a **lock** per resource (a conditional write in DynamoDB that expires after 2 minutes), so two runs never act on the same resource at once. The second run waits, then looks at the final state.

## It stops when something keeps changing it back

If a resource needs fixing more than **3 times in 10 minutes**, something is fighting Plumb: a script, an old pipeline, a person who disagrees. Plumb stops, marks the incident **Needs attention**, and alerts a person instead of looping forever (circuit breaker, `ledger.bump`).

## Every fix is checked

"I sent the API call" is not success. After every fix, Plumb runs CloudFormation drift detection again, and only marks the incident **Fixed** when CloudFormation says the resource matches Git. If it doesn't, Plumb tries once more, then reports that it could not fix it. Failures are never hidden; they show up in `plumb status`.

## It does the smallest possible fix

To close an open port, Plumb removes that one rule. It does not replace the security group or redeploy the stack. Every other rule, attachment and running connection is left alone.

## You can turn the hands off

`plumb autofix off` puts Plumb in report-only mode: it still notices, compares and records everything, and says what it *would* have done, but it changes nothing. The switch is an SSM parameter (`/plumb/mode`), read every 30 seconds. **If Plumb cannot read the switch, it assumes "off"** (fail safe).

## A person decides when it might be on purpose

Changes that could be a deliberate emergency fix (for example a raised rate limit) are never undone automatically. They wait for `plumb undo` or `plumb keep`. "Keep" is temporary (72 hours) so that Git stays the source of truth. See [Rules](rules.md).

## Everything is recorded

Each incident keeps who made the change (CloudTrail identity and source IP), what was different, which rule applied, what Plumb did, and who approved it. This is the audit trail behind `plumb show`.

## No keys anywhere

- Plumb's Lambdas use IAM roles. The CLI and web view use your own credentials.
- GitHub Actions deploys with **OIDC**: short-lived credentials, only for this repository's protected `production` environment. CI scans the full git history for AWS keys on every push.
- The web view listens on `127.0.0.1` only. It refuses requests from other websites (Origin check) and from other host names (DNS-rebinding check).

## Encryption

DynamoDB and S3 use encryption at rest. The CloudTrail bucket refuses non-TLS access and has log file validation turned on.
