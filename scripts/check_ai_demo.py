"""Repeat the AI demo cases through HTTP and record the manual review path."""

import argparse
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1] / "docs" / "experiments"
sys.path.insert(0, str(EXPERIMENTS))
from lab5_release import REGRESSION, REQUIREMENTS


def assess(base_url, case):
    payload = {
        "vacancy_revision": "backend-v1",
        "requirements": REQUIREMENTS,
        "resume_text": case["resume"],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/ai/assessments",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.load(response)
        code = response.status
    result["http_status"] = code
    result["http_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    findings = result["findings"]
    if [row["requirement_id"] for row in findings] != [row["id"] for row in REQUIREMENTS]:
        raise ValueError(f"{case['id']}: the findings do not match the rubric")
    for row in findings:
        if row["status"] == "evidenced":
            quote = row["evidence"]["quote"]
            if not quote or quote not in case["resume"]:
                raise ValueError(f"{case['id']}: evidence is not a verbatim quote")
        elif row["status"] != "needs_review" or not row.get("question"):
            raise ValueError(f"{case['id']}: unresolved requirement without a question")
    return result


def run(base_url, fallback_url, repeats):
    cases = json.loads((EXPERIMENTS / "lab1-cases.json").read_text(encoding="utf-8"))
    cases = [case for case in cases if case["id"] in REGRESSION]
    reference = {}
    runs = []
    for attempt in range(1, repeats + 1):
        for case in cases:
            result = assess(base_url, case)
            findings = result["findings"]
            expected = set(case["gold"])
            actual = {row["requirement_id"] for row in findings if row["status"] == "evidenced"}
            if result["state"] != "evidence_ready" or actual != expected:
                raise ValueError(f"{case['id']}: expected {expected}, got {actual} ({result['state']})")
            if reference.setdefault(case["id"], findings) != findings:
                raise ValueError(f"{case['id']}: findings changed on attempt {attempt}")
            runs.append({"case": case["id"], "attempt": attempt, **result})
    fallback = assess(fallback_url, cases[0])
    if (
        fallback["state"] != "manual_review" or fallback.get("reason") != "model_unavailable"
        or any(row["status"] != "needs_review" for row in fallback["findings"])
    ):
        raise ValueError("The missing-model server did not return a manual review")
    warm = sorted(row["http_latency_ms"] for row in runs[1:])
    return {
        "runs": runs, "fallback": {"case": cases[0]["id"], **fallback},
        "first_http_ms": runs[0]["http_latency_ms"],
        "warm_p95_http_ms": warm[math.ceil(0.95 * len(warm)) - 1],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--fallback-url", default="http://127.0.0.1:8001")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("--repeats must be at least 2")
    result = run(args.base_url, args.fallback_url, args.repeats)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(result['runs'])} stable assessments; first {result['first_http_ms']} ms; "
          f"warm p95 {result['warm_p95_http_ms']} ms; manual review confirmed")
