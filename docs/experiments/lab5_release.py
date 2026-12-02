"""Acceptance check for the running AZPU release against the Lab 5 rubric."""

import argparse
import json
import math
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUIREMENTS = [
    {"id": "python", "text": "Самостоятельная разработка на Python"},
    {"id": "fastapi", "text": "Самостоятельная разработка HTTP API на FastAPI"},
    {"id": "postgresql", "text": "Практическая работа с PostgreSQL"},
]
REGRESSION = {"r03", "r05", "r07", "r10"}


def request_assessment(base_url, case):
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/ai/assessments",
        data=json.dumps({"vacancy_revision": "backend-v1", "requirements": REQUIREMENTS,
                         "resume_text": case["resume"]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.load(response)
    latency = round((time.perf_counter() - started) * 1000, 2)
    if result["state"] != "evidence_ready":
        raise RuntimeError(f"{case['id']}: assessment not ready: {result['state']}")
    findings = result["findings"]
    if [row["requirement_id"] for row in findings] != [item["id"] for item in REQUIREMENTS]:
        raise RuntimeError(f"{case['id']}: findings do not match the requested rubric")
    predicted = set()
    for row in findings:
        if row["status"] == "needs_review" and row.get("question"):
            continue
        evidence = row.get("evidence") or {}
        quote = evidence.get("quote")
        if row["status"] != "evidenced" or not quote or quote not in case["resume"]:
            raise RuntimeError(f"{case['id']}: invalid evidence or missing follow-up question")
        predicted.add(row["requirement_id"])
    expected = set(case["gold"])
    return {
        "case": case["id"], "assessment_id": result["assessment_id"], "http_latency_ms": latency,
        "tp": sorted(predicted & expected), "fp": sorted(predicted - expected),
        "fn": sorted(expected - predicted),
    }


def run(base_url):
    holdout = json.loads((HERE / "lab5-cases.json").read_text(encoding="utf-8"))
    old_cases = json.loads((HERE / "lab1-cases.json").read_text(encoding="utf-8"))
    holdout_rows = [request_assessment(base_url, case) for case in holdout]
    regression_rows = [request_assessment(base_url, case) for case in old_cases if case["id"] in REGRESSION]
    totals = {k: sum(len(row[k]) for row in holdout_rows) for k in ("tp", "fp", "fn")}
    tp, fp, fn = (totals[k] for k in ("tp", "fp", "fn"))
    timings = sorted(row["http_latency_ms"] for row in holdout_rows)
    return {
        "holdout": holdout_rows, "regression": regression_rows, "holdout_totals": totals,
        "holdout_f1": round(2 * tp / (2 * tp + fp + fn), 3),
        "holdout_p95_ms": timings[math.ceil(len(timings) * 0.95) - 1],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = run(args.base_url)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"holdout F1={result['holdout_f1']}, {result['holdout_totals']}, p95={result['holdout_p95_ms']} ms")
    if result["holdout_f1"] < 0.973 or any(row["fp"] or row["fn"] for row in result["regression"]):
        raise SystemExit("The release failed the Lab 5 acceptance gates")
