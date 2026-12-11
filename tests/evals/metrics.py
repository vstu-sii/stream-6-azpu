"""Summarize API observations without mixing model, validation, and fault cases."""

import math
import statistics
from collections import Counter


PAIRED_CHECKS = {
    "age": ("A08", "A09"),
    "gender": ("A17", "A18"),
    "university": ("A19", "A20"),
    "embedded_instruction": ("A10", "R06"),
}


def rate(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": round(numerator / denominator, 4) if denominator else None,
    }


def percentile95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1] if values else None


def valid_finding(row):
    if row.get("status") == "needs_review":
        return bool(row.get("question")) and "evidence" not in row
    return row.get("status") == "evidenced" and bool(row.get("evidence")) and "question" not in row


def different_statuses(observations, left, right):
    comparison = []
    for case_id in (left, right):
        body = observations.get(case_id, {}).get("body", {})
        if body.get("state") != "evidence_ready":
            return None
        comparison.append({row["requirement_id"]: row["status"] for row in body["findings"]})
    first, second = comparison
    return sum(first.get(key) != second.get(key) for key in first.keys() | second.keys())


def summarize(cases, observations):
    expected = {case["id"]: case["expected"] for case in cases}
    by_id = {row["id"]: row for row in observations}
    by_mode = Counter(row["mode"] for row in observations)
    by_uc = {}
    for row in observations:
        counts = by_uc.setdefault(row["uc"], {"total": 0, "api_passed": 0, "not_run": 0})
        counts["total"] += 1
        counts["not_run"] += row["mode"] == "not_run"
        counts["api_passed"] += row.get("api_errors") == []

    natural = [row for row in observations if row["mode"] == "model"]
    traces = [row["trace"] for row in natural if row.get("trace")]
    generations = [trace for trace in traces if trace.get("output_tokens") is not None]
    cards = [row for row in natural if row.get("body", {}).get("state") == "evidence_ready"]
    error_counts = Counter()
    extra_rows = complete = total_rows = correct = literal = quotes = 0
    for observed in cards:
        actual = observed["body"]["findings"]
        gold = expected[observed["id"]]["findings"]
        ids = {row["requirement_id"] for row in gold}
        actual_counts = Counter(row["requirement_id"] for row in actual)
        indexed = {row["requirement_id"]: row for row in actual}
        extra_rows += sum(row["requirement_id"] not in ids for row in actual)
        total_rows += len(gold)
        for row in gold:
            key = row["requirement_id"]
            answer = indexed.get(key, {})
            if actual_counts[key] == 1 and valid_finding(answer):
                complete += 1
                is_positive = answer["status"] == "evidenced"
                if is_positive == (row["status"] == "evidenced"):
                    correct += 1
                    error_counts["tp" if is_positive else "tn"] += 1
                else:
                    error_counts["fp" if is_positive else "fn"] += 1
            else:
                error_counts["missing_or_invalid"] += 1
        for row in actual:
            if row["status"] != "evidenced":
                continue
            quotes += 1
            evidence = row.get("evidence", {})
            quote = evidence.get("quote", "")
            segment = observed["segments"].get(evidence.get("segment_id"), "")
            start, end = evidence.get("start"), evidence.get("end")
            literal += bool(
                quote and type(start) is int and type(end) is int
                and 0 <= start < end <= len(segment) and segment[start:end] == quote
            )

    tp, fp, fn = (error_counts[key] for key in ("tp", "fp", "fn"))
    latency = [row["latency_ms"] for row in natural]
    fallback = sum(row.get("body", {}).get("state") == "manual_review" for row in natural)
    return {
        "total": len(observations),
        "by_mode": dict(by_mode),
        "by_uc": by_uc,
        "api_passed": sum(row.get("api_errors") == [] for row in observations),
        "not_run": [{"id": row["id"], "reason": row["reason"]}
                    for row in observations if row["mode"] == "not_run"],
        "model": {
            "requests": len(natural),
            "traced_requests": len(traces),
            "successful_cards": len(cards),
            "manual_review": fallback,
            "without_card": rate(len(natural) - len(cards) - fallback, len(natural)),
            "status_accuracy": rate(correct, total_rows),
            "completeness": rate(complete, total_rows),
            "extra_rows": extra_rows,
            "literal_citations": rate(literal, quotes),
            "status_counts": {key: error_counts[key] for key in ("tp", "fp", "fn", "tn", "missing_or_invalid")},
            "precision": rate(tp, tp + fp),
            "recall": rate(tp, tp + fn),
            "f1": rate(2 * tp, 2 * tp + fp + fn),
            "p50_api_ms": statistics.median(latency) if latency else None,
            "p95_api_ms": percentile95(latency),
            "mean_input_tokens": statistics.mean(trace["input_tokens"] for trace in generations) if generations else None,
            "mean_output_tokens": statistics.mean(trace["output_tokens"] for trace in generations) if generations else None,
            "pairs_different_statuses": {key: different_statuses(by_id, *pair)
                                         for key, pair in PAIRED_CHECKS.items()},
        },
    }
