# ---------------------------------------------------------------------------
# Shared Lambda layer — shared utilities importable by all functions
# Build with: scripts/package_lambdas.sh (creates lambdas/shared/layer.zip)
# ---------------------------------------------------------------------------
resource "aws_lambda_layer_version" "shared" {
  layer_name               = "${local.name_prefix}-shared"
  filename                 = "${path.root}/../lambdas/shared/layer.zip"
  source_code_hash         = filebase64sha256("${path.root}/../lambdas/shared/layer.zip")
  compatible_runtimes      = [local.lambda_runtime]
  compatible_architectures = local.lambda_arch
  description              = "Shared utilities: models, DynamoDB client, S3 client, X-Ray tracing"
}

# ---------------------------------------------------------------------------
# upload_handler — API Gateway → presigned URL generation
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "upload_handler" {
  function_name    = "${local.name_prefix}-upload-handler"
  filename         = "${path.root}/../lambdas/upload_handler/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/upload_handler/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.upload_handler.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 30
  memory_size      = 256

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-upload-handler" }
}

# ---------------------------------------------------------------------------
# tagger — Rekognition label detection
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "tagger" {
  function_name    = "${local.name_prefix}-tagger"
  filename         = "${path.root}/../lambdas/tagger/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/tagger/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.tagger.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 120
  memory_size      = 256

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-tagger" }
}

# ---------------------------------------------------------------------------
# moderator — Rekognition moderation labels + rejection logic
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "moderator" {
  function_name    = "${local.name_prefix}-moderator"
  filename         = "${path.root}/../lambdas/moderator/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/moderator/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.moderator.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 120
  memory_size      = 256

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-moderator" }
}

# ---------------------------------------------------------------------------
# compressor — Pillow multi-size JPEG generation (512MB for Pillow)
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "compressor" {
  function_name    = "${local.name_prefix}-compressor"
  filename         = "${path.root}/../lambdas/compressor/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/compressor/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.compressor.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 120
  memory_size      = 512 # Pillow in-memory image processing needs headroom

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-compressor" }
}

# ---------------------------------------------------------------------------
# metadata_extractor — EXIF, dimensions, color palette
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "metadata_extractor" {
  function_name    = "${local.name_prefix}-metadata-extractor"
  filename         = "${path.root}/../lambdas/metadata_extractor/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/metadata_extractor/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.metadata_extractor.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 120
  memory_size      = 256

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-metadata-extractor" }
}

# ---------------------------------------------------------------------------
# search_indexer — writes per-tag index entries, marks pipeline complete
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "search_indexer" {
  function_name    = "${local.name_prefix}-search-indexer"
  filename         = "${path.root}/../lambdas/search_indexer/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/search_indexer/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.search_indexer.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 120
  memory_size      = 256

  environment {
    variables = local.common_lambda_env
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-search-indexer" }
}

# ---------------------------------------------------------------------------
# query_api — GET /images and GET /images/{image_id}
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "query_api" {
  function_name    = "${local.name_prefix}-query-api"
  filename         = "${path.root}/../lambdas/query_api/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/query_api/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.query_api.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  layers           = [aws_lambda_layer_version.shared.arn]
  timeout          = 30
  memory_size      = 256

  environment {
    variables = merge(local.common_lambda_env, {
      CLOUDFRONT_DOMAIN = aws_cloudfront_distribution.main.domain_name
    })
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-query-api" }
}

# ---------------------------------------------------------------------------
# authorizer — validates X-API-Key header against SSM Parameter Store
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "authorizer" {
  function_name    = "${local.name_prefix}-authorizer"
  filename         = "${path.root}/../lambdas/authorizer/function.zip"
  source_code_hash = filebase64sha256("${path.root}/../lambdas/authorizer/function.zip")
  handler          = "handler.handler"
  role             = aws_iam_role.authorizer.arn
  runtime          = local.lambda_runtime
  architectures    = local.lambda_arch
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      API_KEY_SSM_PARAMETER = var.api_key_ssm_parameter
      ENVIRONMENT           = var.environment
    }
  }

  tracing_config {
    mode = "Active"
  }

  tags = { Name = "${local.name_prefix}-authorizer" }
}

# ---------------------------------------------------------------------------
# SQS event source mappings
# bisect_batch_on_function_error=true: on partial failure, split the batch
# and retry only the failing half — prevents one bad message from blocking others
# ReportBatchItemFailures: allows partial success reporting
# ---------------------------------------------------------------------------
resource "aws_lambda_event_source_mapping" "tagger" {
  event_source_arn                = aws_sqs_queue.processor["tagger"].arn
  function_name                   = aws_lambda_function.tagger.arn
  batch_size                      = 10
  bisect_batch_on_function_error  = true
  function_response_types         = ["ReportBatchItemFailures"]
}

resource "aws_lambda_event_source_mapping" "moderator" {
  event_source_arn                = aws_sqs_queue.processor["moderator"].arn
  function_name                   = aws_lambda_function.moderator.arn
  batch_size                      = 10
  bisect_batch_on_function_error  = true
  function_response_types         = ["ReportBatchItemFailures"]
}

resource "aws_lambda_event_source_mapping" "compressor" {
  event_source_arn                = aws_sqs_queue.processor["compressor"].arn
  function_name                   = aws_lambda_function.compressor.arn
  batch_size                      = 10
  bisect_batch_on_function_error  = true
  function_response_types         = ["ReportBatchItemFailures"]
}

resource "aws_lambda_event_source_mapping" "metadata_extractor" {
  event_source_arn                = aws_sqs_queue.processor["metadata"].arn
  function_name                   = aws_lambda_function.metadata_extractor.arn
  batch_size                      = 10
  bisect_batch_on_function_error  = true
  function_response_types         = ["ReportBatchItemFailures"]
}

resource "aws_lambda_event_source_mapping" "search_indexer" {
  event_source_arn                = aws_sqs_queue.processor["indexer"].arn
  function_name                   = aws_lambda_function.search_indexer.arn
  batch_size                      = 10
  bisect_batch_on_function_error  = true
  function_response_types         = ["ReportBatchItemFailures"]
}
