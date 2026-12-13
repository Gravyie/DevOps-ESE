# ADR-0005: The operator console runs locally, and actions go through the responder

**Status:** accepted

## Context
Operators need to see incidents and approve reverts. A hosted dashboard (API Gateway + Cognito + S3/CloudFront) adds a public attack surface, authentication and more cost, none of which this problem needs.

## Decision
- The console is a small local server (Python stdlib + vanilla JS) bound to `127.0.0.1`. It uses the operator's own AWS credentials, the same way `kubectl` or `k9s` do.
- It only *reads* AWS directly. Every *action* (revert, accept, exempt, scan) invokes the drift-responder Lambda, so actions go through the same lock, policy, verification and audit trail as automated ones. The approver's IAM identity is recorded in the timeline.
- The dry-run switch is an SSM parameter. Terraform ignores changes to its value (`ignore_changes`), because it is an operational switch and not configuration.
- `--demo` mode serves simulated data, clearly labelled, for rehearsal and as an offline fallback.

## Consequences
Nothing extra to secure or pay for. The console is only available where someone has credentials, which is the right default for a tool that can change production.
