from plumb.events import ignore_reason, parse, short_actor
from plumb.policy import decide, top_level_properties


def ct(name="AuthorizeSecurityGroupIngress", source="ec2.amazonaws.com", rp=None, arn=None, **extra):
    return {"detail-type": "AWS API Call via CloudTrail", "detail": {
        "eventSource": source, "eventName": name, "eventID": "e1", "eventTime": "2026-12-14T09:00:00Z",
        "requestParameters": rp if rp is not None else {"groupId": "sg-123"},
        "userIdentity": {"type": "AssumedRole",
                         "arn": arn or "arn:aws:sts::111:assumed-role/Admin/alice", **extra}}}


def test_parse_security_group_change():
    c = parse(ct())
    assert c.resource_ids == ["sg-123"]
    assert c.actor == "Admin/alice"
    assert c.changed_at_ms > 0


def test_parse_s3_and_ssm():
    assert parse(ct("DeleteBucketPublicAccessBlock", "s3.amazonaws.com", {"bucketName": "b"})).resource_ids == ["b"]
    assert parse(ct("PutParameter", "ssm.amazonaws.com", {"name": "/app/x"})).resource_ids == ["/app/x"]


def test_failed_and_unwatched_calls_are_ignored():
    e = ct()
    e["detail"]["errorCode"] = "UnauthorizedOperation"
    assert parse(e) is None
    assert parse(ct("DescribeSecurityGroups")) is None


def test_loop_guard_ignores_plumb_and_cloudformation():
    own = parse(ct(arn="arn:aws:sts::111:assumed-role/plumb-drift-responder/x"))
    assert "loop guard" in ignore_reason(own, ["plumb-drift-responder"])
    cfn = parse(ct(invokedBy="cloudformation.amazonaws.com"))
    assert "CloudFormation" in ignore_reason(cfn, [])
    human = parse(ct())
    assert ignore_reason(human, ["plumb-drift-responder"]) is None


def test_short_actor():
    assert short_actor("arn:aws:iam::1:user/bob") == "user/bob"


def test_policy_most_severe_rule_wins():
    diffs = [{"PropertyPath": "/Tags/0/Value"}, {"PropertyPath": "/SecurityGroupIngress/1"}]
    d = decide("AWS::EC2::SecurityGroup", "MODIFIED", diffs)
    assert (d.action, d.severity, d.rule_id) == ("auto_revert", "critical", "net.ingress")
    assert d.properties == ["Tags", "SecurityGroupIngress"]


def test_policy_runtime_config_needs_a_human():
    d = decide("AWS::SSM::Parameter", "MODIFIED", [{"PropertyPath": "/Value"}])
    assert d.action == "approve"


def test_policy_unknown_property_defaults_to_human_and_deleted_is_notify():
    assert decide("AWS::Foo::Bar", "MODIFIED", [{"PropertyPath": "/Weird"}]).action == "approve"
    assert decide("AWS::S3::Bucket", "DELETED", []).rule_id == "resource.deleted"


def test_top_level_properties_dedupes():
    assert top_level_properties([{"PropertyPath": "/A/1"}, {"PropertyPath": "/A/2"}, {"PropertyPath": "/B"}]) == ["A", "B"]
