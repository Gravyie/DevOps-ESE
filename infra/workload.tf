# OPTIONAL example stack (var.example_stack): something to try Plumb on.
# Plumb itself does not need it: it watches any stack tagged plumb:governed=true (`plumb watch <stack>`).
# In a real org the app team deploys its stack from its own pipeline; here Terraform creates it so
# ONE `plumb uninstall` removes everything. CI (.github/workflows/cd.yml) deploys later changes.

moved {
  from = aws_cloudformation_stack.workload
  to   = aws_cloudformation_stack.workload[0]
}
moved {
  from = aws_iam_role.cfn_exec
  to   = aws_iam_role.cfn_exec[0]
}
moved {
  from = aws_iam_role_policy.cfn_exec
  to   = aws_iam_role_policy.cfn_exec[0]
}

resource "aws_cloudformation_stack" "workload" {
  count         = local.example ? 1 : 0
  name          = local.stack
  template_body = file("${path.module}/../workload/payments-api.yaml")
  iam_role_arn  = aws_iam_role.cfn_exec[0].arn # CloudFormation acts with this role, not with the deployer's
  tags = {
    (local.governed) = "true" # opt in to Plumb (what `plumb watch` does)
    "plumb:example"  = "true" # lets the CLI find it for `plumb try`
    owner            = "team-payments"
    cost-center      = "cc-1042"
  }
  depends_on = [aws_iam_role_policy.cfn_exec]
}

# CloudFormation service role: the ONLY identity allowed to create/modify the workload.
resource "aws_iam_role" "cfn_exec" {
  count = local.example ? 1 : 0
  name  = "${local.name}-cfn-exec"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "cloudformation.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "cfn_exec" {
  count = local.example ? 1 : 0
  role  = aws_iam_role.cfn_exec[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "Network", Effect = "Allow", Resource = "*", Action = [
        "ec2:CreateVpc", "ec2:DeleteVpc", "ec2:ModifyVpcAttribute", "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup",
        "ec2:AuthorizeSecurityGroupIngress", "ec2:RevokeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
        "ec2:RevokeSecurityGroupEgress", "ec2:UpdateSecurityGroupRuleDescriptionsIngress", "ec2:CreateTags",
      "ec2:DeleteTags", "ec2:Describe*"] },
      { Sid = "Bucket", Effect = "Allow", Resource = [local.bucket_arn_prefix], Action = [
      "s3:CreateBucket", "s3:DeleteBucket", "s3:Put*", "s3:Get*", "s3:List*", "s3:DeleteBucketPolicy"] },
      { Sid = "Params", Effect = "Allow", Resource = [local.param_arn_prefix], Action = [
        "ssm:PutParameter", "ssm:DeleteParameter", "ssm:GetParameter", "ssm:GetParameters",
      "ssm:AddTagsToResource", "ssm:RemoveTagsFromResource", "ssm:ListTagsForResource"] },
      { Sid = "ParamDescribe", Effect = "Allow", Resource = "*", Action = ["ssm:DescribeParameters"] }
    ]
  })
}
