#!/usr/bin/env bash
# package_lambdas.sh — Build deployment packages for all Lambda functions and the shared layer.
# Run this before terraform apply.
#
# Requires: Python 3.11, pip, zip
# Output: lambdas/{name}/function.zip, lambdas/shared/layer.zip

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAMBDAS_DIR="$SCRIPT_DIR/../lambdas"

LAMBDA_NAMES=(
  upload_handler
  tagger
  moderator
  compressor
  metadata_extractor
  search_indexer
  query_api
  authorizer
)

echo "==> Building Lambda packages (python3.11, arm64)"

# ---------------------------------------------------------------------------
# Shared layer
# ---------------------------------------------------------------------------
echo ""
echo "--- Building shared layer ---"
SHARED_DIR="$LAMBDAS_DIR/shared"
LAYER_BUILD="$SHARED_DIR/_layer_build"
LAYER_ZIP="$SHARED_DIR/layer.zip"

rm -rf "$LAYER_BUILD"
mkdir -p "$LAYER_BUILD/python"

# Copy shared Python modules
cp "$SHARED_DIR/models.py" "$LAYER_BUILD/python/"
cp "$SHARED_DIR/dynamodb_client.py" "$LAYER_BUILD/python/"
cp "$SHARED_DIR/s3_client.py" "$LAYER_BUILD/python/"
cp "$SHARED_DIR/tracing.py" "$LAYER_BUILD/python/"

# Install shared dependencies
pip install \
  --quiet \
  --platform manylinux2014_aarch64 \
  --target "$LAYER_BUILD/python/lib/python3.11/site-packages" \
  --implementation cp \
  --python-version 3.11 \
  --only-binary=:all: \
  pydantic==2.6.4 \
  pydantic-core==2.16.3 \
  boto3==1.34.59 \
  botocore==1.34.59 \
  aws-xray-sdk==2.12.1

cd "$LAYER_BUILD"
zip -r "$LAYER_ZIP" python/ -x "*.pyc" -x "__pycache__/*" > /dev/null
cd - > /dev/null
rm -rf "$LAYER_BUILD"
echo "    -> $LAYER_ZIP ($(du -sh "$LAYER_ZIP" | cut -f1))"

# ---------------------------------------------------------------------------
# Individual Lambda functions
# ---------------------------------------------------------------------------
for LAMBDA_NAME in "${LAMBDA_NAMES[@]}"; do
  echo ""
  echo "--- Building $LAMBDA_NAME ---"

  LAMBDA_DIR="$LAMBDAS_DIR/$LAMBDA_NAME"
  BUILD_DIR="$LAMBDA_DIR/_build"
  ZIP_FILE="$LAMBDA_DIR/function.zip"

  if [[ ! -f "$LAMBDA_DIR/handler.py" ]]; then
    echo "    WARNING: $LAMBDA_DIR/handler.py not found, skipping"
    continue
  fi

  rm -rf "$BUILD_DIR"
  mkdir -p "$BUILD_DIR"

  cp "$LAMBDA_DIR/handler.py" "$BUILD_DIR/"

  # Install function-specific dependencies for arm64 Linux (manylinux wheels).
  # Pillow, piexif, colorthief etc. have architecture-specific C extensions.
  # Falls back to host-native wheels if no manylinux build is available.
  if [[ -f "$LAMBDA_DIR/requirements.txt" ]]; then
    pip install \
      --quiet \
      --platform manylinux2014_aarch64 \
      --target "$BUILD_DIR" \
      --implementation cp \
      --python-version 3.11 \
      --only-binary=:all: \
      --requirement "$LAMBDA_DIR/requirements.txt" 2>/dev/null || \
    pip install \
      --quiet \
      --target "$BUILD_DIR" \
      --requirement "$LAMBDA_DIR/requirements.txt" 2>/dev/null || true
  fi

  # Remove files already provided by the shared layer to keep zips small
  rm -f "$BUILD_DIR/models.py" "$BUILD_DIR/dynamodb_client.py" \
        "$BUILD_DIR/s3_client.py" "$BUILD_DIR/tracing.py"

  cd "$BUILD_DIR"
  zip -r "$ZIP_FILE" . -x "*.pyc" -x "__pycache__/*" -x "*.dist-info/*" > /dev/null
  cd - > /dev/null
  rm -rf "$BUILD_DIR"

  echo "    -> $ZIP_FILE ($(du -sh "$ZIP_FILE" | cut -f1))"
done

echo ""
echo "==> All Lambda packages built successfully."
echo "    Now run: cd terraform && terraform apply"
