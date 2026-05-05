# Image Pipeline — Serverless AI Image Processing on AWS

A production-grade serverless image processing pipeline built on AWS. Images uploaded through the React dashboard or REST API are processed by five parallel Lambda functions — AI tagging, content moderation, multi-format compression, EXIF extraction, and search indexing — orchestrated via SNS fan-out and SQS queues. Infrastructure defined entirely in Terraform. Includes a CloudFront-served React frontend, DynamoDB metadata catalog, and a paginated query API with tag-based search.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           UPLOAD FLOW                                       │
│                                                                             │
│  Browser ──► CloudFront ──► React Dashboard                                │
│                                                                             │
│  Browser ──► API Gateway ──► Lambda Authorizer (SSM key validation)        │
│                    │                                                        │
│                    ▼                                                        │
│             upload_handler ──► DynamoDB (status=uploaded)                  │
│                    │                                                        │
│                    └──► S3 presigned PUT URL ◄── Browser uploads directly  │
│                                                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                         PROCESSING FLOW                                     │
│                                                                             │
│  S3 raw bucket (ObjectCreated) ──► SNS topic: image_uploaded               │
│                                          │                                 │
│              ┌───────────────────────────┼───────────────────────────┐     │
│              ▼           ▼              ▼            ▼              ▼     │
│        tagger-SQS  moderator-SQS  compressor-SQS  metadata-SQS  indexer-SQS│
│              │           │              │            │              │     │
│              ▼           ▼              ▼            ▼              ▼     │
│           tagger      moderator     compressor    metadata_    search_     │
│          Lambda        Lambda        Lambda       extractor    indexer     │
│         (Rekognition  (Rekognition  (Pillow 3    Lambda       Lambda      │
│          DetectLabels) Moderation)  variants)   (EXIF+colors) (tag index) │
│              │           │              │            │              │     │
│              └───────────┴──────────────┴────────────┴──────────────┘     │
│                                    │                                       │
│                              DynamoDB image_metadata                       │
│                              DynamoDB search_index                         │
│                                                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                           QUERY FLOW                                        │
│                                                                             │
│  Browser ──► API Gateway ──► query_api Lambda ──► DynamoDB                │
│                                                                             │
│  Browser ──► CloudFront ──► S3 processed bucket (OAI, private)            │
│                                                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                         OBSERVABILITY                                       │
│                                                                             │
│  All Lambdas ──► CloudWatch Logs (30-day retention)                        │
│  All Lambdas ──► X-Ray traces (distributed service map)                    │
│  SQS DLQs ──► CloudWatch Alarms ──► SNS email alert                      │
│  CloudWatch Dashboard: throughput, latency, error rate, DLQ depth          │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Key Architectural Decisions

**Why SNS fan-out instead of Step Functions?**
Fan-out lets all five processors run in parallel without a coordinator — an image gets tagged, moderated, compressed, and indexed simultaneously. Step Functions would add ~200ms orchestration latency and per-state-transition cost for a workflow that has no sequential dependencies between processors (except the search indexer waiting on the tagger).

**Why SQS between SNS and Lambda instead of direct invocation?**
SQS provides buffering, automatic retry with exponential backoff, and dead-letter queues. Direct Lambda invocation via SNS has no backlog handling and loses messages on failure. SQS also enables `bisect_batch_on_function_error` — when one record in a batch fails, SQS splits the batch in half and retries only the failing subset, preventing one bad image from blocking the entire queue.

**Why presigned S3 URLs instead of base64 upload through API Gateway?**
API Gateway has a hard 10MB payload limit. Presigned PUT URLs bypass the API entirely — the file goes direct from browser to S3 without touching any backend compute, which is faster, cheaper, and handles arbitrarily large files. The upload_handler only generates the URL; it never sees the binary data.

**Why DynamoDB instead of RDS?**
Image metadata is inherently schemaless — some images have GPS coordinates, some have lens data, some have neither. DynamoDB's flexible attribute model handles this naturally with no nullable columns, no schema migrations, and no connection pool to manage in serverless. Pay-per-request billing means near-zero cost at low volumes.

**Why arm64 (Graviton2) Lambda?**
AWS Graviton2 processors are approximately 20% cheaper at the same memory allocation and often 10–20% faster for Python workloads due to better branch prediction. All AWS-managed Lambda runtimes support arm64. This is a free optimization with no code changes.

**Why LocalStack for local development?**
LocalStack emulates S3, SQS, SNS, DynamoDB, Lambda, API Gateway, SSM, and X-Ray locally. The `init-aws.sh` script provisions the entire environment in under 60 seconds, allowing full end-to-end pipeline testing without AWS credentials, costs, or the feedback latency of deploying to the cloud.

---

## Tech Stack

| Layer | Technology | Role |
|---|---|---|
| IaC | Terraform ≥ 1.5 | Full infrastructure definition |
| Compute | AWS Lambda (Python 3.11, arm64) | All business logic |
| Upload storage | Amazon S3 (raw bucket) | Original image storage with versioning |
| CDN storage | Amazon S3 (processed bucket) | Compressed variants, private |
| Frontend hosting | Amazon S3 (assets bucket) | Built React app, served via CloudFront |
| Orchestration | Amazon SNS | Fan-out event distribution |
| Queuing | Amazon SQS (+ DLQs) | Per-processor buffering and retry |
| AI — Tagging | Amazon Rekognition DetectLabels | 20 labels per image, hierarchy + confidence |
| AI — Moderation | Amazon Rekognition DetectModerationLabels | Explicit content detection |
| Image processing | Pillow | Compression, resizing, format conversion |
| EXIF extraction | piexif | Camera, lens, GPS metadata |
| Color extraction | ColorThief | 5 dominant colors from palette |
| Database | Amazon DynamoDB (PAY_PER_REQUEST) | Image metadata + search index |
| API | Amazon API Gateway (REST) | Public endpoints |
| Auth | Lambda authorizer + SSM Parameter Store | API key validation |
| CDN | Amazon CloudFront (PriceClass_100) | Image serving + frontend hosting |
| Tracing | AWS X-Ray | Distributed traces across all Lambdas |
| Monitoring | CloudWatch Logs, Metrics, Dashboard, Alarms | Operational visibility |
| Frontend | React 18 + Vite + TypeScript + Tailwind CSS | Dashboard |
| Local dev | LocalStack + Docker Compose | Full AWS emulation |
| Data models | Pydantic v2 | Type-safe DynamoDB serialization |

---

## Prerequisites

- **AWS CLI** configured with credentials (`aws configure`)
- **Terraform** ≥ 1.5.0 (`brew install terraform` / `choco install terraform`)
- **Python 3.11** with pip
- **Node.js 18+** and npm
- **Docker** (for LocalStack local development)
- **Pillow system dependencies** (Linux only): `apt-get install -y libjpeg-dev zlib1g-dev`

---

## Local Development Setup

Get a fully working pipeline running locally in under 5 minutes:

```bash
# 1. Clone the repository
git clone https://github.com/yourname/image-pipeline.git
cd image-pipeline

# 2. Configure environment
cp .env.example .env
# Edit .env — for local dev the defaults are fine

# 3. Build Lambda packages (needed for LocalStack Lambda deployment)
bash scripts/package_lambdas.sh

# 4. Start LocalStack (provisions all resources automatically via init-aws.sh)
cd localstack
docker-compose up -d

# 5. Wait for LocalStack health check (~20-30 seconds)
until curl -sf http://localhost:4566/_localstack/health | grep -q '"s3": "running"'; do
  echo "Waiting for LocalStack..."; sleep 3
done
echo "LocalStack ready!"

# 6. Start the React frontend
cd ../frontend
npm install
npm run dev

# 7. Seed demo images (in a new terminal)
cd ..
python scripts/seed_demo_images.py --local

# 8. Open the dashboard
open http://localhost:5173
```

**Local API key:** `demo-key-1` (loaded into SSM by `init-aws.sh`)

---

## AWS Deployment

```bash
# 1. Configure AWS credentials
aws configure
# or: export AWS_PROFILE=myprofile

# 2. (Optional) customize terraform/variables.tf for your region / prefix

# 3. Full deployment in one command — packages Lambdas, builds frontend, applies Terraform
bash scripts/deploy.sh

# 4. Store API keys in SSM (replace with real key values)
aws ssm put-parameter \
  --name /image-pipeline/api-keys \
  --value '{"key1":"your-secret-api-key-here"}' \
  --type SecureString \
  --overwrite

# 5. Update .env with terraform outputs
echo "VITE_API_BASE_URL=$(cd terraform && terraform output -raw api_gateway_url)" >> .env
echo "VITE_API_KEY=your-secret-api-key-here" >> .env

# 6. Populate the catalog with demo content
python scripts/seed_demo_images.py

# 7. Run a load test to generate CloudWatch metrics
python scripts/load_test.py --concurrency 50 --duration 30

# 8. Open the dashboard
open $(cd terraform && terraform output -raw frontend_url)
```

**Terraform outputs after deploy:**

| Output | Description |
|---|---|
| `api_gateway_url` | Base URL for REST API calls |
| `cloudfront_domain` | CDN domain for images and frontend |
| `demo_api_key_value` | API key value (sensitive) |
| `cloudwatch_dashboard_url` | Direct link to CloudWatch dashboard |
| `xray_service_map_url` | Direct link to X-Ray service map |

---

## API Reference

All endpoints require the `X-API-Key` header.

### POST /images — Request presigned upload URL

```bash
curl -X POST https://{api-url}/images \
  -H "X-API-Key: your-api-key" \
  -H "Content-Type: application/json" \
  -d '{"filename": "photo.jpg", "content_type": "image/jpeg"}'
```

**Response:**
```json
{
  "image_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "upload_url": "https://s3.amazonaws.com/image-pipeline-raw-xxx/images/3fa85f64.../original.jpg?X-Amz-Signature=...",
  "expires_in": 900
}
```

Then upload the file directly to S3:
```bash
curl -X PUT "{upload_url}" \
  -H "Content-Type: image/jpeg" \
  --data-binary @photo.jpg
```

---

### GET /images — List and search processed images

```bash
# All complete images (safe only, newest first)
curl "https://{api-url}/images" \
  -H "X-API-Key: your-api-key"

# Filter by tag
curl "https://{api-url}/images?tag=mountain&min_confidence=0.85" \
  -H "X-API-Key: your-api-key"

# Include rejected images
curl "https://{api-url}/images?safe_only=false&status=rejected" \
  -H "X-API-Key: your-api-key"

# Paginate
curl "https://{api-url}/images?limit=20&cursor=eyJpbWFnZV9pZCI6Ii4uLiJ9" \
  -H "X-API-Key: your-api-key"
```

**Query parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `status` | string | `complete` | Filter by pipeline status |
| `tag` | string | — | Tag-based search via search index |
| `min_confidence` | float | `0.75` | Minimum tag confidence (0–1) |
| `safe_only` | bool | `true` | Exclude rejected images |
| `limit` | int | `20` | Results per page (max 100) |
| `cursor` | string | — | Pagination cursor from previous response |

**Response:**
```json
{
  "count": 20,
  "next_cursor": "eyJpbWFnZV9pZCI6Ii4uLiJ9",
  "items": [
    {
      "image_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "original_filename": "mountain_landscape.jpg",
      "status": "complete",
      "primary_tag": "Mountain",
      "confidence_score": 98.7,
      "is_safe": true,
      "tags": [
        {"label": "Mountain", "confidence": 98.7, "parents": ["Nature", "Outdoor"]},
        {"label": "Snow", "confidence": 94.2, "parents": ["Nature"]}
      ],
      "image_urls": {
        "thumbnail": "https://xxx.cloudfront.net/images/3fa85f64.../thumbnail.jpg",
        "medium": "https://xxx.cloudfront.net/images/3fa85f64.../medium.jpg",
        "large": "https://xxx.cloudfront.net/images/3fa85f64.../large.jpg"
      },
      "processing_duration_ms": 4231,
      "uploaded_at": "2025-01-15T14:23:01Z",
      "processed_at": "2025-01-15T14:23:05Z"
    }
  ]
}
```

---

### GET /images/{image_id} — Full image record

```bash
curl "https://{api-url}/images/3fa85f64-5717-4562-b3fc-2c963f66afa6" \
  -H "X-API-Key: your-api-key"
```

**Response** (full record including EXIF, color palette, all sizes):
```json
{
  "image_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "status": "complete",
  "tagger_status": "complete",
  "moderator_status": "complete",
  "compressor_status": "complete",
  "metadata_status": "complete",
  "indexer_status": "complete",
  "tags": [...],
  "moderation_labels": [],
  "dimensions": {"width": 4032, "height": 3024, "format": "JPEG", "size_bytes": 8234567},
  "exif_data": {
    "camera_make": "Apple",
    "camera_model": "iPhone 15 Pro",
    "iso": 32,
    "aperture": "f/1.78",
    "shutter_speed": "1/2000s",
    "focal_length": "24mm",
    "gps_lat": 46.8182,
    "gps_lon": 8.2275
  },
  "color_palette": ["#a8c5e8", "#3d6b8f", "#f0f4f8", "#8fb5d0", "#2c4a6b"],
  "image_urls": {
    "thumbnail": "https://xxx.cloudfront.net/images/.../thumbnail.jpg",
    "medium": "https://xxx.cloudfront.net/images/.../medium.jpg",
    "large": "https://xxx.cloudfront.net/images/.../large.jpg"
  },
  "processing_duration_ms": 4231
}
```

---

## Running Tests

### Unit tests (no AWS required)

```bash
pip install pytest pytest-mock moto[rekognition,dynamodb,s3,sns,sqs] \
           boto3 Pillow piexif colorthief pydantic aws-xray-sdk

pytest tests/unit/ -v
```

### Integration tests (requires LocalStack)

```bash
# Start LocalStack first
docker-compose -f localstack/docker-compose.yml up -d

# Wait for ready
until curl -sf http://localhost:4566/_localstack/health | grep -q running; do sleep 2; done

# Run integration suite (--slow tests require Lambda deployments)
pytest tests/integration/ -v -m "not slow"

# With Lambda deployments (run package_lambdas.sh first)
pytest tests/integration/ -v
```

---

## Cost Estimate

Estimated AWS cost for **1,000 images/month** at moderate usage:

| Service | Usage | Estimated Cost |
|---|---|---|
| Lambda | 7 functions × 1,000 invocations × avg 2s | ~$0.002 |
| S3 Storage | 5MB avg × 3 variants × 1,000 = 15GB | ~$0.35 |
| S3 Requests | PUT + GET operations | ~$0.01 |
| Rekognition | 2,000 API calls (tag + moderate per image) | ~$2.00 |
| DynamoDB | 1,000 writes + reads, PAY_PER_REQUEST | ~$0.03 |
| CloudFront | 15GB egress + 100K requests | ~$0.13 |
| API Gateway | 3,000 requests (upload + 2 GETs avg) | ~$0.01 |
| SQS | 5,000 messages (fan-out to 5 queues) | ~$0.002 |
| SNS | 1,000 publishes | ~$0.001 |
| **Total** | | **~$2.50/month** |

**Free tier coverage (first 12 months):** Lambda (1M requests), DynamoDB (25GB), S3 (5GB), CloudFront (1TB), API Gateway (1M calls), SNS (1M publishes) — effectively **free** at this scale for new accounts.

The dominant cost at scale is Rekognition at $1.00/1,000 images. Caching Rekognition results in DynamoDB eliminates costs for reprocessing.

---

## Live Demo Sequence (for interviews)

This sequence demonstrates serverless architecture, async pipelines, IaC, observability, and AI integration in under 5 minutes:

**1. Show empty dashboard**
> Open the React dashboard — catalog is empty, stats show zeros. Explain the two-panel layout: uploader + stats on the left, catalog/processing tabs on the right.

**2. Seed 10 demo images simultaneously**
```bash
python scripts/seed_demo_images.py
```
> Ten images enter the pipeline at once. Switch to the Processing tab and watch all five stage pills (Tag / Moderate / Compress / Extract / Index) fill green in real time as each Lambda completes.

**3. Watch CloudWatch Dashboard**
> Open the CloudWatch dashboard link from `terraform output`. Show Lambda invocations spiking, SQS queue depth rising and falling, per-processor duration distributions.

**4. Open X-Ray Service Map**
> Open the X-Ray service map. Show the distributed trace flowing from API Gateway → upload_handler → S3 → (5 parallel arrows to processors) → DynamoDB. Click a trace to see subsegment timing for individual Rekognition and DynamoDB calls.

**5. Run load test**
```bash
python scripts/load_test.py --concurrency 50 --duration 30
```
> 50 concurrent uploads over 30 seconds. Watch CloudWatch metrics spike: Lambda concurrent executions, SQS `ApproximateNumberOfMessagesVisible`, Rekognition API call rate. Demonstrate that SQS provides natural backpressure and no requests are lost.

**6. Filter catalog by tag**
> Click "Nature" or "Architecture" in the tag cloud. The catalog instantly filters using the search_index DynamoDB table — a separate table purpose-built for tag lookups, not a full table scan.

**7. Open an image detail panel**
> Click any image card. Show the full metadata slide-over: all tags with confidence bars, EXIF data table (camera, lens, ISO, GPS coordinates), 5-color palette swatches, and download links for all three CloudFront-served sizes.

**8. Show the Terraform code**
> Open `terraform/iam.tf` — point out the least-privilege IAM roles (each Lambda has exactly the S3 actions it needs on exactly the buckets it needs, no wildcards). Open `terraform/sqs.tf` — show the DLQ redrive policy with `maxReceiveCount=3`. Open `terraform/cloudfront.tf` — show OAI preventing direct S3 access.

**9. Show the DLQ alarm**
> Open `terraform/cloudwatch.tf` — show the CloudWatch alarm that fires if any DLQ receives a message (meaning a processor failed all 3 retry attempts). This is production-grade operational hygiene: failures never go silently unnoticed.

---

## Security Considerations

- **S3 buckets block all public access** — images are served exclusively through CloudFront with Origin Access Identity (OAI). Direct S3 URLs return 403.
- **Lambda IAM roles follow least privilege** — the compressor has `s3:PutObject` only on the processed bucket's `images/*` prefix; the tagger has `rekognition:DetectLabels` only; no Lambda has `s3:*` or `dynamodb:*` wildcards.
- **API keys validated server-side** in a Lambda authorizer reading from SSM Parameter Store — keys never appear in Lambda code or environment variables. In production, rotate keys in SSM without redeploying.
- **EXIF GPS data stripped from compressed variants** — the metadata_extractor stores GPS coordinates in DynamoDB for internal use, but the compressor explicitly passes `exif=b""` to Pillow, ensuring no location data leaks into public-facing CloudFront images.
- **SQS queues encrypted at rest** using SSE-SQS with the AWS-managed key (`alias/aws/sqs`).
- **DynamoDB tables encrypted at rest** by default (AWS-managed keys, enabled via `server_side_encryption { enabled = true }`).
- **CloudFront enforces HTTPS-only** with `redirect-to-https` viewer protocol policy and minimum TLS 1.2.
- **Authorizer results cached 5 minutes** in API Gateway — reduces SSM calls under high load while keeping key revocation latency acceptable.

---

## Extending the Project

Ideas for follow-on features (common interview discussion topics):

**Add Amazon Bedrock image captioning**
Add an eighth Lambda triggered from the same SQS fan-out that calls Bedrock's Claude model with the image to generate a natural-language caption. Store the caption in DynamoDB and expose it in the query API and frontend detail panel.

**Face detection and blurring**
Add a Lambda that calls `rekognition.detect_faces()`, crops face bounding boxes, applies a Gaussian blur via Pillow, and saves the blurred version to the processed bucket as `blurred.jpg`. Toggle on/off per API key.

**Webhook notifications**
Add a DynamoDB Stream on the `image_metadata` table. A Lambda consumer checks for status transitions to `complete`/`rejected` and POSTs a webhook payload to a user-configured URL stored per API key in a separate DynamoDB table.

**Cognito user pool**
Replace the SSM-backed API key authorizer with a Cognito User Pool + JWT authorizer. Each user gets their own image catalog (partition by `user_id`). Add pre-signup Lambda trigger for email domain allowlisting.

**AWS SAM for local Lambda emulation**
Replace LocalStack Lambda execution with `sam local start-lambda` for more accurate cold-start timing and IAM simulation. Keep LocalStack for S3, DynamoDB, SQS, and SNS.

**Multi-region active-active**
Add a DynamoDB Global Table and deploy the Terraform to a second region. Use Route 53 latency routing to direct API calls to the nearest region. S3 Cross-Region Replication keeps processed images available globally.

---

## Teardown

```bash
bash scripts/destroy.sh
```

This empties all S3 buckets (including versioned objects), then runs `terraform destroy`. Prompts for confirmation before proceeding.

For LocalStack:
```bash
docker-compose -f localstack/docker-compose.yml down -v
```
