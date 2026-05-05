variable "aws_region" {
  description = "AWS region to deploy resources"
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  default     = "prod"
}

variable "project_prefix" {
  description = "Prefix for all resource names"
  type        = string
  default     = "image-pipeline"
}

variable "enable_custom_domain" {
  description = "Enable custom domain for CloudFront"
  type        = bool
  default     = false
}

variable "custom_domain" {
  description = "Custom domain name (only used if enable_custom_domain = true)"
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN in us-east-1 for CloudFront custom domain"
  type        = string
  default     = ""
}

variable "api_key_ssm_parameter" {
  description = "SSM Parameter Store path for API keys JSON map {key_id: api_key}"
  type        = string
  default     = "/image-pipeline/api-keys"
}

variable "moderation_alert_email" {
  description = "Email address for moderation alert SNS notifications"
  type        = string
  default     = "admin@example.com"
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 30
}

variable "frontend_cors_origin" {
  description = "Allowed origin for S3 raw bucket CORS (use * for all, or your CloudFront domain)"
  type        = string
  default     = "*"
}
