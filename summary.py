"""Markdown summary generator for ActionBoard."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from db import VALID_STATUSES


def generate_markdown_summary(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a clean Markdown summary grouped by Kanban column."""
    grouped: dict[str, list[dict[str, Any]]] = {status: [] for status in VALID_STATUSES}
    for task in tasks:
        status = task.get("status", "To Do")
        if status not in grouped:
            status = "To Do"
        grouped[status].append(task)

    counts = {status: len(items) for status, items in grouped.items()}
    total = len(tasks)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# ActionBoard Summary",
        "",
        f"_Generated {generated_at} · {total} total task{'s' if total != 1 else ''} "
        f"({counts['To Do']} To Do, {counts['Doing']} Doing, {counts['Done']} Done)_",
        "",
    ]

    if total == 0:
        lines.append("No tasks on the board yet. Paste meeting notes or add a task to get started.")
        return {"markdown": "\n".join(lines), "counts": counts, "total": total}

    for status in VALID_STATUSES:
        items = grouped[status]
        lines.append(f"## {status} ({len(items)})")
        lines.append("")
        if not items:
            lines.append("_No tasks in this column._")
            lines.append("")
            continue

        checkbox = "x" if status == "Done" else " "
        for task in items:
            meta: list[str] = [f"Priority: {task['priority']}"]
            if task.get("owner"):
                meta.append(f"Owner: {task['owner']}")
            if task.get("due_date"):
                meta.append(f"Due: {task['due_date']}")
            if task.get("meeting_title"):
                meta.append(f"Meeting: {task['meeting_title']}")
            lines.append(f"- [{checkbox}] **{task['title']}** — {' · '.join(meta)}")
        lines.append("")

    return {
        "markdown": "\n".join(lines).rstrip() + "\n",
        "counts": counts,
        "total": total,
    }
