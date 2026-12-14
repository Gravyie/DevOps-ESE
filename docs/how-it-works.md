# How it works

## The problem, in one example

Your team defines its infrastructure in Git (a CloudFormation template) and deploys it through a pipeline. Then at 2 a.m. someone opens port 22 "just for a minute" in the AWS console to debug something, and forgets.

Now three things are wrong:

1. **Security.** An SSH port open to the whole internet gets scanned within minutes.
2. **Git is lying.** The template says port 22 is closed. Anyone reading it is misled.
3. **Nobody knows.** CloudFormation can detect this ("drift"), but only when someone thinks to ask, and it never fixes anything.

Plumb closes that gap: it notices the change within seconds, compares it with Git, and then follows your rules.

## The loop

![Plumb control loop](diagrams/02-control-loop.svg)

Every change goes through the same five steps:

| Step | What happens | AWS service |
|---|---|---|
| **1. Notice** | Every change to AWS goes through an API call, from the console, the CLI or a script. CloudTrail records it, and EventBridge passes the ones Plumb cares about to Plumb's Lambda **within seconds**. | CloudTrail, EventBridge |
| **2. Compare** | Plumb asks CloudFormation: *does this one resource still match the template?* (`DetectStackResourceDrift`, about 1 second). The answer lists what is different: expected value vs actual value. | CloudFormation |
| **3. Decide** | A rules file in Git ([`remediation_policy.json`](rules.md)) says what to do with each kind of change: **undo it automatically**, **ask a person**, or **just report it**. | Lambda |
| **4. Fix** | For "undo", Plumb makes the smallest change that restores Git's version. For example, it removes only the one extra firewall rule, not the whole security group. | EC2, S3, SSM APIs |
| **5. Check** | Plumb asks CloudFormation again. It only calls the incident *fixed* when CloudFormation confirms the resource matches Git. If not, it tries once more, then asks a person. | CloudFormation |

Every step is written to an incident record (who changed what, when, what Plumb did and how long it took) in DynamoDB. Plumb sends an email (SNS) and a metric (CloudWatch).

## Measured, not guessed

On a live AWS account (ap-south-1):

| | Typical |
|---|---|
| Change made → Plumb notices | **4-8 seconds** |
| Change made → undone and confirmed | **3-9 seconds** after Plumb notices |

See [the evidence](evidence/live-run-2026-12-14.md) and `plumb report`.

## Three ways Plumb finds a change

1. **Within seconds, from CloudTrail.** This is the normal path, described above.
2. **Every 6 hours, a full comparison** of every watched stack (`DetectStackDrift`), also available as `plumb check`. It is the safety net for anything the fast path missed: an API Plumb does not listen to, an event that was dropped, or a change made while Plumb was not installed. This is not theoretical. On our first install, CloudTrail took a few minutes to start delivering events, and the full check caught the change that the fast path missed ([ADR-0001](adr/0001-event-driven-drift-detection.md)).
3. **AWS Config safety rules** for resources that are **not in any stack**. Example: someone creates a brand-new security group by hand with SSH open. There is no template to compare it with, but the rule "no SSH open to the internet" still applies. Config flags it, and an AWS-provided **Systems Manager Automation runbook** closes the port.

## Why the drift check and the safety rules don't fight

If two automatic fixers can change the same resource, they can undo each other forever, like two thermostats in one room. So every resource has **one writer**:

- Resource **in a watched stack**: Plumb's drift check owns it. Git is the truth, and Config's findings on it are only recorded.
- Resource **in no stack**: Config + Systems Manager own it.

![Drift vs compliance](diagrams/03-drift-vs-compliance.svg)

Details: [ADR-0002](adr/0002-single-writer.md).

## Why not just redeploy the template?

Because it does nothing. CloudFormation compares the template with its **last deployment**, not with what is actually running. An unchanged template is a no-op, even if the live resource has drifted. So Plumb fixes the specific property directly, then confirms it with drift detection ([ADR-0004](adr/0004-targeted-revert.md)).

## One incident, step by step

![Sequence: open SSH](diagrams/04-sequence-open-ssh.svg)

**Next:** [Rules](rules.md) · [Safety](safety.md) · [Architecture](architecture.md)
