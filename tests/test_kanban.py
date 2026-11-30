"""Drag-and-drop wiring tests (no browser access).

Part 1 verifies the wiring statically in static/app.js: the drop handler on
.kanban-column and the ← / → move buttons must both funnel into moveTask,
which PATCHes /api/tasks/{id} with {"status": <target>}.

Part 2 exercises the same status transitions through the API and asserts the
board order/counts reflect them.
"""

from pathlib import Path

from conftest import create_task_via_api

APP_JS = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(
    encoding="utf-8"
)


def test_drop_handler_calls_move_task_with_column_status():
    # Columns are .kanban-column elements carrying data-status.
    assert 'document.querySelectorAll(".kanban-column")' in APP_JS
    assert "const targetStatus = col.dataset.status;" in APP_JS
    # The drop listener reads the dragged task id and hands off to moveTask.
    assert 'col.addEventListener("drop"' in APP_JS
    assert 'event.dataTransfer.getData("text/plain")' in APP_JS
    assert "await moveTask(taskId, targetStatus);" in APP_JS
    # Same-status drops are a no-op (no pointless PATCH).
    assert "if (existing && existing.status === targetStatus) return;" in APP_JS


def test_move_task_patches_task_status_endpoint():
    assert "async function moveTask(taskId, newStatus)" in APP_JS
    assert "`/api/tasks/${taskId}`" in APP_JS
    assert 'method: "PATCH"' in APP_JS
    assert "JSON.stringify({ status: newStatus })" in APP_JS
    # After a move the board re-renders from the server.
    assert "await refreshBoard();" in APP_JS


def test_move_buttons_call_the_same_move_task():
    # ← button moves to the previous column, → button to the next one.
    assert "moveTask(task.id, STATUSES[statusIdx - 1])" in APP_JS
    assert "moveTask(task.id, STATUSES[statusIdx + 1])" in APP_JS
    # Cards are draggable and stash their id on dragstart for the drop handler.
    assert "card.draggable = true;" in APP_JS
    assert 'event.dataTransfer.setData("text/plain", String(task.id));' in APP_JS


def test_status_transitions_through_api(client):
    task = create_task_via_api(client, title="Drag me around")
    task_id = task["id"]

    def counts():
        return client.get("/api/summary").json()["counts"]

    def status_of(task_id):
        board = client.get("/api/tasks").json()
        return next(t["status"] for t in board if t["id"] == task_id)

    assert status_of(task_id) == "To Do"
    assert counts() == {"To Do": 1, "Doing": 0, "Done": 0}

    # To Do → Doing (drop on the Doing column / → button).
    response = client.patch(f"/api/tasks/{task_id}", json={"status": "Doing"})
    assert response.status_code == 200
    assert response.json()["status"] == "Doing"
    assert status_of(task_id) == "Doing"
    assert counts() == {"To Do": 0, "Doing": 1, "Done": 0}

    # Doing → Done (drop on the Done column / → button).
    response = client.patch(f"/api/tasks/{task_id}", json={"status": "Done"})
    assert response.status_code == 200
    assert status_of(task_id) == "Done"
    assert counts() == {"To Do": 0, "Doing": 0, "Done": 1}
    summary = client.get("/api/summary").json()
    assert "- [x] **Drag me around**" in summary["markdown"]

    # Done → To Do (drop back on the To Do column / ← button twice over).
    response = client.patch(f"/api/tasks/{task_id}", json={"status": "To Do"})
    assert response.status_code == 200
    assert status_of(task_id) == "To Do"
    assert counts() == {"To Do": 1, "Doing": 0, "Done": 0}
    summary = client.get("/api/summary").json()
    assert "- [ ] **Drag me around**" in summary["markdown"]


def test_board_order_groups_by_status_then_priority(client):
    create_task_via_api(client, title="Low todo", priority="Low")
    done = create_task_via_api(client, title="High done", priority="High")
    doing = create_task_via_api(client, title="Medium doing", priority="Medium")
    client.patch(f"/api/tasks/{done['id']}", json={"status": "Done"})
    client.patch(f"/api/tasks/{doing['id']}", json={"status": "Doing"})

    board = client.get("/api/tasks").json()
    statuses = [t["status"] for t in board]
    assert statuses == ["To Do", "Doing", "Done"]
    assert client.get("/api/summary").json()["counts"] == {
        "To Do": 1,
        "Doing": 1,
        "Done": 1,
    }
