resource "aws_dynamodb_table" "image_metadata" {
  name         = "${local.name_prefix}-image-metadata"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "image_id"
  range_key    = "version"

  attribute {
    name = "image_id"
    type = "S"
  }

  attribute {
    name = "version"
    type = "S"
  }

  # GSI 1: query images by processing status, sorted by upload time
  attribute {
    name = "status"
    type = "S"
  }

  attribute {
    name = "uploaded_at"
    type = "S"
  }

  # GSI 2: query images by primary AI-detected tag, sorted by confidence
  attribute {
    name = "primary_tag"
    type = "S"
  }

  attribute {
    name = "confidence_score"
    type = "N"
  }

  global_secondary_index {
    name            = "by_status"
    hash_key        = "status"
    range_key       = "uploaded_at"
    projection_type = "ALL"
  }

  global_secondary_index {
    name            = "by_tag"
    hash_key        = "primary_tag"
    range_key       = "confidence_score"
    projection_type = "ALL"
  }

  # TTL for demo cleanup (set expires_at epoch seconds in item)
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled = true
  }

  tags = {
    Name = "${local.name_prefix}-image-metadata"
  }
}

# Search index: enables tag-based image lookup across all images
resource "aws_dynamodb_table" "search_index" {
  name         = "${local.name_prefix}-search-index"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "tag_label"
  range_key    = "image_id"

  attribute {
    name = "tag_label"
    type = "S"
  }

  attribute {
    name = "image_id"
    type = "S"
  }

  server_side_encryption {
    enabled = true
  }

  tags = {
    Name = "${local.name_prefix}-search-index"
  }
}
