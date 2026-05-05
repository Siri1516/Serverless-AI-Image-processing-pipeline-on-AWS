#!/usr/bin/env bash
# deploy.sh — Full deployment: package Lambdas → terraform init/plan/apply → print outputs
#
# Usage: ./scripts/deploy.sh [--plan-only]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$SCRIPT_DIR/.."
TF_DIR="$PROJECT_DIR/terraform"
FRONTEND_DIR="$PROJECT_DIR/frontend"

PLAN_ONLY=false
if [[ "${1:-}" == "--plan-only" ]]; then
  PLAN_ONLY=true
fi

echo "========================================"
echo "  Image Pipeline — Deployment"
echo "========================================"
echo ""

# 1. Package Lambda functions
echo "[1/5] Packaging Lambda functions..."
bash "$SCRIPT_DIR/package_lambdas.sh"

# 2. Build frontend
echo ""
echo "[2/5] Building React frontend..."
cd "$FRONTEND_DIR"
npm install --silent
npm run build
cd - > /dev/null
echo "    -> dist/ built"

# 3. Terraform init
echo ""
echo "[3/5] Initializing Terraform..."
cd "$TF_DIR"
terraform init -reconfigure -upgrade

# 4. Terraform plan
echo ""
echo "[4/5] Planning Terraform changes..."
terraform plan -out=tfplan

if [[ "$PLAN_ONLY" == "true" ]]; then
  echo ""
  echo "Plan-only mode. Review tfplan, then run: terraform apply tfplan"
  exit 0
fi

# 5. Terraform apply
echo ""
echo "[5/5] Applying Terraform changes..."
terraform apply -auto-approve tfplan
rm -f tfplan

# Extract outputs
echo ""
echo "========================================"
echo "  Deployment Complete"
echo "========================================"
echo ""

API_URL=$(terraform output -raw api_gateway_url 2>/dev/null || echo "N/A")
FRONTEND_URL=$(terraform output -raw frontend_url 2>/dev/null || echo "N/A")
CLOUDFRONT=$(terraform output -raw cloudfront_domain 2>/dev/null || echo "N/A")
DASHBOARD=$(terraform output -raw cloudwatch_dashboard_url 2>/dev/null || echo "N/A")
API_KEY=$(terraform output -raw demo_api_key_value 2>/dev/null || echo "N/A")

echo "  API URL:          $API_URL"
echo "  Frontend:         $FRONTEND_URL"
echo "  CloudFront CDN:   $CLOUDFRONT"
echo "  CloudWatch:       $DASHBOARD"
echo "  Demo API Key:     $API_KEY"
echo ""

# 6. Upload frontend to S3
ASSETS_BUCKET=$(terraform output -raw assets_bucket_name 2>/dev/null || echo "")
if [[ -n "$ASSETS_BUCKET" ]]; then
  echo "Uploading frontend to S3 $ASSETS_BUCKET..."
  aws s3 sync "$FRONTEND_DIR/dist/" "s3://$ASSETS_BUCKET/" \
    --delete \
    --cache-control "max-age=300" \
    --exclude "*.html"
  aws s3 cp "$FRONTEND_DIR/dist/index.html" "s3://$ASSETS_BUCKET/index.html" \
    --cache-control "no-cache"
  echo "    -> Frontend deployed to S3"
fi

cd - > /dev/null

echo ""
echo "Next steps:"
echo "  1. Create API keys in SSM: aws ssm put-parameter --name /image-pipeline/api-keys \\"
echo "       --value '{\"key1\":\"your-api-key\"}' --type SecureString"
echo "  2. Run seed script:  python scripts/seed_demo_images.py"
echo "  3. Open dashboard:   $FRONTEND_URL"
