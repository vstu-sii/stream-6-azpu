import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def database_path():
    database = Path(os.getenv("AZPU_DATABASE_PATH", ".azpu/assessments.sqlite3"))
    database.parent.mkdir(parents=True, exist_ok=True)
    return database


def reserve_model_tokens(tokens, daily_limit):
    day = datetime.now(timezone.utc).date().isoformat()
    with closing(sqlite3.connect(database_path())) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS model_token_budget (
                day TEXT PRIMARY KEY,
                reserved_tokens INTEGER NOT NULL
            )
        """)
        result = connection.execute("""
            INSERT INTO model_token_budget (day, reserved_tokens)
            SELECT ?, ? WHERE ? <= ?
            ON CONFLICT(day) DO UPDATE SET
                reserved_tokens = model_token_budget.reserved_tokens + excluded.reserved_tokens
            WHERE model_token_budget.reserved_tokens + excluded.reserved_tokens <= ?
        """, (day, tokens, tokens, daily_limit, daily_limit))
        return result.rowcount == 1


def save_assessment(result: dict) -> None:
    database = database_path()
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS assessments (
                id TEXT PRIMARY KEY,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute(
            "INSERT INTO assessments (id, result_json) VALUES (?, ?)",
            (result["assessment_id"], json.dumps(result, ensure_ascii=False)),
        )
