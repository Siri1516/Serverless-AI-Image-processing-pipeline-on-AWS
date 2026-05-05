output "api_gateway_url" {
  description = "Base URL for the REST API"
  value       = "https://${aws_api_gateway_rest_api.main.id}.execute-api.${local.region}.amazonaws.com/${aws_api_gateway_stage.prod.stage_name}"
}

output "cloudfront_domain" {
  description = "CloudFront distribution domain (use for images and frontend)"
  value       = "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "frontend_url" {
  description = "URL to access the React dashboard"
  value       = "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "cloudwatch_dashboard_url" {
  description = "CloudWatch dashboard URL"
  value       = "https://${local.region}.console.aws.amazon.com/cloudwatch/home?region=${local.region}#dashboards:name=${aws_cloudwatch_dashboard.main.dashboard_name}"
}

output "raw_bucket_name" {
  description = "S3 bucket receiving original uploads"
  value       = aws_s3_bucket.raw.id
}

output "processed_bucket_name" {
  description = "S3 bucket storing compressed image variants"
  value       = aws_s3_bucket.processed.id
}

output "assets_bucket_name" {
  description = "S3 bucket hosting the React frontend"
  value       = aws_s3_bucket.assets.id
}

output "dynamodb_table_name" {
  description = "DynamoDB image metadata table name"
  value       = aws_dynamodb_table.image_metadata.name
}

output "search_index_table_name" {
  description = "DynamoDB search index table name"
  value       = aws_dynamodb_table.search_index.name
}

output "demo_api_key_value" {
  description = "Demo API key value — use as X-API-Key header"
  value       = aws_api_gateway_api_key.main.value
  sensitive   = true
}

output "sns_topic_arn" {
  description = "SNS topic ARN for image_uploaded events"
  value       = aws_sns_topic.image_uploaded.arn
}

output "xray_service_map_url" {
  description = "X-Ray service map URL"
  value       = "https://${local.region}.console.aws.amazon.com/xray/home?region=${local.region}#/service-map"
}
