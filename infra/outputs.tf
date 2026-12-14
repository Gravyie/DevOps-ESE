output "region" { value = var.region }
output "ledger_table" { value = aws_dynamodb_table.ledger.name }
output "drift_function" { value = aws_lambda_function.drift.function_name }
output "compliance_function" { value = aws_lambda_function.compliance.function_name }
output "mode_param" { value = aws_ssm_parameter.mode.name }
output "alerts_topic" { value = aws_sns_topic.alerts.arn }
output "example_stack" { value = local.example ? aws_cloudformation_stack.workload[0].name : "" }
output "example_outputs" { value = local.example ? aws_cloudformation_stack.workload[0].outputs : {} }
output "config_rules" { value = keys(local.managed_rules) }
output "cfn_exec_role_arn" { value = local.example ? aws_iam_role.cfn_exec[0].arn : "" }
output "github_deploy_role_arn" { value = local.gh_deploy ? aws_iam_role.github_deploy[0].arn : "" }
output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards:name=${aws_cloudwatch_dashboard.plumb.dashboard_name}"
}
