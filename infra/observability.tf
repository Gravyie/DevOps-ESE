# Observability: the numbers that tell you whether Plumb is working.

locals {
  ns = "Plumb"
  m  = { for k in ["DriftDetected", "AutoRemediated", "ManualRemediated", "ComplianceViolations", "Escalations", "RemediationFailed"] : k => [local.ns, k] }
}

resource "aws_cloudwatch_dashboard" "plumb" {
  dashboard_name = "${local.name}-overview"
  dashboard_body = jsonencode({
    widgets = [
      { type = "text", x = 0, y = 0, width = 24, height = 2, properties = {
        markdown = "## Plumb: drift & compliance control loop\nSense (CloudTrail / Config / scan) -> Decide (policy) -> Act (revert / SSM) -> Verify (re-detect). Ledger: DynamoDB `${aws_dynamodb_table.ledger.name}`."
      } },
      { type = "metric", x = 0, y = 2, width = 12, height = 6, properties = {
        title   = "Detections vs remediations", region = var.region, stat = "Sum", period = 300, view = "timeSeries",
        metrics = [local.m.DriftDetected, local.m.ComplianceViolations, local.m.AutoRemediated, local.m.ManualRemediated]
      } },
      { type = "metric", x = 12, y = 2, width = 12, height = 6, properties = {
        title = "Time to detect / time to restore (ms)", region = var.region, period = 3600, view = "timeSeries",
        metrics = [
          [local.ns, "MTTD", { stat = "p50", label = "MTTD p50" }],
          [local.ns, "MTTR", { stat = "p50", label = "MTTR p50" }],
          [local.ns, "MTTR", { stat = "p95", label = "MTTR p95" }]
        ]
      } },
      { type = "metric", x = 0, y = 8, width = 12, height = 6, properties = {
        title   = "Needs a human", region = var.region, stat = "Sum", period = 300, view = "timeSeries",
        metrics = [local.m.Escalations, local.m.RemediationFailed]
      } },
      { type = "metric", x = 12, y = 8, width = 12, height = 6, properties = {
        title = "Responder health", region = var.region, stat = "Sum", period = 300, view = "timeSeries",
        metrics = [
          ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.drift.function_name],
          ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.compliance.function_name],
          ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.drift.function_name, { stat = "p95" }]
        ]
      } }
    ]
  })
}

# Alarms page a human through SNS when the automation itself needs help.
resource "aws_cloudwatch_metric_alarm" "escalations" {
  alarm_name          = "${local.name}-circuit-breaker-open"
  alarm_description   = "A resource keeps drifting back after revert. Someone or something is fighting Plumb."
  namespace           = local.ns
  metric_name         = "Escalations"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "remediation_failed" {
  alarm_name          = "${local.name}-remediation-failed"
  alarm_description   = "A revert or runbook failed. Drift is still live."
  namespace           = local.ns
  metric_name         = "RemediationFailed"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "responder_errors" {
  alarm_name          = "${local.name}-responder-errors"
  alarm_description   = "The drift responder Lambda is throwing errors."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.drift.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}
