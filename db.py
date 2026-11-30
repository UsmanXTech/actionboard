"""SQLite persistence layer for ActionBoard (standard-library sqlite3 only)."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_db_env = os.environ.get("ACTIONBOARD_DB")
DB_PATH = Path(_db_env) if _db_env else Path(__file__).resolve().parent / "actionboard.db"

VALID_STATUSES = ("To Do", "Doing", "Done")
VALID_PRIORITIES = ("High", "Medium", "Low")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Create the tasks table if it does not already exist."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                owner TEXT,
                due_date TEXT,
                priority TEXT NOT NULL DEFAULT 'Medium'
                    CHECK (priority IN ('High', 'Medium', 'Low')),
                status TEXT NOT NULL DEFAULT 'To Do'
                    CHECK (status IN ('To Do', 'Doing', 'Done')),
                meeting_title TEXT,
                source_mode TEXT NOT NULL DEFAULT 'heuristic'
                    CHECK (source_mode IN ('gemini', 'heuristic', 'manual')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def list_tasks(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, title, owner, due_date, priority, status,
                   meeting_title, source_mode, created_at, updated_at
            FROM tasks
            ORDER BY
                CASE status
                    WHEN 'To Do' THEN 0
                    WHEN 'Doing' THEN 1
                    WHEN 'Done' THEN 2
                END,
                CASE priority
                    WHEN 'High' THEN 0
                    WHEN 'Medium' THEN 1
                    WHEN 'Low' THEN 2
                END,
                id DESC
            """
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_task(task_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, title, owner, due_date, priority, status,
                   meeting_title, source_mode, created_at, updated_at
            FROM tasks
            WHERE id = ?
            """,
            (task_id,),
        ).fetchone()
    return _row_to_dict(row) if row else None


def create_task(
    title: str,
    owner: str | None = None,
    due_date: str | None = None,
    priority: str = "Medium",
    status: str = "To Do",
    meeting_title: str | None = None,
    source_mode: str = "manual",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = _utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO tasks (
                title, owner, due_date, priority, status,
                meeting_title, source_mode, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                owner,
                due_date,
                priority,
                status,
                meeting_title,
                source_mode,
                now,
                now,
            ),
        )
        conn.commit()
        task_id = cur.lastrowid
    created = get_task(int(task_id), db_path=db_path)
    assert created is not None
    return created


def create_tasks_bulk(
    items: list[dict[str, Any]],
    meeting_title: str | None = None,
    source_mode: str = "heuristic",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Insert a batch of extracted tasks inside a single transaction."""
    if not items:
        return []
    now = _utc_now_iso()
    inserted_ids: list[int] = []
    with get_connection(db_path) as conn:
        for item in items:
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    title, owner, due_date, priority, status,
                    meeting_title, source_mode, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 'To Do', ?, ?, ?, ?)
                """,
                (
                    item["title"],
                    item.get("owner"),
                    item.get("due_date"),
                    item["priority"],
                    meeting_title,
                    source_mode,
                    now,
                    now,
                ),
            )
            inserted_ids.append(int(cur.lastrowid))
        conn.commit()
    return [t for tid in inserted_ids if (t := get_task(tid, db_path=db_path)) is not None]


def update_task(
    task_id: int,
    updates: dict[str, Any],
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    allowed = {"title", "owner", "due_date", "priority", "status", "meeting_title"}
    fields = {k: v for k, v in updates.items() if k in allowed}
    if not fields:
        return get_task(task_id, db_path=db_path)

    fields["updated_at"] = _utc_now_iso()
    assignments = ", ".join(f"{col} = ?" for col in fields)
    values = list(fields.values()) + [task_id]

    with get_connection(db_path) as conn:
        cur = conn.execute(
            f"UPDATE tasks SET {assignments} WHERE id = ?",
            values,
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_task(task_id, db_path=db_path)


def delete_task(task_id: int, db_path: Path = DB_PATH) -> bool:
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.commit()
        return cur.rowcount > 0
