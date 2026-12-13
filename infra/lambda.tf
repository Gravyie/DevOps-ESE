# Two functions, one code package. Separate functions mean separate IAM roles (least privilege).

data "archive_file" "plumb" {
  type        = "zip"
  source_dir  = local.lambda_src
  output_path = "${path.module}/.build/plumb.zip"
  excludes    = ["plumb/__pycache__"]
}

locals {
  compliance_rules = {
    "${local.name}-restricted-ssh" = {
      action   = "auto_remediate", severity = "critical", param = "GroupId"
      document = "AWS-DisablePublicAccessForSecurityGroup"
      why      = "SSH open to the internet on a security group."
    }
    "${local.name}-s3-public-access" = {
      action   = "auto_remediate", severity = "critical", param = "BucketName"
      document = "AWSConfigRemediation-ConfigureS3BucketPublicAccessBlock"
      why      = "Bucket-level public access block is off."
    }
    "${local.name}-s3-versioning" = {
      action   = "auto_remediate", severity = "high", param = "BucketName"
      document = "AWS-ConfigureS3BucketVersioning", extra = { VersioningState = "Enabled" }
      why      = "Bucket versioning is not enabled."
    }
    "${local.name}-required-tags" = {
      action = "notify", severity = "low"
      why    = "Missing owner / cost-center tags."
    }
  }

  common_env = {
    LEDGER_TABLE = aws_dynamodb_table.ledger.name
    TOPIC_ARN    = aws_sns_topic.alerts.arn
    MODE_PARAM   = aws_ssm_parameter.mode.name
    GOVERNED_TAG = local.governed
    # Loop guard: API calls made by these roles are Plumb's own fixes. Ignore them.
    IGNORE_ROLES = join(",", ["${local.name}-drift-responder", "${local.name}-compliance-responder", "${local.name}-ssm-automation"])
  }
}

resource "aws_cloudwatch_log_group" "drift" {
  name              = "/aws/lambda/${local.name}-drift-responder"
  retention_in_days = 7 # explicit so `terraform destroy` removes it (Lambda-created groups would linger)
}

resource "aws_cloudwatch_log_group" "compliance" {
  name              = "/aws/lambda/${local.name}-compliance-responder"
  retention_in_days = 7
}

resource "aws_lambda_function" "drift" {
  function_name    = "${local.name}-drift-responder"
  role             = aws_iam_role.drift.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "plumb.handlers.drift_handler"
  filename         = data.archive_file.plumb.output_path
  source_code_hash = data.archive_file.plumb.output_base64sha256
  timeout          = 300 # a full scan waits on CloudFormation drift detection
  memory_size      = 256
  environment { variables = local.common_env }
  depends_on = [aws_cloudwatch_log_group.drift]
}

resource "aws_lambda_function" "compliance" {
  function_name    = "${local.name}-compliance-responder"
  role             = aws_iam_role.compliance.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "plumb.handlers.compliance_handler"
  filename         = data.archive_file.plumb.output_path
  source_code_hash = data.archive_file.plumb.output_base64sha256
  timeout          = 60
  memory_size      = 256
  environment {
    variables = merge(local.common_env, {
      AUTOMATION_ROLE_ARN = aws_iam_role.ssm_automation.arn
      COMPLIANCE_MAP      = jsonencode(local.compliance_rules)
    })
  }
  depends_on = [aws_cloudwatch_log_group.compliance]
}
