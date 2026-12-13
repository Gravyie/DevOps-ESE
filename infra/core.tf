# Ledger, operating mode, notifications

resource "aws_dynamodb_table" "ledger" {
  name         = "${local.name}-ledger"
  billing_mode = "PAY_PER_REQUEST" # costs nothing while idle
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at" # locks, breaker counters and exemptions expire on their own
    enabled        = true
  }

  server_side_encryption { enabled = true }
}

# Operating mode lives in SSM so operators can flip it from the console without a deploy.
# Terraform deliberately IGNORES later changes to the value: this is an operational switch,
# not configuration. Deliberately ignoring drift on one field is part of the design too.
resource "aws_ssm_parameter" "mode" {
  name  = "/${local.name}/mode"
  type  = "String"
  value = var.initial_mode
  lifecycle { ignore_changes = [value] }
}

resource "aws_sns_topic" "alerts" {
  name = "${local.name}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.notification_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.notification_email
}
