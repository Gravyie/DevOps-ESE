variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "name_prefix" {
  type    = string
  default = "plumb"
}

variable "example_stack" {
  description = "Also deploy a small example CloudFormation stack (VPC, security group, bucket, parameter) to try Plumb on."
  type        = bool
  default     = false
}

variable "example_stack_name" {
  description = "Name of the example stack."
  type        = string
  default     = "payments-api"
}

variable "notification_email" {
  description = "Email for SNS alerts. Leave empty to skip. AWS sends a confirmation mail you must click."
  type        = string
  default     = ""
}

variable "initial_mode" {
  description = "enforce = auto-revert per policy; dry-run = detect and record only."
  type        = string
  default     = "enforce"
  validation {
    condition     = contains(["enforce", "dry-run"], var.initial_mode)
    error_message = "initial_mode must be enforce or dry-run."
  }
}

variable "scan_schedule" {
  description = "Safety-net full drift scan."
  type        = string
  default     = "rate(6 hours)"
}

variable "create_config_recorder" {
  description = "AWS Config allows ONE recorder per region. Set false if the account already has one."
  type        = bool
  default     = true
}

variable "create_trail" {
  description = "CloudTrail trail feeding EventBridge. Set false if the account already has a trail in this region."
  type        = bool
  default     = true
}

variable "github_repo" {
  description = "owner/repo whose GitHub Actions may deploy the example stack via OIDC (no stored keys). Empty = no deploy role."
  type        = string
  default     = ""
}


variable "create_github_oidc_provider" {
  description = "Only one GitHub OIDC provider may exist per account. Set false if it already exists."
  type        = bool
  default     = true
}
