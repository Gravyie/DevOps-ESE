import json

from conftest import SG_ACTUAL, SG_EXPECTED, Recorder, sg_drift
from plumb.reverters import cloudcontrol_patch, revert, sg_rule_diff


def test_sg_diff_revokes_only_the_rogue_rule():
    revoke, authorize = sg_rule_diff(SG_EXPECTED["SecurityGroupIngress"], SG_ACTUAL["SecurityGroupIngress"])
    assert revoke == [("tcp", 22, 22, "0.0.0.0/0", None, None, None)]
    assert authorize == []


def test_sg_diff_normalises_protocol_numbers_and_ignores_descriptions():
    exp = [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "CidrIp": "0.0.0.0/0", "Description": "a"}]
    act = [{"IpProtocol": "6", "FromPort": "443", "ToPort": "443", "CidrIp": "0.0.0.0/0", "Description": "b"}]
    assert sg_rule_diff(exp, act) == ([], [])


def test_sg_diff_restores_a_deleted_rule():
    revoke, authorize = sg_rule_diff(SG_EXPECTED["SecurityGroupIngress"], [])
    assert revoke == [] and len(authorize) == 1


def test_revert_security_group_calls_ec2_minimally():
    ec2 = Recorder()
    actions = revert(lambda n: ec2, "AWS::EC2::SecurityGroup", "sg-123", ["SecurityGroupIngress"], sg_drift())
    assert [c[0] for c in ec2.calls] == ["revoke_security_group_ingress"]
    perm = ec2.calls[0][1]["IpPermissions"][0]
    assert perm == {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}
    assert "revoked ingress tcp/22" in actions[0]


def test_revert_s3_public_access_block():
    s3 = Recorder()
    drift = {"ExpectedProperties": json.dumps({"PublicAccessBlockConfiguration": {
        "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}}),
        "ActualProperties": "{}"}
    revert(lambda n: s3, "AWS::S3::Bucket", "bkt", ["PublicAccessBlockConfiguration"], drift)
    assert s3.calls[0][0] == "put_public_access_block"
    assert all(s3.calls[0][1]["PublicAccessBlockConfiguration"].values())


def test_unknown_property_falls_back_to_cloud_control():
    sys_tag = {"Key": "aws:cloudformation:stack-name", "Value": "s"}
    cc = Recorder({"update_resource": {"ProgressEvent": {"RequestToken": "t"}},
                   "get_resource": {"ResourceDescription": {"Properties": json.dumps({"Tags": [sys_tag]})}},
                   "get_resource_request_status": {"ProgressEvent": {"OperationStatus": "SUCCESS"}}})
    drift = {"ExpectedProperties": json.dumps({"Tags": [{"Key": "owner", "Value": "x"}]}), "ActualProperties": "{}"}
    out = revert(lambda n: cc, "AWS::EC2::SecurityGroup", "sg-1", ["Tags"], drift)
    update = next(kw for name, kw in cc.calls if name == "update_resource")
    patch = json.loads(update["PatchDocument"])
    assert patch == [{"op": "add", "path": "/Tags", "value": [{"Key": "owner", "Value": "x"}, sys_tag]}]
    assert "cloudcontrol" in out[0]


def test_cloudcontrol_patch_removes_undeclared_properties():
    assert cloudcontrol_patch(["Extra"], {}) == [{"op": "remove", "path": "/Extra"}]


def test_tag_revert_keeps_aws_system_tags():
    from plumb.reverters import keep_system_tags
    declared = [{"Key": "owner", "Value": "team"}, {"Key": "cost-center", "Value": "cc-1"}]
    live = [{"Key": "owner", "Value": "team"}, {"Key": "aws:cloudformation:stack-name", "Value": "s"}]
    out = keep_system_tags(declared, live)
    assert {"Key": "cost-center", "Value": "cc-1"} in out
    assert {"Key": "aws:cloudformation:stack-name", "Value": "s"} in out
    assert len(out) == 3
