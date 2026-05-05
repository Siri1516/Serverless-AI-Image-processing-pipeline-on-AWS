#!/usr/bin/env bash
# init-aws.sh — Provision all AWS resources in LocalStack on startup.
# Runs automatically via the LocalStack init hook (/etc/localstack/init/ready.d/).
# Re-running is idempotent: existing resources are kept, missing ones are created.
#
# Full local environment is ready in ~60 seconds after docker-compose up.

set -euo pipefail

export AWS_DEFAULT_REGION=us-east-1
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_ENDPOINT_URL=http://localhost:4566

alias aws="aws --endpoint-url $AWS_ENDPOINT_URL"

echo "[init-aws] Starting LocalStack resource provisioning..."

# ---------------------------------------------------------------------------
# S3 Buckets
# ---------------------------------------------------------------------------
echo "[init-aws] Creating S3 buckets..."
for BUCKET in image-pipeline-raw-local image-pipeline-processed-local image-pipeline-assets-local; do
  aws s3api create-bucket --bucket "$BUCKET" 2>/dev/null || true
  echo "  bucket: $BUCKET"
done

# CORS for raw bucket (allows direct browser PUT via presigned URL)
aws s3api put-bucket-cors \
  --bucket image-pipeline-raw-local \
  --cors-configuration '{
    "CORSRules": [{
      "AllowedHeaders": ["*"],
      "AllowedMethods": ["PUT","POST","GET"],
      "AllowedOrigins": ["*"],
      "ExposeHeaders": ["ETag"],
      "MaxAgeSeconds": 3600
    }]
  }' 2>/dev/null || true

# ---------------------------------------------------------------------------
# DynamoDB Tables
# ---------------------------------------------------------------------------
echo "[init-aws] Creating DynamoDB tables..."

aws dynamodb create-table \
  --table-name image-pipeline-local-image-metadata \
  --billing-mode PAY_PER_REQUEST \
  --attribute-definitions \
    AttributeName=image_id,AttributeType=S \
    AttributeName=version,AttributeType=S \
    AttributeName=status,AttributeType=S \
    AttributeName=uploaded_at,AttributeType=S \
    AttributeName=primary_tag,AttributeType=S \
    AttributeName=confidence_score,AttributeType=N \
  --key-schema \
    AttributeName=image_id,KeyType=HASH \
    AttributeName=version,KeyType=RANGE \
  --global-secondary-indexes '[
    {
      "IndexName":"by_status",
      "KeySchema":[
        {"AttributeName":"status","KeyType":"HASH"},
        {"AttributeName":"uploaded_at","KeyType":"RANGE"}
      ],
      "Projection":{"ProjectionType":"ALL"}
    },
    {
      "IndexName":"by_tag",
      "KeySchema":[
        {"AttributeName":"primary_tag","KeyType":"HASH"},
        {"AttributeName":"confidence_score","KeyType":"RANGE"}
      ],
      "Projection":{"ProjectionType":"ALL"}
    }
  ]' 2>/dev/null || echo "  (image-metadata table already exists)"

aws dynamodb create-table \
  --table-name image-pipeline-local-search-index \
  --billing-mode PAY_PER_REQUEST \
  --attribute-definitions \
    AttributeName=tag_label,AttributeType=S \
    AttributeName=image_id,AttributeType=S \
  --key-schema \
    AttributeName=tag_label,KeyType=HASH \
    AttributeName=image_id,KeyType=RANGE \
  2>/dev/null || echo "  (search-index table already exists)"

echo "  DynamoDB tables ready"

# ---------------------------------------------------------------------------
# SQS Queues (DLQ + main queue per processor)
# ---------------------------------------------------------------------------
echo "[init-aws] Creating SQS queues..."

PROCESSORS=(tagger moderator compressor metadata indexer)

for PROC in "${PROCESSORS[@]}"; do
  # DLQ first
  DLQ_URL=$(aws sqs create-queue \
    --queue-name "image-pipeline-local-${PROC}-dlq" \
    --query 'QueueUrl' --output text 2>/dev/null || \
    aws sqs get-queue-url --queue-name "image-pipeline-local-${PROC}-dlq" \
    --query 'QueueUrl' --output text)
  DLQ_ARN=$(aws sqs get-queue-attributes \
    --queue-url "$DLQ_URL" \
    --attribute-names QueueArn \
    --query 'Attributes.QueueArn' --output text)

  # Main queue with DLQ redrive
  aws sqs create-queue \
    --queue-name "image-pipeline-local-${PROC}-queue" \
    --attributes "{
      \"VisibilityTimeout\":\"150\",
      \"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"
    }" 2>/dev/null || true
  echo "  queue: ${PROC}-queue + ${PROC}-dlq"
done

# ---------------------------------------------------------------------------
# SNS Topic + Subscriptions
# ---------------------------------------------------------------------------
echo "[init-aws] Creating SNS topics and subscriptions..."

SNS_ARN=$(aws sns create-topic \
  --name image-pipeline-local-image-uploaded \
  --query 'TopicArn' --output text 2>/dev/null || \
  aws sns list-topics --query "Topics[?contains(TopicArn,'image-uploaded')].TopicArn" \
  --output text | head -1)

MODERATION_SNS_ARN=$(aws sns create-topic \
  --name image-pipeline-local-moderation-alerts \
  --query 'TopicArn' --output text 2>/dev/null || true)

echo "  SNS topic: $SNS_ARN"

for PROC in "${PROCESSORS[@]}"; do
  QUEUE_URL=$(aws sqs get-queue-url \
    --queue-name "image-pipeline-local-${PROC}-queue" \
    --query 'QueueUrl' --output text)
  QUEUE_ARN=$(aws sqs get-queue-attributes \
    --queue-url "$QUEUE_URL" \
    --attribute-names QueueArn \
    --query 'Attributes.QueueArn' --output text)

  aws sns subscribe \
    --topic-arn "$SNS_ARN" \
    --protocol sqs \
    --notification-endpoint "$QUEUE_ARN" \
    --attributes '{"RawMessageDelivery":"true"}' 2>/dev/null || true
  echo "  subscribed ${PROC}-queue to SNS"
done

# S3 → SNS notification (ObjectCreated on images/ prefix)
aws s3api put-bucket-notification-configuration \
  --bucket image-pipeline-raw-local \
  --notification-configuration "{
    \"TopicConfigurations\": [{
      \"TopicArn\": \"$SNS_ARN\",
      \"Events\": [\"s3:ObjectCreated:*\"],
      \"Filter\": {
        \"Key\": {
          \"FilterRules\": [{\"Name\": \"prefix\", \"Value\": \"images/\"}]
        }
      }
    }]
  }" 2>/dev/null || true
echo "  S3 → SNS notification configured"

# ---------------------------------------------------------------------------
# SSM Parameter Store — demo API keys
# ---------------------------------------------------------------------------
echo "[init-aws] Loading demo API keys into SSM..."

aws ssm put-parameter \
  --name "/image-pipeline/api-keys" \
  --type "SecureString" \
  --value '{"key1":"demo-key-1","key2":"demo-key-2","key3":"load-test-key"}' \
  --overwrite 2>/dev/null || true

echo "  API keys: demo-key-1, demo-key-2, load-test-key"

# ---------------------------------------------------------------------------
# Lambda functions (expects function.zip files to already be built)
# ---------------------------------------------------------------------------
echo "[init-aws] Deploying Lambda functions..."

LAMBDA_DIR="/app/lambdas"  # Mounted from host via docker-compose volume

COMMON_ENV="{
  \"Variables\": {
    \"RAW_BUCKET\":\"image-pipeline-raw-local\",
    \"PROCESSED_BUCKET\":\"image-pipeline-processed-local\",
    \"DYNAMODB_TABLE\":\"image-pipeline-local-image-metadata\",
    \"SEARCH_INDEX_TABLE\":\"image-pipeline-local-search-index\",
    \"SNS_TOPIC_ARN\":\"$SNS_ARN\",
    \"MODERATION_SNS_ARN\":\"$MODERATION_SNS_ARN\",
    \"API_KEY_SSM_PARAMETER\":\"/image-pipeline/api-keys\",
    \"CLOUDFRONT_DOMAIN\":\"localhost:4566\",
    \"ENVIRONMENT\":\"local\",
    \"LOG_LEVEL\":\"INFO\"
  }
}"

FUNCTIONS=(upload_handler tagger moderator compressor metadata_extractor search_indexer query_api authorizer)
for FN in "${FUNCTIONS[@]}"; do
  ZIP="$LAMBDA_DIR/$FN/function.zip"
  FN_NAME="image-pipeline-local-$(echo $FN | tr _ -)"
  if [[ -f "$ZIP" ]]; then
    aws lambda create-function \
      --function-name "$FN_NAME" \
      --runtime python3.11 \
      --handler handler.handler \
      --role arn:aws:iam::000000000000:role/lambda-role \
      --zip-file "fileb://$ZIP" \
      --environment "$COMMON_ENV" \
      --timeout 120 \
      --memory-size 512 2>/dev/null || \
    aws lambda update-function-code \
      --function-name "$FN_NAME" \
      --zip-file "fileb://$ZIP" 2>/dev/null || true
    echo "  deployed: $FN_NAME"
  else
    echo "  SKIP: $ZIP not found (run scripts/package_lambdas.sh first)"
  fi
done

# SQS → Lambda event source mappings
for PROC_MAP in "tagger:tagger" "moderator:moderator" "compressor:compressor" "metadata_extractor:metadata" "search_indexer:indexer"; do
  FN_SUFFIX="${PROC_MAP%%:*}"
  QUEUE_SUFFIX="${PROC_MAP##*:}"
  FN_NAME="image-pipeline-local-$(echo $FN_SUFFIX | tr _ -)"
  QUEUE_URL=$(aws sqs get-queue-url \
    --queue-name "image-pipeline-local-${QUEUE_SUFFIX}-queue" \
    --query 'QueueUrl' --output text 2>/dev/null || true)
  if [[ -n "$QUEUE_URL" ]]; then
    QUEUE_ARN=$(aws sqs get-queue-attributes \
      --queue-url "$QUEUE_URL" \
      --attribute-names QueueArn \
      --query 'Attributes.QueueArn' --output text)
    aws lambda create-event-source-mapping \
      --function-name "$FN_NAME" \
      --event-source-arn "$QUEUE_ARN" \
      --batch-size 10 2>/dev/null || true
    echo "  ESM: $QUEUE_SUFFIX-queue → $FN_NAME"
  fi
done

echo ""
echo "[init-aws] LocalStack provisioning complete!"
echo ""
echo "  S3 raw bucket:      http://localhost:4566/image-pipeline-raw-local"
echo "  DynamoDB table:     image-pipeline-local-image-metadata"
echo "  API keys:           demo-key-1 | demo-key-2 | load-test-key"
echo ""
echo "  Start frontend:     cd frontend && npm run dev"
echo "  Seed images:        python scripts/seed_demo_images.py --local"
echo ""
