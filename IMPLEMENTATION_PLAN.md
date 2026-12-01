# ActionBoard — Implementation Plan: Multi-Agent Workflow on Google's Agent Development Kit (ADK)

> **Status:** PLAN ONLY, except Step 0. No application code was written, nothing submitted.
> **Step 0 (ADK smoke test) DONE 2026-12-01:** `google-adk==2.15.1` installed in the
> project venv; `tests/test_adk_smoke.py` passes (offline construction, no key, no
> network call); full suite 64 passed (63 existing + 1 smoke test).
> **Generated:** 2026-12-01 by the Antigravity CLI (`~/.local/bin/agy --mode plan`) from a prompt
> grounded in the real code, then verified and corrected against the code by the planning agent.
> The agy draft lives at `.gemini/antigravity-cli/brain/3a0dedbc-48f6-4401-bb13-fc432514b39a/implementation_plan.md`
> (outside the repo). This file is the corrected, authoritative plan.
> **Supersedes:** the earlier hand-rolled `workflow.py` agent-class design — that approach is
> obsolete and must NOT be implemented.
> **Direction change (2026-12-01):** the original version of this plan built the agent layer
> on the Google Antigravity SDK (`google-antigravity==0.1.24`). That direction is
> **SUPERSEDED by ADK** — see §14. Do NOT build the agents on the Antigravity SDK.
> The Antigravity SDK survives only as the alternative local runtime named in §2.6;
> its full write-up goes in `ANTIGRAVITY.md` later, by the integration step, not here.

## 0. Goal

Replace the single extraction function (`extractor.extract_tasks`) with a real four-step
multi-agent workflow — **Planner → Extractor → Validator → Board Builder** — built on
Google's **Agent Development Kit (ADK)** (`google-adk`, pinned `==2.15.1`, verified
installed — see §2) for AI mode, with a deterministic Local-mode fallback that runs the
**same four steps over the same tool wrappers** without an LLM. Every run emits an ordered
`activity` log; the API returns it; the Kanban UI shows it; all 63 existing tests stay green;
the Q4 sample still yields exactly 6 tasks.

```mermaid
flowchart LR
    Notes["Meeting Notes + Title"] --> S1["1. Planner<br/>(ADK LlmAgent)"]
    S1 -->|"plan + segments"| S2["2. Extractor<br/>(ADK LlmAgent)"]
    S2 -->|"candidate tasks"| S3["3. Validator<br/>(ADK LlmAgent)"]
    S3 -->|"validated tasks"| S4["4. Board Builder<br/>(db.create_tasks_bulk)"]
    S4 --> Out["API Response:<br/>mode, count, tasks, activity[1..4]"]
```

## 1. Current state (verified against the code, 2026-12-01)

- `app.py` (323 lines): FastAPI. `POST /api/extract` and `POST /api/extract-file` call
  `extract_tasks(...)` then `create_tasks_bulk(...)` and return
  `{"mode", "count", "tasks"}`. `GET /api/health` returns `{"status": "ok", "mode": ...}`.
  `extract_from_file` is already `async def`; `extract_from_notes` is sync.
- `extractor.py` (653 lines): `extract_tasks(notes, meeting_title=None, today=None) ->
  (mode, tasks)`; mode `"gemini"` (Gemini 2.5 Flash via HTTPS when a Gemini API key is
  set — see the key rule in §2.5) or `"heuristic"` (local regex/keyword fallback).
  Existing reusable helpers:
  `dedupe_tasks()`, `validate_tasks_payload()`, `validate_due_date()`,
  `validate_priority()`, `get_active_mode()`, `extract_with_heuristic()`,
  plus private helpers `_split_into_candidate_clauses`, `_is_actionable_clause`,
  `_parse_due_date_heuristic`, `_extract_owner_heuristic`, `_detect_priority_heuristic`,
  `_clean_task_title`, `_merge_duplicate_tasks`, `_NON_OWNER_WORDS`.
- `db.py`: SQLite via stdlib `sqlite3`; `create_tasks_bulk(items, meeting_title, source_mode)`
  inserts with `status='To Do'`; `source_mode` CHECK constraint is
  `('gemini', 'heuristic', 'manual')` — **schema unchanged by this refactor**.
- `summary.py`: Markdown summary from `list_tasks()` — untouched.
- UI: `static/index.html` + `static/app.js` + `static/styles.css` (Material 3).
  `app.js` already maps `"gemini"` → `"AI mode — Gemini 2.5 Flash"` in `updateModeBadge`
  and `"heuristic"` → `"Heuristic mode — set GEMINI_API_KEY for AI extraction"`;
  the honest-label wording changes to `"Local mode"` (see §7).
- Tests: **63 passing** (`.venv/bin/pytest -q`, Python 3.12.3). `tests/conftest.py` has an
  autouse fixture deleting `GEMINI_API_KEY` (tests never hit Gemini) and patches
  `db.get_connection` for DB isolation (patching `db.DB_PATH` alone does NOT work because
  `db.py` binds `DB_PATH` as a default argument at `def` time). **The fixture must
  also delete `GOOGLE_API_KEY`** once ADK lands — see §2.5 / §8 risk 11.
- `requirements.txt`: `fastapi>=0.115.0`, `uvicorn>=0.30.0`, `requests>=2.32.0`,
  `python-multipart>=0.0.9`, plus `google-adk==2.15.1` (added 2026-12-01 after the
  Step 0 smoke test passed — see §2). ADK is **installed in the project venv**.
- Verified probe numbers (run 2026-12-01, `today=2026-11-30`):
  | Sample | Segments | Pre-dedupe candidates | Final tasks |
  |---|---|---|---|
  | `q4_launch_sync.txt` | 18 | 7 | **6** (two shipping-banner mentions merge into 1; banner owned by Sam, due `2026-12-07`) |
  | `warehouse_ops_standup.txt` | 15 | 6 | **6** |
  | `customer_support_retro.txt` | 11 | 6 | **6** |

## 2. Step 0 — ADK smoke test (GATE: passed 2026-12-01 before any app wiring)

### 2.1 Pinned ADK version — verified 2026-12-01

- **Package:** `google-adk==2.15.1` — latest on PyPI at revision time
  (`https://pypi.org/pypi/google-adk/json`, `info.version == 2.15.1`),
  `requires_python >= 3.11` (project venv is Python 3.12.3 — compatible).
  Summary: "Agent Development Kit".
- **Install command (project venv) — already run, clean:**
  ```bash
  .venv/bin/pip install google-adk==2.15.1
  ```
  Install succeeded with no errors (`pip check`: "No broken requirements found").
  `google-adk==2.15.1` was added to `requirements.txt` **after** Tier (a) passed.
  Do not upgrade the pin during this refactor — ADK moves fast and
  `SequentialAgent` is already deprecated in this version (see §8 risk 10).

### 2.2 Verified ADK API surface (from the installed package, 2.15.1 — not from memory)

Inspected in the sandbox with `inspect.signature` / `model_fields` on the installed
package, then exercised by the smoke test (§2.3). Exact names:

- `from google.adk.agents import LlmAgent, SequentialAgent`
- `from google.adk.runners import Runner`
- `from google.adk.sessions import InMemorySessionService`
- `from google.adk.tools import FunctionTool` (explicit wrapper; see tools note below)
- `from google.genai import types` → `types.Content(role="user",
  parts=[types.Part(text=...)])` for the first user message.
- **`LlmAgent(name=..., model="gemini-2.5-flash", instruction=..., tools=[...],
  output_schema=...)`** — a Pydantic model; `name` is the only required field.
  `tools` accepts `list[Callable | BaseTool | BaseToolset]` — **plain Python
  functions are accepted directly**; `FunctionTool(func)` is the explicit
  wrapper. `output_schema` accepts a Pydantic model class, a dict, or a
  `google.genai.types.Schema` — this is the **structured-output mechanism**
  (the old plan's §2.4 open question is RESOLVED: it exists, as `output_schema`
  on `LlmAgent`). `output_key` (field, `str | None`) writes an agent's output
  into session state so a later step can reference it.
- **`SequentialAgent(name=..., sub_agents=[planner, extractor, validator])`** —
  runs its `sub_agents` in order; `sub_agents` is a plain list of `BaseAgent`.
  It is the root agent passed to `Runner` (it is NOT a sub-agent of an
  `LlmAgent`). ⚠️ **Deprecated in 2.15.1** — see §8 risk 10; it still works
  (smoke test passes) and the pin protects this refactor.
- **`Runner(app_name="actionboard", agent=<SequentialAgent>,
  session_service=<InMemorySessionService>)`** — `session_service` is a
  **required keyword-only argument** (no default). `runner.run_async(user_id=...,
  session_id=..., new_message=...)` is an async generator of `Event`s;
  `event.is_final_response()` marks the final event; the text lives in
  `event.content.parts[].text`. There is also a sync `runner.run(...)`.
- **`InMemorySessionService()`** — no-arg construction. `create_session(*,
  app_name=..., user_id=..., state=..., session_id=...)` **is a coroutine —
  await it** (e.g. inside the app's async path, or via `asyncio.run` in a
  script). A sync twin exists: `create_session_sync(...)` (same kwargs,
  returns the `Session` directly). Both verified working in the smoke test.
- **No key, no network at construction time:** building `LlmAgent`s, the
  `SequentialAgent`, the `Runner`, and creating a session all succeed with
  neither `GOOGLE_API_KEY` nor `GEMINI_API_KEY` set. The model is only
  contacted when `runner.run_async(...)` / `runner.run(...)` is iterated.

### 2.3 Smoke test — PASSED 2026-12-01

| Tier | Preconditions | What it runs | Result |
|---|---|---|---|
| **(a) Offline construction** | `GOOGLE_API_KEY` **and** `GEMINI_API_KEY` unset | `tests/test_adk_smoke.py::test_adk_smoke_offline_construction_without_key`: imports ADK; builds 3 `LlmAgent`s (`planner` / `extractor` / `validator`, model `gemini-2.5-flash`, plain-function tool, `output_schema` on Planner); builds `SequentialAgent` and asserts sub-agent order; builds `Runner(app_name="actionboard", agent=..., session_service=InMemorySessionService())`; creates a session via awaited `create_session` **and** via `create_session_sync`; asserts session ids differ and fields round-trip. No `.run_async()` call — the model is never invoked. | ✅ **PASS** — `1 passed` (2026-12-01). Full suite after adding it: **64 passed** (63 existing + 1 smoke test), 0 failures. |
| **(b) Live run** | A Gemini API key present in environment (user-supplied only; **never invented or fetched**) | Iterate `runner.run_async(...)` once with a trivial prompt; assert a non-empty final response and clean shutdown. | **Not run** — no key exists in this sandbox. Deferred, not a failure. Manual/optional only, never in the default suite, and must never require a key in CI. |

The smoke test lives in `tests/test_adk_smoke.py` (Tier (a) only). It is part of the
default suite: it needs no key and makes no network call.

### 2.4 What Step 0 settled (was "UNVERIFIED" in the Antigravity version of this plan)

1. **Structured output: CONFIRMED.** `LlmAgent` has an `output_schema` field
   (Pydantic model class accepted — verified by construction in the smoke test).
   §5 schemas are therefore declared as `output_schema=<Pydantic model>` on the
   relevant `LlmAgent`. The JSON-parse + `validate_tasks_payload_tool` fallback
   stays as a guardrail anyway: `output_schema` constrains the model, it does not
   replace the deterministic validation in §3/§6.
2. **Tool registration: CONFIRMED.** Plain functions go directly in
   `LlmAgent(tools=[fn, ...])`; `FunctionTool(fn)` is the explicit equivalent.
   No parent-agent tool-union rule exists in ADK (that was Antigravity-specific
   and is dropped — each `LlmAgent` simply declares its own tool subset).
3. **Session creation: CONFIRMED coroutine.** `InMemorySessionService.create_session`
   must be awaited; `create_session_sync` is the sync alternative. The workflow
   (§6) awaits it inside the FastAPI async path — never `asyncio.run()` there.
4. **SequentialAgent deprecation: CONFIRMED, new risk.** See §8 risk 10.

### 2.5 API-key rule (DECIDED — read this before touching `extractor.py` or `conftest.py`)

- **AI mode is enabled when `GOOGLE_API_KEY` is set. `GEMINI_API_KEY` is accepted
  as a fallback alias.** This is not a hand-rolled rule: ADK's underlying
  `google-genai` client reads both environment variables and **prefers
  `GOOGLE_API_KEY` when both are set** (verified in the installed
  `google-genai` `_api_client`: "Gets the API key from environment variables,
  prioritizing GOOGLE_API_KEY"; "Both GOOGLE_API_KEY and GEMINI_API_KEY are set.
  Using GOOGLE_API_KEY."). ADK itself needs no key at construction time (§2.2);
  the key is only consumed when the model is actually called.
- **Consequences (all implementation steps, §11):**
  - `extractor.get_active_mode()` must return `"gemini"` when **either**
    `GOOGLE_API_KEY` or `GEMINI_API_KEY` is set (non-empty after strip), else
    `"heuristic"`. Today it checks only `GEMINI_API_KEY` — that is a bug under
    this rule and must be fixed in the same step.
  - `tests/conftest.py` autouse fixture `_force_heuristic_mode` must delete
    **both** `GOOGLE_API_KEY` and `GEMINI_API_KEY` (today it deletes only
    `GEMINI_API_KEY`). Otherwise a `GOOGLE_API_KEY` present in the environment
    would silently flip the whole suite into AI mode.
  - `.env.example` gains `GOOGLE_API_KEY=<redacted>` as the primary line, with
    `GEMINI_API_KEY` kept and documented as the accepted alias. `.env` itself is
    never committed.
  - Mode strings stay `"gemini"` / `"heuristic"` everywhere (API, DB
    `source_mode` CHECK, UI labels) — the key rule changes **which env vars**
    select AI mode, never the mode strings.
- **Local execution needs only the key in `.env` (no GCP project).** The cloud
  path (Vertex AI Agent Engine) still needs a GCP Project ID + credits and is
  BLOCKED — see §9.

### 2.6 Alternatives considered

- **Google Antigravity SDK (`google-antigravity==0.1.24`) — alternative local
  runtime, NOT chosen.** The original version of this plan (2026-12-01, from the
  Antigravity CLI plan run) built the agent layer on it. It was superseded by
  ADK: ADK is Google's supported agent framework with a stable local path
  (`Runner` + `InMemorySessionService` + `GOOGLE_API_KEY`, no GCP project), a
  verified structured-output mechanism (`output_schema`), and a documented
  Vertex AI Agent Engine deploy path for later; the Antigravity SDK is
  Alpha / Research Preview (`Development Status 3 - Alpha`), its structured-output
  mechanism was unverified in the docs read, and it bundles a compiled Go
  `localharness` runtime binary. Do not build the agents on it. Its full
  write-up goes in `ANTIGRAVITY.md` later, by the integration step — not by
  this refactor.

## 3. The four agents (ADK `LlmAgent`s under a `SequentialAgent` root; Board Builder is code, not an LLM)

Root agent: one ADK `SequentialAgent` (`agent_runtime.build_pipeline`, §5) whose
`sub_agents` are three `LlmAgent`s — Planner, Extractor, Validator — run in that
fixed order. Board Builder is the deterministic persistence step — it is **not** an
LLM agent (persisting to SQLite must never depend on model output format).
There is no "parent LlmAgent + static subagents" shape in ADK: the
`SequentialAgent` itself is the orchestrator, and each `LlmAgent` declares its
own `instruction` and its own `tools` subset (§4). Chaining between steps uses
each agent's `output_key` (Planner → `plan`, Extractor → `candidates`,
Validator → `validated_tasks`) plus the shared session state; the exact
`output_key` / state-reference wiring is confirmed against the installed ADK
during implementation (§5) — the activity-log contract in §6.1 does not depend
on it.

| Step | Agent | Inputs | Tools (from §4) | Outputs |
|---|---|---|---|---|
| 1 | **Planner** (`LlmAgent name="planner"`) | `notes`, `meeting_title`, `today` | `split_candidate_clauses_tool`, `detect_participants_tool` | `ExtractionPlan`: `{meeting_title, reference_date, participants, task_types, focus_instructions, candidate_segments}` + activity entry (`tasks_in=0`, `tasks_out=<segment count>`) |
| 2 | **Extractor** (`LlmAgent name="extractor"`) | `notes`, `plan`, `today` | `is_actionable_clause_tool`, `parse_due_date_tool`, `extract_owner_tool`, `detect_priority_tool`, `clean_task_title_tool` | `list[ExtractedTask]`: `{title, owner, due_date, priority, source_quote}` + activity entry (`tasks_in=<segments>`, `tasks_out=<candidates>`) |
| 3 | **Validator** (`LlmAgent name="validator"`) | `notes`, `plan`, `tasks` (candidates), `today` | `verify_quote_in_notes_tool`, `validate_due_date_tool`, `validate_priority_tool`, `validate_tasks_payload_tool`, `dedupe_tasks_tool` | `list[ValidatedTask]` (same 5 fields, cleaned) + activity entry (`tasks_in=<candidates>`, `tasks_out=<validated>`); detail must report kept/dropped/merged/fixed counts |
| 4 | **Board Builder** (deterministic function, not a subagent) | validated tasks, `meeting_title`, `source_mode` | `db.create_tasks_bulk` (via `import db`) | persisted Kanban rows (`id`, `status="To Do"`, timestamps) + activity entry (`tasks_in=<validated>`, `tasks_out=<persisted>`) |

**Agent behaviour (both modes):**
- **Planner:** identifies the meeting (title from input or first non-header line), the
  participants, and what kinds of tasks to look for (`task_types`, e.g.
  `"action_items"`, `"deadlines"`, `"blockers"`, `"unassigned_followups"`); produces the
  extraction plan. Local mode: participants via `detect_participants_tool`, segments via
  `split_candidate_clauses_tool`. AI mode: same tools available to the `LlmAgent`; the
  model may additionally infer `task_types`/`focus_instructions` from the notes.
- **Extractor:** executes the plan. Every task carries a verbatim `source_quote`
  (a substring of `notes`). Local mode: iterate `plan["candidate_segments"]`, apply the
  five tools in order, drop fragments < 4 chars and exact duplicate titles (same
  behaviour as today's `extract_with_heuristic`).
- **Validator:** checks every task against the source text — quote grounded in `notes`?
  owner actually mentioned? date resolvable to `YYYY-MM-DD`? priority valid? — fixes or
  drops bad ones, merges duplicates via `dedupe_tasks_tool`. AI mode: the model reviews
  `(notes, plan, candidates)` for ungrounded owners/dates/false positives/semantic
  duplicates, **then** the same deterministic guardrails run
  (`verify_quote_in_notes_tool`, `validate_*_tool`, `dedupe_tasks_tool`,
  `validate_tasks_payload_tool`) — the deterministic checks are never skipped in AI mode.
- **Board Builder:** strips `source_quote` (the DB has no such column) and persists via
  `db.create_tasks_bulk(clean_tasks, meeting_title=..., source_mode=...)`.

## 4. Tool layer — `agent_tools.py` (NEW)

Thin, typed, JSON-serializable public wrappers around existing `extractor.py` helpers.
**Do not rewrite any heuristic logic.** Every tool is usable by both the ADK agents
and the deterministic Local pipeline (same tools, no LLM, in Local mode).
**Registration (verified, §2.2):** ADK tools are plain Python functions — pass them
directly as `LlmAgent(tools=[fn, ...])`, or wrap explicitly with
`FunctionTool(fn)` from `google.adk.tools`. Both forms were confirmed against the
installed package; prefer plain functions (simplest, and what the Local pipeline
already calls). Each `LlmAgent` declares only its own subset (§3); there is no
parent-agent tool-union rule in ADK.

| Tool function in `agent_tools.py` | Wraps (`extractor.py`) | Return shape |
|---|---|---|
| `split_candidate_clauses_tool(notes: str) -> list[dict]` | `_split_into_candidate_clauses` | `[{"speaker": str \| None, "clause": str}, ...]`; excludes transcript header labels from speaker detection (see §8 risk 1) |
| `detect_participants_tool(notes: str) -> list[str]` | `_split_into_candidate_clauses` + `_NON_OWNER_WORDS` | Deduplicated, ordered participant names; `"Date"` and header labels excluded |
| `is_actionable_clause_tool(clause: str) -> bool` | `_is_actionable_clause` | `bool` |
| `parse_due_date_tool(text: str, reference_date: str \| None = None) -> dict` | `_parse_due_date_heuristic` | `{"due_date": str \| None, "remaining_text": str}`; `reference_date` is ISO `YYYY-MM-DD`, defaults to `date.today()` |
| `extract_owner_tool(clause: str, speaker: str \| None = None) -> dict` | `_extract_owner_heuristic` | `{"owner": str \| None, "remaining_text": str}` |
| `detect_priority_tool(text: str) -> str` | `_detect_priority_heuristic` | `"High" \| "Medium" \| "Low"` |
| `clean_task_title_tool(raw_clause: str, owner: str \| None = None) -> str` | `_clean_task_title` | Cleaned title string |
| `validate_due_date_tool(value: str \| None) -> str \| None` | `validate_due_date` | Normalised `YYYY-MM-DD` or `None`; raises `ExtractionError` on bad input |
| `validate_priority_tool(value: str) -> str` | `validate_priority` | Normalised priority; raises `ExtractionError` on bad input |
| `validate_tasks_payload_tool(tasks: list[dict]) -> list[dict]` | `validate_tasks_payload` | Validates the 4 core fields **and re-attaches each item's `source_quote`** (see §8 risk 2) |
| `dedupe_tasks_tool(tasks: list[dict]) -> list[dict]` | `dedupe_tasks` | Merged tasks; `source_quote` preserved from the kept/more-complete task |
| `verify_quote_in_notes_tool(quote: str, notes: str) -> bool` | *(new, small helper)* | Whitespace/case-normalised substring (or high token-overlap) check that a `source_quote` is grounded in `notes` |

## 5. ADK runtime isolation — `agent_runtime.py` (NEW)

All `google.adk` (and `google.genai`) imports live in this one module. This is the
**Agent Platform integration point** (see §9).

- **Model:** every `LlmAgent` uses `model="gemini-2.5-flash"` (same model as the
  current direct-Gemini path). The key is read from the environment by ADK's
  `google-genai` client at call time (§2.5) — `agent_runtime` never reads, stores,
  or passes a key itself.
- **Pydantic schemas** (declared as `output_schema=<model>` on the relevant
  `LlmAgent` — the mechanism is verified, §2.4 item 1):
  - `CandidateSegment`: `speaker: str | None`, `clause: str`
  - `PlanResult`: `meeting_title: str | None`, `participants: list[str]`,
    `task_types: list[str]`, `candidate_count: int`, `segments: list[CandidateSegment]`
  - `ExtractedTaskItem`: `title: str`, `owner: str | None`, `due_date: str | None`,
    `priority: Literal["High", "Medium", "Low"]`, `source_quote: str`
  - `ValidationReport`: `tasks: list[ExtractedTaskItem]`, `dropped_count: int`,
    `fixed_count: int`, `merged_count: int`, `summary_note: str`
  - `AgentPipelineOutput`: `plan: PlanResult`, `extracted_count: int`,
    `validation: ValidationReport`, `planner_detail: str`, `extractor_detail: str`,
    `validator_detail: str`
  - `output_schema` assignment (to confirm in implementation, not assumed beyond
    the field's existence): Planner → `PlanResult`, Extractor →
    `list[ExtractedTaskItem]` (or a wrapper model holding it), Validator →
    `ValidationReport`. The final pipeline output is still parsed as JSON text
    from the final event and re-validated by the deterministic guardrails (§6) —
    `output_schema` constrains the model, it does not replace validation.
- **The three agents** (`LlmAgent`, each with its own `instruction` and its tool
  subset from §3):
  - `planner = LlmAgent(name="planner", model="gemini-2.5-flash",
    instruction=<planner prompt>, tools=[split_candidate_clauses_tool,
    detect_participants_tool], output_schema=PlanResult, output_key="plan")`
  - `extractor = LlmAgent(name="extractor", model="gemini-2.5-flash",
    instruction=<extractor prompt>, tools=[<its 5 tools>],
    output_schema=<task-list model>, output_key="candidates")`
  - `validator = LlmAgent(name="validator", model="gemini-2.5-flash",
    instruction=<validator prompt>, tools=[<its 5 tools>],
    output_schema=ValidationReport, output_key="validated_tasks")`
  - `output_key` wiring (how the Extractor's instruction references the Planner's
    `{plan}` state, and the Validator's references `{candidates}`) is the one
    remaining ADK detail to confirm against the installed package during
    implementation — the smoke test verified the field exists and the agents
    construct; it did not exercise state passing, because that needs a live
    model call (Tier (b), §2.3). If state-reference templating does not behave
    as expected, fall back to: `workflow.py` runs the three `LlmAgent`s as
    three separate `Runner.run_async` calls, feeding each step's parsed output
    into the next step's prompt explicitly. The activity-log contract (§6.1)
    is identical either way.
- **Root pipeline:** `SequentialAgent(name="actionboard_pipeline",
  sub_agents=[planner, extractor, validator])`. No shell/code-execution tools:
  do not attach a code executor or any write-capable built-in tool; the agents
  can only call the §4 tool functions and return text.
- **Public functions:**
  ```python
  def build_pipeline(reference_date: str) -> SequentialAgent
  def create_runner(pipeline: SequentialAgent) -> Runner
  ```
  `build_pipeline` creates the three `LlmAgent`s and the `SequentialAgent`;
  `create_runner` builds `Runner(app_name="actionboard", agent=pipeline,
  session_service=InMemorySessionService())` and returns `(runner, session_service)`
  (or holds the session service internally — pick one, document it; the Runner
  needs the service at construction, §2.2, and the workflow needs it to create
  the session). `build_pipeline` is the **single swap point** for the future
  cloud path (§9).

## 6. Workflow orchestrator + activity-log contract — `workflow.py` (NEW)

Coordinates the 4 steps in both modes, sharing `agent_tools.py` and `db.create_tasks_bulk`.

### 6.1 Exact activity-log entry shape

Every `run_extraction_workflow*` call returns an ordered `activity` list of **exactly
4 entries** — one per step, even when the notes contain 0 actionable tasks. Each entry
has exactly these 6 keys:

```python
class ActivityEntry(TypedDict):
    step: int       # 1, 2, 3, or 4
    agent: str      # "Planner" | "Extractor" | "Validator" | "Board Builder"
    action: str     # short verb phrase, e.g. "Created extraction plan"
    detail: str     # concrete counts/names/reasons from the step
    tasks_in: int   # task/segment count entering the step
    tasks_out: int  # task/segment count leaving the step
```

Count convention (fixed, so handoff tests can assert it):
Planner `tasks_out` = candidate segment count; Extractor `tasks_in` = segments,
`tasks_out` = candidates; Validator `tasks_in` = candidates, `tasks_out` = validated;
Board Builder `tasks_in` = validated, `tasks_out` = persisted.
Example for `samples/q4_launch_sync.txt` (Local mode):

```json
[
  {"step": 1, "agent": "Planner", "action": "Created extraction plan",
   "detail": "Identified meeting 'Northwind Traders - Q4 Catalog Launch Sync', 4 participants (Alex, Priya, Sam, Jordan), and 18 candidate segments.",
   "tasks_in": 0, "tasks_out": 18},
  {"step": 2, "agent": "Extractor", "action": "Extracted candidate tasks",
   "detail": "Extracted 7 candidate tasks with source quotes using local heuristics.",
   "tasks_in": 18, "tasks_out": 7},
  {"step": 3, "agent": "Validator", "action": "Validated and deduplicated tasks",
   "detail": "Checked 7 tasks against notes: kept 6, dropped 0, merged 1 duplicate, fixed 0 fields.",
   "tasks_in": 7, "tasks_out": 6},
  {"step": 4, "agent": "Board Builder", "action": "Built Kanban board",
   "detail": "Persisted 6 tasks to the To Do column.",
   "tasks_in": 6, "tasks_out": 6}
]
```

### 6.2 Public function signatures (`workflow.py`)

```python
def make_activity_entry(step: int, agent: str, action: str, detail: str,
                        tasks_in: int, tasks_out: int) -> dict[str, Any]: ...

def run_planner_local(notes: str, meeting_title: str | None = None
                      ) -> tuple[dict[str, Any], dict[str, Any]]:
    """-> (plan, activity_entry). Uses detect_participants_tool +
    split_candidate_clauses_tool; resolves meeting_title fallback from the
    first non-header line if omitted; classifies task_types."""

def run_extractor_local(plan: dict[str, Any], notes: str,
                        today: date | None = None
                        ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """-> (candidate tasks with source_quote, activity_entry). Iterates
    plan['segments']; applies the five extractor tools in order; drops
    fragments < 4 chars and exact duplicate titles (same as
    extract_with_heuristic today)."""

def run_validator_local(candidates: list[dict[str, Any]], notes: str,
                        participants: list[str], today: date | None = None
                        ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """-> (validated tasks, activity_entry). Verifies quotes, clears
    ungrounded owners, validates/normalises dates and priorities,
    validates via validate_tasks_payload_tool (source_quote preserved
    alongside), dedupes via dedupe_tasks_tool."""

def run_board_builder(validated_tasks: list[dict[str, Any]],
                      meeting_title: str | None = None,
                      source_mode: str = "heuristic"
                      ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """-> (persisted task rows, activity_entry). Strips source_quote via
    validate_tasks_payload, then db.create_tasks_bulk(...) using
    `import db` (never a copied DB_PATH)."""

async def run_adk_extraction_async(notes: str, meeting_title: str | None = None,
                                   today: date | None = None
                                   ) -> tuple[list[dict[str, Any]],
                                              list[dict[str, Any]]]:
    """-> (validated tasks, activity entries 1-3). Builds the pipeline via
    agent_runtime.build_pipeline(ref_date) and a Runner via
    agent_runtime.create_runner(pipeline); creates the session with
    `await session_service.create_session(app_name="actionboard",
    user_id="actionboard-user")` (a coroutine — await it, §2.2); then
    iterates `runner.run_async(user_id=..., session_id=session.id,
    new_message=types.Content(role="user", parts=[types.Part(text=prompt)]))`,
    collects the `event.is_final_response()` event, parses its text as JSON
    into AgentPipelineOutput (mechanism per §2.4), then runs the deterministic
    guardrails (validate_tasks_payload_tool + dedupe_tasks_tool). Wraps
    ADK/parse failures in ExtractionError. Never calls asyncio.run() here —
    the caller is already inside FastAPI's running loop."""

async def run_extraction_workflow_async(notes: str, meeting_title: str | None = None,
                                        today: date | None = None,
                                        persist: bool = True) -> dict[str, Any]:
    """-> {"mode", "count", "tasks", "activity"}. Dispatches on
    get_active_mode() (key rule §2.5 — "gemini" when GOOGLE_API_KEY or
    GEMINI_API_KEY is set): "gemini" -> run_adk_extraction_async; "heuristic" ->
    run_planner_local -> run_extractor_local -> run_validator_local.
    If persist, runs run_board_builder(..., source_mode=mode)."""

def run_extraction_workflow(notes: str, meeting_title: str | None = None,
                            today: date | None = None,
                            persist: bool = True) -> dict[str, Any]:
    """Synchronous bridge for non-async callers: asyncio.run() when no loop
    is active, thread-executor fallback when called inside a running loop.
    Returns {"mode", "count", "tasks", "activity"}."""
```

### 6.3 Exact API response change (`app.py`)

`POST /api/extract` and `POST /api/extract-file` return:

```json
{
  "mode": "heuristic",
  "count": 6,
  "tasks": ["<persisted task rows, unchanged shape>"],
  "activity": ["<4 ordered ActivityEntry dicts per §6.1>"]
}
```

- Existing fields `mode` (`"gemini"` / `"heuristic"` — **unchanged strings**),
  `count`, `tasks` are unchanged. Only `"activity"` is added.
- `GET /api/health` unchanged (`{"status": "ok", "mode": ...}`).
- Error behaviour unchanged: empty notes → 400/422 as today; `ExtractionError`
  (including ADK failures in AI mode) → 502.
- `app.py` changes: import `run_extraction_workflow_async` from `workflow`;
  convert `extract_from_notes` to `async def` (matching `extract_from_file`) and
  `await run_extraction_workflow_async(notes=..., meeting_title=..., persist=True)`;
  same call in `extract_from_file`. Remove the direct `create_tasks_bulk` calls from
  both endpoints (persistence now happens inside Board Builder).

## 7. UI — "Agent activity" panel + honest mode labels

### `static/index.html` (MODIFY)
- All existing element IDs stay untouched.
- Add, inside `<main class="main-grid">` between the input card and the board section:
  ```html
  <section id="activityPanel" class="surface-card activity-card" aria-labelledby="activity-heading">
    <h2 id="activity-heading" class="section-title">Agent activity</h2>
    <span id="activityModePill" class="count-pill hidden"></span>  <!-- "AI mode" | "Local mode" -->
    <p id="activityEmpty" class="activity-empty">Run extraction to see the 4-step agent workflow (Planner → Extractor → Validator → Board Builder).</p>
    <ol id="activityList" class="activity-list hidden" aria-live="polite"></ol>
  </section>
  ```
  Each `<li class="activity-step" data-step="1..4">` rendered by JS shows: step number,
  agent name, action, detail, and an in → out count chip (`"${tasks_in} in → ${tasks_out} out"`).

### `static/app.js` (MODIFY)
- Cache `#activityPanel`, `#activityModePill`, `#activityEmpty`, `#activityList` in `els`.
- Add `renderActivity(activity, mode)`; call it in `handleExtract()` with
  `result.activity` and `result.mode`.
- Honest labels: `"gemini"` → `"AI mode"`, `"heuristic"` → `"Local mode"` — in
  `updateModeBadge(mode)` and in the `handleExtract()` status banner. The fallback is
  **never** labelled as an AI agent. Keep `#modeBadge`, `#modeBadgeText`,
  `.mode-gemini`, `.mode-heuristic` classes.
- **Do not touch** any line asserted by `tests/test_kanban.py`: the `.kanban-column`
  drop handler, `moveTask`, `refreshBoard()`, drag/drop wiring (§8 risk 5).

### `static/styles.css` (MODIFY)
- Material 3 tonal styles for `.activity-card`, `.activity-list`, `.activity-step`,
  `.activity-step-badge`, `.activity-counts-chip`, `.activity-empty`, reusing the
  existing `--md-*` CSS custom properties; responsive `@media (max-width: 600px)` rules
  matching the existing breakpoints.

## 8. Risks & existing-code constraints (verified)

1. **False participant `"Date"` (Q4).** `_split_into_candidate_clauses`
   (`extractor.py`) matches the header line `Date: Nov 30` in `q4_launch_sync.txt`
   because `"Date"` is not in `_NON_OWNER_WORDS` — naive speaker extraction yields
   participants `['Alex', 'Date', 'Jordan', 'Priya', 'Sam']`. Fix: add `"Date"` and
   header labels (`Topic`, `Subject`, `Agenda`, `Attendees`, `Participants`,
   `Location`, `Time`, `Meeting`, `Title`, `Summary`) to `_NON_OWNER_WORDS` (or a
   dedicated `_HEADER_LABELS` check in `_split_into_candidate_clauses`) so `Date`
   never becomes a speaker — and so `current_speaker` cannot leak `"Date"` onto a
   following `"I'll ..."` line. Verify Q4 still yields 18 segments → 7 → 6.
2. **`validate_tasks_payload()` strips `source_quote`.** It rebuilds each task dict
   with only `title`, `owner`, `due_date`, `priority` (verified by probe). `source_quote`
   must be captured **before** calling it and re-attached after — in
   `validate_tasks_payload_tool` and anywhere else validation runs. Board Builder
   strips it again (via `validate_tasks_payload`) before `db.create_tasks_bulk`,
   since the DB has no `source_quote` column.
3. **`_merge_duplicate_tasks` and `source_quote`.** It starts from `dict(kept)`, so a
   `source_quote` present only on the dropped duplicate is lost. Update it to fill a
   missing `source_quote` from the other task when merging.
4. **Circular import `extractor.py` ↔ `workflow.py`.** `workflow.py` imports tool
   wrappers from `extractor.py`; if `extract_tasks()` (in `extractor.py`) delegates to
   `workflow.run_extraction_workflow(persist=False)` to stay backward-compatible, a
   top-level import would be circular. **Fix: lazy import of `workflow` inside
   `extract_tasks()`** (or keep `extract_tasks` implemented directly in `extractor.py`
   and have `workflow` call it — pick one, document it; the lazy import is the
   recommended shape). `extract_tasks()` must keep returning `(mode, tasks)` with
   4-key task dicts and **no DB side effects** (tests in `test_extractor.py` unpack
   the tuple without a DB fixture).
5. **DB isolation in tests.** `tests/conftest.py` patches `db.get_connection`.
   `workflow.py` / Board Builder must `import db` and call `db.create_tasks_bulk(...)`
   — never copy `DB_PATH` or open SQLite directly.
6. **Static JS assertions.** `tests/test_kanban.py` asserts exact literal substrings
   in `static/app.js` (`document.querySelectorAll(".kanban-column")`,
   `const targetStatus = col.dataset.status;`, `async function moveTask(taskId, newStatus)`,
   `if (existing && existing.status === targetStatus) return;`, `await refreshBoard();`,
   `event.dataTransfer.getData("text/plain")`). Those lines must remain verbatim.
7. **API test constraints.** `test_api.py` asserts exact `GET /api/health` equality,
   6 tasks for **all three** samples in heuristic mode, and the Q4 banner task
   (`owner == "Sam"`, `due_date == "2026-12-07"`) — the API tests pass no `today`, so
   date resolution relies on `date.today()` plus `_parse_due_date_heuristic`
   ("next Monday" → 2026-12-07 from both 2026-11-30 and 2026-12-01). Local date
   resolution must keep using that helper unchanged.
8. **ADK moves fast; the pin is the protection.** `google-adk==2.15.1` is pinned
   in `requirements.txt` and installed in the venv (smoke test passed, §2.3).
   Do not upgrade the pin during this refactor — newer ADK versions may remove
   `SequentialAgent` (see risk 10) or change `Runner`/`LlmAgent` signatures.
9. **Async boundary.** `run_extraction_workflow_async` is awaited from FastAPI async
   endpoints (a loop is running there) — never call `asyncio.run()` inside them;
   the sync bridge (`run_extraction_workflow`) is only for sync callers
   (`extract_tasks`, tests). Inside the ADK path, `session_service.create_session`
   is a coroutine and must be awaited (§2.2); `create_session_sync` is the sync
   alternative for non-async callers only. `Runner` requires `session_service`
   as a keyword argument at construction — there is no default.
10. **NEW — `SequentialAgent` is deprecated in ADK 2.15.1.** The installed
    package marks it `@deprecated('SequentialAgent is deprecated in favor of
    Workflow and will be removed in a future version. Workflow cannot yet be
    used as an LlmAgent sub-agent.')`
    (`google/adk/agents/sequential_agent.py:87-95`); constructing one emits a
    `DeprecationWarning` (observed in the smoke-test run). It **still works** in
    2.15.1 and the `==2.15.1` pin protects this refactor, so the plan keeps it
    as the orchestrator — but treat it as tech debt with a known successor:
    `Workflow` (`google.adk.workflow.Workflow`, also exported as top-level
    `google.adk.Workflow`), a graph-based node with `edges`. Do NOT switch to
    `Workflow` in this refactor: it is unverified as a `Runner` root
    (`Runner` accepts `agent: BaseAgent | None` or `node: BaseNode | None` —
    `Workflow` is a `BaseNode`, so `Runner(node=...)` is the plausible shape,
    but no smoke test has exercised it), and the deprecation note itself says
    `Workflow` cannot yet be used as an `LlmAgent` sub-agent. Follow-up after
    this refactor lands: smoke-test `Workflow` as the pipeline root and migrate
    off `SequentialAgent` before any ADK upgrade.
11. **NEW — two key env vars, one stale fixture.** ADK's `google-genai` client
    reads `GOOGLE_API_KEY` first and `GEMINI_API_KEY` second (§2.5). The current
    code only knows `GEMINI_API_KEY` (`extractor.get_active_mode()`,
    `tests/conftest.py` autouse fixture, `.env.example`). If the implementation
    wires ADK without updating all three, a `GOOGLE_API_KEY` in the environment
    would enable AI mode in the app while the tests still assume heuristic-only
    (or vice versa). Fix all three together in the same step (§11).

## 9. Agent Platform readiness — BLOCKED, integration point defined

- **Blocked:** running on Google's Agent Platform / the Vertex AI Agent Engine
  deploy path needs a GCP Project ID + billing/credits, which are unavailable in
  this environment. **No Agent Engine or ADK cloud setup is attempted in this
  refactor.** Local execution needs only a Gemini API key as `GOOGLE_API_KEY`
  in `.env` (no GCP project) — see §2.5.
- **Integration point (for later):** `agent_runtime.build_pipeline(reference_date)`
  is the single swap point. When a GCP project + credits exist, add a sibling
  cloud construction in `agent_runtime.py` (Vertex AI Agent Engine deploy —
  `adk deploy` / Agent Engine `create` with `project` + `location`, per the ADK
  docs at that time; the exact deploy call is NOT specified here because it was
  not verified against any live project) and switch `create_runner()` to it.
  No changes needed in `agent_tools.py`, `workflow.py`, `app.py`, or
  `extractor.py` — agents, tools, activity log, and API contracts are
  transport-agnostic by construction.
- **What makes it ready:** clean agent/tool separation (tools are plain functions in
  `agent_tools.py`, agent wiring is isolated in `agent_runtime.py`, orchestration in
  `workflow.py`); no hard-coded platform calls anywhere else.

## 10. Local fallback — honesty rule

- The same four steps run deterministically without a key (`run_planner_local` →
  `run_extractor_local` → `run_validator_local` → `run_board_builder`), calling the
  **same tool wrappers** the ADK agents use. This is the current heuristic behaviour
  reorganised into four logged steps — it must produce the same 6/6/6 task counts.
- Mode string stays `"heuristic"`; the UI shows **"Local mode"**. The fallback is
  never presented as the AI agent, in the badge, the status banner, the activity
  panel, or any copy.

## 11. File-by-file change list

| Action | File | Change |
|---|---|---|
| MODIFY | `requirements.txt` | Add `google-adk==2.15.1` — **done 2026-12-01** (after Step 0 Tier (a) passed). |
| NEW | `agent_tools.py` | 12 thin public tool wrappers (§4) around `extractor.py` helpers; `verify_quote_in_notes_tool` is the only new logic. |
| NEW | `agent_runtime.py` | All `google.adk` / `google.genai` imports; Pydantic schemas as `output_schema`; 3 `LlmAgent`s under a `SequentialAgent` root; `build_pipeline()` / `create_runner()` (§5). |
| NEW | `workflow.py` | 4-step orchestrator, Local + ADK paths, `make_activity_entry`, `run_*_local`, `run_board_builder`, `run_adk_extraction_async`, `run_extraction_workflow_async`, `run_extraction_workflow` (§6). |
| MODIFY | `extractor.py` | Add `"Date"` + header labels to `_NON_OWNER_WORDS` (or a `_HEADER_LABELS` check); fill missing `source_quote` in `_merge_duplicate_tasks`; route `extract_tasks()` through `workflow.run_extraction_workflow(persist=False)` via a **lazy import** (§8 risk 4); **key rule (§2.5): `get_active_mode()` returns `"gemini"` when `GOOGLE_API_KEY` *or* `GEMINI_API_KEY` is set**; the ADK path replaces the direct HTTPS Gemini call, so remove `_extract_with_gemini` / `_build_gemini_prompt` once the ADK path is live and tests pass (they become unreachable); keep `extract_with_heuristic`, `dedupe_tasks`, `validate_tasks_payload`, `validate_due_date`, `validate_priority`, `get_active_mode`, `ExtractionError` backward-compatible. |
| MODIFY | `tests/conftest.py` | Autouse fixture `_force_heuristic_mode` deletes **both** `GOOGLE_API_KEY` and `GEMINI_API_KEY` (§2.5, §8 risk 11). |
| MODIFY | `.env.example` | Primary line `GOOGLE_API_KEY=<redacted>`; keep `GEMINI_API_KEY` documented as the accepted fallback alias (§2.5). Never commit `.env`. |
| MODIFY | `app.py` | Wire `POST /api/extract` + `POST /api/extract-file` to `run_extraction_workflow_async`; return `"activity"` (§6.3); make `extract_from_notes` async; drop direct `create_tasks_bulk` calls from both endpoints. |
| MODIFY | `static/index.html` | Add `#activityPanel` (`#activity-heading`, `#activityModePill`, `#activityEmpty`, `#activityList`) between input card and board section. |
| MODIFY | `static/app.js` | `renderActivity(activity, mode)`; `"AI mode"` / `"Local mode"` labels; leave all `test_kanban.py`-asserted lines verbatim. |
| MODIFY | `static/styles.css` | Material 3 styles for the activity panel. |
| NEW | `tests/test_adk_smoke.py` | **Done 2026-12-01, passing** — Step 0 Tier (a) ADK smoke test (§2.3). |
| NEW | `tests/test_workflow.py` | Per-agent tests, handoff tests, mocked-LLM ADK tests, API `activity` contract tests (§12). |

## 12. Test plan (`tests/test_workflow.py` NEW + additions to `test_api.py`)

New file `tests/test_workflow.py`:

1. **ADK smoke test Tier (a)** — `tests/test_adk_smoke.py::
   test_adk_smoke_offline_construction_without_key` — **already written and
   passing (2026-12-01)**. With `GOOGLE_API_KEY` and `GEMINI_API_KEY` both
   deleted (its own autouse fixture deletes both), it imports `LlmAgent`,
   `SequentialAgent`, `Runner`, `InMemorySessionService`; builds the 3
   `LlmAgent`s with plain-function tools and `output_schema`; builds the
   `SequentialAgent` and asserts sub-agent order; constructs the `Runner`;
   creates a session via awaited `create_session` and via
   `create_session_sync`. No key, no network, no `run_async()` call. (Known
   cosmetic: constructing `SequentialAgent` emits a `DeprecationWarning` —
   see §8 risk 10; it does not fail the test.)
2. **Per-agent step tests (Local mode):**
   - Planner: Q4 participants are exactly `{Alex, Priya, Sam, Jordan}` — `"Date"`
     is **not** a participant; 18 candidate segments for Q4 (15 warehouse, 11 support).
   - Extractor: 7 pre-dedupe candidates on Q4, every task has a non-empty
     `source_quote` that is a substring of the notes.
   - Validator: drops a task with an ungrounded/missing `source_quote`; clears an
     owner not mentioned in the notes; resolves or clears an unresolvable date;
     preserves `source_quote` across `validate_tasks_payload_tool` and
     `dedupe_tasks_tool`; merges Q4's 2 shipping-banner candidates into the final 6.
   - Board Builder: persists via `db.create_tasks_bulk` under the `tmp_db_path`
     fixture; rows have `status == "To Do"`, IDs assigned, no `source_quote` column.
3. **Handoff tests:** Planner output feeds Extractor
   (`activity[0]["tasks_out"] == activity[1]["tasks_in"]`); Extractor feeds Validator;
   Validator feeds Board Builder; board state after the run equals Validator output.
   Non-actionable notes still return all 4 ordered activity steps with
   `tasks_out == 0` at Validator and Board Builder.
4. **End-to-end `run_extraction_workflow` (Local):** Q4 → `mode == "heuristic"`,
   exactly 6 tasks (1 shipping-banner task, owner Sam, due `2026-12-07`), 4 ordered
   activity entries with exact keys `{step, agent, action, detail, tasks_in, tasks_out}`
   and counts `0→18, 18→7, 7→6, 6→6`. Warehouse + customer-support samples → 6 tasks
   and 4 activity steps each.
5. **Mocked-LLM ADK tests:** monkeypatch `GOOGLE_API_KEY` (and/or
   `GEMINI_API_KEY` — either must select AI mode per §2.5) + mock
   `agent_runtime.create_runner` / `Runner.run_async` to yield mock `Event`s
   whose final response text is an `AgentPipelineOutput` JSON. Assert
   `mode == "gemini"`, `source_mode == "gemini"` in SQLite, all 4 activity steps
   present, and that ADK validation/dedupe guardrails still enforce valid output and
   merge duplicates. Error path: mock a malformed/failing ADK run → `ExtractionError`
   → `POST /api/extract` returns 502. Also assert the key rule directly:
   `get_active_mode()` is `"gemini"` with only `GOOGLE_API_KEY` set, `"gemini"`
   with only `GEMINI_API_KEY` set, and `"heuristic"` with neither.
6. **API + UI wiring tests** (add to `tests/test_api.py`, existing tests untouched):
   `POST /api/extract` and `POST /api/extract-file` return `mode`, `count`, `tasks`,
   and `activity` (4 entries, exact keys). Static checks that `static/index.html`
   contains `#activityPanel`, `#activityList`, `#activityModePill`, and that
   `static/app.js` maps `"gemini"`/`"heuristic"` to `"AI mode"`/`"Local mode"`.

**Regression gate:** `.venv/bin/pytest -v` — all 63 existing tests plus all new tests
pass, 0 failures, 0 skipped (except Tier (b), which is manual-only and skipped when
no key is present). Baseline at revision time: **64 passed** (63 existing + the
Step 0 smoke test in `tests/test_adk_smoke.py`).

## 13. Verification plan (manual, post-implementation)

1. Without `GEMINI_API_KEY`: start the server (`./run.sh`), open the UI, load
   **Northwind Traders — Q4 Catalog Launch Sync**, click **Extract tasks**. Badge reads
   **Local mode**; **Agent activity** shows 4 steps
   (`Planner 0→18`, `Extractor 18→7`, `Validator 7→6`, `Board Builder 6→6`); 6 cards
   appear in **To Do** (1 shipping-banner task, Sam, due 2026-12-07). Drag a card to
   **Doing**/**Done**; Markdown Summary export still works.
2. *Optional, only if a Gemini API key is supplied via the environment
   (`GOOGLE_API_KEY`, or `GEMINI_API_KEY` as the alias — §2.5):* run Step 0
   Tier (b), restart with the key set, verify the badge reads **AI mode** and the
   activity panel reflects the AI run; Q4 still yields 6 tasks.

## 14. Provenance & corrections to the agy draft

- `agy --mode plan` **worked** (exit 0, ~148 s). It read the repo, confirmed the
  63-test baseline, and produced the draft this file is based on.
- Corrections made to the draft after verification against the code:
  1. **`response_schema` / `response.structured_output()` are unverified** in the
     docs pages read (overview, subagents, PyPI README). The draft asserted them as
     fact; this plan marks them **to-confirm in Step 0 Tier (a)** (§2.4) with a
     JSON-parse + `validate_tasks_payload_tool` fallback.
  2. **Circular import `extractor.py` ↔ `workflow.py`** was not flagged by agy;
     added as risk 4 (§8) with the lazy-import fix.
  3. **Count convention pinned explicitly** (§6.1): Planner `tasks_out` = segment
     count (18 for Q4), so the handoff invariant `step[n].tasks_out ==
     step[n+1].tasks_in` holds across all four steps (the first agy draft used
     `0→0` for the Planner; the second used `0→18` — this plan standardises on `0→18`).
  4. Verified independently: `.venv` Python is 3.12.3 (the Antigravity SDK needed
     ≥3.10 ✓; ADK 2.15.1 needs ≥3.11 ✓);
     `requirements.txt` contents match the draft; the Antigravity SDK was not
     installed, and was never installed — ADK was installed instead (§2.1);
     probe numbers (18/7→6, 15/6→6, 11/6→6) and the `"Date"` false participant
     were re-verified by running the current code.

### 14.1 Direction change 2026-12-01: Antigravity SDK → ADK (supersedes the above)

- **What changed:** the agent layer was originally designed on the Google
  Antigravity SDK (`google-antigravity==0.1.24`, Alpha / Research Preview).
  That direction is **superseded**: the agent layer is now built on Google's
  **Agent Development Kit (ADK)**, `google-adk==2.15.1` (latest on PyPI at
  revision time, `requires_python >= 3.11`, installed in the project venv).
  Do NOT build the agents on the Antigravity SDK. The Antigravity SDK is
  documented only as the alternative local runtime (§2.6); its full write-up
  goes in `ANTIGRAVITY.md` later, by the integration step.
- **Why ADK:** ADK is Google's supported agent framework with (a) a stable local
  path — `Runner` + `InMemorySessionService` + a Gemini API key, no GCP
  project; (b) a **verified** structured-output mechanism (`LlmAgent.output_schema`,
  §2.4 item 1) where the Antigravity SDK's was unverified in the docs read;
  (c) plain-Python-function tools with no parent-agent tool-union rule; and
  (d) a documented Vertex AI Agent Engine deploy path for the later cloud step
  (§9). The Antigravity SDK bundles a compiled Go `localharness` runtime binary
  and is Alpha.
- **What the revision kept exactly:** the 4-step workflow; the activity-log entry
  shape and Q4 counts (0→18, 18→7, 7→6, 6→6); the API change
  (`{"mode", "count", "tasks", "activity"}`, mode strings `"gemini"`/`"heuristic"`);
  the UI panel element IDs and honest "AI mode"/"Local mode" labels; the test
  plan structure; Q4 = exactly 6 tasks; all 63 existing tests green; the local
  deterministic fallback running the same four steps over the same tool wrappers.
- **What the revision rewrote:** §0, §2 (Step 0 gate, now ADK + passed), §2.5
  (API-key rule), §2.6 (alternatives), §3 (ADK `LlmAgent`s + `SequentialAgent`
  root), §4 (tool registration), §5 (`agent_runtime.py` as the ADK module),
  §6.2 (`run_adk_extraction_async`), §8 risks 8–9 + new risks 10–11, §9 (Vertex
  AI Agent Engine cloud path), §11 (requirements / runtime / extractor / conftest /
  `.env.example` rows), §12 items 1 + 5, §13 item 2, and this provenance section.
  Unchanged: §1 (except the key/requirements lines), §6.1 activity-log contract,
  §6.3 API response, §7 UI, §8 risks 1–7, §10 local fallback, §12 items 2–4 + 6.
- **Step 0 result (the evidence for the switch):** `google-adk==2.15.1`
  installed cleanly (`pip check`: no broken requirements);
  `tests/test_adk_smoke.py` **passes** — offline construction of 3 `LlmAgent`s,
  a `SequentialAgent`, a `Runner` with `InMemorySessionService`, and session
  creation via both awaited `create_session` and `create_session_sync`, with no
  key set and no network call to an LLM. Full suite: **64 passed** (63 existing
  + 1 smoke test). Tier (b) live run is deferred (no key in this sandbox).
- **New risks the ADK design introduces (all from the installed 2.15.1 package):**
  1. `SequentialAgent` is **deprecated** in 2.15.1 in favour of `Workflow`
     (exact warning text and the `Workflow` follow-up in §8 risk 10). The pin
     protects this refactor; do not upgrade ADK without migrating off it.
  2. The `output_key` / session-state chaining between the three `LlmAgent`s
     is the one ADK detail **not yet exercised live** (needs a model call);
     §5 names the fallback (three separate `Runner.run_async` calls with
     explicit handoff) if state templating misbehaves.
  3. Two key env vars (`GOOGLE_API_KEY` preferred, `GEMINI_API_KEY` alias) —
     `get_active_mode()`, `conftest.py`, and `.env.example` must all be updated
     together (§2.5, §8 risk 11), or tests and app can disagree about the mode.
