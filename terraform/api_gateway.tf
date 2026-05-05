resource "aws_api_gateway_rest_api" "main" {
  name        = "${local.name_prefix}-api"
  description = "Image Pipeline REST API — upload, query, and manage processed images"

  endpoint_configuration {
    types = ["REGIONAL"]
  }

  tags = {
    Name = "${local.name_prefix}-api"
  }
}

# REQUEST type authorizer reads the X-API-Key header and validates against SSM
resource "aws_api_gateway_authorizer" "api_key" {
  name                             = "${local.name_prefix}-authorizer"
  rest_api_id                      = aws_api_gateway_rest_api.main.id
  authorizer_uri                   = aws_lambda_function.authorizer.invoke_arn
  authorizer_credentials           = aws_iam_role.api_gateway_authorizer.arn
  type                             = "REQUEST"
  identity_source                  = "method.request.header.X-API-Key"
  authorizer_result_ttl_in_seconds = 300
}

# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------
resource "aws_api_gateway_resource" "images" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "images"
}

resource "aws_api_gateway_resource" "image_by_id" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_resource.images.id
  path_part   = "{image_id}"
}

# ---------------------------------------------------------------------------
# POST /images — generate presigned upload URL
# ---------------------------------------------------------------------------
resource "aws_api_gateway_method" "post_images" {
  rest_api_id        = aws_api_gateway_rest_api.main.id
  resource_id        = aws_api_gateway_resource.images.id
  http_method        = "POST"
  authorization      = "CUSTOM"
  authorizer_id      = aws_api_gateway_authorizer.api_key.id
  request_parameters = { "method.request.header.X-API-Key" = true }
}

resource "aws_api_gateway_integration" "post_images" {
  rest_api_id             = aws_api_gateway_rest_api.main.id
  resource_id             = aws_api_gateway_resource.images.id
  http_method             = aws_api_gateway_method.post_images.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.upload_handler.invoke_arn
}

# ---------------------------------------------------------------------------
# GET /images — list and search images
# ---------------------------------------------------------------------------
resource "aws_api_gateway_method" "get_images" {
  rest_api_id   = aws_api_gateway_rest_api.main.id
  resource_id   = aws_api_gateway_resource.images.id
  http_method   = "GET"
  authorization = "CUSTOM"
  authorizer_id = aws_api_gateway_authorizer.api_key.id

  request_parameters = {
    "method.request.header.X-API-Key"          = true
    "method.request.querystring.status"         = false
    "method.request.querystring.tag"            = false
    "method.request.querystring.min_confidence" = false
    "method.request.querystring.safe_only"      = false
    "method.request.querystring.limit"          = false
    "method.request.querystring.cursor"         = false
  }
}

resource "aws_api_gateway_integration" "get_images" {
  rest_api_id             = aws_api_gateway_rest_api.main.id
  resource_id             = aws_api_gateway_resource.images.id
  http_method             = aws_api_gateway_method.get_images.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.query_api.invoke_arn
}

# ---------------------------------------------------------------------------
# GET /images/{image_id} — single image with full metadata
# ---------------------------------------------------------------------------
resource "aws_api_gateway_method" "get_image_by_id" {
  rest_api_id   = aws_api_gateway_rest_api.main.id
  resource_id   = aws_api_gateway_resource.image_by_id.id
  http_method   = "GET"
  authorization = "CUSTOM"
  authorizer_id = aws_api_gateway_authorizer.api_key.id

  request_parameters = {
    "method.request.header.X-API-Key"  = true
    "method.request.path.image_id"     = true
  }
}

resource "aws_api_gateway_integration" "get_image_by_id" {
  rest_api_id             = aws_api_gateway_rest_api.main.id
  resource_id             = aws_api_gateway_resource.image_by_id.id
  http_method             = aws_api_gateway_method.get_image_by_id.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.query_api.invoke_arn
}

# ---------------------------------------------------------------------------
# Lambda permissions — allow API Gateway to invoke each function
# ---------------------------------------------------------------------------
resource "aws_lambda_permission" "upload_handler_apigw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.upload_handler.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.main.execution_arn}/*/*"
}

resource "aws_lambda_permission" "query_api_apigw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.query_api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.main.execution_arn}/*/*"
}

resource "aws_lambda_permission" "authorizer_apigw" {
  statement_id  = "AllowAPIGatewayInvokeAuthorizer"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.authorizer.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.main.execution_arn}/authorizers/*"
}

# ---------------------------------------------------------------------------
# Deployment and stage — redeploy whenever any method or integration changes
# ---------------------------------------------------------------------------
resource "aws_api_gateway_deployment" "main" {
  rest_api_id = aws_api_gateway_rest_api.main.id

  triggers = {
    redeployment = sha1(jsonencode([
      aws_api_gateway_method.post_images.id,
      aws_api_gateway_method.get_images.id,
      aws_api_gateway_method.get_image_by_id.id,
      aws_api_gateway_integration.post_images.id,
      aws_api_gateway_integration.get_images.id,
      aws_api_gateway_integration.get_image_by_id.id,
      aws_api_gateway_authorizer.api_key.id,
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_api_gateway_stage" "prod" {
  deployment_id = aws_api_gateway_deployment.main.id
  rest_api_id   = aws_api_gateway_rest_api.main.id
  stage_name    = var.environment

  xray_tracing_enabled = true

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId          = "$context.requestId"
      ip                 = "$context.identity.sourceIp"
      requestTime        = "$context.requestTime"
      httpMethod         = "$context.httpMethod"
      resourcePath       = "$context.resourcePath"
      status             = "$context.status"
      protocol           = "$context.protocol"
      responseLength     = "$context.responseLength"
      integrationLatency = "$context.integrationLatency"
      authorizerLatency  = "$context.authorizer.latency"
    })
  }

  tags = {
    Name = "${local.name_prefix}-api-stage"
  }
}

# ---------------------------------------------------------------------------
# API key and usage plan — demo key embedded, 1000 req/day, 10 req/s burst
# ---------------------------------------------------------------------------
resource "aws_api_gateway_api_key" "main" {
  name    = "${local.name_prefix}-demo-key"
  enabled = true
}

resource "aws_api_gateway_usage_plan" "main" {
  name        = "${local.name_prefix}-usage-plan"
  description = "Default usage plan: 1000 requests/day, 10/s burst"

  api_stages {
    api_id = aws_api_gateway_rest_api.main.id
    stage  = aws_api_gateway_stage.prod.stage_name
  }

  quota_settings {
    limit  = 1000
    period = "DAY"
  }

  throttle_settings {
    burst_limit = 10
    rate_limit  = 5
  }
}

resource "aws_api_gateway_usage_plan_key" "main" {
  key_id        = aws_api_gateway_api_key.main.id
  key_type      = "API_KEY"
  usage_plan_id = aws_api_gateway_usage_plan.main.id
}
