"""ADK runtime isolation for ActionBoard (plan §5).

All ``google.adk`` / ``google.genai`` imports live in this module only.
This is the single swap point for the future Vertex AI Agent Engine cloud
path (plan §9): when a GCP project + credits exist, add a sibling cloud
construction here and switch ``create_runner()`` to it. No other module
needs to change.

Local execution needs only a Gemini API key as ``GOOGLE_API_KEY`` in
``.env`` (``GEMINI_API_KEY`` is accepted as a fallback alias); ADK's
``google-genai`` client reads the key from the environment at call time —
this module never reads, stores, or passes a key itself.

Note: ``SequentialAgent`` is deprecated in google-adk 2.15.1 (in favour of
``Workflow``) but still works, and the ``==2.15.1`` pin protects this
refactor — see plan §8 risk 10. Do NOT switch to ``Workflow`` here.
"""

from __future__ import annotations

import warnings
from typing import Literal

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from pydantic import BaseModel, Field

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

MODEL = "gemini-2.5-flash"
APP_NAME = "actionboard"


# ---------------------------------------------------------------------------
# Pydantic schemas (used as LlmAgent output_schema — structured output)
# ---------------------------------------------------------------------------


class CandidateSegment(BaseModel):
    speaker: str | None = None
    clause: str


class PlanResult(BaseModel):
    meeting_title: str | None = None
    participants: list[str] = Field(default_factory=list)
    task_types: list[str] = Field(default_factory=list)
    candidate_count: int = 0
    segments: list[CandidateSegment] = Field(default_factory=list)


class ExtractedTaskItem(BaseModel):
    title: str
    owner: str | None = None
    due_date: str | None = None
    priority: Literal["High", "Medium", "Low"] = "Medium"
    source_quote: str


class ExtractedTasksResult(BaseModel):
    tasks: list[ExtractedTaskItem] = Field(default_factory=list)


class ValidationReport(BaseModel):
    tasks: list[ExtractedTaskItem] = Field(default_factory=list)
    dropped_count: int = 0
    fixed_count: int = 0
    merged_count: int = 0
    summary_note: str = ""


class AgentPipelineOutput(BaseModel):
    plan: PlanResult
    extracted_count: int = 0
    validation: ValidationReport
    planner_detail: str = ""
    extractor_detail: str = ""
    validator_detail: str = ""


# ---------------------------------------------------------------------------
# Agent instructions
# ---------------------------------------------------------------------------

_PLANNER_INSTRUCTION = (
    "You are the Planner for ActionBoard meeting-notes extraction. "
    "You receive raw meeting notes, a meeting title (which may be empty), "
    "and a reference date. Use split_candidate_clauses_tool to split the "
    "notes into candidate segments and detect_participants_tool to list the "
    "participants. Identify the meeting title (use the given title, or the "
    "first non-header line of the notes), the participants, and the kinds of "
    "tasks to look for (action_items, deadlines, blockers, "
    "unassigned_followups as applicable). Return the extraction plan as "
    "structured output: meeting_title, participants, task_types, "
    "candidate_count, and the full segments list."
)

_EXTRACTOR_INSTRUCTION = (
    "You are the Extractor for ActionBoard meeting-notes extraction. "
    "You receive the raw meeting notes and the Planner's plan, available in "
    "session state as {plan}. For each candidate segment in the plan, use "
    "is_actionable_clause_tool to decide whether it is actionable, then "
    "parse_due_date_tool, extract_owner_tool, detect_priority_tool, and "
    "clean_task_title_tool in that order to build a task. Every task MUST "
    "carry a verbatim source_quote that is a substring of the notes. Drop "
    "fragments whose cleaned title is shorter than 4 characters and exact "
    "duplicate titles. Return the candidate tasks as structured output."
)

_VALIDATOR_INSTRUCTION = (
    "You are the Validator for ActionBoard meeting-notes extraction. "
    "You receive the raw meeting notes, the Planner's plan ({plan}), and the "
    "Extractor's candidate tasks, available in session state as {candidates}. "
    "Check every task against the notes: use verify_quote_in_notes_tool to "
    "confirm each source_quote is grounded in the notes (drop ungrounded "
    "tasks), clear any owner not mentioned in the notes, use "
    "validate_due_date_tool and validate_priority_tool to normalise dates "
    "and priorities (fix or clear invalid ones), then run "
    "validate_tasks_payload_tool and dedupe_tasks_tool to merge duplicates. "
    "Report dropped_count, fixed_count, and merged_count honestly. Return "
    "the validated tasks as structured output."
)


# ---------------------------------------------------------------------------
# Pipeline construction
# ---------------------------------------------------------------------------


def build_pipeline(reference_date: str) -> SequentialAgent:
    """Build the Planner → Extractor → Validator pipeline.

    ``reference_date`` is an ISO ``YYYY-MM-DD`` date string used for
    relative due-date resolution; it is embedded in the agents'
    instructions via the workflow prompt, not stored on the agents.
    """
    planner = LlmAgent(
        name="planner",
        model=MODEL,
        instruction=_PLANNER_INSTRUCTION,
        tools=[split_candidate_clauses_tool, detect_participants_tool],
        output_schema=PlanResult,
        output_key="plan",
    )
    extractor = LlmAgent(
        name="extractor",
        model=MODEL,
        instruction=_EXTRACTOR_INSTRUCTION,
        tools=[
            is_actionable_clause_tool,
            parse_due_date_tool,
            extract_owner_tool,
            detect_priority_tool,
            clean_task_title_tool,
        ],
        output_schema=ExtractedTasksResult,
        output_key="candidates",
    )
    validator = LlmAgent(
        name="validator",
        model=MODEL,
        instruction=_VALIDATOR_INSTRUCTION,
        tools=[
            verify_quote_in_notes_tool,
            validate_due_date_tool,
            validate_priority_tool,
            validate_tasks_payload_tool,
            dedupe_tasks_tool,
        ],
        output_schema=ValidationReport,
        output_key="validated_tasks",
    )
    with warnings.catch_warnings():
        # SequentialAgent is deprecated in ADK 2.15.1 but still works and
        # is pinned by this refactor (plan §8 risk 10). Silence only this
        # known warning at construction; do not hide other warnings.
        warnings.filterwarnings(
            "ignore",
            message=".*SequentialAgent is deprecated.*",
            category=DeprecationWarning,
        )
        pipeline = SequentialAgent(
            name="actionboard_pipeline",
            sub_agents=[planner, extractor, validator],
        )
    return pipeline


def create_runner(
    pipeline: SequentialAgent,
) -> tuple[Runner, InMemorySessionService]:
    """Build a Runner for the pipeline.

    Returns ``(runner, session_service)`` — the caller needs the session
    service to create the session (``create_session`` is a coroutine and
    must be awaited; see plan §2.2).
    """
    session_service = InMemorySessionService()
    runner = Runner(
        app_name=APP_NAME,
        agent=pipeline,
        session_service=session_service,
    )
    return runner, session_service
