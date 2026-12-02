#!/usr/bin/env bash
set -euo pipefail

project="lab5-failure-$RANDOM"
trap 'docker compose -p "$project" down -v' EXIT

run_case() {
    docker compose -p "$project" run --rm --no-deps -T -e "$1" app python - "$2" <<'PY'
import os
import sqlite3
import sys

from fastapi.testclient import TestClient

from backend.app import app

with TestClient(app) as client:
    result = client.post("/v1/ai/assessments", json={
        "vacancy_revision": "lab5-failure",
        "requirements": [{"id": "python", "text": "Python"}],
        "resume_text": "I developed a service in Python.",
    })
    if sys.argv[1] == "model":
        assert result.status_code == 200, result.text
        payload = result.json()
        assert payload["state"] == "manual_review", payload
        assert payload["reason"] == "model_unavailable", payload
        with sqlite3.connect(os.environ["AZPU_DATABASE_PATH"]) as db:
            assert db.execute("SELECT id FROM assessments WHERE id = ?", (payload["assessment_id"],)).fetchone()
        print("model: HTTP 200 manual_review/model_unavailable; fallback saved")
    else:
        assert result.status_code == 503, result.text
        assert result.json()["code"] == "storage_unavailable", result.text
        assert result.headers["Retry-After"] == "30", result.headers
        print("database: HTTP 503 storage_unavailable; Retry-After: 30")
    assert client.get("/healthz").status_code == 200
PY
}

run_case AZPU_MODEL_PATH=/missing/model.gguf model
run_case AZPU_DATABASE_PATH=/dev/null/assessments.sqlite3 database
