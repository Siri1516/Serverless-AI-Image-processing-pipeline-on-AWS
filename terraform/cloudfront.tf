# OAI for processed images — keeps S3 bucket private while CloudFront serves content
resource "aws_cloudfront_origin_access_identity" "processed" {
  comment = "${local.name_prefix}: OAI for processed images bucket"
}

# OAI for frontend assets — same pattern for the React app
resource "aws_cloudfront_origin_access_identity" "assets" {
  comment = "${local.name_prefix}: OAI for frontend assets bucket"
}

resource "aws_cloudfront_distribution" "main" {
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "${local.name_prefix} distribution"
  default_root_object = "index.html"
  price_class         = "PriceClass_100" # US + Europe — cheapest tier

  aliases = var.enable_custom_domain ? [var.custom_domain] : []

  # ---------- Origins ----------

  origin {
    domain_name = aws_s3_bucket.assets.bucket_regional_domain_name
    origin_id   = "frontend-assets"
    s3_origin_config {
      origin_access_identity = aws_cloudfront_origin_access_identity.assets.cloudfront_access_identity_path
    }
  }

  origin {
    domain_name = aws_s3_bucket.processed.bucket_regional_domain_name
    origin_id   = "processed-images"
    s3_origin_config {
      origin_access_identity = aws_cloudfront_origin_access_identity.processed.cloudfront_access_identity_path
    }
  }

  # ---------- Cache behaviors ----------

  # /images/* — long cache (7 days) served from processed bucket
  ordered_cache_behavior {
    path_pattern           = "/images/*"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    target_origin_id       = "processed-images"
    compress               = true
    viewer_protocol_policy = "redirect-to-https"

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    default_ttl = 604800 # 7 days
    max_ttl     = 604800
    min_ttl     = 0
  }

  # Default behavior: frontend SPA (short cache — 5 min for rapid demo iterations)
  default_cache_behavior {
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD"]
    target_origin_id       = "frontend-assets"
    compress               = true
    viewer_protocol_policy = "redirect-to-https"

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    default_ttl = 300 # 5 minutes
    max_ttl     = 300
    min_ttl     = 0

    # SPA routing: rewrite unknown paths to index.html so React Router works
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_routing.arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = !var.enable_custom_domain
    acm_certificate_arn            = var.enable_custom_domain ? var.acm_certificate_arn : null
    ssl_support_method             = var.enable_custom_domain ? "sni-only" : null
    minimum_protocol_version       = var.enable_custom_domain ? "TLSv1.2_2021" : "TLSv1"
  }

  tags = {
    Name = "${local.name_prefix}-distribution"
  }
}

# Rewrites non-file paths (no extension) to /index.html so React Router handles routing
resource "aws_cloudfront_function" "spa_routing" {
  name    = "${local.name_prefix}-spa-routing"
  runtime = "cloudfront-js-1.0"
  comment = "Redirect SPA routes to index.html for React Router"
  publish = true

  code = <<-JS
    function handler(event) {
      var request = event.request;
      var uri = request.uri;
      if (!uri.includes('.') || uri === '/') {
        request.uri = '/index.html';
      }
      return request;
    }
  JS
}
