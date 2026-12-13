# The governed workload: a CloudFormation stack, the thing app teams own.
# In a real org the app team deploys it from their own pipeline. Here Terraform also
# creates it, so ONE `terraform destroy` removes everything. CI deploys later changes
# (.github/workflows/cd.yml) from the same template file, so both paths agree.

resource "aws_cloudformation_stack" "workload" {
  name          = local.stack
  template_body = file("${path.module}/../workload/payments-api.yaml")
  iam_role_arn  = aws_iam_role.cfn_exec.arn # CloudFormation acts with this role, not with the deployer's
  tags = {
    (local.governed) = "true" # opt in to Plumb
    owner            = "team-payments"
    cost-center      = "cc-1042"
  }
  depends_on = [aws_iam_role_policy.cfn_exec]
}

# CloudFormation service role: the ONLY identity allowed to create/modify the workload.
resource "aws_iam_role" "cfn_exec" {
  name = "${local.name}-cfn-exec"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "cloudformation.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "cfn_exec" {
  role = aws_iam_role.cfn_exec.id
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
