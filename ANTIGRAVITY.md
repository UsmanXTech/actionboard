# ActionBoard — Antigravity & Agent Platform Notes

> **Status:** 2026-12-01. Everything in this file describes what is actually in
> this repo, as verified by running it. Claims about things not yet run are
> labelled as such.
>
> **One-line summary:** ActionBoard's agent layer is built on Google's **Agent
> Development Kit (ADK)** (`google-adk==2.15.1`), not on the Antigravity SDK.
> The Antigravity **CLI** (`agy`) produced the implementation plan; the
> Antigravity **SDK** (`google-antigravity`) is documented here only as the
> alternative local runtime that was considered and not chosen.

---

## 1. The agent workflow

Every extraction — pasting notes, picking a sample, or uploading a `.txt`
file — runs the same four steps, in order, through
`POST /api/extract` or `POST /api/extract-file`. The response is always:

```json
{"mode": "gemini" | "heuristic", "count": 6, "tasks": [...], "activity": [...]}
```

### 1.1 The four agents

| Step | Agent | What it is | Inputs | Outputs |
| --- | --- | --- | --- | --- |
| 1 | **Planner** | ADK `LlmAgent` (`name="planner"`, model `gemini-2.5-flash`) | `notes`, `meeting_title`, `today` | `ExtractionPlan`: meeting title, participants, `task_types`, `candidate_segments` |
| 2 | **Extractor** | ADK `LlmAgent` (`name="extractor"`, model `gemini-2.5-flash`) | `notes`, Planner's `plan` (session state key `plan`) | Candidate tasks: `{title, owner, due_date, priority, source_quote}` |
| 3 | **Validator** | ADK `LlmAgent` (`name="validator"`, model `gemini-2.5-flash`) | `notes`, `plan`, Extractor's `candidates` (session state key `candidates`) | Validated tasks + `dropped_count` / `fixed_count` / `merged_count` |
| 4 | **Board Builder** | Deterministic function, **not** an LLM agent | Validated tasks, `meeting_title`, `source_mode` | Persisted Kanban rows (`status="To Do"`) via `db.create_tasks_bulk` |

The three `LlmAgent`s run under one ADK `SequentialAgent` root
(`name="actionboard_pipeline"`, `sub_agents=[planner, extractor, validator]`).
Board Builder is deliberately code, not a model call: persisting to SQLite
must never depend on model output format.

**Chaining:** each agent writes its output to session state via `output_key`
(`plan`, `candidates`, `validated_tasks`), so the next step can reference it
(`{plan}`, `{candidates}` in the following agent's instruction). This
state-reference wiring is the one ADK detail not yet exercised live — it
needs a model call (see §5). The documented fallback, if it misbehaves, is
to run the three agents as three separate `Runner.run_async` calls with the
parsed output fed explicitly into the next step's prompt. The activity-log
contract (§1.3) is identical either way.

**Structured output:** each agent declares `output_schema=<Pydantic model>`
(`PlanResult`, `ExtractedTasksResult`, `ValidationReport`, all in
`agent_runtime.py`). The schema constrains the model; it does not replace
validation — see §1.2.

### 1.2 The tools — `agent_tools.py` (12 wrappers)

All twelve tools are thin, typed, JSON-serializable plain Python functions
around existing `extractor.py` helpers. No heuristic logic was rewritten.
The same wrappers are used by the ADK agents (passed directly in
`LlmAgent(tools=[...])`) **and** by the deterministic Local pipeline in
`workflow.py` — one tool layer, two runtimes. Each agent declares only its
own subset:

| Tool | Wraps (`extractor.py`) | Used by |
| --- | --- | --- |
| `split_candidate_clauses_tool(notes)` → `list[{speaker, clause}]` | `_split_into_candidate_clauses` | Planner |
| `detect_participants_tool(notes)` → `list[str]` | `_split_into_candidate_clauses` + `_NON_OWNER_WORDS` | Planner |
| `is_actionable_clause_tool(clause)` → `bool` | `_is_actionable_clause` | Extractor |
| `parse_due_date_tool(text, reference_date=None)` → `{due_date, remaining_text}` | `_parse_due_date_heuristic` | Extractor |
| `extract_owner_tool(clause, speaker=None)` → `{owner, remaining_text}` | `_extract_owner_heuristic` | Extractor |
| `detect_priority_tool(text)` → `"High" \| "Medium" \| "Low"` | `_detect_priority_heuristic` | Extractor |
| `clean_task_title_tool(raw_clause, owner=None)` → `str` | `_clean_task_title` | Extractor |
| `verify_quote_in_notes_tool(quote, notes)` → `bool` | *(new, small helper — the only new logic)* | Validator |
| `validate_due_date_tool(value)` → `YYYY-MM-DD \| None` | `validate_due_date` | Validator |
| `validate_priority_tool(value)` → `str` | `validate_priority` | Validator |
| `validate_tasks_payload_tool(tasks)` → `list[dict]` | `validate_tasks_payload` (+ re-attaches each item's `source_quote`, which the helper strips) | Validator |
| `dedupe_tasks_tool(tasks)` → `list[dict]` | `dedupe_tasks` | Validator |

No code-execution or write-capable built-in tools are attached to any agent:
the agents can only call the functions above and return text. All writes go
through Board Builder.

**Deterministic guardrails run in both modes.** In AI mode the Validator
agent reviews the candidates, and then the same deterministic checks run over
the model output anyway (`verify_quote_in_notes_tool`,
`validate_*_tool`, `dedupe_tasks_tool`, `validate_tasks_payload_tool`) — they
are never skipped. An ADK or parse failure is wrapped in `ExtractionError`
and surfaces as HTTP 502 from both extract endpoints.

### 1.3 Handoffs and the activity-log contract

Every run returns an ordered `activity` list of **exactly 4 entries** — one
per step, even when the notes contain 0 actionable tasks. Each entry has
exactly these 6 keys:

```python
{"step": int, "agent": str, "action": str, "detail": str,
 "tasks_in": int, "tasks_out": int}
```

Count convention (fixed, so handoff tests can assert it): Planner
`tasks_out` = candidate segment count; Extractor `tasks_in` = segments,
`tasks_out` = candidates; Validator `tasks_in` = candidates, `tasks_out` =
validated; Board Builder `tasks_in` = validated, `tasks_out` = persisted.
The invariant `step[n].tasks_out == step[n+1].tasks_in` holds across all
four steps.

Verified example — `samples/q4_launch_sync.txt`, Local mode (run 2026-12-01,
live server smoke test):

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

The other two samples give the same shape in Local mode: warehouse
(15 segments → 6 tasks) and customer support (11 segments → 6 tasks).

### 1.4 The two modes — honest labels

- **AI mode** (`mode == "gemini"`): a Gemini API key is set
  (`GOOGLE_API_KEY`, or `GEMINI_API_KEY` as the accepted fallback alias —
  ADK's `google-genai` client prefers `GOOGLE_API_KEY` when both are set).
  The ADK pipeline in `agent_runtime.py` runs steps 1–3; Board Builder
  persists with `source_mode="gemini"`. UI label: **"AI mode"**.
- **Local mode** (`mode == "heuristic"`): no key is set. The same four steps
  run deterministically over the same tool wrappers
  (`run_planner_local` → `run_extractor_local` → `run_validator_local` →
  `run_board_builder` in `workflow.py`), with no LLM call. UI label:
  **"Local mode"**. The fallback is never presented as the AI agent — not in
  the badge, the status banner, the activity panel, or any copy.

Mode strings stay `"gemini"` / `"heuristic"` everywhere (API, DB
`source_mode` CHECK constraint, UI code); only the displayed labels are
"AI mode" / "Local mode".

### 1.5 Where the pieces live

| File | Role |
| --- | --- |
| `agent_tools.py` | The 12 tool wrappers (§1.2). No ADK imports. |
| `agent_runtime.py` | **All** `google.adk` / `google.genai` imports. Pydantic `output_schema` models, the three `LlmAgent`s, the `SequentialAgent` root, `build_pipeline()` / `create_runner()`. This is the Agent Platform integration point (§3). |
| `workflow.py` | The 4-step orchestrator: Local path, ADK path (`run_adk_extraction_async`), `run_extraction_workflow_async` / `run_extraction_workflow`, `make_activity_entry`, Board Builder. |
| `extractor.py` | The heuristic helpers the tools wrap; `get_active_mode()` (key rule, §1.4); `extract_tasks()` kept backward-compatible, delegating to the workflow via a lazy import (no circular import). |
| `app.py` | FastAPI endpoints; both extract endpoints `await run_extraction_workflow_async(...)` and return `{"mode", "count", "tasks", "activity"}`. `ExtractionError` → 502. |
| `static/index.html` / `static/app.js` / `static/styles.css` | Kanban UI + **Agent activity** panel (`#activityPanel`, `#activityModePill`, `#activityEmpty`, `#activityList`; `renderActivity()` in `app.js`). |

---

## 2. How this project was built with Antigravity

### 2.1 The plan run (Antigravity CLI, `agy`)

The multi-agent rework was planned — not written — by the Antigravity CLI:

- **Command:** `~/.local/bin/agy --mode plan`, run 2026-12-01 against the
  real repo. It exited 0 in ~148 s, having read the code, confirmed the
  63-test baseline, and produced a draft plan.
- **Draft artifact:** `.gemini/antigravity-cli/brain/3a0dedbc-48f6-4401-bb13-fc432514b39a/implementation_plan.md`
  (outside this repo, under the user's home directory). That draft built the
  agent layer on the Google Antigravity SDK (`google-antigravity==0.1.24`).
- **Corrected plan in this repo:** `IMPLEMENTATION_PLAN.md` (776 lines) is
  the verified, authoritative version. It was checked line-by-line against
  the code and corrected where the draft was wrong — the corrections are
  listed in its §14 (unverified `response_schema` claims, the unflagged
  `extractor.py` ↔ `workflow.py` circular-import risk, and the Planner count
  convention, standardised on `0→18`).
- **The direction change:** during Step 0 the plan's direction was superseded
  from the Antigravity SDK to ADK (§2.2, §4). `IMPLEMENTATION_PLAN.md` §14.1
  records the change and what it kept vs. rewrote.

### 2.2 Agent-mode implementation

After the plan, the build was carried out by agents in agent mode, one step
at a time against `IMPLEMENTATION_PLAN.md`:

1. **Step 0 (ADK smoke test, gate):** `google-adk==2.15.1` installed in the
   project venv; `tests/test_adk_smoke.py` written and passing — offline
   construction of 3 `LlmAgent`s, a `SequentialAgent`, a `Runner` with
   `InMemorySessionService`, and session creation via both awaited
   `create_session` and `create_session_sync`, with no key set and no network
   call to an LLM. Suite at that point: 64 passed (63 existing + 1 smoke).
2. **Tool layer:** `agent_tools.py` — the 12 wrappers of §1.2.
3. **Runtime isolation:** `agent_runtime.py` — ADK imports confined to one
   module, Pydantic schemas, the three agents, `build_pipeline()` /
   `create_runner()`.
4. **Orchestrator:** `workflow.py` — Local + ADK paths, the activity-log
   contract, Board Builder.
5. **Wiring:** `extractor.py` (key rule, header-label fix, `source_quote`
   preservation), `app.py` (both extract endpoints return `activity`),
   `tests/conftest.py` (fixture deletes both key env vars), `.env.example`
   (`GOOGLE_API_KEY` primary, `GEMINI_API_KEY` alias).
6. **UI:** the Agent activity panel + honest "AI mode" / "Local mode" labels
   (`static/index.html`, `static/app.js`, `static/styles.css`).
7. **Tests:** `tests/test_workflow.py` (21 test functions: per-agent steps,
   handoffs, end-to-end Local runs, mocked-LLM ADK tests, the key rule) plus
   API/UI contract additions in `tests/test_api.py`.
8. **Integration (this step):** full-suite re-run, live no-key server smoke
   test, this file, `DEMO.md` / `SUBMISSION.md` updates, demo video
   re-record, commit + push to `main`.

### 2.3 Artifacts

| Artifact | What it is |
| --- | --- |
| `IMPLEMENTATION_PLAN.md` | The corrected, authoritative ADK-based plan (776 lines). |
| `tests/test_adk_smoke.py` | Step 0 Tier (a) smoke test — offline ADK construction, no key, no network. Part of the default suite. |
| `tests/test_workflow.py` | Per-agent, handoff, mocked-LLM, and key-rule tests for the 4-step workflow. |
| `.gemini/antigravity-cli/brain/3a0dedbc-48f6-4401-bb13-fc432514b39a/implementation_plan.md` | The original `agy --mode plan` draft (outside the repo). Kept for provenance; superseded by `IMPLEMENTATION_PLAN.md`. |

### 2.4 Test status (verified 2026-12-01, integration step)

- **92 passed, 0 failed** (`.venv/bin/python -m pytest tests/ -q`):
  63 original + 1 ADK smoke + 28 new workflow/API tests.
- Live no-key smoke test on a real server (`./run.sh`, isolated DB):
  `GET /api/health` 200; Q4 extract → 6 tasks + 4 activity entries
  (0→18, 18→7, 7→6, 6→6); drag/move via `PATCH /api/tasks/{id}` and
  `GET /api/summary` both work.

---

## 3. The exact integration point for Google's Agent Platform / Vertex AI Agent Engine

**This is the single swap point — nothing else changes:**

```python
# agent_runtime.py
def build_pipeline(reference_date: str) -> SequentialAgent: ...
def create_runner(pipeline: SequentialAgent) -> tuple[Runner, InMemorySessionService]: ...
```

### 3.1 What changes when a GCP Project ID + credits exist

1. Add a **sibling cloud construction in `agent_runtime.py`** — a Vertex AI
   Agent Engine deployment of the same pipeline (per the ADK docs at that
   time: `adk deploy` / Agent Engine `create` with `project` + `location`).
   The exact deploy call is **not specified here** because it was never
   verified against a live project — do not invent one; read the ADK docs
   current at deploy time.
2. Switch `create_runner()` to return/run against the deployed agent instead
   of the local `Runner` + `InMemorySessionService`.

### 3.2 What stays untouched

- `agent_tools.py` — the agents' tools are plain functions; transport-agnostic.
- `workflow.py` — orchestration, the activity-log contract, and the
  deterministic guardrails are transport-agnostic. `run_adk_extraction_async`
  keeps calling `build_pipeline()` / `create_runner()` and parsing the final
  event the same way.
- `app.py`, `extractor.py`, the API response shape
  (`{"mode", "count", "tasks", "activity"}`), the UI, and the tests.

That is what makes the project ready: clean agent/tool separation, all ADK
imports confined to `agent_runtime.py`, and no hard-coded platform calls
anywhere else.

### 3.3 What local execution needs (today, no GCP project)

Only a Gemini API key as `GOOGLE_API_KEY` in `.env` (`GEMINI_API_KEY`
accepted as the fallback alias). ADK's `google-genai` client reads the key
from the environment at call time; `agent_runtime.py` never reads, stores, or
passes a key itself. No GCP project, no billing account, and no Agent Engine
deployment are needed for the local AI path.

---

## 4. The Antigravity SDK (`google-antigravity`) — alternative local runtime, NOT chosen

### 4.1 What it is

The Google Antigravity SDK (`google-antigravity==0.1.24`, as pinned in the
original plan draft) is the Python SDK for building agents that run on the
Antigravity local runtime. It was the agent layer in the original
`agy --mode plan` draft: `Agent(LocalAgentConfig(...))` construction, isolated
in `agent_runtime.py` so a future cloud config could swap in at one function
boundary — the same isolation shape ADK now occupies.

### 4.2 Why ADK was chosen for the agent layer instead

1. **Supported framework with a stable local path.** ADK (`google-adk`)
   runs locally with `Runner` + `InMemorySessionService` + a Gemini API key
   — no GCP project — and that path was **verified by construction** in the
   Step 0 smoke test (offline, no key, no network call).
2. **Verified structured output.** `LlmAgent.output_schema` (Pydantic model
   accepted) was confirmed against the installed `google-adk==2.15.1`
   package. The Antigravity SDK's structured-output mechanism was unverified
   in the docs read during planning.
3. **Simpler tool model.** ADK accepts plain Python functions directly in
   `LlmAgent(tools=[...])`, with no parent-agent tool-union rule; each agent
   declares its own tool subset.
4. **Documented cloud path.** ADK has a documented Vertex AI Agent Engine
   deploy path for the later cloud step (§3). The Antigravity SDK is
   Alpha / Research Preview (Development Status 3 — Alpha) and bundles a
   compiled Go `localharness` runtime binary.
5. **The switch was evidence-based, not assumed.** `google-adk==2.15.1`
   installed cleanly (`pip check`: no broken requirements) and the smoke
   test passed before any app code was wired to it. The Antigravity SDK was
   never installed in this repo.

Nothing in this repo imports `google-antigravity`, and `requirements.txt`
does not list it. Do not build the agents on it; this section exists so the
choice — and the alternative — are on the record.

---

## 5. Blockers — stated plainly

| Blocker | Effect | Unblocks when |
| --- | --- | --- |
| **No GCP Project ID** | No Vertex AI / Agent Engine deploy; the cloud path in §3 cannot be built or tested. No Agent Platform / ADK cloud setup was attempted. | User supplies a GCP Project ID (and the project has the Agent Engine API enabled). |
| **No billing account / no credits** | No cloud spend is possible; the credits proof for the submission is still pending. | User supplies a fresh Google Cloud credits link (Discord) and it is claimed. |
| **No Gemini API key** | AI-mode Tier (b) live run is **untested**: no real `runner.run_async(...)` call has ever been made, so the `output_key` state chaining (§1.1), the live `output_schema` behaviour, and the AI-mode activity counts have not been exercised end-to-end. The mocked-LLM tests in `tests/test_workflow.py` cover the parsing/guardrail path only. | User supplies a key (`GOOGLE_API_KEY`, or `GEMINI_API_KEY` as alias) and Tier (b) is run once. |
| **Not deployed** | No public URL for the submission. | User picks a deploy target: Render / Fly.io / VPS (see `README.md`). |

**Also known, not blockers:**

- `SequentialAgent` is **deprecated** in `google-adk==2.15.1` in favour of
  `Workflow` (`google.adk.workflow.Workflow`). It still works, the
  `==2.15.1` pin protects this refactor, and construction silences only that
  known warning. Do not upgrade ADK without first smoke-testing `Workflow`
  as the pipeline root and migrating off `SequentialAgent`
  (`IMPLEMENTATION_PLAN.md` §8 risk 10).
- Due dates in the demo resolve relative to the day the demo runs ("by
  Friday" = the coming Friday). The Q4 task list is stable; the exact dates
  shift with the run day — see `DEMO.md`.
