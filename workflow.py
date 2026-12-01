"""Four-step extraction orchestrator (plan §6).

Coordinates Planner → Extractor → Validator → Board Builder in both
modes, sharing the ``agent_tools.py`` wrappers:

- Local (heuristic) mode: the same four steps run deterministically over
  the same tool wrappers, with no LLM call.
- AI (gemini) mode: the ADK pipeline in ``agent_runtime.py`` runs steps
  1–3, then the SAME deterministic guardrails (quote verification,
  validation, dedupe) run over the model output — never skipped.

Every run returns an ordered ``activity`` list of exactly 4 entries, one
per step, each with exactly the 6 keys
``{step, agent, action, detail, tasks_in, tasks_out}``.
"""

from __future__ import annotations

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

import db
from agent_runtime import AgentPipelineOutput, build_pipeline, create_runner
from agent_tools import (
    clean_task_title_tool,
    dedupe_tasks_tool,
    detect_participants_tool,
    detect_priority_tool,
    extract_owner_tool,
    is_actionable_clause_tool,
    parse_due_date_tool,
    split_candidate_clauses_tool,
    validate_due_date_tool,
    validate_priority_tool,
    validate_tasks_payload_tool,
    verify_quote_in_notes_tool,
)
from extractor import ExtractionError, get_active_mode, validate_tasks_payload

_HEADER_LABELS = {
    "Topic",
    "Subject",
    "Agenda",
    "Attendees",
    "Participants",
    "Location",
    "Time",
    "Meeting",
    "Title",
    "Summary",
    "Date",
}
_HEADER_LINE_RE = re.compile(
    r"^(?:Date|Topic|Subject|Agenda|Attendees|Participants|Location|Time|Meeting|Title|Summary)\s*:",
    re.IGNORECASE,
)


def make_activity_entry(
    step: int,
    agent: str,
    action: str,
    detail: str,
    tasks_in: int,
    tasks_out: int,
) -> dict[str, Any]:
    """Build one activity-log entry with exactly the 6 contract keys."""
    return {
        "step": step,
        "agent": agent,
        "action": action,
        "detail": detail,
        "tasks_in": tasks_in,
        "tasks_out": tasks_out,
    }


def _resolve_meeting_title(notes: str, meeting_title: str | None) -> str | None:
    if meeting_title and meeting_title.strip():
        return meeting_title.strip()
    for raw_line in notes.splitlines():
        line = raw_line.strip()
        if not line or _HEADER_LINE_RE.match(line):
            continue
        return line
    return None


def _classify_task_types(notes: str) -> list[str]:
    lowered = notes.lower()
    task_types = ["action_items", "deadlines"]
    if "blocker" in lowered or "blocking" in lowered:
        task_types.append("blockers")
    if "someone" in lowered or "somebody" in lowered or "no specific owner" in lowered:
        task_types.append("unassigned_followups")
    return task_types


def run_planner_local(
    notes: str,
    meeting_title: str | None = None,
    today: date | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Plan the extraction. Returns ``(plan, activity_entry)``.

    ``today`` is accepted (default: today) so the plan's reference date is
    deterministic for callers that pass one; the plan signature in §6.2
    lists only ``(notes, meeting_title)``.
    """
    ref_date = today or date.today()
    participants = detect_participants_tool(notes)
    segments = split_candidate_clauses_tool(notes)
    title = _resolve_meeting_title(notes, meeting_title)
    plan: dict[str, Any] = {
        "meeting_title": title,
        "reference_date": ref_date.isoformat(),
        "participants": participants,
        "task_types": _classify_task_types(notes),
        "focus_instructions": (
            "Extract concrete, actionable tasks with owners and due dates "
            "where mentioned; every task needs a verbatim source quote."
        ),
        "candidate_segments": segments,
        "segments": segments,
    }
    if participants:
        people = f"{len(participants)} participants ({', '.join(participants)})"
    else:
        people = "0 participants"
    detail = (
        f"Identified meeting '{title}', {people}, "
        f"and {len(segments)} candidate segments."
        if title
        else f"Identified {people} and {len(segments)} candidate segments."
    )
    entry = make_activity_entry(
        1, "Planner", "Created extraction plan", detail, 0, len(segments)
    )
    return plan, entry


def run_extractor_local(
    plan: dict[str, Any],
    notes: str,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract candidate tasks from the plan. Returns ``(candidates, entry)``."""
    ref_date = today or date.today()
    reference_date = plan.get("reference_date") or ref_date.isoformat()
    candidates: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    segments = plan.get("candidate_segments") or plan.get("segments") or []
    for segment in segments:
        clause = segment.get("clause", "") if isinstance(segment, dict) else str(segment)
        speaker = segment.get("speaker") if isinstance(segment, dict) else None
        if not is_actionable_clause_tool(clause):
            continue
        due = parse_due_date_tool(clause, reference_date)
        owner_info = extract_owner_tool(due["remaining_text"], speaker)
        priority = detect_priority_tool(clause)
        title = clean_task_title_tool(owner_info["remaining_text"], owner_info["owner"])
        if len(title) < 4:
            continue
        if title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        candidates.append(
            {
                "title": title[:160],
                "owner": owner_info["owner"],
                "due_date": due["due_date"],
                "priority": priority,
                "source_quote": clause,
            }
        )

    entry = make_activity_entry(
        2,
        "Extractor",
        "Extracted candidate tasks",
        f"Extracted {len(candidates)} candidate tasks with source quotes "
        "using local heuristics.",
        len(segments),
        len(candidates),
    )
    return candidates, entry


def run_validator_local(
    candidates: list[dict[str, Any]],
    notes: str,
    participants: list[str],
    today: date | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate candidates against the notes. Returns ``(validated, entry)``."""
    dropped = 0
    fixed = 0
    checked: list[dict[str, Any]] = []
    notes_lower = notes.lower()

    for task in candidates:
        quote = task.get("source_quote") or ""
        if not verify_quote_in_notes_tool(quote, notes):
            dropped += 1
            continue
        item = dict(task)
        owner = item.get("owner")
        if owner and owner.lower() not in notes_lower:
            item["owner"] = None
            fixed += 1
        if item.get("due_date") is not None:
            try:
                item["due_date"] = validate_due_date_tool(item["due_date"])
            except ExtractionError:
                item["due_date"] = None
                fixed += 1
        try:
            item["priority"] = validate_priority_tool(item.get("priority") or "Medium")
        except ExtractionError:
            item["priority"] = "Medium"
            fixed += 1
        checked.append(item)

    validated = validate_tasks_payload_tool(checked)
    # dedupe_tasks_tool returns the merged list; compute merged count from it.
    deduped = dedupe_tasks_tool(validated)
    merged_count = len(validated) - len(deduped)
    validated = deduped

    entry = make_activity_entry(
        3,
        "Validator",
        "Validated and deduplicated tasks",
        f"Checked {len(candidates)} tasks against notes: kept {len(validated)}, "
        f"dropped {dropped}, merged {merged_count} duplicate, "
        f"fixed {fixed} fields.",
        len(candidates),
        len(validated),
    )
    return validated, entry


def run_board_builder(
    validated_tasks: list[dict[str, Any]],
    meeting_title: str | None = None,
    source_mode: str = "heuristic",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Persist validated tasks. Returns ``(persisted rows, entry)``."""
    clean_tasks = validate_tasks_payload(validated_tasks)
    persisted = db.create_tasks_bulk(
        clean_tasks, meeting_title=meeting_title, source_mode=source_mode
    )
    entry = make_activity_entry(
        4,
        "Board Builder",
        "Built Kanban board",
        f"Persisted {len(persisted)} tasks to the To Do column.",
        len(validated_tasks),
        len(persisted),
    )
    return persisted, entry


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.match(
        r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL | re.IGNORECASE
    )
    if fence_match:
        return fence_match.group(1).strip()
    return text


def _parse_pipeline_output(text: str) -> AgentPipelineOutput:
    cleaned = _strip_json_fences(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ExtractionError(f"ADK pipeline output was not valid JSON: {exc}") from exc
    if isinstance(data, list):
        # Model returned a bare task list; wrap it as a validation report.
        data = {
            "plan": {"segments": []},
            "extracted_count": len(data),
            "validation": {"tasks": data},
        }
    try:
        return AgentPipelineOutput.model_validate(data)
    except Exception as exc:
        raise ExtractionError(f"ADK pipeline output failed validation: {exc}") from exc


async def run_adk_extraction_async(
    notes: str,
    meeting_title: str | None = None,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the ADK pipeline (steps 1–3). Returns ``(validated, entries 1–3)``.

    The deterministic guardrails (quote verification, validation, dedupe)
    always run over the model output — they are never skipped in AI mode.
    ADK/parse failures are wrapped in ``ExtractionError``.
    Never calls ``asyncio.run()`` here — the caller is already inside a
    running loop.
    """
    from google.genai import types

    ref_date = today or date.today()
    pipeline = build_pipeline(ref_date.isoformat())
    runner, session_service = create_runner(pipeline)
    try:
        session = await session_service.create_session(
            app_name="actionboard", user_id="actionboard-user"
        )
        title_line = (
            f"Meeting title: {meeting_title.strip()}\n"
            if meeting_title and meeting_title.strip()
            else ""
        )
        prompt = (
            "Extract concrete, actionable tasks from the meeting notes below.\n"
            f"Today's date is {ref_date.isoformat()} ({ref_date.strftime('%A')}).\n"
            f"{title_line}"
            "Return the full pipeline result as JSON matching the "
            "AgentPipelineOutput schema: plan (meeting_title, participants, "
            "task_types, candidate_count, segments), extracted_count, and "
            "validation (tasks with title, owner, due_date YYYY-MM-DD or "
            "null, priority High/Medium/Low, source_quote verbatim from the "
            "notes; dropped_count, fixed_count, merged_count, summary_note), "
            "plus planner_detail, extractor_detail, validator_detail strings.\n\n"
            "Meeting notes:\n"
            f"{notes.strip()}"
        )
        final_text: str | None = None
        async for event in runner.run_async(
            user_id="actionboard-user",
            session_id=session.id,
            new_message=types.Content(
                role="user", parts=[types.Part(text=prompt)]
            ),
        ):
            if event.is_final_response():
                parts = getattr(event.content, "parts", None) or []
                final_text = "".join(
                    getattr(part, "text", "") or "" for part in parts
                )
        if not final_text:
            raise ExtractionError("ADK pipeline returned no final response.")
        pipeline_output = _parse_pipeline_output(final_text)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"ADK pipeline failed: {exc}") from exc

    plan = pipeline_output.plan
    segments = [s.model_dump() for s in plan.segments]
    segment_count = plan.candidate_count or len(segments)
    raw_tasks = [t.model_dump() for t in pipeline_output.validation.tasks]

    # Deterministic guardrails — never skipped in AI mode.
    candidates = [
        t
        for t in raw_tasks
        if verify_quote_in_notes_tool(t.get("source_quote") or "", notes)
    ]
    dropped_guardrail = len(raw_tasks) - len(candidates)
    validated = validate_tasks_payload_tool(candidates)
    deduped = dedupe_tasks_tool(validated)
    merged_guardrail = len(validated) - len(deduped)
    validated = deduped

    planner_detail = pipeline_output.planner_detail or (
        f"Identified meeting '{plan.meeting_title}', "
        f"{len(plan.participants)} participants "
        f"({', '.join(plan.participants)}), and {segment_count} candidate segments."
        if plan.participants
        else f"Identified {segment_count} candidate segments."
    )
    extractor_detail = pipeline_output.extractor_detail or (
        f"Extracted {pipeline_output.extracted_count} candidate tasks "
        "with source quotes using the AI pipeline."
    )
    validator_detail = pipeline_output.validator_detail or (
        f"Checked {len(raw_tasks)} tasks against notes: kept {len(validated)}, "
        f"dropped {pipeline_output.validation.dropped_count + dropped_guardrail}, "
        f"merged {pipeline_output.validation.merged_count + merged_guardrail} "
        "duplicate, "
        f"fixed {pipeline_output.validation.fixed_count} fields."
    )
    entries = [
        make_activity_entry(
            1, "Planner", "Created extraction plan", planner_detail, 0, segment_count
        ),
        make_activity_entry(
            2,
            "Extractor",
            "Extracted candidate tasks",
            extractor_detail,
            segment_count,
            pipeline_output.extracted_count,
        ),
        make_activity_entry(
            3,
            "Validator",
            "Validated and deduplicated tasks",
            validator_detail,
            pipeline_output.extracted_count,
            len(validated),
        ),
    ]
    return validated, entries


async def run_extraction_workflow_async(
    notes: str,
    meeting_title: str | None = None,
    today: date | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Run the 4-step workflow. Returns ``{"mode", "count", "tasks", "activity"}``."""
    mode = get_active_mode()
    ref_date = today or date.today()

    if mode == "gemini":
        validated, activity = await run_adk_extraction_async(
            notes, meeting_title=meeting_title, today=ref_date
        )
        title = meeting_title
    else:
        plan, planner_entry = run_planner_local(
            notes, meeting_title=meeting_title, today=ref_date
        )
        candidates, extractor_entry = run_extractor_local(
            plan, notes, today=ref_date
        )
        validated, validator_entry = run_validator_local(
            candidates, notes, plan["participants"], today=ref_date
        )
        activity = [planner_entry, extractor_entry, validator_entry]
        title = plan.get("meeting_title") or meeting_title

    if persist:
        persisted, builder_entry = run_board_builder(
            validated, meeting_title=title, source_mode=mode
        )
        activity.append(builder_entry)
        return {
            "mode": mode,
            "count": len(persisted),
            "tasks": persisted,
            "activity": activity,
        }

    # No persistence: still exactly 4 activity entries; the Board Builder
    # step reports that persistence was skipped.
    activity.append(
        make_activity_entry(
            4,
            "Board Builder",
            "Skipped persistence",
            f"Persistence skipped; {len(validated)} validated tasks not stored.",
            len(validated),
            0,
        )
    )
    return {
        "mode": mode,
        "count": len(validated),
        "tasks": validate_tasks_payload(validated),
        "activity": activity,
    }


def run_extraction_workflow(
    notes: str,
    meeting_title: str | None = None,
    today: date | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Synchronous bridge for non-async callers.

    Uses ``asyncio.run()`` when no loop is active; when called inside a
    running loop, runs the async workflow on a worker thread with its own
    loop instead.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            run_extraction_workflow_async(
                notes, meeting_title=meeting_title, today=today, persist=persist
            )
        )
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            asyncio.run,
            run_extraction_workflow_async(
                notes, meeting_title=meeting_title, today=today, persist=persist
            ),
        )
        return future.result()
