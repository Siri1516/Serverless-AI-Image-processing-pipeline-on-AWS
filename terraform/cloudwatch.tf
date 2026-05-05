# ---------------------------------------------------------------------------
# Log groups — one per Lambda, 30-day retention by default
# ---------------------------------------------------------------------------
locals {
  lambda_functions = {
    upload_handler    = aws_lambda_function.upload_handler.function_name
    tagger            = aws_lambda_function.tagger.function_name
    moderator         = aws_lambda_function.moderator.function_name
    compressor        = aws_lambda_function.compressor.function_name
    metadata_extractor = aws_lambda_function.metadata_extractor.function_name
    search_indexer    = aws_lambda_function.search_indexer.function_name
    query_api         = aws_lambda_function.query_api.function_name
    authorizer        = aws_lambda_function.authorizer.function_name
  }
}

resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.lambda_functions
  name              = "/aws/lambda/${each.value}"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/${local.name_prefix}"
  retention_in_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# Operational dashboard
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = "${local.name_prefix}-pipeline"

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Pipeline Throughput (images/hour)"
          period = 3600
          stat   = "Sum"
          view   = "timeSeries"
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.upload_handler.function_name, { label = "Uploads" }],
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.tagger.function_name, { label = "Tagged" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 0
        width  = 12
        height = 6
        properties = {
          title  = "Processing Success Rate (%)"
          period = 300
          stat   = "Average"
          view   = "timeSeries"
          metrics = [
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.tagger.function_name, { label = "Tagger Errors", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.moderator.function_name, { label = "Moderator Errors", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.compressor.function_name, { label = "Compressor Errors", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.metadata_extractor.function_name, { label = "Metadata Errors", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.search_indexer.function_name, { label = "Indexer Errors", stat = "Sum" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 6
        width  = 12
        height = 6
        properties = {
          title  = "Average Processing Duration (ms)"
          period = 300
          stat   = "Average"
          view   = "timeSeries"
          metrics = [
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.tagger.function_name, { label = "Tagger" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.moderator.function_name, { label = "Moderator" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.compressor.function_name, { label = "Compressor" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.metadata_extractor.function_name, { label = "Metadata" }],
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.search_indexer.function_name, { label = "Indexer" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 6
        width  = 12
        height = 6
        properties = {
          title  = "DLQ Depth (messages — should be 0)"
          period = 300
          stat   = "Maximum"
          view   = "timeSeries"
          metrics = [for k in local.processor_queues : [
            "AWS/SQS", "ApproximateNumberOfMessagesVisible",
            "QueueName", aws_sqs_queue.dlq[k].name,
            { label = "${k} DLQ" }
          ]]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 12
        width  = 24
        height = 6
        properties = {
          title  = "SQS Queue Depth (in-flight messages)"
          period = 60
          stat   = "Maximum"
          view   = "timeSeries"
          metrics = [for k in local.processor_queues : [
            "AWS/SQS", "ApproximateNumberOfMessagesVisible",
            "QueueName", aws_sqs_queue.processor[k].name,
            { label = k }
          ]]
        }
      },
    ]
  })
}

# ---------------------------------------------------------------------------
# Alarms — DLQ depth > 0 means messages failed all 3 retries
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "dlq_depth" {
  for_each = local.processor_queues

  alarm_name          = "${local.name_prefix}-${each.key}-dlq-depth"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Maximum"
  threshold           = 0
  alarm_description   = "Messages in ${each.key} DLQ — processor Lambda failing persistently"
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.dlq[each.key].name
  }

  alarm_actions = [aws_sns_topic.moderation_alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "lambda_error_rate" {
  for_each = local.lambda_functions

  alarm_name          = "${local.name_prefix}-${each.key}-errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 5
  alarm_description   = "${each.key} Lambda error rate exceeded threshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = each.value
  }
}
