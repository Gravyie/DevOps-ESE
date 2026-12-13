# AWS Config: continuous compliance evaluation of live resources.
# Cost control: records ONLY the two resource types we evaluate, and rules are
# scoped by tag (plumb:governed=true). That scope is also the blast radius.

resource "aws_s3_bucket" "config" {
  bucket        = "${local.name}-config-${local.account}-${var.region}"
  force_destroy = true # so `terraform destroy` can delete it with snapshots inside
}

resource "aws_s3_bucket_public_access_block" "config" {
  bucket                  = aws_s3_bucket.config.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "config" {
  bucket = aws_s3_bucket.config.id
  rule {
    id     = "expire"
    status = "Enabled"
    filter {}
    expiration { days = 7 }
  }
}

resource "aws_config_configuration_recorder" "this" {
  count    = var.create_config_recorder ? 1 : 0
  name     = "${local.name}-recorder"
  role_arn = aws_iam_role.config.arn
  recording_group {
    all_supported                 = false
    include_global_resource_types = false
    resource_types                = ["AWS::EC2::SecurityGroup", "AWS::S3::Bucket"]
  }
}

resource "aws_config_delivery_channel" "this" {
  count          = var.create_config_recorder ? 1 : 0
  name           = "${local.name}-delivery"
  s3_bucket_name = aws_s3_bucket.config.bucket
  depends_on     = [aws_config_configuration_recorder.this, aws_iam_role_policy.config]
}

resource "aws_config_configuration_recorder_status" "this" {
  count      = var.create_config_recorder ? 1 : 0
  name       = aws_config_configuration_recorder.this[0].name
  is_enabled = true # destroy stops the recorder first, then deletes it
  depends_on = [aws_config_delivery_channel.this]
}

locals {
  managed_rules = {
    "${local.name}-restricted-ssh"   = { id = "INCOMING_SSH_DISABLED", params = null }
    "${local.name}-s3-public-access" = { id = "S3_BUCKET_LEVEL_PUBLIC_ACCESS_PROHIBITED", params = null }
    "${local.name}-s3-versioning"    = { id = "S3_BUCKET_VERSIONING_ENABLED", params = null }
    "${local.name}-required-tags"    = { id = "REQUIRED_TAGS", params = jsonencode({ tag1Key = "owner", tag2Key = "cost-center" }) }
  }
}

resource "aws_config_config_rule" "rules" {
  for_each         = local.managed_rules
  name             = each.key
  input_parameters = each.value.params
  source {
    owner             = "AWS"
    source_identifier = each.value.id
  }
  scope {
    tag_key   = local.governed
    tag_value = "true"
  }
  depends_on = [aws_config_configuration_recorder_status.this]
}
