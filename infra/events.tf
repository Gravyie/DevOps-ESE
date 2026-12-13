# Sensors: three event sources feed two responders.

locals {
  watched = jsondecode(file("${local.lambda_src}/plumb/watched_events.json"))
}

# 1) Fast path: any watched mutating API call (console, CLI, SDK) -> drift responder.
resource "aws_cloudwatch_event_rule" "api_changes" {
  name        = "${local.name}-api-changes"
  description = "Mutating API calls on governed resource types (from CloudTrail)"
  event_pattern = jsonencode({
    "detail-type" = ["AWS API Call via CloudTrail"]
    detail = {
      eventSource = keys(local.watched)
      eventName   = distinct(flatten(values(local.watched)))
    }
  })
}

resource "aws_cloudwatch_event_target" "api_changes" {
  rule = aws_cloudwatch_event_rule.api_changes.name
  arn  = aws_lambda_function.drift.arn
  retry_policy {
    maximum_retry_attempts       = 2
    maximum_event_age_in_seconds = 3600
  }
}

# 2) Safety net: periodic full drift scan of every governed stack.
resource "aws_cloudwatch_event_rule" "scan" {
  name                = "${local.name}-scheduled-scan"
  schedule_expression = var.scan_schedule
}

resource "aws_cloudwatch_event_target" "scan" {
  rule  = aws_cloudwatch_event_rule.scan.name
  arn   = aws_lambda_function.drift.arn
  input = jsonencode({ plumb_action = "sweep" })
}

# 3) Policy path: AWS Config compliance changes -> compliance responder.
resource "aws_cloudwatch_event_rule" "compliance" {
  name = "${local.name}-config-compliance"
  event_pattern = jsonencode({
    source        = ["aws.config"]
    "detail-type" = ["Config Rules Compliance Change"]
    detail        = { configRuleName = keys(local.compliance_rules) }
  })
}

resource "aws_cloudwatch_event_target" "compliance" {
  rule = aws_cloudwatch_event_rule.compliance.name
  arn  = aws_lambda_function.compliance.arn
}

resource "aws_lambda_permission" "api_changes" {
  statement_id  = "events-api-changes"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.drift.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.api_changes.arn
}

resource "aws_lambda_permission" "scan" {
  statement_id  = "events-scan"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.drift.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.scan.arn
}

resource "aws_lambda_permission" "compliance" {
  statement_id  = "events-compliance"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.compliance.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.compliance.arn
}
