# CD identity: GitHub Actions gets short-lived AWS credentials through OIDC. There are NO
# access keys in the repo or in GitHub secrets. The role can only update the workload
# stack, and only by passing the CloudFormation service role above.

resource "aws_iam_openid_connect_provider" "github" {
  count           = var.enable_github_deploy && var.create_github_oidc_provider ? 1 : 0
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1", "1c58a3a8518e8759bf075b76b750d4f2df264fcd"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.enable_github_deploy && !var.create_github_oidc_provider ? 1 : 0
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  github_oidc_arn = var.enable_github_deploy ? (
    var.create_github_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
  ) : ""
}

resource "aws_iam_role" "github_deploy" {
  count = var.enable_github_deploy ? 1 : 0
  name  = "${local.name}-github-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = local.github_oidc_arn }
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        # Only this repo, and only through the protected 'production' environment (required reviewer).
        # GitHub issues either the classic subject (repo:owner/name:...) or the immutable one
        # (repo:owner@<id>/name@<id>:...), which survives renames; accept both, nothing wider.
        StringLike = { "token.actions.githubusercontent.com:sub" = [
          "repo:${var.github_repo}:environment:production",
          "repo:${split("/", var.github_repo)[0]}@*/${split("/", var.github_repo)[1]}@*:environment:production",
        ] }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github_deploy" {
  count = var.enable_github_deploy ? 1 : 0
  role  = aws_iam_role.github_deploy[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid      = "DeployWorkloadStack", Effect = "Allow",
        Resource = "arn:aws:cloudformation:${var.region}:${local.account}:stack/${local.stack}/*",
        Action = ["cloudformation:CreateChangeSet", "cloudformation:ExecuteChangeSet", "cloudformation:DescribeChangeSet",
          "cloudformation:DeleteChangeSet", "cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents",
      "cloudformation:GetTemplate", "cloudformation:UpdateStack"] },
      # Post-deploy verification. DetectStackDrift reads each resource with the caller's own
      # credentials, so the role also needs read-only access to what the stack contains.
      { Sid      = "VerifyNoDrift", Effect = "Allow",
        Resource = "arn:aws:cloudformation:${var.region}:${local.account}:stack/${local.stack}/*",
      Action = ["cloudformation:DetectStackDrift", "cloudformation:DetectStackResourceDrift", "cloudformation:DescribeStackResourceDrifts", "cloudformation:DescribeStackResources"] },
      { Sid = "DriftStatusAndResourceReads", Effect = "Allow", Resource = "*",
        Action = ["cloudformation:DescribeStackDriftDetectionStatus",
          "ec2:DescribeVpcs", "ec2:DescribeVpcAttribute", "ec2:DescribeSecurityGroups", "ec2:DescribeSecurityGroupRules",
          "s3:GetBucketPublicAccessBlock", "s3:GetBucketVersioning", "s3:GetEncryptionConfiguration", "s3:GetBucketTagging",
          "s3:GetBucketPolicy", "s3:GetBucketAcl", "s3:GetBucketLocation", "s3:GetBucketOwnershipControls", "s3:GetLifecycleConfiguration",
      "ssm:GetParameter", "ssm:GetParameters", "ssm:DescribeParameters", "ssm:ListTagsForResource"] },
      { Sid = "ValidateTemplates", Effect = "Allow", Resource = "*",
      Action = ["cloudformation:ValidateTemplate", "cloudformation:GetTemplateSummary"] },
      { Sid = "PassExecRoleOnly", Effect = "Allow", Resource = aws_iam_role.cfn_exec.arn, Action = "iam:PassRole",
      Condition = { StringEquals = { "iam:PassedToService" = "cloudformation.amazonaws.com" } } }
    ]
  })
}
