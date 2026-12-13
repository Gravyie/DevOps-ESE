output "region" { value = var.region }
output "ledger_table" { value = aws_dynamodb_table.ledger.name }
output "drift_function" { value = aws_lambda_function.drift.function_name }
output "compliance_function" { value = aws_lambda_function.compliance.function_name }
output "mode_param" { value = aws_ssm_parameter.mode.name }
output "alerts_topic" { value = aws_sns_topic.alerts.arn }
output "workload_stack" { value = aws_cloudformation_stack.workload.name }
output "workload_outputs" { value = aws_cloudformation_stack.workload.outputs }
output "config_rules" { value = keys(local.managed_rules) }
output "cfn_exec_role_arn" { value = aws_iam_role.cfn_exec.arn }
output "github_deploy_role_arn" { value = var.enable_github_deploy ? aws_iam_role.github_deploy[0].arn : "" }
output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards:name=${aws_cloudwatch_dashboard.plumb.dashboard_name}"
}
