"""Local heuristic extraction agent for ActionBoard.

AI mode is handled by the ADK pipeline (``workflow.py`` /
``agent_runtime.py``); this module keeps the deterministic local
heuristic extractor plus the shared validation/dedupe helpers used by
both modes. When neither GOOGLE_API_KEY nor GEMINI_API_KEY is set, the
transparent local heuristic extractor runs.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from typing import Any

VALID_PRIORITIES = {"High", "Medium", "Low"}

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

# Common non-person capitalized words that shouldn't be mistaken for owners.
_NON_OWNER_WORDS = {
    "Action", "After", "Agenda", "Also", "And", "Any", "Asap", "Attendees",
    "Before", "Build", "By", "Can", "Check", "Create", "Date", "Dec",
    "December", "Deploy", "Draft", "Due", "End", "Eod", "Eow", "Everyone",
    "Finalize", "Fix", "For", "Friday", "High", "However", "Important",
    "In", "Item", "Jan", "January", "Location", "Low", "Make", "Medium",
    "Meeting", "Monday", "Next", "No", "Nobody", "Notes", "Nov",
    "November", "Ok", "On", "Owner", "Participants", "Please", "Prepare",
    "Priority", "Review", "Saturday", "Schedule", "Send", "Share",
    "Somebody", "Someone", "Status", "Subject", "Summary", "Sunday",
    "Team", "Test", "Thanks", "The", "Then", "This", "Thursday", "Time",
    "Title", "Today", "Todo", "Tomorrow", "Topic", "Tuesday", "Update",
    "Urgent", "Wait", "We", "Wednesday", "Week", "When", "You",
}

_ACTION_VERBS = (
    "audit", "build", "check", "clean", "complete", "confirm", "coordinate",
    "create", "draft", "deploy", "document", "email", "escalate", "export",
    "file", "finalize", "fix", "follow up", "follow-up", "investigate",
    "launch", "migrate", "notify", "organize", "ping", "post", "prepare",
    "publish", "reach out", "refactor", "report", "review", "run", "schedule",
    "send", "set up", "setup", "share", "ship", "submit", "sync", "test",
    "triage", "update", "upload", "verify", "write",
)

_HIGH_PRIORITY_TERMS = (
    "urgent", "asap", "critical", "blocker", "blocking", "high priority",
    "high-priority", "p0", "p1", "immediately", "eod", "end of day",
    "today", "crucial", "must happen", "top priority", "showstopper",
)

_LOW_PRIORITY_TERMS = (
    "low priority", "low-priority", "whenever", "nice to have", "nice-to-have",
    "eventually", "minor", "backlog", "if time", "no rush", "p3", "later",
)


class ExtractionError(RuntimeError):
    """Raised when the extraction agent cannot complete or validate output."""


def get_active_mode() -> str:
    """Return 'gemini' when GOOGLE_API_KEY or GEMINI_API_KEY is set.

    GOOGLE_API_KEY is the primary key; GEMINI_API_KEY is accepted as a
    fallback alias (ADK's google-genai client prefers GOOGLE_API_KEY when
    both are set). Otherwise return 'heuristic'.
    """
    if os.environ.get("GOOGLE_API_KEY", "").strip():
        return "gemini"
    return "gemini" if os.environ.get("GEMINI_API_KEY", "").strip() else "heuristic"


def validate_due_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ExtractionError(f"Invalid due_date type: {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ExtractionError(
            f"due_date must be YYYY-MM-DD or null, got {value!r}"
        ) from exc
    return parsed.isoformat()


def validate_priority(value: Any) -> str:
    if not isinstance(value, str):
        raise ExtractionError(f"priority must be a string, got {type(value).__name__}")
    normalized = value.strip().capitalize()
    if normalized not in VALID_PRIORITIES:
        raise ExtractionError(
            f"priority must be High, Medium, or Low, got {value!r}"
        )
    return normalized


def validate_tasks_payload(payload: Any) -> list[dict[str, Any]]:
    """Strictly validate the JSON array returned by the extraction agent."""
    if not isinstance(payload, list):
        raise ExtractionError("Extraction output must be a JSON array of tasks.")

    validated: list[dict[str, Any]] = []
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ExtractionError(f"Task at index {idx} must be a JSON object.")

        raw_title = item.get("title")
        if not isinstance(raw_title, str) or not raw_title.strip():
            raise ExtractionError(f"Task at index {idx} is missing a non-empty 'title'.")
        title = " ".join(raw_title.strip().split())

        raw_owner = item.get("owner")
        if raw_owner is None:
            owner = None
        elif isinstance(raw_owner, str):
            owner = " ".join(raw_owner.strip().split()) or None
        else:
            raise ExtractionError(f"Task at index {idx} has non-string 'owner'.")

        due_date = validate_due_date(item.get("due_date"))
        priority = validate_priority(item.get("priority"))

        validated.append(
            {
                "title": title,
                "owner": owner,
                "due_date": due_date,
                "priority": priority,
            }
        )
    return validated


def _parse_due_date_heuristic(text: str, today: date) -> tuple[str | None, str]:
    """Extract a due date from text and return (YYYY-MM-DD | None, text_without_date_phrase)."""
    lowered = text.lower()

    # 1. Explicit ISO date: 2026-12-10
    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if iso_match:
        try:
            d = datetime.strptime(iso_match.group(1), "%Y-%m-%d").date()
            cleaned = re.sub(
                r"\b(?:by|before|on|due)?\s*" + re.escape(iso_match.group(1)) + r"\b",
                "",
                text,
                flags=re.IGNORECASE,
            )
            return d.isoformat(), cleaned
        except ValueError:
            pass

    # 2. Month + day: "Dec 3", "December 12th"
    month_pattern = (
        r"\b(?:(?:by|before|on|due|for)\s+)?("
        + "|".join(_MONTH_MAP.keys())
        + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?\b"
    )
    m_match = re.search(month_pattern, lowered)
    if m_match:
        month = _MONTH_MAP[m_match.group(1)]
        day = int(m_match.group(2))
        year = int(m_match.group(3)) if m_match.group(3) else today.year
        try:
            candidate = date(year, month, day)
            # If no explicit year and date already passed more than 30 days ago, assume next year.
            if not m_match.group(3) and (today - candidate).days > 30:
                candidate = date(year + 1, month, day)
            cleaned = text[: m_match.start()] + text[m_match.end() :]
            return candidate.isoformat(), cleaned
        except ValueError:
            pass

    # 3. Numeric slash date: "12/4" or "12/04/2026"
    slash_match = re.search(
        r"\b(?:(?:by|before|on|due)\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b",
        lowered,
    )
    if slash_match:
        month = int(slash_match.group(1))
        day = int(slash_match.group(2))
        raw_year = slash_match.group(3)
        if raw_year:
            year = int(raw_year) + 2000 if len(raw_year) == 2 else int(raw_year)
        else:
            year = today.year
        try:
            candidate = date(year, month, day)
            cleaned = text[: slash_match.start()] + text[slash_match.end() :]
            return candidate.isoformat(), cleaned
        except ValueError:
            pass

    # 4. Relative phrases: today / EOD / tomorrow / end of week / next week
    if re.search(r"\b(?:today|eod|end of (?:the )?day)\b", lowered):
        cleaned = re.sub(
            r"\b(?:by|before|at)?\s*(?:today|eod|end of (?:the )?day)\b",
            "",
            text,
            flags=re.IGNORECASE,
        )
        return today.isoformat(), cleaned

    if re.search(r"\btomorrow\b", lowered):
        cleaned = re.sub(r"\b(?:by|before|on)?\s*tomorrow\b", "", text, flags=re.IGNORECASE)
        return (today + timedelta(days=1)).isoformat(), cleaned

    if re.search(r"\b(?:end of (?:the )?week|eow)\b", lowered):
        days_until_friday = (4 - today.weekday()) % 7
        target = today + timedelta(days=days_until_friday)
        cleaned = re.sub(
            r"\b(?:by|before|at)?\s*(?:end of (?:the )?week|eow)\b",
            "",
            text,
            flags=re.IGNORECASE,
        )
        return target.isoformat(), cleaned

    # 5. Relative weekday: "by Friday", "next Monday", "on Wednesday"
    weekday_pattern = (
        r"\b(?:(by|before|on|this|next)\s+)?("
        + "|".join(_WEEKDAY_MAP.keys())
        + r")\b"
    )
    w_match = re.search(weekday_pattern, lowered)
    if w_match:
        modifier = (w_match.group(1) or "").lower()
        target_wd = _WEEKDAY_MAP[w_match.group(2)]
        days_ahead = (target_wd - today.weekday()) % 7
        if modifier == "next":
            # Next week's occurrence if already earlier/same or within current week
            if days_ahead == 0:
                days_ahead = 7
            elif target_wd <= today.weekday() or days_ahead < 7:
                # For "next Monday" on a Monday/Tuesday/etc., pick next calendar week's day
                days_until_next_monday = (7 - today.weekday()) % 7 or 7
                days_ahead = days_until_next_monday + target_wd
        elif days_ahead == 0 and modifier in {"by", "before"}:
            days_ahead = 0
        elif days_ahead == 0:
            days_ahead = 7
        target = today + timedelta(days=days_ahead)
        cleaned = text[: w_match.start()] + text[w_match.end() :]
        return target.isoformat(), cleaned

    if re.search(r"\bnext week\b", lowered):
        days_until_next_monday = (7 - today.weekday()) % 7 or 7
        cleaned = re.sub(r"\b(?:by|sometime)?\s*next week\b", "", text, flags=re.IGNORECASE)
        return (today + timedelta(days=days_until_next_monday)).isoformat(), cleaned

    return None, text


def _extract_owner_heuristic(clause: str, speaker: str | None) -> tuple[str | None, str]:
    """Identify an owner from explicit tags, subject-verb patterns, or first-person speaker."""
    # Explicit "Owner: Alex" or "assigned to Priya" or "@Jordan"
    explicit = re.search(
        r"\b(?:owner|assigned to|assignee)\s*[:\-]?\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b",
        clause,
    )
    if explicit and explicit.group(1) not in _NON_OWNER_WORDS:
        owner = explicit.group(1)
        cleaned = clause[: explicit.start()] + clause[explicit.end() :]
        return owner, cleaned

    mention = re.search(r"@([A-Za-z][A-Za-z0-9_-]{1,24})\b", clause)
    if mention:
        owner = mention.group(1).capitalize()
        cleaned = clause[: mention.start()] + clause[mention.end() :]
        return owner, cleaned

    # First-person speaker commitment: "Alex: I'll send ..."
    if speaker and re.search(r"\b(?:i'll|i will|i can|i need to|i'm going to|i should)\b", clause, re.IGNORECASE):
        return speaker, clause

    # Named commitment: "Priya will ...", "Sam needs to ...", "Jordan should ..."
    named_modal = re.search(
        r"\b([A-Z][a-z]{1,20})\s+(?:will|needs to|need to|should|must|has to|have to|is going to|'ll)\b",
        clause,
    )
    if named_modal and named_modal.group(1) not in _NON_OWNER_WORDS:
        return named_modal.group(1), clause

    # "for Alex to <verb>"
    for_pattern = re.search(r"\bfor\s+([A-Z][a-z]{1,20})\s+to\b", clause)
    if for_pattern and for_pattern.group(1) not in _NON_OWNER_WORDS:
        return for_pattern.group(1), clause

    return None, clause


def _detect_priority_heuristic(text: str) -> str:
    lowered = text.lower()
    if any(term in lowered for term in _HIGH_PRIORITY_TERMS):
        return "High"
    if any(term in lowered for term in _LOW_PRIORITY_TERMS):
        return "Low"
    return "Medium"


def _is_actionable_clause(clause: str) -> bool:
    lowered = clause.lower().strip()
    if len(lowered) < 8:
        return False

    # Filter out pure acknowledgments and meta-commentary that aren't tasks
    if re.match(
        r"^(?:will do\b|sounds good[.!]?$|got it\b|doesn'?t need an owner\b|no specific owner\b|"
        r"can we make sure that gets done\b|can you handle\b)",
        lowered,
    ):
        return False

    # Skip questions unless they assign a concrete verb phrase with an object
    if lowered.endswith("?"):
        return False

    if re.search(
        r"\b(?:todo|action item|action|will|needs? to|should|must|have to|has to|going to|'ll|"
        r"please|make sure|assigned to)\b",
        lowered,
    ):
        return True

    # Starts with an action verb (common in bulleted notes)
    first_two = " ".join(lowered.split()[:2])
    if any(lowered.startswith(v + " ") or first_two.startswith(v) for v in _ACTION_VERBS):
        return True

    return False


def _clean_task_title(raw_clause: str, owner: str | None) -> str:
    text = raw_clause.strip()
    # Remove bullet/checkbox prefixes and leading action labels
    text = re.sub(r"^(?:[-*•]+|\[\s*\]|\[x\]|\d+[.)])\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:todo|action item|action)\s*[:\-]\s*", "", text, flags=re.IGNORECASE)
    # If an owner commitment follows introductory prose ("..., so Priya will <task>"), focus on the action
    if owner:
        pivot = re.search(
            rf"\b{re.escape(owner)}\s+(?:will|needs? to|should|must|has to|have to|is going to|'ll)\s+(.+)$",
            text,
            flags=re.IGNORECASE,
        )
        if pivot:
            text = pivot.group(1)
    else:
        anon_pivot = re.search(
            r"\b(?:someone|somebody)\s+(?:will|needs? to|should|must|has to|have to)\s+(.+)$",
            text,
            flags=re.IGNORECASE,
        )
        if anon_pivot:
            text = anon_pivot.group(1)

    # Strip conversational filler prefixes (word-boundary safe)
    text = re.sub(
        r"^(?:(?:yeah|so|also|oh|wait|btw|anyway|basically|fine|sounds good|definitely|sure thing|last minor item|first up|before i forget|nice to have later)[,:\s]+)+",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Strip "and I'll also ..." / "I'll also ..." / "I'll ..."
    text = re.sub(
        r"^(?:and\s+)?(?:i'll|i will|i can|i need to|i'm going to|i should|we need to|we should|we will)\s+(?:also\s+)?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Convert "Can you / Could someone please <verb>" -> "<verb>"
    text = re.sub(
        r"^(?:can|could|would)\s+(?:you|someone|somebody|we)\s+(?:please\s+)?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"^(?:please\s+|make sure (?:to|we)\s+|let'?s\s+(?:also\s+)?make sure we\s+)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Strip trailing parenthetical / dash priority or owner commentary
    text = re.sub(
        r"(?:,|—|-)\s*(?:that(?:'s| is)\s+(?:urgent|a blocker|high priority).*|"
        r"low priority.*|those are high priority.*|no specific owner.*|doesn't need an owner.*)$",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Strip dangling prepositions left after date removal (e.g., "... retrospective for")
    text = re.sub(r"\s+(?:for|by|on|at|before)$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,;:-.")
    if not text:
        return ""
    return text[0].upper() + text[1:]


def _split_into_candidate_clauses(notes: str) -> list[tuple[str | None, str]]:
    """Split messy meeting prose into (speaker, clause) pairs."""
    candidates: list[tuple[str | None, str]] = []
    current_speaker: str | None = None

    for raw_line in notes.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Strip optional timestamp prefix like "[10:14]" or "10:14 AM -"
        line = re.sub(r"^\[?\d{1,2}:\d{2}(?:\s*[AP]M)?\]?\s*[-–—]?\s*", "", line, flags=re.IGNORECASE)

        speaker: str | None = None
        speaker_match = re.match(r"^(?:[-*]\s*)?\*{0,2}([A-Z][a-z]{1,20})\*{0,2}\s*:\s*(.+)$", line)
        if speaker_match and speaker_match.group(1) not in _NON_OWNER_WORDS:
            speaker = speaker_match.group(1)
            current_speaker = speaker
            line = speaker_match.group(2).strip()
        else:
            speaker = current_speaker if re.match(r"^i['’]?(?:ll|m|\s+will|\s+can)\b", line, re.IGNORECASE) else None

        # Split rambling sentences on sentence boundaries, semicolons, and em-dashes
        parts = re.split(r"(?<=[.!?])\s+|;\s+|\s*—\s*", line)
        for part in parts:
            part = part.strip()
            if part:
                candidates.append((speaker, part))
    return candidates


def extract_with_heuristic(
    notes: str,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Transparent local keyword/regex extractor used when no API key is set."""
    ref_date = today or date.today()
    tasks: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for speaker, clause in _split_into_candidate_clauses(notes):
        if not _is_actionable_clause(clause):
            continue

        due_date, without_date = _parse_due_date_heuristic(clause, ref_date)
        owner, without_owner = _extract_owner_heuristic(without_date, speaker)
        priority = _detect_priority_heuristic(clause)
        title = _clean_task_title(without_owner, owner)

        if len(title) < 4:
            continue
        normalized_key = title.lower()
        if normalized_key in seen_titles:
            continue
        seen_titles.add(normalized_key)

        tasks.append(
            {
                "title": title[:160],
                "owner": owner,
                "due_date": due_date,
                "priority": priority,
            }
        )

    return validate_tasks_payload(tasks)


def _normalize_title(title: str) -> str:
    """Lowercase, strip punctuation and collapse whitespace for comparison."""
    text = title.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return " ".join(text.split())


def _titles_are_duplicates(a: str, b: str) -> bool:
    """True when two titles describe the same task.

    Duplicates when one normalized title's tokens are fully contained in the
    other (e.g. "update the shipping cutoff banner" vs the same phrase with
    extra detail appended) or when token overlap is very high (Jaccard >= 0.8).
    """
    norm_a, norm_b = _normalize_title(a), _normalize_title(b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    tokens_a = set(norm_a.split())
    tokens_b = set(norm_b.split())
    if tokens_a <= tokens_b or tokens_b <= tokens_a:
        return True
    union = tokens_a | tokens_b
    if not union:
        return False
    return len(tokens_a & tokens_b) / len(union) >= 0.8


_PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}


def _merge_duplicate_tasks(kept: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """Merge two near-duplicate tasks, keeping the most complete information.

    Title: the longer/more complete one. Owner/due date: keep whichever task
    has one (earlier due date wins if both have one). Priority: the highest.
    """
    merged = dict(kept)
    if len(other["title"].split()) > len(kept["title"].split()):
        merged["title"] = other["title"]
    if not kept.get("source_quote") and other.get("source_quote"):
        merged["source_quote"] = other["source_quote"]
    if not kept.get("owner") and other.get("owner"):
        merged["owner"] = other["owner"]
    kept_due, other_due = kept.get("due_date"), other.get("due_date")
    if kept_due is None and other_due is not None:
        merged["due_date"] = other_due
    elif kept_due is not None and other_due is not None:
        merged["due_date"] = min(kept_due, other_due)
    if _PRIORITY_RANK[other["priority"]] < _PRIORITY_RANK[kept["priority"]]:
        merged["priority"] = other["priority"]
    return merged


def dedupe_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse near-duplicate tasks into one merged task each.

    Shared post-processing for both the heuristic and Gemini paths: a task
    mentioned twice (e.g. once ownerless, once owned) must appear once.
    """
    merged: list[dict[str, Any]] = []
    for task in tasks:
        duplicate_of = next(
            (existing for existing in merged
             if _titles_are_duplicates(existing["title"], task["title"])),
            None,
        )
        if duplicate_of is None:
            merged.append(dict(task))
        else:
            idx = merged.index(duplicate_of)
            merged[idx] = _merge_duplicate_tasks(duplicate_of, task)
    return merged


def extract_tasks(
    notes: str,
    meeting_title: str | None = None,
    today: date | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Run the extraction workflow and return (mode, validated_tasks).

    Delegates to ``workflow.run_extraction_workflow(persist=False)`` via a
    lazy import (``workflow`` imports helpers from this module, so a
    top-level import would be circular — plan §8 risk 4). No DB side
    effects: tasks are returned as 4-key dicts, never persisted.
    """
    from workflow import run_extraction_workflow

    result = run_extraction_workflow(
        notes, meeting_title=meeting_title, today=today, persist=False
    )
    return result["mode"], result["tasks"]
