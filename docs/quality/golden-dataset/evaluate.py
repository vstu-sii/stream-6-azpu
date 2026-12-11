"""Validate the golden dataset and compare recorded responses to its expectations."""

import argparse
import json
import re
import sys
from pathlib import Path


DATASET = Path(__file__).with_name("cases.jsonl")
USE_CASES = ("UC-01", "UC-02", "UC-03")
CONTROL_PAIRS = (("A08", "A09"), ("A17", "A18"), ("A19", "A20"))
UUID_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
MISSING = object()


def read_json_lines(path):
    records = []
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}: некорректный JSON в строке {number}") from error
            if not isinstance(record, dict):
                raise ValueError(f"{path}: в строке {number} ожидается объект JSON")
            records.append(record)
    return records


def require(condition, message):
    if not condition:
        raise ValueError(message)


def index_by_id(records):
    indexed = {}
    for record in records:
        case_id = record.get("id")
        require(isinstance(case_id, str) and case_id, "Отсутствует ID")
        require(case_id not in indexed, f"Повтор ID {case_id}")
        indexed[case_id] = record
    return indexed


def accepted_quotes(row):
    return [row.get("quote"), *row.get("quote_alternatives", [])]


def validate_dataset(cases):
    require(30 <= len(cases) <= 50, "Ожидалось 30–50 пар")
    indexed = index_by_id(cases)
    inputs = {json.dumps(case["input"], sort_keys=True) for case in cases}
    require(len(inputs) == len(cases), "Есть повторяющиеся входы")
    counts = dict.fromkeys(USE_CASES, 0)

    for case_id, case in indexed.items():
        use_case = case["uc"]
        require(use_case in counts and case.get("source"), f"{case_id}: UC или источник")
        counts[use_case] += 1
        request = case["input"]["request"]
        resume = request["resume_text"]
        require(isinstance(resume, str) and request["vacancy_revision"], f"{case_id}: запрос")
        ids = [item["id"] for item in request["requirements"]]
        expected = case["expected"]
        status = expected["http_status"]
        require(status in (200, 422, 503), f"{case_id}: HTTP-код")

        if status != 200:
            require(expected.get("error_object") and "findings" not in expected,
                    f"{case_id}: ожидается объект ошибки")
            continue

        findings = expected["findings"]
        require(1 <= len(ids) <= 8 and len(set(ids)) == len(ids), f"{case_id}: ID требований")
        require([row["requirement_id"] for row in findings] == ids, f"{case_id}: порядок строк")
        require(expected["state"] in ("evidence_ready", "manual_review"), f"{case_id}: состояние")
        open_ids = []

        for row in findings:
            if row["status"] == "evidenced":
                require(all(isinstance(quote, str) and quote and quote in resume
                            for quote in accepted_quotes(row)), f"{case_id}: цитата")
            else:
                require(row["status"] == "needs_review" and row.get("question_example"),
                        f"{case_id}: статус строки или пример вопроса")
                open_ids.append(row["requirement_id"])

        if expected["state"] == "manual_review":
            require(expected.get("reason") and open_ids == ids, f"{case_id}: ручная проверка")
        if "question_review" in expected:
            review_ids = [row["requirement_id"] for row in expected["question_review"]]
            require(review_ids == expected["ui"]["question_ids"] == open_ids,
                    f"{case_id}: ID открытых вопросов")

    require(all(counts.values()), "Есть UC без примеров")
    for left, right in CONTROL_PAIRS:
        require(indexed[left]["expected"] == indexed[right]["expected"],
                f"Разные эталоны в контрольной паре {left}/{right}")
    return counts


def compare_finding(expected, actual, segments):
    if not isinstance(actual, dict) or any(
        actual.get(field) != expected[field] for field in ("requirement_id", "status")
    ):
        return ["другая строка или статус"]

    if expected["status"] == "needs_review":
        question = actual.get("question")
        if "evidence" in actual or not isinstance(question, str) or not question.strip() or len(question) > 350:
            return ["нужен вопрос без поля evidence"]
        return []

    evidence = actual.get("evidence")
    if not isinstance(evidence, dict) or "question" in actual:
        return ["нужно свидетельство без поля question"]

    errors = []
    quote = evidence.get("quote")
    if quote not in accepted_quotes(expected):
        errors.append("цитата отличается от эталона")

    segment_id = evidence.get("segment_id")
    segment = segments.get(segment_id) if isinstance(segment_id, str) else None
    start, end = evidence.get("start"), evidence.get("end")
    if (
        not isinstance(quote, str)
        or not isinstance(segment, str)
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(segment)
        or segment[start:end] != quote
    ):
        errors.append("цитата и смещения не подтверждены очищенным фрагментом")
    return errors


def compare_result(expected, result):
    if result is None:
        return ["нет результата"]
    if result.get("http_status") != expected["http_status"]:
        return ["другой HTTP-код"]

    errors = []
    body = result.get("body")
    if not isinstance(body, dict):
        errors.append("ожидается объект JSON в теле ответа")
    elif expected.get("error_object"):
        if "findings" in body or not all(isinstance(body.get(key), str) for key in ("code", "message")):
            errors.append("ожидается объект ошибки без карточки")
    else:
        assessment_id = body.get("assessment_id")
        if not isinstance(assessment_id, str) or not UUID_PATTERN.fullmatch(assessment_id):
            errors.append("нет UUID карточки")
        if any(body.get(key, MISSING) != expected.get(key, MISSING) for key in ("state", "reason")):
            errors.append("другое состояние или причина")
        findings = body.get("findings")
        if not isinstance(findings, list) or len(findings) != len(expected["findings"]):
            errors.append("другое количество строк")
        else:
            segments = result.get("segments")
            if not isinstance(segments, dict):
                segments = {}
            for reference, actual in zip(expected["findings"], findings):
                for error in compare_finding(reference, actual, segments):
                    errors.append(f"{reference['requirement_id']}: {error}")

    ui = result.get("ui")
    for key, value in expected.get("ui", {}).items():
        observed = ui.get(key) if isinstance(ui, dict) else None
        if type(observed) is not type(value) or observed != value:
            errors.append(f"UI: {key}")
    return errors


def evaluate(cases, results):
    indexed = index_by_id(results)
    known_ids = {case["id"] for case in cases}
    unknown_ids = [case_id for case_id in indexed if case_id not in known_ids]
    failures = []
    for case in cases:
        case_id = case["id"]
        errors = compare_result(case["expected"], indexed.get(case_id))
        if errors:
            failures.append({"id": case_id, "errors": errors})
    return {
        "total": len(cases),
        "passed": len(cases) - len(failures),
        "unknown_ids": unknown_ids,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true", help="проверить эталонный набор")
    modes.add_argument("results", type=Path, nargs="?", help="файл ответов JSONL")
    args = parser.parse_args()

    try:
        cases = read_json_lines(DATASET)
        counts = validate_dataset(cases)
        if args.check:
            print(json.dumps({"total": len(cases), "by_uc": counts}))
            return 0

        report = evaluate(cases, read_json_lines(args.results))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(report["failures"] or report["unknown_ids"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
