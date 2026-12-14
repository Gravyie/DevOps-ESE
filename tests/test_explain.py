"""The plain-English layer: what people read in the CLI, the web view and alert emails."""
import json

from plumb import explain


def drift(rtype, diffs, **kw):
    return {"kind": "drift", "resource_type": rtype, "differences": diffs, "drift_status": "MODIFIED", **kw}


def test_open_port_to_internet_is_named():
    i = drift("AWS::EC2::SecurityGroup", [{"PropertyPath": "/SecurityGroupIngress/1", "DifferenceType": "ADD",
                                           "ActualValue": json.dumps({"CidrIp": "0.0.0.0/0", "FromPort": 22, "ToPort": 22, "IpProtocol": "tcp"})}])
    assert explain.what(i) == "Port 22 (SSH) was opened to the whole internet"


def test_port_range_and_private_source():
    r = {"CidrIp": "10.0.0.0/8", "FromPort": 8000, "ToPort": 8100, "IpProtocol": "tcp"}
    assert explain.port_phrase(r) == "Ports 8000-8100"
    assert explain.source_phrase(r) == "10.0.0.0/8"
    assert explain.port_phrase({"IpProtocol": "-1"}) == "All traffic"


def test_bucket_changes():
    pab = drift("AWS::S3::Bucket", [{"PropertyPath": "/PublicAccessBlockConfiguration", "DifferenceType": "REMOVE"}])
    ver = drift("AWS::S3::Bucket", [{"PropertyPath": "/VersioningConfiguration/Status", "DifferenceType": "NOT_EQUAL",
                                     "ExpectedValue": "Enabled", "ActualValue": "Suspended"}])
    assert explain.what(pab) == "Public-access protection was turned off"
    assert explain.what(ver) == "Versioning was turned off"


def test_parameter_value_and_tags():
    p = drift("AWS::SSM::Parameter", [{"PropertyPath": "/Value", "DifferenceType": "NOT_EQUAL", "ExpectedValue": "250", "ActualValue": "100000"}])
    assert explain.what(p) == "Value was changed from 250 to 100000"
    t = drift("AWS::EC2::VPC", [{"PropertyPath": "/Tags/1", "DifferenceType": "REMOVE",
                                 "ExpectedValue": json.dumps({"Key": "cost-center", "Value": "x"})}])
    assert explain.what(t) == "Tag cost-center was removed"


def test_deleted_and_compliance():
    assert "deleted" in explain.what(drift("AWS::S3::Bucket", [], drift_status="DELETED"))
    c = {"kind": "compliance", "rule_name": "plumb-restricted-ssh"}
    assert explain.what(c).startswith("SSH is open to the whole internet")


def test_outcome_states_tell_the_reader_what_to_do():
    fixed = {"status": "RESOLVED", "resolved_by": "policy", "mttr_ms": 8000}
    assert explain.outcome(fixed) == "Plumb put it back 8s after the change, and checked that it matches Git."
    assert explain.state(fixed) == "fixed"
    ask = {"status": "AWAITING_APPROVAL"}
    assert "Undo it, or keep it" in explain.outcome(ask) and explain.state(ask) == "needs-you"
    assert explain.state({"status": "DEFERRED"}) == "internal"
    assert "approved" in explain.outcome({"status": "RESOLVED", "resolved_by": "human:root"})


def test_timeline_steps_are_translated():
    assert explain.step({"stage": "decide", "msg": "Policy net.ingress: critical -> auto_revert. Network."}) == \
        "Rule net.ingress: risky, so undo automatically."
    assert explain.step({"stage": "verify", "msg": "Verified: CloudFormation reports IN_SYNC (round 1)."}) == \
        "Checked again: it matches Git."


def test_policy_table_covers_every_rule():
    pol = json.loads(open(explain.__file__.replace("explain.py", "remediation_policy.json")).read())
    rows = explain.policy_rows(pol)
    assert len(rows) == len(pol["rules"]) + 2  # + deleted + anything else
    assert all(r["action"] in ("Undo automatically", "Ask you first", "Tell you") for r in rows)


def test_durations():
    assert explain.duration(800) == "1s"
    assert explain.duration(65_000) == "1m 05s"
    assert explain.duration(None) == "-"


def test_config_echo_of_a_stack_resource_is_hidden():
    assert explain.state({"kind": "compliance", "status": "RESOLVED", "stack": "payments-api"}) == "internal"
    assert explain.state({"kind": "compliance", "status": "RESOLVED"}) == "fixed"


def test_found_by_regular_check_does_not_claim_time_since_change():
    from plumb import explain
    i = {"status": "RESOLVED", "resolved_by": "drift-loop", "mttr_ms": 2000, "source": "scheduled-scan"}
    assert "after finding it" in explain.outcome(i)
    i["source"] = "cloudtrail"
    assert "after the change" in explain.outcome(i)
