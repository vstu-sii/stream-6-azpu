"""Sample a public health endpoint at a fixed interval; keep failed probes."""

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


def percentile(values, fraction):
    ordered = sorted(values)
    return round(ordered[math.ceil(len(ordered) * fraction) - 1], 2) if ordered else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--samples", type=int, default=31)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or args.interval <= 0:
        parser.error("samples and interval must be positive")

    entries = []
    schedule = time.monotonic()
    for _ in range(args.samples):
        time.sleep(max(0, schedule - time.monotonic()))
        began = time.monotonic()
        observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            with urlopen(args.url, timeout=5) as response:
                ok = response.status == 200 and json.load(response).get("status") == "ok"
        except (OSError, ValueError):
            ok = False
        entries.append({"at": observed_at, "ok": ok, "ms": round((time.monotonic() - began) * 1000, 2)})
        schedule += args.interval

    successful = [item["ms"] for item in entries if item["ok"]]
    report = {
        "url": args.url,
        "interval_seconds": args.interval,
        "healthy_probes": len(successful),
        "sampled_availability_pct": round(100 * len(successful) / len(entries), 2),
        "p50_ms": percentile(successful, 0.50),
        "p95_ms": percentile(successful, 0.95),
        "samples": entries,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "samples"}))


if __name__ == "__main__":
    main()
