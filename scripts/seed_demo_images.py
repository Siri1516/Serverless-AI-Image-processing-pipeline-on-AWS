#!/usr/bin/env python3
"""
seed_demo_images.py — Download free stock photos and push them through the pipeline.

Usage:
  python scripts/seed_demo_images.py                    # use AWS (reads .env)
  python scripts/seed_demo_images.py --local            # use LocalStack on port 4566
  python scripts/seed_demo_images.py --count 5          # upload N images (default 10)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Demo image URLs — public domain / CC0 images from Unsplash Source
# These are direct resized CDN links that don't require an API key.
# ---------------------------------------------------------------------------
DEMO_IMAGES = [
    ("mountain_landscape.jpg", "https://images.unsplash.com/photo-1506905925346-21bda4d32df4?w=1200&q=80"),
    ("city_skyline.jpg",       "https://images.unsplash.com/photo-1477959858617-67f85cf4f1df?w=1200&q=80"),
    ("forest_path.jpg",        "https://images.unsplash.com/photo-1448375240586-882707db888b?w=1200&q=80"),
    ("ocean_sunset.jpg",       "https://images.unsplash.com/photo-1505118380757-91f5f5632de0?w=1200&q=80"),
    ("cafe_interior.jpg",      "https://images.unsplash.com/photo-1501339847302-ac426a4a7cbb?w=1200&q=80"),
    ("street_photography.jpg", "https://images.unsplash.com/photo-1477346611705-65d1883cee1e?w=1200&q=80"),
    ("flower_macro.jpg",       "https://images.unsplash.com/photo-1490750967868-88df5691cc3f?w=1200&q=80"),
    ("architecture.jpg",       "https://images.unsplash.com/photo-1486325212027-8081e485255e?w=1200&q=80"),
    ("wildlife_bird.jpg",      "https://images.unsplash.com/photo-1444464666168-49d633b86797?w=1200&q=80"),
    ("food_plating.jpg",       "https://images.unsplash.com/photo-1476224203421-9ac39bcb3327?w=1200&q=80"),
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Seed demo images into the pipeline")
    p.add_argument("--local", action="store_true", help="Use LocalStack (http://localhost:4566)")
    p.add_argument("--api-url", help="Override API base URL")
    p.add_argument("--api-key", help="Override API key")
    p.add_argument("--count", type=int, default=10, help="Number of images to upload (max 10)")
    p.add_argument("--poll-timeout", type=int, default=120, help="Seconds to wait for processing")
    return p.parse_args()


def load_env() -> dict[str, str]:
    env_file = Path(__file__).parent.parent / ".env"
    env: dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def api_request(method: str, url: str, api_key: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "X-API-Key": api_key,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def upload_to_presigned(url: str, data: bytes, content_type: str) -> None:
    req = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers={"Content-Type": content_type},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        _ = resp.read()


def poll_until_complete(api_url: str, api_key: str, image_id: str, timeout: int) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = api_request("GET", f"{api_url}/images/{image_id}", api_key)
        status = result.get("status", "")
        if status in ("complete", "failed", "rejected"):
            return result
        time.sleep(3)
    return {"status": "timeout", "image_id": image_id}


def main() -> None:
    args = parse_args()
    env = load_env()

    if args.local:
        api_url = args.api_url or "http://localhost:4566/restapis/local/prod/_user_request_"
        api_key = args.api_key or env.get("LOCAL_API_KEY", "demo-key-1")
    else:
        api_url = args.api_url or env.get("VITE_API_BASE_URL", "")
        api_key = args.api_key or env.get("VITE_API_KEY", "")

    if not api_url or not api_key:
        print("ERROR: Set VITE_API_BASE_URL and VITE_API_KEY in .env or pass --api-url/--api-key")
        sys.exit(1)

    images_to_upload = DEMO_IMAGES[: min(args.count, len(DEMO_IMAGES))]
    print(f"\nSeeding {len(images_to_upload)} demo images → {api_url}\n")

    results: list[dict] = []

    for filename, photo_url in images_to_upload:
        print(f"  Downloading {filename}...", end=" ", flush=True)
        try:
            with urllib.request.urlopen(photo_url, timeout=30) as resp:
                image_data = resp.read()
            print(f"{len(image_data) // 1024}KB", end=" ")
        except Exception as e:
            print(f"SKIP (download failed: {e})")
            continue

        try:
            resp = api_request("POST", f"{api_url}/images", api_key, {
                "filename": filename,
                "content_type": "image/jpeg",
            })
            image_id = resp["image_id"]
            upload_url = resp["upload_url"]
        except Exception as e:
            print(f"SKIP (API error: {e})")
            continue

        try:
            upload_to_presigned(upload_url, image_data, "image/jpeg")
        except Exception as e:
            print(f"SKIP (S3 upload error: {e})")
            continue

        print(f"→ {image_id[:8]}… uploaded, waiting...", end=" ", flush=True)

        result = poll_until_complete(api_url, api_key, image_id, args.poll_timeout)
        status = result.get("status", "unknown")

        tags = [t["label"] for t in result.get("tags", [])[:3]]
        duration = result.get("processing_duration_ms")
        duration_str = f"{duration}ms" if duration else "N/A"

        print(f"{status} ({duration_str}) tags={tags}")
        results.append(result)

    print(f"\n{'='*50}")
    complete = sum(1 for r in results if r.get("status") == "complete")
    rejected = sum(1 for r in results if r.get("status") == "rejected")
    failed   = sum(1 for r in results if r.get("status") in ("failed", "timeout"))

    print(f"Results: {complete} complete, {rejected} rejected, {failed} failed")

    if complete > 0:
        durations = [r["processing_duration_ms"] for r in results
                     if r.get("status") == "complete" and r.get("processing_duration_ms")]
        if durations:
            print(f"Avg processing time: {sum(durations) // len(durations)}ms")

        all_tags: dict[str, int] = {}
        for r in results:
            for t in r.get("tags", []):
                all_tags[t["label"]] = all_tags.get(t["label"], 0) + 1
        top_tags = sorted(all_tags.items(), key=lambda x: x[1], reverse=True)[:5]
        print(f"Top tags: {', '.join(f'{t}({c})' for t, c in top_tags)}")

    print("\nDone! Open the dashboard to see the catalog.\n")


if __name__ == "__main__":
    main()
