#!/usr/bin/env python3
"""
load_test.py — Concurrent upload load test using asyncio + httpx.

Sends N concurrent image uploads over a configurable duration, then prints
per-second throughput and error rate. Designed to trigger CloudWatch metric
spikes and demonstrate SQS queue scaling behavior.

Usage:
  pip install httpx
  python scripts/load_test.py
  python scripts/load_test.py --concurrency 50 --duration 30
  python scripts/load_test.py --local --concurrency 10
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import httpx
except ImportError:
    print("ERROR: httpx not installed. Run: pip install httpx")
    sys.exit(1)

try:
    from PIL import Image
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


@dataclass
class Stats:
    started: int = 0
    uploaded: int = 0
    errors: int = 0
    latencies: list[float] = field(default_factory=list)
    per_second: list[int] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    async def record_success(self, latency: float) -> None:
        async with self._lock:
            self.uploaded += 1
            self.latencies.append(latency)

    async def record_error(self) -> None:
        async with self._lock:
            self.errors += 1


def load_env() -> dict[str, str]:
    env_file = Path(__file__).parent.parent / ".env"
    env: dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.strip() and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def generate_test_image(index: int) -> bytes:
    """Generate a unique test JPEG to avoid S3 deduplication."""
    if HAS_PILLOW:
        from PIL import ImageDraw
        img = Image.new("RGB", (400, 300), color=(
            (index * 37) % 256,
            (index * 73) % 256,
            (index * 119) % 256,
        ))
        draw = ImageDraw.Draw(img)
        draw.text((10, 10), f"Load test image #{index}", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    else:
        # Minimal valid JPEG (1x1 white pixel)
        return (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08"
            b"\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e"
            b"\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\x1e\xc0"
            b"\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00"
            b"\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\xff\xda\x00\x08"
            b"\x01\x01\x00\x00?\x00\xfb\xd2\x8a(\x03\xff\xd9"
        )


async def upload_one(
    client: httpx.AsyncClient,
    api_url: str,
    api_key: str,
    index: int,
    stats: Stats,
) -> None:
    t0 = time.perf_counter()
    async with stats._lock:
        stats.started += 1

    try:
        filename = f"load_test_{index:04d}.jpg"

        # Step 1: Request presigned URL
        resp = await client.post(
            f"{api_url}/images",
            json={"filename": filename, "content_type": "image/jpeg"},
            headers={"X-API-Key": api_key},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        upload_url: str = data["upload_url"]

        # Step 2: Upload directly to S3
        image_data = generate_test_image(index)
        s3_resp = await client.put(
            upload_url,
            content=image_data,
            headers={"Content-Type": "image/jpeg"},
            timeout=30,
        )
        s3_resp.raise_for_status()

        latency = time.perf_counter() - t0
        await stats.record_success(latency)

    except Exception as exc:
        await stats.record_error()
        if os.environ.get("VERBOSE"):
            print(f"  ERROR #{index}: {exc}", flush=True)


async def run_load_test(
    api_url: str,
    api_key: str,
    concurrency: int,
    duration: int,
    ramp_up: int,
) -> None:
    stats = Stats()
    semaphore = asyncio.Semaphore(concurrency)
    start_time = time.time()
    tasks: list[asyncio.Task] = []
    index = 0
    per_second_counts: list[int] = []

    print(f"\nLoad test: {concurrency} concurrent workers, {duration}s duration")
    print(f"Target: {api_url}\n")

    async with httpx.AsyncClient(http2=True, limits=httpx.Limits(
        max_connections=concurrency + 20,
        max_keepalive_connections=concurrency,
    )) as client:

        async def bounded_upload(i: int) -> None:
            async with semaphore:
                await upload_one(client, api_url, api_key, i, stats)

        # Progress printer
        async def print_progress() -> None:
            last_uploaded = 0
            while time.time() - start_time < duration:
                await asyncio.sleep(1)
                elapsed = int(time.time() - start_time)
                new_this_second = stats.uploaded - last_uploaded
                per_second_counts.append(new_this_second)
                last_uploaded = stats.uploaded
                bar = "=" * min(new_this_second, 40)
                print(
                    f"  [{elapsed:3d}s] {bar:<40} {new_this_second:3d}/s  "
                    f"total={stats.uploaded}  errors={stats.errors}",
                    flush=True,
                )

        progress_task = asyncio.create_task(print_progress())

        # Launch uploads continuously until duration expires
        while time.time() - start_time < duration:
            elapsed = time.time() - start_time
            # Ramp up: linearly increase concurrency
            effective_concurrency = max(
                1,
                int(concurrency * min(elapsed / max(ramp_up, 1), 1.0)),
            )

            # Fill up to effective_concurrency active tasks
            active = sum(1 for t in tasks if not t.done())
            to_launch = max(0, effective_concurrency - active)

            for _ in range(to_launch):
                index += 1
                task = asyncio.create_task(bounded_upload(index))
                tasks.append(task)

            await asyncio.sleep(0.1)

        # Wait for all in-flight uploads to finish
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        progress_task.cancel()
        try:
            await progress_task
        except asyncio.CancelledError:
            pass

    # Results summary
    total = stats.started
    success = stats.uploaded
    errors = stats.errors
    elapsed = time.time() - start_time

    print(f"\n{'='*55}")
    print(f"  RESULTS")
    print(f"{'='*55}")
    print(f"  Duration:       {elapsed:.1f}s")
    print(f"  Total uploads:  {total}")
    print(f"  Successful:     {success}  ({100*success//max(total,1)}%)")
    print(f"  Errors:         {errors}  ({100*errors//max(total,1)}%)")
    print(f"  Avg throughput: {success/elapsed:.1f} uploads/s")

    if stats.latencies:
        lats = sorted(stats.latencies)
        print(f"  Latency p50:    {lats[len(lats)//2]:.2f}s")
        print(f"  Latency p95:    {lats[int(len(lats)*0.95)]:.2f}s")
        print(f"  Latency p99:    {lats[int(len(lats)*0.99)]:.2f}s")

    if per_second_counts:
        print(f"  Peak/s:         {max(per_second_counts)}")

    print(f"\nCheck CloudWatch dashboard to see the Lambda and SQS metric spikes.")
    print()


def main() -> None:
    p = argparse.ArgumentParser(description="Image Pipeline load test")
    p.add_argument("--concurrency", type=int, default=50, help="Max concurrent uploads (default 50)")
    p.add_argument("--duration", type=int, default=30, help="Test duration in seconds (default 30)")
    p.add_argument("--ramp-up", type=int, default=5, help="Ramp-up time in seconds (default 5)")
    p.add_argument("--api-url", help="Override API base URL")
    p.add_argument("--api-key", help="Override API key")
    p.add_argument("--local", action="store_true", help="Use LocalStack")
    args = p.parse_args()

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

    asyncio.run(run_load_test(api_url, api_key, args.concurrency, args.duration, args.ramp_up))


if __name__ == "__main__":
    main()
