# ---------------------------------------------------------------------------
# Shared trust policy — all Lambda functions assume roles via this document
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Base permissions every Lambda function needs: CloudWatch Logs + X-Ray
data "aws_iam_policy_document" "lambda_base" {
  statement {
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = [
      "arn:aws:logs:${local.region}:${local.account_id}:log-group:/aws/lambda/${local.name_prefix}-*",
      "arn:aws:logs:${local.region}:${local.account_id}:log-group:/aws/lambda/${local.name_prefix}-*:*",
    ]
  }

  statement {
    effect = "Allow"
    actions = [
      "xray:PutTraceSegments",
      "xray:PutTelemetryRecords",
      "xray:GetSamplingRules",
      "xray:GetSamplingTargets",
    ]
    resources = ["*"]
  }
}

# ---------------------------------------------------------------------------
# upload_handler — needs s3:PutObject to sign presigned PUT URLs,
# and dynamodb:PutItem to create the initial image record
# ---------------------------------------------------------------------------
resource "aws_iam_role" "upload_handler" {
  name               = "${local.name_prefix}-upload-handler-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "upload_handler" {
  name   = "policy"
  role   = aws_iam_role.upload_handler.id
  policy = data.aws_iam_policy_document.upload_handler.json
}

data "aws_iam_policy_document" "upload_handler" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.raw.arn}/images/*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }
}

# ---------------------------------------------------------------------------
# tagger — reads raw images, calls Rekognition, writes DynamoDB
# ---------------------------------------------------------------------------
resource "aws_iam_role" "tagger" {
  name               = "${local.name_prefix}-tagger-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "tagger" {
  name   = "policy"
  role   = aws_iam_role.tagger.id
  policy = data.aws_iam_policy_document.tagger.json
}

data "aws_iam_policy_document" "tagger" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/images/*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["rekognition:DetectLabels"]
    resources = ["*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.processor["tagger"].arn]
  }
}

# ---------------------------------------------------------------------------
# moderator — reads raw images, calls Rekognition moderation, publishes to SNS
# ---------------------------------------------------------------------------
resource "aws_iam_role" "moderator" {
  name               = "${local.name_prefix}-moderator-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "moderator" {
  name   = "policy"
  role   = aws_iam_role.moderator.id
  policy = data.aws_iam_policy_document.moderator.json
}

data "aws_iam_policy_document" "moderator" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/images/*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["rekognition:DetectModerationLabels"]
    resources = ["*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.moderation_alerts.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.processor["moderator"].arn]
  }
}

# ---------------------------------------------------------------------------
# compressor — reads raw, writes processed variants, checks moderation status
# ---------------------------------------------------------------------------
resource "aws_iam_role" "compressor" {
  name               = "${local.name_prefix}-compressor-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "compressor" {
  name   = "policy"
  role   = aws_iam_role.compressor.id
  policy = data.aws_iam_policy_document.compressor.json
}

data "aws_iam_policy_document" "compressor" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/images/*"]
  }

  # Write only to images/ prefix in processed bucket
  statement {
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.processed.arn}/images/*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.processor["compressor"].arn]
  }
}

# ---------------------------------------------------------------------------
# metadata_extractor — reads raw, writes metadata to DynamoDB only
# ---------------------------------------------------------------------------
resource "aws_iam_role" "metadata_extractor" {
  name               = "${local.name_prefix}-metadata-extractor-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "metadata_extractor" {
  name   = "policy"
  role   = aws_iam_role.metadata_extractor.id
  policy = data.aws_iam_policy_document.metadata_extractor.json
}

data "aws_iam_policy_document" "metadata_extractor" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/images/*"]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.processor["metadata"].arn]
  }
}

# ---------------------------------------------------------------------------
# search_indexer — reads/writes image_metadata, writes search_index
# ---------------------------------------------------------------------------
resource "aws_iam_role" "search_indexer" {
  name               = "${local.name_prefix}-search-indexer-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "search_indexer" {
  name   = "policy"
  role   = aws_iam_role.search_indexer.id
  policy = data.aws_iam_policy_document.search_indexer.json
}

data "aws_iam_policy_document" "search_indexer" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.image_metadata.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:BatchWriteItem"]
    resources = [aws_dynamodb_table.search_index.arn]
  }

  statement {
    effect    = "Allow"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.processor["indexer"].arn]
  }
}

# ---------------------------------------------------------------------------
# query_api — read-only access to both DynamoDB tables
# ---------------------------------------------------------------------------
resource "aws_iam_role" "query_api" {
  name               = "${local.name_prefix}-query-api-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "query_api" {
  name   = "policy"
  role   = aws_iam_role.query_api.id
  policy = data.aws_iam_policy_document.query_api.json
}

data "aws_iam_policy_document" "query_api" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"]
    resources = [
      aws_dynamodb_table.image_metadata.arn,
      "${aws_dynamodb_table.image_metadata.arn}/index/*",
    ]
  }

  statement {
    effect    = "Allow"
    actions   = ["dynamodb:Query"]
    resources = [
      aws_dynamodb_table.search_index.arn,
      "${aws_dynamodb_table.search_index.arn}/index/*",
    ]
  }
}

# ---------------------------------------------------------------------------
# authorizer — SSM read-only for API key validation
# ---------------------------------------------------------------------------
resource "aws_iam_role" "authorizer" {
  name               = "${local.name_prefix}-authorizer-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "authorizer" {
  name   = "policy"
  role   = aws_iam_role.authorizer.id
  policy = data.aws_iam_policy_document.authorizer.json
}

data "aws_iam_policy_document" "authorizer" {
  source_policy_documents = [data.aws_iam_policy_document.lambda_base.json]

  statement {
    effect    = "Allow"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${local.region}:${local.account_id}:parameter${var.api_key_ssm_parameter}"]
  }
}

# ---------------------------------------------------------------------------
# API Gateway role — invokes the authorizer Lambda
# ---------------------------------------------------------------------------
resource "aws_iam_role" "api_gateway_authorizer" {
  name               = "${local.name_prefix}-apigw-authorizer-role"
  assume_role_policy = data.aws_iam_policy_document.apigw_assume_role.json
}

data "aws_iam_policy_document" "apigw_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["apigateway.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "api_gateway_invoke_authorizer" {
  name   = "invoke-authorizer"
  role   = aws_iam_role.api_gateway_authorizer.id
  policy = data.aws_iam_policy_document.apigw_invoke_authorizer.json
}

data "aws_iam_policy_document" "apigw_invoke_authorizer" {
  statement {
    effect    = "Allow"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.authorizer.arn]
  }
}
