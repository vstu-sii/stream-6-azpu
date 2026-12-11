"""Verify that inference and trace failures preserve the assessment contract."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app import app
from ml.models import baseline


class ModelFallbackTest(unittest.TestCase):
    def test_api_handles_invalid_inference_and_unwritable_trace(self):
        requests = {
            "vacancy_revision": "demo-v1",
            "requirements": [{"id": "python", "text": "Практический опыт Python"}],
            "resume_text": "Писал сервис на Python.",
        }
        broken_replies = [
            {"choices": []},
            {"choices": [{"text": None}], "usage": {"completion_tokens": 0}},
            {"choices": [{"text": ""}], "usage": {"completion_tokens": 0}},
        ]
        valid_reply = {
            "choices": [{"text": '{"python":"s1"}'}],
            "usage": {"completion_tokens": 9},
        }
        engine = Mock(side_effect=[*broken_replies, valid_reply])
        engine.tokenize.return_value = [1, 2, 3]
        with tempfile.TemporaryDirectory() as directory:
            settings = {
                "AZPU_MODEL_PATH": "test.gguf",
                "AZPU_PROMPT_MODE": "guard5",
                "AZPU_SYNTHETIC_CACHE": "0",
                "AZPU_DATABASE_PATH": str(Path(directory) / "assessments.sqlite3"),
                "AZPU_TRACE_FILE": directory,
            }
            with (patch.dict(os.environ, settings),
                  patch.object(baseline, "_engine", return_value=engine),
                  patch.object(baseline, "_grammar", return_value=None),
                  TestClient(app) as client):
                for reply in broken_replies:
                    with self.subTest(reply=reply):
                        response = client.post("/v1/ai/assessments", json=requests)
                        self.assertEqual(response.status_code, 200)
                        result = response.json()
                        self.assertEqual(result["state"], "manual_review")
                        self.assertEqual(result["reason"], "invalid_model_output")
                        self.assertEqual(result["findings"][0]["status"], "needs_review")
                        self.assertTrue(result["findings"][0]["question"])

                response = client.post("/v1/ai/assessments", json=requests)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["findings"][0]["status"], "evidenced")
                self.assertEqual(engine.call_args.args[0], [1, 2, 3])
                self.assertEqual(engine.tokenize.call_count, engine.call_count)
