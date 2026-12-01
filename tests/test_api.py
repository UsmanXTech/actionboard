"""API tests for every ActionBoard endpoint."""

from pathlib import Path

import pytest

from conftest import create_task_via_api, sample_text

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
INDEX_HTML = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
APP_JS = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

ACTIVITY_KEYS = {"step", "agent", "action", "detail", "tasks_in", "tasks_out"}
AGENTS_IN_ORDER = ["Planner", "Extractor", "Validator", "Board Builder"]

SAMPLE_FILES = [
    "q4_launch_sync.txt",
    "warehouse_ops_standup.txt",
    "customer_support_retro.txt",
]

# Post-dedupe expected counts in heuristic mode.
EXPECTED_COUNTS = {
    "q4_launch_sync.txt": 6,
    "warehouse_ops_standup.txt": 6,
    "customer_support_retro.txt": 6,
}


def test_root_serves_frontend(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert b"ActionBoard" in response.content


def test_health_ok_heuristic_mode(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mode": "heuristic"}


def test_samples_lists_all_three(client):
    response = client.get("/api/samples")
    assert response.status_code == 200
    samples = response.json()
    assert len(samples) == 3
    assert {s["id"] for s in samples} == set(SAMPLE_FILES)
    for sample in samples:
        assert sample["label"]
        assert sample["meeting_title"]
        assert sample["content"].strip()
        assert sample["content"] == sample_text(sample["id"])


@pytest.mark.parametrize("filename", SAMPLE_FILES)
def test_extract_each_sample_creates_tasks(client, filename):
    notes = sample_text(filename)
    response = client.post(
        "/api/extract", json={"notes": notes, "meeting_title": "Sample"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "heuristic"
    assert body["count"] == EXPECTED_COUNTS[filename]
    assert len(body["tasks"]) == EXPECTED_COUNTS[filename]
    assert all(task["id"] for task in body["tasks"])

    # Tasks are persisted on the board.
    board = client.get("/api/tasks").json()
    assert len(board) == EXPECTED_COUNTS[filename]


def test_extract_q4_has_exactly_one_shipping_banner_task(client):
    response = client.post(
        "/api/extract", json={"notes": sample_text("q4_launch_sync.txt")}
    )
    assert response.status_code == 200
    banner_tasks = [
        t for t in response.json()["tasks"] if "shipping cutoff banner" in t["title"].lower()
    ]
    assert len(banner_tasks) == 1
    assert banner_tasks[0]["owner"] == "Sam"
    assert banner_tasks[0]["due_date"] == "2026-12-07"


def test_extract_empty_notes_rejected(client):
    response = client.post("/api/extract", json={"notes": "   "})
    assert response.status_code == 400


def test_extract_blank_notes_string_rejected_by_validation(client):
    response = client.post("/api/extract", json={"notes": ""})
    assert response.status_code == 422


def test_extract_notes_with_no_actionable_tasks(client):
    response = client.post(
        "/api/extract",
        json={
            "notes": "Great meeting, everyone. Thanks for joining. "
            "See you all next week, same time."
        },
    )
    assert response.status_code == 200
    assert response.json()["count"] == 0
    assert response.json()["tasks"] == []
    assert client.get("/api/tasks").json() == []


def test_extract_file_txt_ok(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("warehouse.txt", sample_text("warehouse_ops_standup.txt"), "text/plain")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "heuristic"
    assert body["count"] == 6
    assert len(client.get("/api/tasks").json()) == 6


def test_extract_file_non_txt_rejected(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("notes.pdf", b"not a txt file", "application/pdf")},
    )
    assert response.status_code == 400


def test_extract_file_empty_rejected(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert response.status_code == 400


def test_extract_file_whitespace_only_rejected(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("blank.txt", b"   \n  ", "text/plain")},
    )
    assert response.status_code == 400


def test_extract_file_non_utf8_rejected(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("bad.txt", b"\xff\xfe\x00\x01\x02", "text/plain")},
    )
    assert response.status_code == 400


def test_create_task_echoes_fields(client):
    response = client.post(
        "/api/tasks",
        json={
            "title": "  Draft the launch recap  ",
            "owner": "Alex",
            "due_date": "2026-12-04",
            "priority": "High",
        },
    )
    assert response.status_code == 201
    task = response.json()
    assert task["title"] == "Draft the launch recap"
    assert task["owner"] == "Alex"
    assert task["due_date"] == "2026-12-04"
    assert task["priority"] == "High"
    assert task["status"] == "To Do"
    assert task["id"]


def test_create_task_defaults(client):
    response = client.post("/api/tasks", json={"title": "Minimal task"})
    assert response.status_code == 201
    task = response.json()
    assert task["owner"] is None
    assert task["due_date"] is None
    assert task["priority"] == "Medium"
    assert task["status"] == "To Do"


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "Bad date", "due_date": "not-a-date"},
        {"title": "Bad date", "due_date": "12/04/2026"},
        {"title": "Bad date", "due_date": "2026-13-01"},
        {"title": "Bad priority", "priority": "Urgent"},
        {"title": "Bad priority", "priority": "critical"},
        {"title": "Bad status", "status": "Blocked"},
        {"title": "Bad status", "status": "In Progress"},
        {"title": "   "},
        {"title": ""},
    ],
)
def test_create_task_validation_errors(client, payload):
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 422, response.text


def test_patch_task_updates_and_persists(client):
    task = create_task_via_api(client)
    response = client.patch(
        f"/api/tasks/{task['id']}",
        json={
            "title": "Updated title",
            "owner": "Priya",
            "due_date": "2026-12-10",
            "priority": "High",
            "status": "Doing",
        },
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["title"] == "Updated title"
    assert updated["owner"] == "Priya"
    assert updated["due_date"] == "2026-12-10"
    assert updated["priority"] == "High"
    assert updated["status"] == "Doing"

    # Change persists on a fresh read.
    board = client.get("/api/tasks").json()
    assert len(board) == 1
    assert board[0]["title"] == "Updated title"
    assert board[0]["status"] == "Doing"


def test_patch_nonexistent_task_404(client):
    response = client.patch("/api/tasks/9999", json={"title": "Nope"})
    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "Blocked"},
        {"status": "In Progress"},
        {"priority": "Urgent"},
        {"due_date": "tomorrow"},
        {"title": "   "},
    ],
)
def test_patch_task_validation_errors(client, payload):
    task = create_task_via_api(client)
    response = client.patch(f"/api/tasks/{task['id']}", json=payload)
    assert response.status_code == 422, response.text


def test_delete_task_then_repeat_404(client):
    task = create_task_via_api(client)
    response = client.delete(f"/api/tasks/{task['id']}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True, "id": task["id"]}
    assert client.get("/api/tasks").json() == []

    repeat = client.delete(f"/api/tasks/{task['id']}")
    assert repeat.status_code == 404


def test_delete_nonexistent_task_404(client):
    assert client.delete("/api/tasks/9999").status_code == 404


def test_summary_empty_board(client):
    response = client.get("/api/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["counts"] == {"To Do": 0, "Doing": 0, "Done": 0}
    assert "No tasks on the board yet" in body["markdown"]


def test_summary_counts_and_done_checkboxes(client):
    todo = create_task_via_api(client, title="Todo item")
    doing = create_task_via_api(client, title="Doing item")
    done = create_task_via_api(client, title="Done item")
    client.patch(f"/api/tasks/{doing['id']}", json={"status": "Doing"})
    client.patch(f"/api/tasks/{done['id']}", json={"status": "Done"})

    response = client.get("/api/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["counts"] == {"To Do": 1, "Doing": 1, "Done": 1}

    markdown = body["markdown"]
    assert "- [x] **Done item**" in markdown
    assert "- [ ] **Todo item**" in markdown
    assert "- [ ] **Doing item**" in markdown
    assert "## To Do (1)" in markdown
    assert "## Doing (1)" in markdown
    assert "## Done (1)" in markdown
    _ = todo  # created for the board; counts asserted above


# ---------------------------------------------------------------------------
# API + UI wiring for the 4-step workflow (plan §12 item 6)
# ---------------------------------------------------------------------------


def _assert_activity_contract(activity, expected_counts=None):
    assert len(activity) == 4
    assert [e["step"] for e in activity] == [1, 2, 3, 4]
    assert [e["agent"] for e in activity] == AGENTS_IN_ORDER
    for entry in activity:
        assert set(entry.keys()) == ACTIVITY_KEYS
        assert isinstance(entry["action"], str) and entry["action"]
        assert isinstance(entry["detail"], str) and entry["detail"]
    if expected_counts is not None:
        assert [(e["tasks_in"], e["tasks_out"]) for e in activity] == expected_counts


def test_extract_returns_activity_contract(client):
    response = client.post(
        "/api/extract", json={"notes": sample_text("q4_launch_sync.txt")}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "heuristic"
    assert body["count"] == 6
    assert len(body["tasks"]) == 6
    assert "activity" in body
    _assert_activity_contract(
        body["activity"], expected_counts=[(0, 18), (18, 7), (7, 6), (6, 6)]
    )


def test_extract_file_returns_activity_contract(client):
    response = client.post(
        "/api/extract-file",
        files={"file": ("warehouse.txt", sample_text("warehouse_ops_standup.txt"), "text/plain")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "heuristic"
    assert body["count"] == 6
    assert len(body["tasks"]) == 6
    assert "activity" in body
    _assert_activity_contract(
        body["activity"], expected_counts=[(0, 15), (15, 6), (6, 6), (6, 6)]
    )


def test_static_index_has_activity_panel_ids():
    assert 'id="activityPanel"' in INDEX_HTML
    assert 'id="activityList"' in INDEX_HTML
    assert 'id="activityModePill"' in INDEX_HTML


def test_static_app_js_maps_modes_to_honest_labels():
    # "gemini" -> "AI mode", "heuristic" -> "Local mode"; the fallback is
    # never labelled as an AI agent.
    assert '"gemini"' in APP_JS
    assert '? "AI mode" : "Local mode"' in APP_JS
    assert "renderActivity(result.activity, result.mode)" in APP_JS
