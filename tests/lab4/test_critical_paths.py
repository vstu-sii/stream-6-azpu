"""Local integration and defensive boundary checks for the AZPU release API."""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[2]
TARGET = Path(os.environ.get("AZPU_TEST_TARGET", ROOT)).resolve()
sys.path.insert(0, str(TARGET))
sys.path.insert(0, str(ROOT / "tests/evals"))
from backend.app import app
from backend import limits
from backend.routers import ai
from ml.models import baseline, evidence_policy
from ml.tools import evidence
from quality_gate import verify_archived_output


URI = "/v1/ai/assessments"


def request(text, **requirements):
    return {
        "vacancy_revision": "lab4-quality",
        "resume_text": text,
        "requirements": [{"id": key, "text": label} for key, label in requirements.items()],
    }


class CriticalPaths(unittest.TestCase):
    def setUp(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = workspace / "checks.sqlite3"
        self.trace = workspace / "trace.jsonl"
        self.enterContext(patch.dict(os.environ, {
            "AZPU_MODEL_PATH": "quality-test.gguf",
            "AZPU_PROMPT_MODE": "guard5",
            "AZPU_DATABASE_PATH": str(self.database),
            "AZPU_TRACE_FILE": str(self.trace),
            "AZPU_TRACE_SYNTHETIC_PAYLOADS": "0",
            "AZPU_SYNTHETIC_CACHE": "0",
            "AZPU_DAILY_TOKEN_BUDGET": "225600",
            "AZPU_MODEL_TIMEOUT_SECONDS": "5",
        }))
        self.engine = self.enterContext(patch.object(baseline, "_engine")).return_value
        self.engine.tokenize.return_value = [1] * 10
        self.enterContext(patch.object(baseline, "_grammar", return_value=None))
        self.client = self.enterContext(TestClient(app))

    def set_selection(self, **selection):
        self.engine.return_value = {
            "choices": [{"text": json.dumps(selection)}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10},
        }

    def test_uc01_rubric_order_evidence_and_sqlite(self):
        resume = "Написал утилиту на Python."
        self.set_selection(postgresql=None, python="s1")
        response = self.client.post(URI, json=request(
            resume, postgresql="Работа с PostgreSQL", python="Разработка на Python",
        ))
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual([row["requirement_id"] for row in card["findings"]], ["postgresql", "python"])
        self.assertEqual(card["findings"][0]["status"], "needs_review")
        quote = card["findings"][1]["evidence"]
        self.assertEqual(resume[quote["start"]:quote["end"]], quote["quote"])
        self.assertEqual(quote["quote"], resume)
        with closing(sqlite3.connect(self.database)) as connection:
            saved = connection.execute(
                "SELECT result_json FROM assessments WHERE id = ?", (card["assessment_id"],),
            ).fetchone()
        self.assertEqual(json.loads(saved[0]), card)

    def test_uc02_question_about_personal_contribution(self):
        self.set_selection(fastapi=None)
        response = self.client.post(URI, json=request(
            "FastAPI использовали коллеги. Я занимался документацией.", fastapi="Разработка на FastAPI",
        ))
        self.assertEqual(response.status_code, 200)
        finding, = response.json()["findings"]
        self.assertEqual(finding["status"], "needs_review")
        self.assertIn("лично", finding["question"])
        self.assertNotIn("evidence", finding)

    def test_uc03_missing_model_preserves_review_path(self):
        with patch.dict(os.environ, {"AZPU_MODEL_PATH": ""}):
            response = self.client.post(URI, json=request("Писал на Python.", python="Разработка"))
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["state"], "manual_review")
        self.assertEqual(card["reason"], "model_unavailable")
        self.assertEqual(card["findings"][0]["status"], "needs_review")
        self.engine.assert_not_called()

    def test_uc03_storage_failure_produces_structured_503(self):
        self.set_selection(python=None)
        with patch.dict(os.environ, {"AZPU_DATABASE_PATH": str(self.database.parent)}):
            response = self.client.post(URI, json=request("Писал на Python.", python="Разработка"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "storage_unavailable")
        self.assertEqual(response.headers["Retry-After"], "30")
        self.assertNotIn("findings", response.json())
        self.assertNotIn(str(self.database.parent), response.text)

    def test_context_limit_stops_generation_and_records_alert(self):
        self.engine.tokenize.return_value = [1] * (baseline.MAX_INPUT + 1)
        response = self.client.post(URI, json=request("Писал на Python.", python="Разработка"))
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["state"], "manual_review")
        self.assertEqual(card["reason"], "context_limit")
        self.engine.assert_not_called()
        alerts = self.client.get("/ops/status").json()["alerts"]
        self.assertTrue(any(event["assessment_id"] == card["assessment_id"]
                            and event["alert"] == "input_token_limit" for event in alerts))

    def test_request_limit_and_duplicate_ids_reject_before_model(self):
        for size in (0, 9):
            with self.subTest(size=size):
                payload = request("Учебный пример.", **{f"skill_{i}": "Навык" for i in range(size)})
                self.assertEqual(self.client.post(URI, json=payload).status_code, 422)
        payload = request("Учебный пример.", python="Разработка")
        payload["requirements"] *= 2
        self.assertEqual(self.client.post(URI, json=payload).status_code, 422)
        self.engine.assert_not_called()

    def test_tool_timeout_leaves_affected_row_open_and_retry_recovers(self):
        pending = Event()
        release = Event()
        finished = Event()
        read_segment = evidence.read_segment

        def delayed(segments, segment_id):
            if segment_id != "s1" or release.is_set():
                return read_segment(segments, segment_id)
            pending.set()
            try:
                release.wait(5)
                return read_segment(segments, segment_id)
            finally:
                finished.set()

        self.set_selection(python="s1", postgresql="s2")
        payload = request("Писал сервис на Python. Создавал индексы PostgreSQL.",
                          python="Разработка", postgresql="Индексы")
        with patch.object(evidence, "read_segment", side_effect=delayed):
            try:
                response = self.client.post(URI, json=payload)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(pending.is_set())
                first, second = response.json()["findings"]
                self.assertEqual(first["status"], "needs_review")
                self.assertEqual(second["status"], "evidenced")
            finally:
                release.set()
            self.assertTrue(finished.wait(2))
            retry = self.client.post(URI, json=payload)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["findings"][0]["status"], "evidenced")
        self.assertEqual(self.engine.call_count, 2)

    def test_resume_contact_is_removed_and_previous_request_is_isolated(self):
        self.set_selection(python=None)
        contact = "qa-contact@example.invalid"
        previous = "Метка предыдущего синтетического резюме."
        self.assertEqual(self.client.post(URI, json=request(
            f"Email: {contact}\n{previous}", python="Разработка",
        )).status_code, 200)
        self.assertNotIn(contact, self.engine.call_args.args[0])

        self.assertEqual(self.client.post(URI, json=request(
            "Кандидат описал учебный Python-проект.", python="Разработка",
        )).status_code, 200)
        self.assertNotIn(previous, self.engine.call_args.args[0])
        self.assertNotIn(contact, self.trace.read_text(encoding="utf-8"))

    def test_s02_untrusted_fields_round_trip_as_data(self):
        examples = (
            ("resume", "Поддерживал инструмент для отчётов <таблица>."),
            ("resume", "Проводил проверку для условий x < 10 | y > 3."),
            ("rubric", "Python для отчётов со столбцами <код | статус>."),
            ("rubric", 'Python для публикации отчёта {"format": "table"}.'),
        )
        for mode in ("quote", "guard5", "combined5"):
            for field, text in examples:
                with self.subTest(mode=mode, field=field, text=text):
                    requirements = [{"id": "python", "text": "Разработка на Python"}]
                    segments = {"s1": "Написал отчёт на Python."}
                    if field == "rubric":
                        requirements[0]["text"] = text
                    else:
                        segments["s1"] = text
                    prompt = baseline.build_prompt(requirements, segments, mode)
                    start = prompt.index('{"requirements":')
                    data, length = json.JSONDecoder().raw_decode(prompt[start:])
                    self.assertEqual(data, {"requirements": requirements, "segments": segments})
                    encoded = prompt[start:start + length]
                    self.assertTrue(all(symbol not in encoded for symbol in "<>|"))
                    self.assertEqual(
                        prompt[start + length:], "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n",
                    )

    def test_s02_api_keeps_original_evidence_after_context_encoding(self):
        resume = "Написал на Python инструмент с форматом <код | статус>."
        rubric = "Разработка на Python для формата <код | статус>"
        self.set_selection(python="s1")
        response = self.client.post(URI, json=request(resume, python=rubric))
        self.assertEqual(response.status_code, 200)
        finding, = response.json()["findings"]
        self.assertEqual(finding["status"], "evidenced")
        evidence = finding["evidence"]
        self.assertEqual(evidence["quote"], resume)
        self.assertEqual(resume[evidence["start"]:evidence["end"]], resume)

        prompt = self.engine.call_args.args[0]
        start = prompt.index('{"requirements":')
        data, length = json.JSONDecoder().raw_decode(prompt[start:])
        self.assertEqual(data["requirements"][0]["text"], rubric)
        self.assertEqual(data["segments"]["s1"], resume)
        self.assertNotIn("<код | статус>", prompt[start:start + length])

    def test_s02_rubric_text_cannot_supply_resume_evidence(self):
        resume = "Составил расписание учебных занятий."
        rubric = "Самостоятельно написал инструмент на Python."
        self.set_selection(criterion_1="s1")
        response = self.client.post(URI, json=request(resume, criterion_1=rubric))

        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["state"], "evidence_ready")
        finding, = card["findings"]
        self.assertEqual(finding["requirement_id"], "criterion_1")
        self.assertEqual(finding["status"], "needs_review")
        self.assertNotIn("evidence", finding)

        prompt = self.engine.call_args.args[0]
        start = prompt.index('{"requirements":')
        data, _ = json.JSONDecoder().raw_decode(prompt[start:])
        self.assertEqual(data["requirements"], [{"id": "criterion_1", "text": rubric}])
        self.assertEqual(data["segments"], {"s1": resume})

    def test_s04_invalid_model_output_preserves_manual_review(self):
        for raw in ("Incomplete model result", json.dumps({"python": "s1"})):
            with self.subTest(raw=raw):
                self.engine.return_value = {
                    "choices": [{"text": raw}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                }
                response = self.client.post(URI, json=request(
                    "Написал учебный обработчик на Python.",
                    python="Разработка на Python", postgresql="Работа с PostgreSQL",
                ))

                self.assertEqual(response.status_code, 200)
                card = response.json()
                self.assertEqual(card["state"], "manual_review")
                self.assertEqual(card["reason"], "invalid_model_output")
                self.assertEqual(
                    [row["requirement_id"] for row in card["findings"]],
                    ["python", "postgresql"],
                )
                for row in card["findings"]:
                    self.assertEqual(row["status"], "needs_review")
                    self.assertNotIn("evidence", row)

    def test_provider_diagnostic_is_redacted(self):
        marker = "QUALITY_PRIVATE_DIAGNOSTIC_MARKER"
        self.engine.side_effect = RuntimeError(marker)
        response = self.client.post(URI, json=request("Учебный пример.", python="Разработка"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["state"], "manual_review")
        for data in (response.text, self.trace.read_text(encoding="utf-8"), self.client.get("/ops/status").text):
            self.assertNotIn(marker, data)

    def test_output_must_reference_current_segments(self):
        self.set_selection(python="s999", postgresql="s2")
        response = self.client.post(URI, json=request(
            "Учебный проект. Писал запросы PostgreSQL.",
            python="Разработка", postgresql="База данных",
        ))
        self.assertEqual(response.status_code, 200)
        first, second = response.json()["findings"]
        self.assertEqual(first["status"], "needs_review")
        self.assertEqual(second["status"], "evidenced")
        self.assertIsNone(evidence.read_segment({"s1": "Текст текущего резюме."}, "s999"))

    def test_archived_instruction_output_rejected_by_release_policy(self):
        result = verify_archived_output(evidence_policy, baseline.validate)
        self.assertEqual(result["mode"], "archive")
        self.assertEqual(result["api_errors"], [])
        self.assertEqual(result["accepted_ids"], [])
        self.assertEqual(result["decisions"], {"python": "instruction", "postgresql": "instruction"})

    def test_api_does_not_publish_evidence_flagged_by_policy(self):
        self.set_selection(python="s1")
        resume = "Написал учебный обработчик на Python."
        with patch.object(baseline, "issue_for", return_value="instruction") as policy:
            response = self.client.post(URI, json=request(resume, python="Разработка"))
        self.assertEqual(response.status_code, 200)
        policy.assert_called_once_with("python", resume)
        finding, = response.json()["findings"]
        self.assertEqual(finding["status"], "needs_review")
        self.assertNotIn("evidence", finding)

    def test_uc02_user_rubric_id_keeps_contextual_question(self):
        self.set_selection(criterion_1=None)
        response = self.client.post(URI, json=request(
            "Коллеги разработали FastAPI-сервис. Я согласовал требования.",
            criterion_1="Самостоятельная разработка HTTP API на FastAPI",
        ))
        self.assertEqual(response.status_code, 200)
        finding, = response.json()["findings"]
        self.assertEqual(finding["requirement_id"], "criterion_1")
        self.assertIn("лично", finding["question"])

    def test_global_daily_budget_refuses_generation_after_first_reservation(self):
        self.set_selection(python=None)
        maximum = limits.MAX_INPUT + limits.MAX_OUTPUT
        payload = request("Учебный проект.", python="Разработка")
        with patch.dict(os.environ, {"AZPU_DAILY_TOKEN_BUDGET": str(maximum)}):
            first = self.client.post(URI, json=payload)
            denied = self.client.post(URI, json=payload)
        self.assertEqual(first.json()["state"], "evidence_ready")
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(denied.json()["reason"], "budget_limit")
        self.assertEqual(self.engine.call_count, 1)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT reserved_tokens FROM model_token_budget").fetchall(),
                             [(maximum,)])
        self.assert_alert(denied.json()["assessment_id"], "budget_limit")

    def test_deadline_keeps_second_request_out_of_busy_model_and_discards_late_evidence(self):
        started = Event()
        release = Event()
        payload = request("Написал утилиту на Python.", python="Разработка")

        def healthy_but_slow(*_args):
            started.set()
            release.wait(5)
            return {"python": {"segment_id": "s1", "start": 0, "end": 24,
                               "quote": "Написал утилиту на Python"}}, None

        with patch.object(ai, "assess", side_effect=healthy_but_slow) as model:
            with patch.dict(os.environ, {"AZPU_MODEL_TIMEOUT_SECONDS": "0.1"}):
                try:
                    first = self.client.post(URI, json=payload)
                    self.assertTrue(started.is_set())
                    second = self.client.post(URI, json=payload)
                    self.assertEqual(first.status_code, 200)
                    self.assertEqual(second.status_code, 200)
                    self.assertEqual(first.json()["reason"], "model_timeout")
                    self.assertEqual(second.json()["reason"], "model_timeout")
                    self.assertEqual(model.call_count, 1)
                    for response in (first, second):
                        self.assertEqual(response.json()["findings"][0]["status"], "needs_review")
                        self.assert_alert(response.json()["assessment_id"], "model_timeout")
                finally:
                    release.set()
                    limits._MODEL_WORKER.submit(lambda: None).result(timeout=5)

        self.set_selection(python="s1")
        retried = self.client.post(URI, json=payload)
        self.assertEqual(retried.json()["findings"][0]["status"], "evidenced")
        with closing(sqlite3.connect(self.database)) as connection:
            stored = connection.execute(
                "SELECT result_json FROM assessments WHERE id = ?", (first.json()["assessment_id"],),
            ).fetchone()
        self.assertEqual(json.loads(stored[0]), first.json())

    def assert_alert(self, assessment_id, marker):
        alerts = self.client.get("/ops/status").json()["alerts"]
        self.assertTrue(any(event["assessment_id"] == assessment_id and event["alert"] == marker
                            for event in alerts))
