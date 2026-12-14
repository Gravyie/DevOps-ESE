# ADR-0003: Terraform with local state; one destroy removes everything

**Status:** accepted (lab scope)

## Context
The project is assessed, then must cost nothing afterwards. A remote S3 backend would itself be a resource that outlives `terraform destroy`. Resources created *outside* Terraform, such as Lambda-created log groups, chaos security groups or non-empty buckets, commonly block or survive a destroy.

## Decision
- Terraform owns everything, **including the governed CloudFormation stack** (`aws_cloudformation_stack`), so one `terraform destroy` removes the workload too.
- Local state, git-ignored.
- `force_destroy` on Plumb's buckets; log groups declared explicitly; the Config recorder is stopped by Terraform before deletion.
- `plumb uninstall` deletes security groups made by `plumb try rogue-sg` (they would otherwise block VPC deletion), runs `terraform destroy`, then searches the account for anything named `plumb-*` and fails loudly on leftovers.
- Each install keeps its state in `~/.plumb/deployments/<account>-<region>/`, outside the repository, so it can never be committed by accident.

## Consequences
- Only one operator can run `apply` at a time. For production we would use an S3 backend with versioning and locking (UC02's pattern), and CD would run `terraform apply` with OIDC.
- After teardown the CD workflow cannot create anything: its IAM role is gone and the job is gated on a repo variable.
