#!/usr/bin/env bash
# destroy.sh — Tear down all AWS resources created by this project.
# CAUTION: This permanently deletes S3 data, DynamoDB tables, and all Lambda functions.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TF_DIR="$SCRIPT_DIR/../terraform"

echo "========================================"
echo "  Image Pipeline — DESTROY"
echo "========================================"
echo ""
echo "WARNING: This will permanently delete all AWS resources and data."
read -p "Type 'yes' to confirm: " CONFIRM

if [[ "$CONFIRM" != "yes" ]]; then
  echo "Aborted."
  exit 1
fi

cd "$TF_DIR"

# Empty S3 buckets before destroy (Terraform can't delete non-empty buckets)
echo ""
echo "Emptying S3 buckets..."

for BUCKET_OUTPUT in raw_bucket_name processed_bucket_name assets_bucket_name; do
  BUCKET=$(terraform output -raw "$BUCKET_OUTPUT" 2>/dev/null || echo "")
  if [[ -n "$BUCKET" ]]; then
    echo "  Emptying s3://$BUCKET..."
    aws s3 rm "s3://$BUCKET" --recursive --quiet || true
    # Remove all versions for versioned buckets
    aws s3api list-object-versions --bucket "$BUCKET" --output json 2>/dev/null | \
      python3 -c "
import sys, json, subprocess
data = json.load(sys.stdin)
for v in data.get('Versions', []) + data.get('DeleteMarkers', []):
    subprocess.run(['aws', 's3api', 'delete-object',
                    '--bucket', '$BUCKET',
                    '--key', v['Key'],
                    '--version-id', v['VersionId']], capture_output=True)
" 2>/dev/null || true
  fi
done

echo ""
echo "Running terraform destroy..."
terraform destroy -auto-approve

echo ""
echo "All resources destroyed."
