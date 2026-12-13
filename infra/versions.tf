terraform {
  required_version = ">= 1.6"
  required_providers {
    aws     = { source = "hashicorp/aws", version = ">= 5.70, < 7.0" }
    archive = { source = "hashicorp/archive", version = ">= 2.4" }
  }
  # State is local on purpose. This is a lab: one `terraform destroy` must leave
  # NOTHING behind, including a state bucket. In production: S3 backend with
  # versioning + DynamoDB/S3-native locking (see docs/adr/0003-terraform-local-state.md).
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      project    = "plumb"
      managed-by = "terraform"
      repo       = var.github_repo
    }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account    = data.aws_caller_identity.me.account_id
  name       = var.name_prefix
  stack      = var.workload_stack_name
  governed   = "plumb:governed"
  lambda_src = "${path.module}/../src"
}
