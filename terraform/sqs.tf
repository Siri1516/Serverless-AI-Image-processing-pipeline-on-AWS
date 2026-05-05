locals {
  processor_queues = toset(["tagger", "moderator", "compressor", "metadata", "indexer"])
}

# Dead-letter queues — messages land here after maxReceiveCount=3 failed attempts
resource "aws_sqs_queue" "dlq" {
  for_each = local.processor_queues

  name                      = "${local.name_prefix}-${each.key}-dlq"
  message_retention_seconds = 1209600 # 14 days — plenty of time for manual inspection
  kms_master_key_id         = "alias/aws/sqs"

  tags = {
    Name      = "${local.name_prefix}-${each.key}-dlq"
    Processor = each.key
  }
}

# Main processing queues — one per processor Lambda
resource "aws_sqs_queue" "processor" {
  for_each = local.processor_queues

  name                       = "${local.name_prefix}-${each.key}-queue"
  visibility_timeout_seconds = 150 # Must exceed Lambda timeout (120s) with headroom
  message_retention_seconds  = 86400
  kms_master_key_id          = "alias/aws/sqs"

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[each.key].arn
    maxReceiveCount     = 3
  })

  tags = {
    Name      = "${local.name_prefix}-${each.key}-queue"
    Processor = each.key
  }
}

# Allow SNS to enqueue messages into each processor queue
resource "aws_sqs_queue_policy" "processor" {
  for_each  = local.processor_queues
  queue_url = aws_sqs_queue.processor[each.key].url
  policy    = data.aws_iam_policy_document.sqs_receive_from_sns[each.key].json
}

data "aws_iam_policy_document" "sqs_receive_from_sns" {
  for_each = local.processor_queues

  statement {
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.processor[each.key].arn]

    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_sns_topic.image_uploaded.arn]
    }
  }
}
