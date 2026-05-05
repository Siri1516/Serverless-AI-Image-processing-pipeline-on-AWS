terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_prefix
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

resource "random_string" "suffix" {
  length  = 8
  special = false
  upper   = false
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  account_id  = data.aws_caller_identity.current.account_id
  region      = data.aws_region.current.name
  suffix      = random_string.suffix.result
  name_prefix = "${var.project_prefix}-${var.environment}"

  raw_bucket_name       = "${var.project_prefix}-raw-${local.suffix}"
  processed_bucket_name = "${var.project_prefix}-processed-${local.suffix}"
  assets_bucket_name    = "${var.project_prefix}-assets-${local.suffix}"

  # Environment variables shared across all Lambda functions
  common_lambda_env = {
    RAW_BUCKET              = local.raw_bucket_name
    PROCESSED_BUCKET        = local.processed_bucket_name
    DYNAMODB_TABLE          = aws_dynamodb_table.image_metadata.name
    SEARCH_INDEX_TABLE      = aws_dynamodb_table.search_index.name
    SNS_TOPIC_ARN           = aws_sns_topic.image_uploaded.arn
    MODERATION_SNS_ARN      = aws_sns_topic.moderation_alerts.arn
    ENVIRONMENT             = var.environment
    POWERTOOLS_SERVICE_NAME = var.project_prefix
    LOG_LEVEL               = "INFO"
    AWS_XRAY_TRACING_NAME   = var.project_prefix
  }

  lambda_arch    = ["arm64"]
  lambda_runtime = "python3.11"
}
