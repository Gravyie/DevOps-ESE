# ADR-0004: Targeted reverts with a Cloud Control fallback, not stack redeploys

**Status:** accepted

## Context
The intuitive fix for drift is to redeploy the stack. That does not work: CloudFormation diffs the new template against its **record of the last deploy**, not against live state. An unchanged template returns "No updates are to be performed" and the drift stays. Forcing an update (for example by changing a dummy parameter) updates *only properties that changed in the template*, so it still would not restore a console-added rule.

## Decision
- `DetectStackResourceDrift` returns `ExpectedProperties` (what Git says) and `ActualProperties` (what is live). Plumb computes the smallest change between them.
- **Specialised reverters** for well-understood types: security groups (revoke or authorize only the differing rules, ignoring descriptions and normalising protocol numbers), S3 public access block and versioning, and SSM parameter values.
- **Generic fallback**: AWS Cloud Control API `UpdateResource` with an RFC 6902 JSON Patch that sets each drifted top-level property back to its declared value. It covers most resource types without new code.
- **Verify**: drift detection runs again. If the resource is not `IN_SYNC`, Plumb retries once (another change may have raced it), then marks the incident `FAILED`, which triggers an alarm.

## Consequences
Minimal blast radius: a revert never touches unrelated rules or properties. Properties with no specialised reverter still get handled, and each new specialised reverter is a small, testable function.
