"""Tests for the four-step ADK workflow (IMPLEMENTATION_PLAN.md §12).

Covers, in Local (heuristic) mode: per-agent step tests, handoff tests,
and end-to-end ``run_extraction_workflow``; plus mocked-LLM ADK tests
(no real model call ever happens — the Runner is stubbed) and the
``get_active_mode`` key rule. The Tier (a) ADK smoke test already lives
in ``tests/test_adk_smoke.py`` and is NOT duplicated here.

All relative-date tests pin ``today`` to Monday 2026-11-30 so results
are deterministic regardless of when the suite runs.
"""

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest

import db
import workflow
from agent_tools import dedupe_tasks_tool, validate_tasks_payload_tool
from conftest import sample_text
from extractor import ExtractionError, get_active_mode
from workflow import (
    make_activity_entry,
    run_adk_extraction_async,
    run_board_builder,
    run_extraction_workflow,
    run_extractor_local,
    run_planner_local,
    run_validator_local,
)

TODAY = date(2026, 11, 30)  # a Monday

ACTIVITY_KEYS = {"step", "agent", "action", "detail", "tasks_in", "tasks_out"}
AGENTS_IN_ORDER = ["Planner", "Extractor", "Validator", "Board Builder"]
NON_ACTIONABLE_NOTES = (
    "Great meeting, everyone. Thanks for joining. "
    "See you all next week, same time."
)

# Quotes below are verbatim substrings of samples/q4_launch_sync.txt.
BANNER_QUOTE_OWNERLESS = (
    "someone needs to update the shipping cutoff banner on the homepage "
    "with the December deadlines"
)
BANNER_QUOTE_SAM = "I'll update the shipping cutoff banner next Monday"
PRICING_QUOTE = "Priya will fix the mobile pricing badge CSS by Friday"


def _assert_activity_contract(activity, expected_counts=None):
    """Exact §6.1 contract: 4 ordered entries, exactly 6 keys each."""
    assert len(activity) == 4
    assert [e["step"] for e in activity] == [1, 2, 3, 4]
    assert [e["agent"] for e in activity] == AGENTS_IN_ORDER
    for entry in activity:
        assert set(entry.keys()) == ACTIVITY_KEYS
        assert isinstance(entry["action"], str) and entry["action"]
        assert isinstance(entry["detail"], str) and entry["detail"]
        assert isinstance(entry["tasks_in"], int)
        assert isinstance(entry["tasks_out"], int)
    if expected_counts is not None:
        assert [(e["tasks_in"], e["tasks_out"]) for e in activity] == expected_counts


def _q4_plan():
    plan, _ = run_planner_local(sample_text("q4_launch_sync.txt"), today=TODAY)
    return plan


def _q4_candidates():
    notes = sample_text("q4_launch_sync.txt")
    candidates, _ = run_extractor_local(_q4_plan(), notes, today=TODAY)
    return notes, candidates


# ---------------------------------------------------------------------------
# Per-agent step tests (Local mode)
# ---------------------------------------------------------------------------


def test_planner_q4_participants_exact_no_date():
    plan, _ = run_planner_local(sample_text("q4_launch_sync.txt"), today=TODAY)
    assert set(plan["participants"]) == {"Alex", "Priya", "Sam", "Jordan"}
    assert "Date" not in plan["participants"]


@pytest.mark.parametrize(
    "filename,expected_segments",
    [
        ("q4_launch_sync.txt", 18),
        ("warehouse_ops_standup.txt", 15),
        ("customer_support_retro.txt", 11),
    ],
)
def test_planner_segment_counts(filename, expected_segments):
    plan, entry = run_planner_local(sample_text(filename), today=TODAY)
    assert len(plan["candidate_segments"]) == expected_segments
    assert entry["step"] == 1
    assert entry["agent"] == "Planner"
    assert entry["tasks_in"] == 0
    assert entry["tasks_out"] == expected_segments


def test_make_activity_entry_has_exactly_six_keys():
    entry = make_activity_entry(
        1, "Planner", "Created extraction plan", "detail", 0, 18
    )
    assert set(entry.keys()) == ACTIVITY_KEYS
    assert entry == {
        "step": 1,
        "agent": "Planner",
        "action": "Created extraction plan",
        "detail": "detail",
        "tasks_in": 0,
        "tasks_out": 18,
    }


def test_extractor_q4_seven_candidates_with_grounded_quotes():
    notes, candidates = _q4_candidates()
    assert len(candidates) == 7
    for task in candidates:
        quote = task["source_quote"]
        assert isinstance(quote, str) and quote.strip()
        assert quote in notes, f"source_quote not a substring of notes: {quote!r}"


def test_extractor_activity_counts_match_planner_output():
    notes = sample_text("q4_launch_sync.txt")
    plan, planner_entry = run_planner_local(notes, today=TODAY)
    _, extractor_entry = run_extractor_local(plan, notes, today=TODAY)
    assert extractor_entry["step"] == 2
    assert extractor_entry["agent"] == "Extractor"
    assert extractor_entry["tasks_in"] == planner_entry["tasks_out"] == 18
    assert extractor_entry["tasks_out"] == 7


def test_validator_drops_ungrounded_and_missing_quote():
    notes = sample_text("q4_launch_sync.txt")
    candidates = [
        {
            "title": "Ungrounded task",
            "owner": "Alex",
            "due_date": "2026-12-04",
            "priority": "Medium",
            "source_quote": "totally made up phrase xyz",
        },
        {
            "title": "Missing quote task",
            "owner": "Alex",
            "due_date": "2026-12-04",
            "priority": "Medium",
            "source_quote": "",
        },
        {
            "title": "Fix the mobile pricing badge CSS",
            "owner": "Priya",
            "due_date": "2026-12-04",
            "priority": "Medium",
            "source_quote": PRICING_QUOTE,
        },
    ]
    validated, entry = run_validator_local(
        candidates, notes, ["Alex", "Priya", "Sam", "Jordan"], today=TODAY
    )
    assert len(validated) == 1
    assert validated[0]["title"] == "Fix the mobile pricing badge CSS"
    assert entry["tasks_in"] == 3
    assert entry["tasks_out"] == 1


def test_validator_clears_owner_not_mentioned_in_notes():
    notes = sample_text("q4_launch_sync.txt")
    candidates = [
        {
            "title": "Fix the mobile pricing badge CSS",
            "owner": "Zoe",
            "due_date": "2026-12-04",
            "priority": "High",
            "source_quote": PRICING_QUOTE,
        }
    ]
    validated, _ = run_validator_local(
        candidates, notes, ["Alex", "Priya", "Sam", "Jordan"], today=TODAY
    )
    assert len(validated) == 1
    assert validated[0]["owner"] is None
    # The grounded quote survives the owner fix.
    assert validated[0]["source_quote"] == PRICING_QUOTE


def test_validator_clears_unresolvable_due_date_and_keeps_valid_one():
    notes = sample_text("q4_launch_sync.txt")
    candidates = [
        {
            "title": "Bad date task",
            "owner": "Alex",
            "due_date": "not-a-date",
            "priority": "Medium",
            "source_quote": PRICING_QUOTE,
        },
        {
            "title": "Good date task",
            "owner": "Alex",
            "due_date": "2026-12-07",
            "priority": "Medium",
            "source_quote": PRICING_QUOTE,
        },
    ]
    validated, _ = run_validator_local(
        candidates, notes, ["Alex", "Priya", "Sam", "Jordan"], today=TODAY
    )
    assert len(validated) == 2
    by_title = {t["title"]: t for t in validated}
    assert by_title["Bad date task"]["due_date"] is None
    assert by_title["Good date task"]["due_date"] == "2026-12-07"


def test_validate_tasks_payload_tool_preserves_source_quote():
    tasks = [
        {
            "title": "Fix the mobile pricing badge CSS",
            "owner": "Priya",
            "due_date": "2026-12-04",
            "priority": "Medium",
            "source_quote": PRICING_QUOTE,
        }
    ]
    validated = validate_tasks_payload_tool(tasks)
    assert len(validated) == 1
    assert validated[0]["source_quote"] == PRICING_QUOTE
    assert validated[0]["title"] == "Fix the mobile pricing badge CSS"


def test_dedupe_tasks_tool_preserves_source_quote():
    tasks = [
        {
            "title": "Update the shipping cutoff banner on the homepage",
            "owner": None,
            "due_date": None,
            "priority": "Medium",
            "source_quote": BANNER_QUOTE_OWNERLESS,
        },
        {
            "title": "Update the shipping cutoff banner",
            "owner": "Sam",
            "due_date": "2026-12-07",
            "priority": "Medium",
            "source_quote": BANNER_QUOTE_SAM,
        },
    ]
    merged = dedupe_tasks_tool(tasks)
    assert len(merged) == 1
    assert merged[0]["source_quote"]
    assert merged[0]["owner"] == "Sam"
    assert merged[0]["due_date"] == "2026-12-07"


def test_validator_merges_q4_shipping_banner_candidates_into_final_six():
    notes, candidates = _q4_candidates()
    assert len(candidates) == 7
    banner_candidates = [
        t for t in candidates if "shipping cutoff banner" in t["title"].lower()
    ]
    assert len(banner_candidates) == 2
    validated, entry = run_validator_local(
        candidates, notes, ["Alex", "Priya", "Sam", "Jordan"], today=TODAY
    )
    assert len(validated) == 6
    assert entry["tasks_in"] == 7
    assert entry["tasks_out"] == 6
    banner = [t for t in validated if "shipping cutoff banner" in t["title"].lower()]
    assert len(banner) == 1
    assert banner[0]["owner"] == "Sam"
    assert banner[0]["due_date"] == "2026-12-07"
    assert banner[0]["source_quote"]


def test_board_builder_persists_validated_tasks(tmp_db_path):
    db.init_db()
    notes, candidates = _q4_candidates()
    validated, _ = run_validator_local(
        candidates, notes, ["Alex", "Priya", "Sam", "Jordan"], today=TODAY
    )
    persisted, entry = run_board_builder(
        validated, meeting_title="Q4 Sync", source_mode="heuristic"
    )
    assert len(persisted) == 6
    assert entry["step"] == 4
    assert entry["agent"] == "Board Builder"
    assert entry["tasks_in"] == 6
    assert entry["tasks_out"] == 6
    for row in persisted:
        assert row["id"]
        assert row["status"] == "To Do"
        assert "source_quote" not in row
    # Rows are really in the DB, not just returned.
    assert len(db.list_tasks()) == 6


# ---------------------------------------------------------------------------
# Handoff tests
# ---------------------------------------------------------------------------


def test_handoff_counts_chain_and_board_matches_validator(tmp_db_path):
    db.init_db()
    notes = sample_text("q4_launch_sync.txt")
    plan, planner_entry = run_planner_local(notes, today=TODAY)
    candidates, extractor_entry = run_extractor_local(plan, notes, today=TODAY)
    validated, validator_entry = run_validator_local(
        candidates, notes, plan["participants"], today=TODAY
    )
    persisted, builder_entry = run_board_builder(
        validated, meeting_title=plan["meeting_title"], source_mode="heuristic"
    )

    # Each step's output count is the next step's input count.
    assert planner_entry["tasks_out"] == extractor_entry["tasks_in"] == 18
    assert extractor_entry["tasks_out"] == validator_entry["tasks_in"] == 7
    assert validator_entry["tasks_out"] == builder_entry["tasks_in"] == 6
    assert builder_entry["tasks_out"] == 6

    # Board state after the run equals Validator output (4 core fields).
    # Compare as sorted multisets: list_tasks() orders by status/priority.
    core = ("title", "owner", "due_date", "priority")
    expected = sorted(tuple(t[k] for k in core) for t in validated)
    assert sorted(tuple(r[k] for k in core) for r in persisted) == expected
    assert sorted(tuple(r[k] for k in core) for r in db.list_tasks()) == expected


def test_non_actionable_notes_still_return_four_steps(tmp_db_path):
    db.init_db()
    result = run_extraction_workflow(
        NON_ACTIONABLE_NOTES, meeting_title="Sync", today=TODAY, persist=True
    )
    assert result["mode"] == "heuristic"
    assert result["count"] == 0
    assert result["tasks"] == []
    _assert_activity_contract(result["activity"])
    activity = result["activity"]
    assert activity[2]["agent"] == "Validator"
    assert activity[2]["tasks_out"] == 0
    assert activity[3]["agent"] == "Board Builder"
    assert activity[3]["tasks_out"] == 0
    assert db.list_tasks() == []


# ---------------------------------------------------------------------------
# End-to-end run_extraction_workflow (Local)
# ---------------------------------------------------------------------------


def test_run_extraction_workflow_q4_local(tmp_db_path):
    db.init_db()
    result = run_extraction_workflow(
        sample_text("q4_launch_sync.txt"),
        meeting_title="Northwind Traders — Q4 Catalog Launch Sync",
        today=TODAY,
        persist=True,
    )
    assert result["mode"] == "heuristic"
    assert result["count"] == 6
    assert len(result["tasks"]) == 6
    banner = [
        t for t in result["tasks"] if "shipping cutoff banner" in t["title"].lower()
    ]
    assert len(banner) == 1
    assert banner[0]["owner"] == "Sam"
    assert banner[0]["due_date"] == "2026-12-07"
    _assert_activity_contract(
        result["activity"], expected_counts=[(0, 18), (18, 7), (7, 6), (6, 6)]
    )
    assert len(db.list_tasks()) == 6


@pytest.mark.parametrize(
    "filename", ["warehouse_ops_standup.txt", "customer_support_retro.txt"]
)
def test_run_extraction_workflow_other_samples_six_tasks(tmp_db_path, filename):
    db.init_db()
    result = run_extraction_workflow(
        sample_text(filename), today=TODAY, persist=True
    )
    assert result["mode"] == "heuristic"
    assert result["count"] == 6
    assert len(result["tasks"]) == 6
    _assert_activity_contract(result["activity"])


# ---------------------------------------------------------------------------
# Mocked-LLM ADK tests (no real model call; Runner is stubbed)
# ---------------------------------------------------------------------------


class _FakeEvent:
    def __init__(self, text):
        self.content = SimpleNamespace(parts=[SimpleNamespace(text=text)])

    def is_final_response(self):
        return True


class _FakeSessionService:
    async def create_session(self, **kwargs):
        return SimpleNamespace(id="fake-session-id")


class _FakeRunner:
    """Stands in for ADK's Runner; yields one final event with canned JSON."""

    def __init__(self, text):
        self._text = text

    async def run_async(self, **kwargs):
        yield _FakeEvent(self._text)


def _fake_create_runner_factory(text):
    def _fake_create_runner(pipeline):
        return _FakeRunner(text), _FakeSessionService()

    return _fake_create_runner


def _adk_payload(tasks, candidate_count=2, extracted_count=None):
    return json.dumps(
        {
            "plan": {
                "meeting_title": "Northwind Traders - Q4 Catalog Launch Sync",
                "participants": ["Alex", "Priya", "Sam", "Jordan"],
                "task_types": ["action_items", "deadlines"],
                "candidate_count": candidate_count,
                "segments": [
                    {"speaker": "Sam", "clause": BANNER_QUOTE_OWNERLESS},
                    {"speaker": "Sam", "clause": BANNER_QUOTE_SAM},
                ],
            },
            "extracted_count": (
                len(tasks) if extracted_count is None else extracted_count
            ),
            "validation": {
                "tasks": tasks,
                "dropped_count": 0,
                "fixed_count": 0,
                "merged_count": 0,
                "summary_note": "mocked ADK run",
            },
            "planner_detail": "Mock planner detail.",
            "extractor_detail": "Mock extractor detail.",
            "validator_detail": "Mock validator detail.",
        }
    )


def _mock_banner_tasks():
    """2 duplicate banner tasks + 1 ungrounded task, as a mock model might emit."""
    return [
        {
            "title": "Update the shipping cutoff banner on the homepage",
            "owner": None,
            "due_date": None,
            "priority": "Medium",
            "source_quote": BANNER_QUOTE_OWNERLESS,
        },
        {
            "title": "Update the shipping cutoff banner",
            "owner": "Sam",
            "due_date": "2026-12-07",
            "priority": "Medium",
            "source_quote": BANNER_QUOTE_SAM,
        },
        {
            "title": "Build a rocket ship to Mars",
            "owner": "Alex",
            "due_date": "2026-12-04",
            "priority": "High",
            "source_quote": "Build a rocket ship to Mars",
        },
    ]


def test_mocked_adk_workflow_returns_gemini_mode_and_guards_output(
    tmp_db_path, monkeypatch
):
    db.init_db()
    monkeypatch.setenv("GOOGLE_API_KEY", "dummy-test-key")
    monkeypatch.setattr(
        workflow, "create_runner", _fake_create_runner_factory(_adk_payload(_mock_banner_tasks()))
    )
    result = run_extraction_workflow(
        sample_text("q4_launch_sync.txt"),
        meeting_title="Northwind Traders - Q4 Catalog Launch Sync",
        today=TODAY,
        persist=True,
    )
    assert result["mode"] == "gemini"
    # Guardrails: the ungrounded task is dropped, the 2 banner dupes merge.
    assert result["count"] == 1
    assert len(result["tasks"]) == 1
    banner = result["tasks"][0]
    assert "shipping cutoff banner" in banner["title"].lower()
    assert banner["owner"] == "Sam"
    assert banner["due_date"] == "2026-12-07"
    _assert_activity_contract(
        result["activity"], expected_counts=[(0, 2), (2, 3), (3, 1), (1, 1)]
    )
    # Persisted with the AI source mode.
    rows = db.list_tasks()
    assert len(rows) == 1
    assert rows[0]["source_mode"] == "gemini"
    assert rows[0]["status"] == "To Do"


def test_mocked_adk_workflow_with_gemini_api_key_alias(tmp_db_path, monkeypatch):
    db.init_db()
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")
    monkeypatch.setattr(
        workflow, "create_runner", _fake_create_runner_factory(_adk_payload(_mock_banner_tasks()))
    )
    result = run_extraction_workflow(
        sample_text("q4_launch_sync.txt"), today=TODAY, persist=True
    )
    assert result["mode"] == "gemini"
    assert result["count"] == 1
    assert db.list_tasks()[0]["source_mode"] == "gemini"


def test_mocked_adk_malformed_output_raises_extraction_error(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "dummy-test-key")
    monkeypatch.setattr(
        workflow, "create_runner", _fake_create_runner_factory("this is not json")
    )
    with pytest.raises(ExtractionError):
        asyncio.run(
            run_adk_extraction_async(
                sample_text("q4_launch_sync.txt"), today=TODAY
            )
        )


def test_api_extract_returns_502_on_adk_failure(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "dummy-test-key")
    monkeypatch.setattr(
        workflow, "create_runner", _fake_create_runner_factory("this is not json")
    )
    response = client.post(
        "/api/extract", json={"notes": sample_text("q4_launch_sync.txt")}
    )
    assert response.status_code == 502


def test_get_active_mode_key_rule(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert get_active_mode() == "heuristic"

    monkeypatch.setenv("GOOGLE_API_KEY", "dummy-test-key")
    assert get_active_mode() == "gemini"

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")
    assert get_active_mode() == "gemini"
