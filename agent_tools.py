"""Thin public tool wrappers around ``extractor.py`` helpers.

Every tool here is a plain Python function, usable both as an ADK tool
(passed directly in ``LlmAgent(tools=[...])``) and by the deterministic
Local pipeline in ``workflow.py``. No heuristic logic lives here — each
wrapper delegates to an existing helper in ``extractor.py``. The single
exception is :func:`verify_quote_in_notes_tool`, which is new, small logic
(plan §4).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from extractor import (
    _NON_OWNER_WORDS,
    _clean_task_title,
    _detect_priority_heuristic,
    _extract_owner_heuristic,
    _is_actionable_clause,
    _parse_due_date_heuristic,
    _split_into_candidate_clauses,
    dedupe_tasks,
    validate_due_date,
    validate_priority,
    validate_tasks_payload,
)


def split_candidate_clauses_tool(notes: str) -> list[dict[str, Any]]:
    """Split notes into ``[{"speaker": str | None, "clause": str}, ...]``."""
    return [
        {"speaker": speaker, "clause": clause}
        for speaker, clause in _split_into_candidate_clauses(notes)
    ]


def detect_participants_tool(notes: str) -> list[str]:
    """Deduplicated, ordered participant names from the notes.

    Speakers seen by ``_split_into_candidate_clauses`` (header labels such
    as ``"Date"`` are already excluded there via ``_NON_OWNER_WORDS``), plus
    owners named in explicit commitment patterns, in first-seen order.
    """
    participants: list[str] = []
    for speaker, clause in _split_into_candidate_clauses(notes):
        if speaker and speaker not in _NON_OWNER_WORDS and speaker not in participants:
            participants.append(speaker)
        owner, _ = _extract_owner_heuristic(clause, speaker)
        if owner and owner not in _NON_OWNER_WORDS and owner not in participants:
            participants.append(owner)
    return participants


def is_actionable_clause_tool(clause: str) -> bool:
    """Return True when a clause looks like a concrete action item."""
    return _is_actionable_clause(clause)


def parse_due_date_tool(
    text: str, reference_date: str | None = None
) -> dict[str, Any]:
    """Extract a due date; ``reference_date`` is ISO ``YYYY-MM-DD``."""
    ref = date.fromisoformat(reference_date) if reference_date else date.today()
    due_date, remaining_text = _parse_due_date_heuristic(text, ref)
    return {"due_date": due_date, "remaining_text": remaining_text}


def extract_owner_tool(
    clause: str, speaker: str | None = None
) -> dict[str, Any]:
    """Identify the owner of a clause and the clause without the owner tag."""
    owner, remaining_text = _extract_owner_heuristic(clause, speaker)
    return {"owner": owner, "remaining_text": remaining_text}


def detect_priority_tool(text: str) -> str:
    """Return ``"High" | "Medium" | "Low"`` for a clause."""
    return _detect_priority_heuristic(text)


def clean_task_title_tool(raw_clause: str, owner: str | None = None) -> str:
    """Clean a raw clause into a concise task title."""
    return _clean_task_title(raw_clause, owner)


def validate_due_date_tool(value: str | None) -> str | None:
    """Normalise a due date to ``YYYY-MM-DD`` or ``None``.

    Raises ``ExtractionError`` on bad input.
    """
    return validate_due_date(value)


def validate_priority_tool(value: str) -> str:
    """Normalise a priority; raises ``ExtractionError`` on bad input."""
    return validate_priority(value)


def validate_tasks_payload_tool(tasks: list[dict]) -> list[dict]:
    """Validate the 4 core fields and re-attach each item's ``source_quote``.

    ``validate_tasks_payload`` rebuilds each task with only the 4 core
    fields, so the quote is captured before validation and re-attached
    after (plan §8 risk 2).
    """
    quotes = [
        item.get("source_quote") if isinstance(item, dict) else None
        for item in tasks
    ]
    validated = validate_tasks_payload(tasks)
    for task, quote in zip(validated, quotes):
        if quote:
            task["source_quote"] = quote
    return validated


def dedupe_tasks_tool(tasks: list[dict]) -> list[dict]:
    """Merge near-duplicate tasks; ``source_quote`` survives the merge."""
    return dedupe_tasks(tasks)


def _normalize_text(text: str) -> str:
    lowered = text.lower()
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return " ".join(lowered.split())


def verify_quote_in_notes_tool(quote: str, notes: str) -> bool:
    """Check a ``source_quote`` is grounded in the notes.

    Whitespace/case-normalised substring check, with a high token-overlap
    fallback (>= 80% of the quote's tokens present in the notes).
    """
    if not quote or not quote.strip():
        return False
    norm_quote = _normalize_text(quote)
    norm_notes = _normalize_text(notes)
    if not norm_quote:
        return False
    if norm_quote in norm_notes:
        return True
    quote_tokens = set(norm_quote.split())
    notes_tokens = set(norm_notes.split())
    if not quote_tokens:
        return False
    return len(quote_tokens & notes_tokens) / len(quote_tokens) >= 0.8
