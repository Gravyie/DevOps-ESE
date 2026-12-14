# Rules: what Plumb does with each change

Plumb does not treat every change the same. Some changes are dangerous and never on purpose. Others may be a deliberate emergency fix. The rules live in one file in Git, [`src/plumb/remediation_policy.json`](https://github.com/Gravyie/DevOps-ESE/blob/main/src/plumb/remediation_policy.json), so changing Plumb's behaviour goes through a reviewed pull request like any other code.

## The three actions

| Action | When to use it | What the person sees |
|---|---|---|
| **Undo automatically** | Risky and never a good idea to do by hand | `✓ Fixed: Plumb put it back 3s after the change` |
| **Ask you first** | Might be a deliberate hot-fix during an outage | `! Needs you`: `plumb undo <id>` or `plumb keep <id>` |
| **Tell you** | Low risk, but Git should be updated | `i Reported` |

## The default rules

| Change | Severity | Action | Why |
|---|---|---|---|
| A firewall (security group) lets new traffic in | critical | Undo automatically | An unplanned open port is exploitable within minutes. |
| A firewall (security group) lets new traffic out | high | Undo automatically | Egress changes can enable data exfiltration. |
| A bucket's public-access protection is turned off | critical | Undo automatically | The most common cloud data leak. |
| A bucket's versioning is turned off | high | Undo automatically | Overwritten or deleted artifacts can't be recovered. |
| A setting's value (SSM parameter) is changed | medium | **Ask you first** | It may be an on-purpose hot-fix; undoing it blindly could restart an outage. |
| Tags are added, changed or removed | low | Tell you | Matters for billing and on-call, not a security risk. |
| A resource was deleted by hand | high | Tell you | It can't be patched back; redeploy the stack from Git. |
| Anything else | medium | Ask you first | Safe default for properties without a rule. |

If one change touches several properties, the **most severe** matching rule wins.

## Undo or keep?

When Plumb asks you:

- **`plumb undo <id>`** puts the resource back the way Git says, then checks it.
- **`plumb keep <id>`** means "this change was on purpose". Plumb leaves that resource alone for **72 hours** (`--hours` to change). During that time, put the new value into the template in Git and deploy it. If you don't, Plumb flags it again when the 72 hours are up, because Git still says something else.

There is no "keep forever". Git stays the source of truth.

## Changing a rule

Each rule matches a resource type and a top-level property from the CloudFormation template:

```json
{
  "id": "config.runtime-value",
  "label": "A setting's value (SSM parameter) is changed",
  "resource_type": "AWS::SSM::Parameter",
  "property": "Value",
  "severity": "medium",
  "action": "approve",
  "why": "Runtime config may have been hot-fixed on purpose during an incident…"
}
```

`action` is `auto_revert` (undo automatically), `approve` (ask you) or `notify` (tell you). `resource_type` can be `*`. After editing, run the tests (`pytest`) and `plumb setup` to deploy the new Lambda code.

## Which resources can Plumb undo?

| Resource type | Undo method |
|---|---|
| `AWS::EC2::SecurityGroup` | Removes or re-adds individual rules (never replaces the whole group) |
| `AWS::S3::Bucket` | Public-access block, versioning; other settings via Cloud Control |
| `AWS::SSM::Parameter` | Sets the value back |
| Anything else | AWS Cloud Control API (generic JSON patch), for any type that supports it |

Plumb can *detect* drift on every resource type CloudFormation supports.

**Next:** [Safety](safety.md) · [Commands](commands.md)
