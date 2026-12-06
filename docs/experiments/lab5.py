"""Run the held-out comparison and ablations through the same assessment API."""

import argparse
import asyncio
import csv
import json
import os
from pathlib import Path

from lab1 import CASES
from lab3 import HERE, run

MODES = ("quote", "segment", "prompt5", "guard5", "combined5")
CRITICAL_CASES = ("r05", "r07", "r10")
REGRESSION_MODES = ("segment", "prompt5", "guard5", "combined5")


def regression_result(path, cases):
    gold = {case["id"]: set(case["gold"]) for case in cases}
    with path.open(encoding="utf-8", newline="") as stream:
        predictions = {row["case"]: set(filter(None, row["predicted"].split(",")))
                       for row in csv.DictReader(stream)}
    return {
        "false_confirmed": {key: sorted(predictions[key] - gold[key]) for key in CRITICAL_CASES},
        "r03": sorted(predictions["r03"]),
        "r07": sorted(predictions["r07"]),
    }


async def evaluate(model, destination):
    destination.mkdir(parents=True, exist_ok=True)
    holdout = json.loads((HERE / "lab5-cases.json").read_text(encoding="utf-8"))
    result = {"holdout": {}, "regression": {}}
    for mode in MODES:
        os.environ["AZPU_PROMPT_MODE"] = mode
        path = destination / f"lab5-holdout-{mode}.csv"
        result["holdout"][mode] = await run(model, path, holdout, measure_api=True)
        print("holdout", mode, json.dumps(result["holdout"][mode]), flush=True)
    await complete_regression(model, destination, result)


async def complete_regression(model, destination, result):
    regression = [case for case in CASES if case["id"] in (*CRITICAL_CASES, "r03")]
    for mode in REGRESSION_MODES:
        if mode in result["regression"]:
            continue
        os.environ["AZPU_PROMPT_MODE"] = mode
        path = destination / f"lab5-regression-{mode}.csv"
        await run(model, path, regression, measure_api=True)
        result["regression"][mode] = regression_result(path, regression)
        print("regression", mode, json.dumps(result["regression"][mode]), flush=True)
    (destination / "lab5-summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=HERE)
    args = parser.parse_args()
    asyncio.run(evaluate(args.model, args.output_dir))
