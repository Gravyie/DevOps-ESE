"""End-to-end control loop against fakes: detect -> decide -> act -> verify -> record."""
from conftest import Recorder, sg_drift
from plumb import compliance, drift
from plumb.events import ChangeEvent


def change():
    return ChangeEvent("e1", "ec2.amazonaws.com", "AuthorizeSecurityGroupIngress", ["sg-123"],
                       "arn:aws:sts::1:assumed-role/Admin/alice", "Admin/alice", 1_700_000_000_000)


def run(deps):
    return drift.process(deps, stack="payments-api", logical_id="ApiSecurityGroup", physical_id="sg-123",
                         resource_type="AWS::EC2::SecurityGroup", source="cloudtrail", change=change())


def test_critical_drift_is_reverted_and_verified(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": [{"StackResourceDrift": sg_drift("MODIFIED")},
                                                    {"StackResourceDrift": sg_drift("IN_SYNC")}]})
    ec2 = Recorder()
    deps = fake_deps({"cloudformation": cfn, "ec2": ec2})
    inc = run(deps)
    assert inc["status"] == "RESOLVED"
    assert inc["resolved_by"] == "policy"
    assert inc["actor"] == "Admin/alice"
    assert ec2.calls[0][0] == "revoke_security_group_ingress"
    stages = [t["stage"] for t in inc["timeline"]]
    assert stages[:2] == ["detect", "decide"] and "act" in stages and stages[-1] == "verify"
    assert deps.ledger.open == {} and deps.ledger.locks == set()   # closed and unlocked


def test_dry_run_changes_nothing(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": {"StackResourceDrift": sg_drift("MODIFIED")}})
    ec2 = Recorder()
    inc = run(fake_deps({"cloudformation": cfn, "ec2": ec2}, mode="dry-run"))
    assert inc["status"] == "DRY_RUN" and ec2.calls == []


def test_exemption_is_respected(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": {"StackResourceDrift": sg_drift("MODIFIED")}})
    ec2 = Recorder()
    deps = fake_deps({"cloudformation": cfn, "ec2": ec2})
    deps.ledger.exempt("sg-123", 24, "maintenance", "bob")
    assert run(deps)["status"] == "EXEMPT" and ec2.calls == []


def test_circuit_breaker_stops_a_fight(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": {"StackResourceDrift": sg_drift("MODIFIED")}})
    ec2 = Recorder()
    deps = fake_deps({"cloudformation": cfn, "ec2": ec2})
    deps.ledger.counts["sg-123"] = 3          # already reverted 3x this window
    inc = run(deps)
    assert inc["status"] == "ESCALATED" and ec2.calls == []


def test_revert_that_does_not_stick_fails_after_two_rounds(fake_deps, monkeypatch):
    monkeypatch.setattr(drift.time, "sleep", lambda s: None)
    cfn = Recorder({"detect_stack_resource_drift": {"StackResourceDrift": sg_drift("MODIFIED")}})
    inc = run(fake_deps({"cloudformation": cfn, "ec2": Recorder()}))
    assert inc["status"] == "FAILED"


def test_in_sync_change_creates_no_incident(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": {"StackResourceDrift": sg_drift("IN_SYNC")}})
    deps = fake_deps({"cloudformation": cfn})
    assert run(deps) is None and deps.ledger.incidents == {}


def test_config_violation_on_governed_resource_defers_to_drift_loop(fake_deps):
    cfn = Recorder({
        "describe_stack_resources": {"StackResources": [{"PhysicalResourceId": "sg-123", "StackName": "payments-api",
                                                          "LogicalResourceId": "ApiSecurityGroup",
                                                          "ResourceType": "AWS::EC2::SecurityGroup"}]},
        "describe_stacks": {"Stacks": [{"Tags": [{"Key": "plumb:governed", "Value": "true"}]}]}})
    ssm = Recorder()
    deps = fake_deps({"cloudformation": cfn, "ssm": ssm})
    deps.settings.compliance_map = {"plumb-restricted-ssh": {"action": "auto_remediate", "param": "GroupId",
                                                             "document": "AWS-DisablePublicAccessForSecurityGroup"}}
    detail = {"configRuleName": "plumb-restricted-ssh", "resourceId": "sg-123",
              "resourceType": "AWS::EC2::SecurityGroup", "newEvaluationResult": {"complianceType": "NON_COMPLIANT"}}
    inc = compliance.handle(deps, detail)
    assert inc["status"] == "DEFERRED" and ssm.calls == []     # single writer: no SSM fight

    detail["newEvaluationResult"]["complianceType"] = "COMPLIANT"
    assert compliance.handle(deps, detail)["status"] == "RESOLVED"


def test_config_violation_on_clickops_resource_runs_ssm(fake_deps):
    cfn = Recorder({"describe_stack_resources": lambda **k: (_ for _ in ()).throw(Exception("not in a stack"))})
    ssm = Recorder({"start_automation_execution": {"AutomationExecutionId": "exec-1"}})
    deps = fake_deps({"cloudformation": cfn, "ssm": ssm})
    deps.settings.automation_role_arn = "arn:aws:iam::1:role/auto"
    deps.settings.compliance_map = {"plumb-restricted-ssh": {"action": "auto_remediate", "param": "GroupId",
                                                             "document": "AWS-DisablePublicAccessForSecurityGroup"}}
    inc = compliance.handle(deps, {"configRuleName": "plumb-restricted-ssh", "resourceId": "sg-rogue",
                                   "resourceType": "AWS::EC2::SecurityGroup",
                                   "newEvaluationResult": {"complianceType": "NON_COMPLIANT"}})
    assert inc["status"] == "REMEDIATING" and inc["ssm_execution_id"] == "exec-1"
    name, kw = ssm.calls[0]
    assert kw["Parameters"] == {"GroupId": ["sg-rogue"], "AutomationAssumeRole": ["arn:aws:iam::1:role/auto"]}


def test_unchanged_drift_waiting_on_human_is_not_renotified(fake_deps):
    """Alert fatigue: a scan finding the same un-approved drift again must not re-route or re-notify."""
    import json
    d = {"StackResourceDriftStatus": "MODIFIED", "ExpectedProperties": json.dumps({"Value": "250"}),
         "ActualProperties": json.dumps({"Value": "100000"}),
         "PropertyDifferences": [{"PropertyPath": "/Value", "DifferenceType": "NOT_EQUAL",
                                  "ExpectedValue": "250", "ActualValue": "100000"}]}
    deps = fake_deps({"cloudformation": Recorder({"detect_stack_resource_drift": {"StackResourceDrift": d}})})
    kw = dict(stack="payments-api", logical_id="RateLimitParameter", physical_id="/payments-api/rate-limit-rps",
              resource_type="AWS::SSM::Parameter", source="scheduled-scan")
    first = drift.process(deps, **kw)
    assert first["status"] == "AWAITING_APPROVAL"
    second = drift.process(deps, **kw)
    assert second["id"] == first["id"]
    assert [t["stage"] for t in second["timeline"]].count("decide") == 2   # only from the first pass
    assert "Still drifted, unchanged" in second["timeline"][-1]["msg"]


def test_scan_found_drift_records_fix_time_not_mttr(fake_deps):
    cfn = Recorder({"detect_stack_resource_drift": [{"StackResourceDrift": sg_drift("MODIFIED")},
                                                    {"StackResourceDrift": sg_drift("IN_SYNC")}]})
    deps = fake_deps({"cloudformation": cfn, "ec2": Recorder()})
    inc = drift.process(deps, stack="payments-api", logical_id="ApiSecurityGroup", physical_id="sg-123",
                        resource_type="AWS::EC2::SecurityGroup", source="scheduled-scan")
    assert inc["status"] == "RESOLVED" and "mttr_ms" not in inc and "fix_ms" in inc
