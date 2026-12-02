"""Run a bounded benchmark against the isolated staging Compose project."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.request import Request, urlopen

from probe_uptime import percentile

URL = "http://127.0.0.1:8001/v1/ai/assessments"
PAYLOAD = json.dumps({
    "vacancy_revision": "lab5-load",
    "requirements": [{"id": "python", "text": "Hands-on Python development"}],
    "resume_text": "I built and maintained a production service in Python.",
}).encode()


def assess():
    started = time.monotonic()
    try:
        request = Request(URL, data=PAYLOAD, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
            ok = result.get("state") == "evidence_ready" and bool(result.get("assessment_id"))
    except (OSError, ValueError):
        ok = False
    return {"ok": ok, "ms": round((time.monotonic() - started) * 1000, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=16)
    args = parser.parse_args()
    if not 8 <= args.requests <= 40:
        parser.error("--requests must be 8–40")

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not assess()["ok"]:
        raise SystemExit("Warm-up did not complete with a real model result")
    rounds = []
    for workers in (1, 2, 4, 8):
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            samples = list(pool.map(lambda _: assess(), range(args.requests)))
        elapsed = time.monotonic() - start
        successful = sum(item["ok"] for item in samples)
        rounds.append({
            "concurrency": workers,
            "requests": len(samples),
            "successful": successful,
            "successful_rps": round(successful / elapsed, 3),
            "p50_ms": percentile([item["ms"] for item in samples], 0.50),
            "p95_ms": percentile([item["ms"] for item in samples], 0.95),
            "samples": samples,
        })
    print(json.dumps({"started_at": started, "url": URL, "rounds": rounds}, indent=2))


if __name__ == "__main__":
    main()
