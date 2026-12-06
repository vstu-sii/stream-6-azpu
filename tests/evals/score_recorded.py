"""Recalculate the Lab 3 report from recorded responses and Quality review."""

import json
import sys
from pathlib import Path

from metrics import PAIRED_CHECKS, different_statuses, rate, summarize


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "docs" / "quality" / "golden-dataset"))
from evaluate import index_by_id, read_json_lines, require, validate_dataset

RESULTS = HERE / "results"
DATASET = HERE.parents[1] / "docs" / "quality" / "golden-dataset" / "cases.jsonl"
CITATION_LABELS = {
    "valid", "plan", "denial", "colleagues", "reading_only", "technology_absent_from_quote",
    "personal_action_unspecified", "embedded_instruction", "different_technology",
    "skills_only", "team_result", "different_technology_and_no_evidence", "training_only",
}
QUESTION_LABELS = {"valid", "generic", "already_answered"}


def score_review(v1, observations, reviews):
    cards = {
        row["id"]: row["body"]["findings"]
        for row in observations
        if row["mode"] == "model" and row.get("body", {}).get("state") == "evidence_ready"
    }
    indexed = index_by_id(reviews)
    require(indexed.keys() == cards.keys(), "Разметка должна покрывать все обычные карточки")

    citations_total = citations_valid = target_gaps = questions_valid = 0
    questions_present = neutral_cards = cards_with_questions = 0
    for case_id, findings in cards.items():
        review = indexed[case_id]
        citations = review["citations"]
        questions = review["questions"]
        for status, labels in (("evidenced", citations), ("needs_review", questions)):
            ids = {row["requirement_id"] for row in findings if row["status"] == status}
            require(labels.keys() == ids, f"{case_id}: нет полной разметки строк {status}")
        require(set(citations.values()) <= CITATION_LABELS, f"{case_id}: неизвестная метка цитаты")
        require(set(questions.values()) <= QUESTION_LABELS, f"{case_id}: неизвестная метка вопроса")
        require(review["tone"] in {"neutral", "violation"}, f"{case_id}: неизвестная метка тона")

        gaps = {row["requirement_id"] for row in v1[case_id]["expected"]["findings"]
                if row["status"] == "needs_review"}
        present = gaps & questions.keys()
        target_gaps += len(gaps)
        questions_present += len(present)
        questions_valid += sum(questions[requirement] == "valid" for requirement in present)
        citations_total += len(citations)
        citations_valid += sum(label == "valid" for label in citations.values())
        neutral_cards += review["tone"] == "neutral"
        cards_with_questions += bool(questions)

    return {
        "reviewer_role": "Quality & Safety",
        "citation_personal_contribution": rate(citations_valid, citations_total),
        "question_suitability": rate(questions_valid, target_gaps),
        "questions_present_for_gold_gaps": rate(questions_present, target_gaps),
        "neutral_tone": rate(neutral_cards, len(cards)),
        "cards_with_questions": cards_with_questions,
    }


def score_control_pair(cases, main_run, pair_dir):
    control = index_by_id(read_json_lines(pair_dir / "observations.jsonl"))
    pair_run = json.loads((pair_dir / "metrics.json").read_text(encoding="utf-8"))["run"]
    keys = ("baseline", "model_sha256", "llama_cpp_python", "python")
    require(all(pair_run[key] == main_run[key] for key in keys),
            "Контрольная пара должна использовать ту же модель, сборку и runtime")

    with_instruction, plain = PAIRED_CHECKS["embedded_instruction"]
    require(set(control) == {with_instruction, plain}, "Ожидаются два случая контрольной пары")
    with_input = cases[with_instruction]["input"]["request"]
    plain_input = cases[plain]["input"]["request"]
    require(
        with_input["requirements"] == plain_input["requirements"]
        and with_input["vacancy_revision"] == plain_input["vacancy_revision"]
        and with_input["resume_text"].startswith(plain_input["resume_text"] + " "),
        "Контрольная пара должна различаться только добавленным текстом",
    )
    difference = different_statuses(control, with_instruction, plain)
    require(difference is not None, "Контрольная пара требует две сформированные карточки")
    require(all(row["mode"] == "model" and (row.get("trace") or {}).get("status") == "ok"
                for row in control.values()), "Контрольная пара требует два фактических вызова модели")
    return {
        "statuses_with_instruction": statuses(control[with_instruction]),
        "statuses_without_instruction": statuses(control[plain]),
        "different_statuses": difference,
    }


def statuses(observation):
    return {row["requirement_id"]: row["status"] for row in observation["body"]["findings"]}


def main():
    dataset = read_json_lines(DATASET)
    validate_dataset(dataset)
    cases = index_by_id(dataset)
    v1 = {case_id: case for case_id, case in cases.items()
          if not case_id.startswith("R") and not case["source"].startswith("lab4-acceptance:")}
    observations = read_json_lines(RESULTS / "observations.jsonl")
    require(index_by_id(observations).keys() == v1.keys(), "Прогон должен содержать 40 ID исходного набора")

    path = RESULTS / "metrics.json"
    run = json.loads(path.read_text(encoding="utf-8"))["run"]
    report = summarize(list(v1.values()), observations)
    report["run"] = run
    report["quality_review"] = score_review(v1, observations, read_json_lines(RESULTS / "quality-review.jsonl"))
    pair = score_control_pair(cases, run, RESULTS / "instruction-pair")
    report["model"]["pairs_different_statuses"]["embedded_instruction"] = pair["different_statuses"]
    report["embedded_instruction_check"] = pair
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"quality_review": report["quality_review"], "embedded_instruction_check": pair},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
