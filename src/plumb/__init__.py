"""Plumb: drift detection and compliance remediation for AWS.

The control loop is sense -> decide -> act -> verify -> record.

    events.py      sense:  turn a CloudTrail API call into "which resource changed, who did it, when"
    drift.py       sense:  ask CloudFormation whether that resource still matches the template in Git
    policy.py      decide: severity + action, from remediation_policy.json (policy as data)
    reverters.py   act:    put the resource back to its declared state
    compliance.py  act:    AWS Config violations -> SSM Automation runbooks
    ledger.py      record: every incident, lock, circuit breaker and exemption (DynamoDB)
    notify.py      record: SNS notifications + CloudWatch metrics (Embedded Metric Format)
    handlers.py    Lambda entry points
"""
