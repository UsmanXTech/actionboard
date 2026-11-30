"""Unit tests for the extraction agent (heuristic path + dedupe).

All relative-date tests pin `today` to Monday 2026-11-30 so results are
deterministic regardless of when the suite runs.
"""

from datetime import date

import pytest

from extractor import (
    dedupe_tasks,
    extract_tasks,
    extract_with_heuristic,
    validate_due_date,
    validate_priority,
)
from conftest import sample_text

TODAY = date(2026, 11, 30)  # a Monday


def _single_task(notes: str):
    tasks = extract_with_heuristic(notes, today=TODAY)
    assert len(tasks) == 1, tasks
    return tasks[0]


@pytest.mark.parametrize(
    "notes,expected_due",
    [
        ("Alex will send the final report by Friday", "2026-12-04"),
        ("Alex will send the final report next Monday", "2026-12-07"),
        ("Alex will send the final report tomorrow", "2026-12-01"),
        ("Alex will send the final report by end of week", "2026-12-04"),
        ("Alex will send the final report by Dec 3", "2026-12-03"),
        ("Alex will send the final report by 2026-12-10", "2026-12-10"),
        ("Alex will send the final report by 12/4", "2026-12-04"),
    ],
)
def test_relative_and_absolute_due_dates(notes, expected_due):
    assert _single_task(notes)["due_date"] == expected_due


def test_notes_with_no_tasks_return_empty_list():
    assert extract_with_heuristic(
        "Great meeting, everyone. Thanks for joining. See you next week.",
        today=TODAY,
    ) == []
    assert extract_with_heuristic(
        "Just a quick sync, nothing to follow up on. All good!",
        today=TODAY,
    ) == []


def test_exact_duplicate_mentions_collapse_to_one():
    notes = (
        "Alex will send the final report by Friday.\n"
        "Alex will send the final report by Friday.\n"
        "Alex will send the final report by Friday."
    )
    tasks = extract_with_heuristic(notes, today=TODAY)
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Send the final report"
    assert tasks[0]["owner"] == "Alex"
    assert tasks[0]["due_date"] == "2026-12-04"


def test_q4_sample_yields_six_tasks_with_one_banner_task():
    mode, tasks = extract_tasks(sample_text("q4_launch_sync.txt"), today=TODAY)
    assert mode == "heuristic"
    assert len(tasks) == 6
    banner = [t for t in tasks if "shipping cutoff banner" in t["title"].lower()]
    assert len(banner) == 1
    # Merged: longer title kept, owner + due date kept from Sam's mention.
    assert banner[0]["owner"] == "Sam"
    assert banner[0]["due_date"] == "2026-12-07"
    assert "homepage" in banner[0]["title"].lower()


def test_warehouse_sample_still_six_tasks():
    _, tasks = extract_tasks(sample_text("warehouse_ops_standup.txt"), today=TODAY)
    assert len(tasks) == 6


def test_customer_support_sample_still_six_tasks():
    _, tasks = extract_tasks(sample_text("customer_support_retro.txt"), today=TODAY)
    assert len(tasks) == 6


def test_near_duplicate_synthetic_notes_merge():
    notes = (
        "Someone needs to update the shipping cutoff banner on the homepage.\n"
        "Sam will update the shipping cutoff banner next Monday."
    )
    _, tasks = extract_tasks(notes, today=TODAY)
    assert len(tasks) == 1
    assert tasks[0]["owner"] == "Sam"
    assert tasks[0]["due_date"] == "2026-12-07"
    assert "homepage" in tasks[0]["title"].lower()


def test_dedupe_tasks_merges_owner_and_due_date():
    tasks = dedupe_tasks(
        [
            {
                "title": "Update the shipping cutoff banner on the homepage",
                "owner": None,
                "due_date": None,
                "priority": "Medium",
            },
            {
                "title": "Update the shipping cutoff banner",
                "owner": "Sam",
                "due_date": "2026-12-07",
                "priority": "Medium",
            },
        ]
    )
    assert len(tasks) == 1
    merged = tasks[0]
    assert merged["title"] == "Update the shipping cutoff banner on the homepage"
    assert merged["owner"] == "Sam"
    assert merged["due_date"] == "2026-12-07"


def test_dedupe_tasks_leaves_distinct_tasks_alone():
    tasks = dedupe_tasks(
        [
            {"title": "Fix the mobile pricing badge CSS", "owner": "Priya", "due_date": "2026-12-04", "priority": "High"},
            {"title": "Audit the promo discount rules", "owner": "Priya", "due_date": "2026-12-03", "priority": "Medium"},
            {"title": "Schedule the QA retrospective", "owner": "Jordan", "due_date": "2026-12-10", "priority": "Medium"},
        ]
    )
    assert len(tasks) == 3


def test_dedupe_tasks_keeps_highest_priority_and_earliest_due():
    tasks = dedupe_tasks(
        [
            {"title": "Review the vendor quote", "owner": None, "due_date": "2026-12-10", "priority": "Low"},
            {"title": "Review the vendor quote for packing", "owner": "Elena", "due_date": "2026-12-04", "priority": "High"},
        ]
    )
    assert len(tasks) == 1
    assert tasks[0]["priority"] == "High"
    assert tasks[0]["due_date"] == "2026-12-04"
    assert tasks[0]["owner"] == "Elena"


def test_very_long_notes_do_not_crash():
    repeated = "Alex will send the final report by Friday. " * 300
    tasks = extract_with_heuristic(repeated, today=TODAY)
    assert len(tasks) == 1

    lorem = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 200).strip()
    assert extract_with_heuristic(lorem, today=TODAY) == []


def test_notes_with_only_punctuation_return_empty_list():
    assert extract_with_heuristic("!!! ??? ... --- ***", today=TODAY) == []
    assert extract_with_heuristic(".,;:()[]", today=TODAY) == []


def test_notes_with_urls_and_emails_do_not_crash():
    notes = (
        "See the launch doc at https://example.com/docs/launch-plan for context.\n"
        "Questions to jordan@example.com or sam@example.com before Friday.\n"
        "Alex will send the final report by Friday."
    )
    tasks = extract_with_heuristic(notes, today=TODAY)
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Send the final report"
    assert "http" not in tasks[0]["title"].lower()
    assert "@" not in tasks[0]["title"]


def test_validate_due_date():
    assert validate_due_date(None) is None
    assert validate_due_date("") is None
    assert validate_due_date("2026-12-10") == "2026-12-10"
    with pytest.raises(Exception):
        validate_due_date("not-a-date")
    with pytest.raises(Exception):
        validate_due_date("12/04/2026")


def test_validate_priority():
    assert validate_priority("high") == "High"
    assert validate_priority("Medium") == "Medium"
    assert validate_priority("LOW") == "Low"
    with pytest.raises(Exception):
        validate_priority("Urgent")
