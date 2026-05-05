# Primary orchestration topic — S3 publishes here on every ObjectCreated event
resource "aws_sns_topic" "image_uploaded" {
  name = "${local.name_prefix}-image-uploaded"

  tags = {
    Name = "${local.name_prefix}-image-uploaded"
  }
}

# Allow S3 to publish to the SNS topic (required for bucket notifications)
resource "aws_sns_topic_policy" "s3_publish" {
  arn    = aws_sns_topic.image_uploaded.arn
  policy = data.aws_iam_policy_document.sns_s3_publish.json
}

data "aws_iam_policy_document" "sns_s3_publish" {
  statement {
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.image_uploaded.arn]

    principals {
      type        = "Service"
      identifiers = ["s3.amazonaws.com"]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:s3:::${local.raw_bucket_name}"]
    }
  }
}

# Fan-out: subscribe all five processor queues to the SNS topic
# raw_message_delivery=true means the SQS body IS the S3 event JSON (no SNS envelope)
resource "aws_sns_topic_subscription" "processor" {
  for_each = local.processor_queues

  topic_arn            = aws_sns_topic.image_uploaded.arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.processor[each.key].arn
  raw_message_delivery = true

  depends_on = [aws_sqs_queue_policy.processor]
}

# Secondary topic for moderation alerts — email notification on image rejection
resource "aws_sns_topic" "moderation_alerts" {
  name = "${local.name_prefix}-moderation-alerts"

  tags = {
    Name = "${local.name_prefix}-moderation-alerts"
  }
}

resource "aws_sns_topic_subscription" "moderation_email" {
  topic_arn = aws_sns_topic.moderation_alerts.arn
  protocol  = "email"
  endpoint  = var.moderation_alert_email
}
