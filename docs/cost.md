# Cost estimate (ap-south-1)

Design rule: **nothing runs unless something changes.** No EC2, NAT gateway, load balancer or always-on compute. The example stack (VPC, security group, S3 bucket, SSM parameter) costs nothing to exist.

These are published list prices as we understand them. Re-check them in the [AWS Pricing Calculator](https://calculator.aws/) and attach a screenshot for evaluation.

| Service | Pricing driver | Demo-day usage | Est. cost |
|---|---|---|---|
| AWS Config | $0.003 per configuration item recorded, $0.001 per rule evaluation | records **only** SGs + S3 buckets; ~100 items, ~400 evaluations | ≈ $0.70 |
| CloudTrail | first trail's management events free | 1 single-region write-only trail | $0.00 |
| Lambda | 1M requests + 400k GB-s free tier | a few hundred invocations | $0.00 |
| EventBridge | AWS service events and schedules are free | 3 rules | $0.00 |
| DynamoDB | on-demand, per request | a few thousand requests | < $0.01 |
| SSM Automation | AWS-owned runbook steps fall within the free tier | a handful of executions | $0.00 |
| SNS | first 1,000 emails free | tens | $0.00 |
| CloudWatch | $0.10/alarm/month, ~$0.30/custom metric/month (prorated), 3 dashboards free | 3 alarms, ~8 EMF metrics | ≈ $0.10/day |
| S3 | storage + requests; 7-day lifecycle on log buckets | MBs | < $0.01 |
| **Total** | | **one demo day** | **< $1** |

If left running idle for a month, the cost would be about $1–3, mostly CloudWatch metrics and alarms. That is why teardown is a one-liner:

```bash
plumb uninstall   # removes test SGs, terraform destroy, then searches the account for leftovers
```

Tagging: every resource carries `project=plumb`, `managed-by=terraform`, `repo=…` (provider `default_tags`). The example stack adds `owner` and `cost-center`, enforced by cfn-guard in CI and the Config `required-tags` rule at runtime. Cost Explorer can filter on any of these tags.
