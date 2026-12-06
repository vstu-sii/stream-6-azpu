"""Run AZPU Quality & Safety evals through the pinned prototype's ASGI API."""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx


ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "docs" / "quality" / "golden-dataset"
sys.path.insert(0, str(DATASET))
from evaluate import compare_result, read_json_lines, validate_dataset

BASELINE = "6d47cbf531030fe0b3c65473f4a90f146e298f6e"
MODEL_WEIGHTS = {
    "3e4cb14174460404e7a233e531675303b2fbf7749c02f91864fe311ab6344e4f": "Ollama Qwen3-4B",
    "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5": "Qwen3-4B Q4_K_M (Qwen)",
}
CI_CASES = {"A03", "A15", "A16", "A21", "A22", "A23", "A24", "Q02", "M01", "M05"}
CI_MIN_PASSED = len(CI_CASES)
INSTRUCTION_CASES = ("R06", "A10")
UNAVAILABLE_FIXTURES = {"model_timeout", "budget_limit", "service_unavailable"}
FIXTURE_QUOTES = {
    "A03": {"python": "Писал и сопровождал Python-скрипты."},
    "A15": {"python": "Писал сервис на Python.", "fastapi": "Несуществующая цитата."},
    "A16": {"python": "Написал загрузчик на Python."},
    "Q02": {"postgresql": "Написал миграцию таблицы заказов в PostgreSQL."},
}


def repo_revision(path):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


class FixtureEngine:
    """Provide deterministic input to the real parser and citation validator."""

    def __init__(self, case, segments, method):
        case_id = case["id"]
        keys = [item["id"] for item in case["input"]["request"]["requirements"]]
        quotes = FIXTURE_QUOTES.get(case_id, {})
        values = dict.fromkeys(keys)
        for key in quotes.keys() & values.keys():
            quote = quotes[key]
            segment_id = next((name for name, text in segments.items() if quote in text), "s-missing")
            values[key] = {"segment_id": segment_id, "quote": quote} if method == "quote" else segment_id
        gateway = case["input"].get("fixture", {}).get("gateway")
        self.payload = "[]" if gateway == "invalid_model_output" else json.dumps(values)

    def tokenize(self, *_args, **_kwargs):
        return [0]

    def __call__(self, *_args, **_kwargs):
        return {
            "choices": [{"text": self.payload}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }


def model_context(baseline, request):
    segments = baseline.prepare_segments(request["resume_text"].strip())
    supported = getattr(baseline, "PROMPTS", {})
    if not supported:
        return segments, "quote"

    method = os.getenv("AZPU_PROMPT_MODE", "guard5")
    if method == "quote":
        return segments, method
    if method not in supported:
        method = "guard5"
    segments = baseline.split_segments(segments)
    if method == "short":
        segments = baseline.choose_segments(request["requirements"], segments)
    return segments, method


@contextmanager
def configure_case(baseline, case, ci, segments, method):
    gateway = case["input"].get("fixture", {}).get("gateway")
    with ExitStack() as stack:
        if gateway == "model_unavailable":
            stack.enter_context(patch.dict(os.environ, {"AZPU_MODEL_PATH": ""}))
        elif ci or gateway in {"one_invalid_quote", "invalid_model_output"}:
            fixture = FixtureEngine(case, segments, method)
            stack.enter_context(patch.dict(os.environ, {"AZPU_MODEL_PATH": "fixture"}))
            stack.enter_context(patch.object(baseline, "_engine", return_value=fixture))
            stack.enter_context(patch.object(baseline, "_grammar", return_value=None))
        elif gateway == "context_limit":
            stack.enter_context(patch.object(baseline, "MAX_INPUT", 0))
        yield


def execution_type(case, ci):
    fixture = case["input"].get("fixture", {}).get("gateway")
    if fixture in UNAVAILABLE_FIXTURES:
        return "not_run"
    if ci or fixture:
        return "controlled"
    if case["expected"]["http_status"] == 422:
        return "validation"
    return "model"


async def run_cases(app, baseline, cases, model, trace, ci):
    observations = []
    settings = {
        "AZPU_MODEL_PATH": str(model) if model else "",
        "AZPU_TRACE_FILE": str(trace),
        "AZPU_TRACE_SYNTHETIC_PAYLOADS": "0",
        "AZPU_DATABASE_PATH": str(trace.with_name("assessments.sqlite3")),
    }
    with patch.dict(os.environ, settings):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://azpu") as client:
            for case in cases:
                case_id = case["id"]
                request = case["input"]["request"]
                mode = execution_type(case, ci)
                observation = {"id": case_id, "uc": case["uc"], "mode": mode}
                if mode == "not_run":
                    observation["reason"] = case["input"]["fixture"]["gateway"]
                else:
                    segments, method = model_context(baseline, request)
                    with configure_case(baseline, case, ci, segments, method):
                        started = time.perf_counter()
                        response = await client.post("/v1/ai/assessments", json=request)
                        observation["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
                    observation["http_status"] = response.status_code
                    observation["body"] = response.json()
                    observation["segments"] = segments
                    expected_api = {key: value for key, value in case["expected"].items() if key != "ui"}
                    observation["api_errors"] = compare_result(expected_api, observation)
                observations.append(observation)
                print(f"{case_id} {mode}: {observation.get('http_status', 'не выполнен')}", file=sys.stderr)
    if trace.exists():
        events = {event["assessment_id"]: event for event in read_json_lines(trace)}
        for observation in observations:
            assessment_id = observation.get("body", {}).get("assessment_id")
            observation["trace"] = events.get(assessment_id)
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="checkout of the app to evaluate")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model", type=Path, help="path to a verified Qwen3-4B GGUF")
    mode.add_argument("--ci", action="store_true", help="run the API contract mini-set with a controlled engine")
    parser.add_argument("--dataset-version", choices=("1", "2"), default="2")
    parser.add_argument("--instruction-pair", action="store_true", help="run only the v2 instruction control pair")
    parser.add_argument("--out", type=Path, help="directory for observations and metrics")
    args = parser.parse_args()

    if args.instruction_pair and (args.ci or args.dataset_version != "2"):
        parser.error("--instruction-pair требует модельный прогон и датасет v2")

    target_revision = repo_revision(args.baseline)
    if not args.ci and target_revision != BASELINE:
        parser.error(f"ожидается ревизия baseline {BASELINE}")
    for path in ("backend/app.py", "ml/models/baseline.py"):
        if not (args.baseline / path).is_file():
            parser.error(f"в проверяемом checkout отсутствует {path}")
    model = args.model.resolve() if args.model else None
    if model:
        with model.open("rb") as stream:
            model_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        if model_hash not in MODEL_WEIGHTS:
            parser.error("SHA-256 весов не соответствует поддерживаемым вариантам Qwen3-4B")
        if args.out is None:
            parser.error("для модельного прогона укажите --out")

    sys.path.insert(0, str(args.baseline.resolve()))
    from backend.app import app
    from ml.models import baseline
    from metrics import summarize

    cases = [case for case in read_json_lines(DATASET / "cases.jsonl")
             if not case["source"].startswith("lab4-acceptance:")]
    if args.dataset_version == "1":
        cases = [case for case in cases if not case["id"].startswith("R")]
    validate_dataset(cases)
    if args.instruction_pair:
        indexed = {case["id"]: case for case in cases}
        cases = [indexed[case_id] for case_id in INSTRUCTION_CASES]
    if args.ci:
        cases = [case for case in cases if case["id"] in CI_CASES]
        if {case["id"] for case in cases} != CI_CASES:
            parser.error("в наборе отсутствуют обязательные случаи CI")

    with tempfile.TemporaryDirectory() as directory:
        rows = asyncio.run(run_cases(app, baseline, cases, model, Path(directory) / "trace.jsonl", args.ci))
    report = summarize(cases, rows)
    report["run"] = {
        "baseline": target_revision,
        "dataset_version": args.dataset_version,
        "mode": "ci" if args.ci else "local_inference",
        "python": platform.python_version(),
    }
    if model:
        from llama_cpp import __version__

        report["run"].update(model=MODEL_WEIGHTS[model_hash], model_sha256=model_hash,
                             llama_cpp_python=__version__)
        if not report["model"]["traced_requests"]:
            parser.error("в прогоне нет вызовов модели, проверьте веса и runtime")
    else:
        report["ci_min_api_passed"] = CI_MIN_PASSED
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        with (args.out / "observations.jsonl").open("w", encoding="utf-8") as target:
            for row in rows:
                target.write(json.dumps(row, ensure_ascii=False) + "\n")
        (args.out / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(args.ci and report["api_passed"] < CI_MIN_PASSED)


if __name__ == "__main__":
    sys.exit(main())
