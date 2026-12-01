"""Shared fixtures for ActionBoard tests.

DB isolation note: db.py binds DB_PATH as a default argument at def time, so
monkeypatching db.DB_PATH alone does NOT redirect the db functions. Every db
function goes through db.get_connection, so patching that one name redirects
all persistence (including init_db run by the app lifespan) to a fresh tmp
SQLite file per test.
"""

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
from app import app  # noqa: E402

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture(autouse=True)
def _force_heuristic_mode(monkeypatch):
    """Never hit Gemini in tests: force the transparent heuristic extractor.

    ADK's google-genai client reads GOOGLE_API_KEY first and GEMINI_API_KEY
    second, so BOTH must be absent or the suite could silently flip into
    AI mode (plan §2.5 / §8 risk 11).
    """
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture()
def tmp_db_path(tmp_path, monkeypatch):
    db_file = tmp_path / "actionboard-test.db"

    def fake_get_connection(db_path=db.DB_PATH):
        conn = sqlite3.connect(str(db_file))
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(db, "get_connection", fake_get_connection)
    return db_file


@pytest.fixture()
def client(tmp_db_path):
    """TestClient with lifespan (init_db runs against the tmp DB)."""
    with TestClient(app) as test_client:
        yield test_client


def sample_text(name: str) -> str:
    return (SAMPLES_DIR / name).read_text(encoding="utf-8")


def create_task_via_api(client, **overrides):
    payload = {
        "title": "Write the launch recap",
        "owner": "Alex",
        "due_date": "2026-12-04",
        "priority": "Medium",
    }
    payload.update(overrides)
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()
