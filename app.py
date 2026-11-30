"""FastAPI application for ActionBoard."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from db import (
    VALID_PRIORITIES,
    VALID_STATUSES,
    create_task,
    create_tasks_bulk,
    delete_task,
    init_db,
    list_tasks,
    update_task,
)
from extractor import (
    ExtractionError,
    extract_tasks,
    get_active_mode,
    validate_due_date,
    validate_priority,
)
from summary import generate_markdown_summary

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
SAMPLES_DIR = BASE_DIR / "samples"

SAMPLE_METADATA = {
    "q4_launch_sync.txt": "Northwind Traders — Q4 Catalog Launch Sync",
    "warehouse_ops_standup.txt": "Northwind Logistics — Warehouse Weekly Standup",
    "customer_support_retro.txt": "Customer Support Escalation & Portal Retro",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="ActionBoard",
    description="Turn messy meeting notes into a persistent Kanban task board.",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ExtractRequest(BaseModel):
    notes: str = Field(..., min_length=1, description="Raw meeting notes or transcript")
    meeting_title: str | None = Field(default=None, max_length=200)


class TaskCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    owner: str | None = Field(default=None, max_length=120)
    due_date: str | None = Field(default=None)
    priority: str = Field(default="Medium")
    status: str = Field(default="To Do")
    meeting_title: str | None = Field(default=None, max_length=200)


class TaskUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    owner: str | None = Field(default=None, max_length=120)
    due_date: str | None = Field(default=None)
    priority: str | None = Field(default=None)
    status: str | None = Field(default=None)
    meeting_title: str | None = Field(default=None, max_length=200)


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


def _validate_status(value: str) -> str:
    cleaned = " ".join(value.strip().split())
    for valid in VALID_STATUSES:
        if cleaned.lower() == valid.lower():
            return valid
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"status must be one of {list(VALID_STATUSES)}",
    )


@app.get("/")
def serve_frontend() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": get_active_mode()}


@app.get("/api/samples")
def get_samples() -> list[dict[str, str]]:
    samples: list[dict[str, str]] = []
    if not SAMPLES_DIR.exists():
        return samples
    for filename, label in SAMPLE_METADATA.items():
        path = SAMPLES_DIR / filename
        if path.is_file():
            samples.append(
                {
                    "id": filename,
                    "label": label,
                    "meeting_title": label,
                    "content": path.read_text(encoding="utf-8"),
                }
            )
    return samples


@app.post("/api/extract")
def extract_from_notes(payload: ExtractRequest) -> dict[str, Any]:
    notes = payload.notes.strip()
    if not notes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Meeting notes cannot be empty.",
        )
    meeting_title = _clean_optional_str(payload.meeting_title)

    try:
        mode, extracted = extract_tasks(notes=notes, meeting_title=meeting_title)
    except ExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    created = create_tasks_bulk(
        extracted,
        meeting_title=meeting_title,
        source_mode=mode,
    )
    return {"mode": mode, "count": len(created), "tasks": created}


@app.post("/api/extract-file")
async def extract_from_file(
    file: UploadFile = File(...),
    meeting_title: str | None = Form(default=None),
) -> dict[str, Any]:
    filename = file.filename or ""
    if filename and not filename.lower().endswith(".txt"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .txt transcript files are supported.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    try:
        notes = raw_bytes.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be UTF-8 plain text.",
        ) from exc

    if not notes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file has no readable text.",
        )

    resolved_title = _clean_optional_str(meeting_title)
    if not resolved_title and filename:
        resolved_title = Path(filename).stem.replace("_", " ").replace("-", " ").strip()

    try:
        mode, extracted = extract_tasks(notes=notes, meeting_title=resolved_title)
    except ExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    created = create_tasks_bulk(
        extracted,
        meeting_title=resolved_title,
        source_mode=mode,
    )
    return {"mode": mode, "count": len(created), "tasks": created}


@app.get("/api/tasks")
def get_all_tasks() -> list[dict[str, Any]]:
    return list_tasks()


@app.post("/api/tasks", status_code=status.HTTP_201_CREATED)
def create_single_task(payload: TaskCreateRequest) -> dict[str, Any]:
    title = " ".join(payload.title.strip().split())
    if not title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Task title cannot be empty.",
        )
    try:
        due_date = validate_due_date(payload.due_date)
        priority = validate_priority(payload.priority)
    except ExtractionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    task_status = _validate_status(payload.status)
    return create_task(
        title=title,
        owner=_clean_optional_str(payload.owner),
        due_date=due_date,
        priority=priority,
        status=task_status,
        meeting_title=_clean_optional_str(payload.meeting_title),
        source_mode="manual",
    )


@app.patch("/api/tasks/{task_id}")
def patch_task(task_id: int, payload: TaskUpdateRequest) -> dict[str, Any]:
    raw_updates = payload.model_dump(exclude_unset=True)
    updates: dict[str, Any] = {}

    if "title" in raw_updates:
        title = " ".join((raw_updates["title"] or "").strip().split())
        if not title:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Task title cannot be empty.",
            )
        updates["title"] = title

    if "owner" in raw_updates:
        updates["owner"] = _clean_optional_str(raw_updates["owner"])

    if "meeting_title" in raw_updates:
        updates["meeting_title"] = _clean_optional_str(raw_updates["meeting_title"])

    if "due_date" in raw_updates:
        try:
            updates["due_date"] = validate_due_date(raw_updates["due_date"])
        except ExtractionError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if "priority" in raw_updates:
        if raw_updates["priority"] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"priority must be one of {list(VALID_PRIORITIES)}",
            )
        try:
            updates["priority"] = validate_priority(raw_updates["priority"])
        except ExtractionError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if "status" in raw_updates:
        if raw_updates["status"] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"status must be one of {list(VALID_STATUSES)}",
            )
        updates["status"] = _validate_status(raw_updates["status"])

    updated = update_task(task_id, updates)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found.",
        )
    return updated


@app.delete("/api/tasks/{task_id}")
def remove_task(task_id: int) -> dict[str, Any]:
    deleted = delete_task(task_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found.",
        )
    return {"deleted": True, "id": task_id}


@app.get("/api/summary")
def get_summary() -> dict[str, Any]:
    return generate_markdown_summary(list_tasks())


if __name__ == "__main__":
    import os

    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
