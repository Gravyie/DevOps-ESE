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
        # only the main branch of this repo, via the protected 'production' environment
        StringLike = { "token.actions.githubusercontent.com:sub" = "repo:${var.github_repo}:environment:production" }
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
      { Sid = "ValidateTemplates", Effect = "Allow", Resource = "*",
      Action = ["cloudformation:ValidateTemplate", "cloudformation:GetTemplateSummary"] },
      { Sid = "PassExecRoleOnly", Effect = "Allow", Resource = aws_iam_role.cfn_exec.arn, Action = "iam:PassRole",
      Condition = { StringEquals = { "iam:PassedToService" = "cloudformation.amazonaws.com" } } }
    ]
  })
}
