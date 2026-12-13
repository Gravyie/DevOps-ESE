#!/usr/bin/env bash
# Proves `terraform destroy` left nothing billable behind. Run after `make down`.
# Exit code 0 = clean. Screenshot the output as cost-hygiene evidence.
set -uo pipefail
REGION="${AWS_REGION:-$(cd "$(dirname "$0")/../infra" && terraform output -raw region 2>/dev/null || echo ap-south-1)}"
STACK="${STACK:-payments-api}"
fail=0
check() { # name, command producing output that must be empty
  local name="$1"; shift
  local out; out="$("$@" 2>/dev/null)"
  if [[ -z "$out" || "$out" == "None" || "$out" == "[]" ]]; then printf "  \033[32mPASS\033[0m  %s\n" "$name"
  else printf "  \033[31mFAIL\033[0m  %s\n        %s\n" "$name" "$out"; fail=1; fi
}
echo "Plumb teardown check · region $REGION"
check "CloudFormation stack $STACK gone" aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" --query 'Stacks[?StackStatus!=`DELETE_COMPLETE`].StackName' --output text
check "Lambda functions"      aws lambda list-functions --region "$REGION" --query 'Functions[?starts_with(FunctionName, `plumb-`)].FunctionName' --output text
check "DynamoDB ledger"       aws dynamodb list-tables --region "$REGION" --query 'TableNames[?starts_with(@, `plumb-`)]' --output text
check "Config recorder"       aws configservice describe-configuration-recorders --region "$REGION" --query 'ConfigurationRecorders[?starts_with(name, `plumb-`)].name' --output text
check "Config rules"          aws configservice describe-config-rules --region "$REGION" --query 'ConfigRules[?starts_with(ConfigRuleName, `plumb-`)].ConfigRuleName' --output text
check "CloudTrail trail"      aws cloudtrail describe-trails --region "$REGION" --query 'trailList[?Name==`plumb-trail`].Name' --output text
check "EventBridge rules"     aws events list-rules --region "$REGION" --name-prefix plumb- --query 'Rules[].Name' --output text
check "CloudWatch alarms"     aws cloudwatch describe-alarms --region "$REGION" --alarm-name-prefix plumb- --query 'MetricAlarms[].AlarmName' --output text
check "Log groups"            aws logs describe-log-groups --region "$REGION" --log-group-name-prefix /aws/lambda/plumb- --query 'logGroups[].logGroupName' --output text
check "S3 buckets"            aws s3api list-buckets --query "Buckets[?starts_with(Name, 'plumb-') || starts_with(Name, '$STACK-artifacts-')].Name" --output text
check "Chaos security groups" aws ec2 describe-security-groups --region "$REGION" --filters Name=tag:plumb:chaos,Values=true --query 'SecurityGroups[].GroupId' --output text
check "IAM roles"             aws iam list-roles --query 'Roles[?starts_with(RoleName, `plumb-`)].RoleName' --output text
check "SNS topic"             aws sns list-topics --region "$REGION" --query 'Topics[?contains(TopicArn, `:plumb-alerts`)].TopicArn' --output text
[[ $fail == 0 ]] && echo "Clean: nothing left that can bill." || echo "Leftovers found. Re-run 'make down' or delete them manually."
exit $fail
