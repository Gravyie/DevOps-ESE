# IAM: one role per job, each with only the permissions that job needs.
# Write permissions are fenced by the plumb:governed tag or by resource-name prefix.

locals {
  # used only by the example stack's CloudFormation role (workload.tf)
  bucket_arn_prefix = "arn:aws:s3:::${local.stack}-artifacts-*"
  param_arn_prefix  = "arn:aws:ssm:${var.region}:${local.account}:parameter/${local.stack}/*"
  governed_cond = {
    test     = "StringEquals"
    variable = "aws:ResourceTag/${local.governed}"
    values   = ["true"]
  }
}

data "aws_iam_policy_document" "assume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "common" {
  statement {
    sid       = "Ledger"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Scan"]
    resources = [aws_dynamodb_table.ledger.arn]
  }
  statement {
    sid       = "Notify"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
  }
  statement {
    sid       = "ReadMode"
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.mode.arn]
  }
  statement {
    sid       = "ResolveOwnership"
    actions   = ["cloudformation:DescribeStacks", "cloudformation:DescribeStackResources", "cloudformation:ListStacks"]
    resources = ["*"] # lookup by physical id has no resource-level scoping
  }
}

# Drift responder

resource "aws_iam_role" "drift" {
  name               = "${local.name}-drift-responder"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

data "aws_iam_policy_document" "drift" {
  source_policy_documents = [data.aws_iam_policy_document.common.json]

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.drift.arn}:*"]
  }
  statement {
    sid = "DetectDrift"
    actions = ["cloudformation:DetectStackDrift", "cloudformation:DetectStackResourceDrift",
    "cloudformation:DescribeStackDriftDetectionStatus", "cloudformation:DescribeStackResourceDrifts"]
    resources = ["*"]
  }
  # CloudFormation drift detection reads live resources with the CALLER's permissions.
  statement {
    sid       = "ReadForDriftDetection"
    actions   = ["ec2:Describe*", "ssm:DescribeParameters"]
    resources = ["*"]
  }
  # Bucket-level reads only (s3:GetBucket* and friends). No s3:GetObject: Plumb never reads your data.
  statement {
    sid = "ReadBucketSettings"
    actions = ["s3:GetBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration",
      "s3:GetReplicationConfiguration", "s3:GetAccelerateConfiguration", "s3:GetAnalyticsConfiguration",
      "s3:GetInventoryConfiguration", "s3:GetMetricsConfiguration", "s3:GetIntelligentTieringConfiguration",
    "s3:ListAllMyBuckets"]
    resources = ["*"]
  }
  statement {
    sid       = "ReadParameters"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:ListTagsForResource"]
    resources = ["arn:aws:ssm:${var.region}:${local.account}:parameter/*"]
  }
  # WRITES are fenced by the watch tag. `plumb watch` tags a stack, CloudFormation copies the tag
  # onto its resources, and only then may Plumb change them. `plumb unwatch` takes the permission away.
  statement {
    sid = "RevertWatchedSecurityGroups"
    actions = ["ec2:RevokeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupIngress",
    "ec2:RevokeSecurityGroupEgress", "ec2:AuthorizeSecurityGroupEgress", "ec2:CreateTags", "ec2:DeleteTags"]
    resources = ["arn:aws:ec2:${var.region}:${local.account}:security-group/*"]
    condition {
      test     = local.governed_cond.test
      variable = local.governed_cond.variable
      values   = local.governed_cond.values
    }
  }
  # VPC tags (hygiene rule) on watched VPCs
  statement {
    sid       = "RetagWatchedVpcs"
    actions   = ["ec2:CreateTags", "ec2:DeleteTags"]
    resources = ["arn:aws:ec2:${var.region}:${local.account}:vpc/*"]
    condition {
      test     = local.governed_cond.test
      variable = local.governed_cond.variable
      values   = local.governed_cond.values
    }
  }
  statement {
    sid       = "RevertWatchedParameters"
    actions   = ["ssm:PutParameter", "ssm:AddTagsToResource", "ssm:RemoveTagsFromResource"]
    resources = ["arn:aws:ssm:${var.region}:${local.account}:parameter/*"]
    condition {
      test     = local.governed_cond.test
      variable = local.governed_cond.variable
      values   = local.governed_cond.values
    }
  }
  # S3 cannot be fenced by tags in IAM, so the code checks the stack's tag before acting, and the role
  # can only switch protective settings (public-access block, versioning) and tags.
  statement {
    sid       = "RevertBucketSettings"
    actions   = ["s3:PutBucketPublicAccessBlock", "s3:PutBucketVersioning", "s3:PutBucketTagging"]
    resources = ["arn:aws:s3:::*"]
  }
  statement {
    sid       = "GenericFallback"
    actions   = ["cloudformation:UpdateResource", "cloudformation:GetResourceRequestStatus", "cloudformation:GetResource"] # Cloud Control API uses the cloudformation: prefix
    resources = ["*"]                                                                                                      # Cloud Control runs with the caller's permissions, so the statements above still bound it
  }
}

resource "aws_iam_role_policy" "drift" {
  role   = aws_iam_role.drift.id
  policy = data.aws_iam_policy_document.drift.json
}

# Compliance responder

resource "aws_iam_role" "compliance" {
  name               = "${local.name}-compliance-responder"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

data "aws_iam_policy_document" "compliance" {
  source_policy_documents = [data.aws_iam_policy_document.common.json]

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.compliance.arn}:*"]
  }
  statement {
    sid     = "StartRunbooks"
    actions = ["ssm:StartAutomationExecution"]
    # AWS-owned runbooks are addressed as arn:aws:ssm:<region>::document/<name> (no account id)
    resources = concat(
      [for r in local.compliance_rules : "arn:aws:ssm:${var.region}::document/${r.document}" if try(r.document, null) != null],
      [for r in local.compliance_rules : "arn:aws:ssm:${var.region}:*:automation-definition/${r.document}:*" if try(r.document, null) != null],
      ["arn:aws:ssm:${var.region}:${local.account}:automation-execution/*"]
    )
  }
  statement {
    sid       = "PassAutomationRole"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.ssm_automation.arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ssm.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "compliance" {
  role   = aws_iam_role.compliance.id
  policy = data.aws_iam_policy_document.compliance.json
}

# Role assumed by SSM Automation runbooks

resource "aws_iam_role" "ssm_automation" {
  name = "${local.name}-ssm-automation"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Action = "sts:AssumeRole"
      Principal = { Service = "ssm.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = local.account } }
    }]
  })
}

data "aws_iam_policy_document" "ssm_automation" {
  statement {
    sid       = "Read"
    actions   = ["ec2:DescribeSecurityGroups", "ec2:DescribeSecurityGroupRules", "s3:GetBucketPublicAccessBlock", "s3:GetBucketVersioning"]
    resources = ["*"]
  }
  statement {
    sid       = "CloseSsh"
    actions   = ["ec2:RevokeSecurityGroupIngress"]
    resources = ["arn:aws:ec2:${var.region}:${local.account}:security-group/*"]
    condition {
      test     = local.governed_cond.test
      variable = local.governed_cond.variable
      values   = local.governed_cond.values
    }
  }
  statement {
    sid       = "FixBuckets"
    actions   = ["s3:PutBucketPublicAccessBlock", "s3:PutBucketVersioning"]
    resources = ["arn:aws:s3:::*"] # S3 bucket APIs cannot be conditioned on bucket tags; Config's tag scope selects targets
  }
}

resource "aws_iam_role_policy" "ssm_automation" {
  role   = aws_iam_role.ssm_automation.id
  policy = data.aws_iam_policy_document.ssm_automation.json
}

# AWS Config recorder role

resource "aws_iam_role" "config" {
  name = "${local.name}-config"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "config.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "config" {
  role       = aws_iam_role.config.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWS_ConfigRole"
}

resource "aws_iam_role_policy" "config" {
  role = aws_iam_role.config.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.config.arn}/AWSLogs/${local.account}/*",
      Condition = { StringLike = { "s3:x-amz-acl" = "bucket-owner-full-control" } } },
      { Effect = "Allow", Action = ["s3:GetBucketAcl"], Resource = aws_s3_bucket.config.arn }
    ]
  })
}
