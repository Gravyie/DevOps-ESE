# ADR-0002: Single writer per resource (drift loop vs. Config/SSM)

**Status:** accepted

## Context
Two controllers can modify a security group:
- the **drift loop**, which drives the resource toward *what Git declares*;
- **Config + SSM Automation**, which drive it toward *what is safe* (for example, no SSH from 0.0.0.0/0).

Usually both targets agree. When the template itself is unsafe (it slipped past review), they disagree. SSM revokes the rule, the drift loop sees drift and restores it, Config flags it again, and so on forever. It is the same problem as two thermostats in one room, and Kubernetes has it when two controllers own one field.

## Decision
- Resources **owned by a governed stack**: the drift loop is the only writer. Config violations are recorded as `DEFERRED` and close automatically when Config re-evaluates to `COMPLIANT`. If a violation persists while drift is `IN_SYNC`, the template is wrong, and the fix belongs in Git.
- Resources **not in any stack** (click-ops): Config + SSM Automation is the writer.
- Template-level violations are stopped **before deploy** by `cfn-guard` in CI, using the same invariants as the Config rules.
- As a backstop for any fight we did not foresee, a circuit breaker stops after 3 remediations per resource in 10 minutes and escalates to a human.

## Consequences
The system cannot oscillate. Each resource has exactly one owner, which can be explained in a single sentence.
