# ActionBoard — Submission Package

**Project:** ActionBoard
**Repo:** https://github.com/UsmanXTech/actionboard (branch `main`)
**Event:** GDG DevFest Buildathon — "Agents of Change"
**Checked:** 1 Dec 2026 (~08:40 PKT, after the ADK multi-agent rework)

## What it is

ActionBoard turns messy meeting notes into a persistent Kanban task board.
Paste or upload a meeting transcript and a four-step multi-agent pipeline
pulls out structured tasks — title, owner, due date, priority — onto a
three-column board (To Do / Doing / Done), with every step visible in an
**Agent activity** panel. Tasks can be edited, moved, deleted, and exported
as a Markdown summary. Everything persists in SQLite.

- **Agents:** Planner → Extractor → Validator (ADK `LlmAgent`s,
  `gemini-2.5-flash`, under a `SequentialAgent`) → Board Builder
  (deterministic persistence). Gemini 2.5 Flash when `GOOGLE_API_KEY` (or
  `GEMINI_API_KEY`) is set; a deterministic Local mode otherwise that runs
  the same four steps over the same 12 tool wrappers — never labelled as AI.
  Every run returns an ordered `activity` log (Q4 sample: 0→18, 18→7, 7→6,
  6→6); see `ANTIGRAVITY.md` for the full workflow, tools, and handoffs.
- **Stack:** FastAPI + SQLite (standard-library `sqlite3`), Google ADK
  (`google-adk==2.15.1`), Material 3 UI (single-page static frontend),
  pytest suite.
- **Run:** `./run.sh` (uvicorn, port 8000, honours `PORT` env var), or
  `docker compose up` (Dockerfile + `docker-compose.yml` included).

## Submission checklist

| Item | Status |
|---|---|
| Public repo (main, commit `9c022c5`) | ✅ Ready — pushed 1 Dec 2026 ~08:50 PKT; `git status` clean, remote matches local |
| Automated tests — **92/92 green** | ✅ Ready — full suite re-run 1 Dec 2026 ~08:40 PKT (63 original + 1 ADK smoke + 28 new workflow/API tests), 0 failures |
| Demo video (30-second script in `DEMO.md`: Q4 sample → exactly 6 tasks + 4-step activity panel) | ✅ Ready — `demo/actionboard-demo-30s.mp4`, re-recorded 1 Dec 2026 after the activity panel landed, real browser capture: exactly 30.000 s, 1280×800 H.264, 25 fps, 518,103 bytes, silent (verified with ffprobe) |
| Multi-agent workflow (ADK) + activity panel + honest AI/Local labels | ✅ Ready — `IMPLEMENTATION_PLAN.md` implemented; see `ANTIGRAVITY.md` |
| Deployed link | ❌ BLOCKED — pending the user's deploy pick: Render / Fly.io / VPS |
| Google Cloud credits proof | ❌ BLOCKED — pending the user's fresh Discord credits link |

## Honest scope notes

- **Not deployed.** No public URL exists yet; nothing in this package claims
  otherwise.
- **Gemini live mode is NOT tested.** No API key exists in this environment;
  all verification below ran in Local (heuristic) mode. The ADK AI path
  activates from `GOOGLE_API_KEY` (`GEMINI_API_KEY` as fallback alias — see
  `.env.example`) but has not been exercised end-to-end: no real
  `runner.run_async(...)` call has ever been made, so the `output_key`
  state chaining between the three `LlmAgent`s and the AI-mode activity
  counts are untested. Mocked-LLM tests cover the parsing/guardrail path
  only. See `ANTIGRAVITY.md` §5.
- **Agent Platform / Vertex AI is NOT set up.** No GCP Project ID, no billing
  account, no credits — no cloud setup was attempted. `agent_runtime.py`
  (`build_pipeline()` / `create_runner()`) is the single swap point for a
  future Agent Engine deployment; see `ANTIGRAVITY.md` §3.
- **Docker build/compose NOT executed.** Docker is not installed in this
  sandbox, so no image was built and no container was run. What was verified
  instead is listed under "Deploy readiness" below.

## Deploy readiness (checked 1 Dec 2026)

- `docker-compose.yml` — **valid YAML** (parsed with PyYAML in a throwaway
  venv in `/tmp`; venv deleted afterwards). One service (`actionboard`),
  `build: .`, port `${PORT:-8000}:8000`, named volume `actionboard-data`
  mounted at `/data`, `ACTIONBOARD_DB=/data/actionboard.db`,
  `env_file: .env` with `required: false`.
- `Dockerfile` — **reviewed line by line, no syntax errors found.**
  `python:3.12-slim`, non-root `appuser`, `/data` owned by the app user,
  deps installed before app code (layer caching), `EXPOSE $PORT`,
  `CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]` (fixed 1 Dec, commit `1b129a3`: `exec` added so uvicorn is PID 1).
- `.env.example` — present and sane: `GOOGLE_API_KEY` primary line,
  `GEMINI_API_KEY` documented as the accepted fallback alias,
  `PORT=8000`, `ACTIONBOARD_DB=/data/actionboard.db`. No real `.env` file
  exists in the repo (no key committed).
- `.dockerignore` — present: excludes `.venv`, `__pycache__`, `*.pyc`,
  `.git`, `actionboard.db`, `.env`. (Minor: `tests/`, `.pytest_cache/`,
  `samples/` and docs are still copied into the image — harmless bloat only.)
- `.gitignore` — present: `.venv/`, `__pycache__/`, `*.pyc`,
  `actionboard.db`, `.env`, `*.log`, `.pytest_cache/`.
- `git status` clean at commit `b8b72eb`; this file (`SUBMISSION.md`) is the
  only new file.

### Findings / things to fix before submission

1. **Docker not verified by execution** (no Docker in sandbox). Before
   claiming "deploys with one command", run `docker compose up --build`
   once on a machine with Docker and confirm the app answers on the mapped
   port.
2. **`sh -c` without `exec` in the Dockerfile CMD — FIXED 1 Dec (commit `1b129a3`).** CMD now uses `exec uvicorn ...` so uvicorn is PID 1 and receives SIGTERM directly.
3. **`env_file: required: false`** in Compose needs Docker Compose v2.24+.
   Fine on current Docker Desktop / Render / Fly, but an old Compose
   install would reject the file.
4. **DB file replaced at runtime → 500s until restart.** `init_db()` runs
   only at server startup. Observed once during this check: a parallel
   agent recreated `actionboard.db` while the smoke-test server was running
   and `POST /api/tasks` returned HTTP 500 `no such table: tasks` until the
   server restarted. Not a defect for single-user demo use, but the app does
   not self-heal if the DB file is swapped underneath it.
5. **Directory DB deliberately NOT deleted at the end of this check.** The
   smoke test ran against an isolated DB in `/tmp` (deleted afterwards)
   because a parallel agent's live server (port 8000) shares the project's
   `actionboard.db`. At end of check that file held **6 rows belonging to the
   parallel agent's work**; deleting it would have broken their running
   server (see finding 4). The file is gitignored, so it does not affect
   the submission. Before recording the demo, start from a clean board per
   `DEMO.md` (stop server, delete `actionboard.db`, restart).

## Fresh-boot smoke test (1 Dec 2026, port 18083, isolated DB)

Server started with `ACTIONBOARD_DB=/tmp/ab-smoke.db`
(isolated DB; the repo's `actionboard.db` was never created). This run is
the integration re-verification after the ADK rework — the earlier
1 Dec smoke test (port 18082, pre-rework) is superseded by this one:

| Step | Result |
|---|---|
| `GET /api/health` | ✅ 200 — `{"status": "ok", "mode": "heuristic"}` |
| `POST /api/extract-file` with `samples/q4_launch_sync.txt` | ✅ 200 — **6 tasks**, Local mode, matching `DEMO.md` exactly (titles, owners, priorities; due dates shift with the run day as documented, e.g. "tomorrow" → 2026-12-02) **plus 4 activity entries** (0→18, 18→7, 7→6, 6→6) |
| `PATCH /api/tasks/1` (`status: "Doing"`) | ✅ 200 — move persisted |
| `GET /api/summary` | ✅ 200 — 6 total (5 To Do, 1 Doing, 0 Done), Markdown summary renders |
| Full test suite (`.venv/bin/python -m pytest tests/ -q`) | ✅ **92 passed, 0 failed** |
| Cleanup | ✅ Server stopped, port 18083 free, isolated `/tmp` DB deleted; no `actionboard.db` left in the repo |

## Demo video

`demo/actionboard-demo-30s.mp4` — **re-recorded 1 Dec 2026** after the
Agent activity panel landed (the previous video pre-dated it). Real browser
capture of the live app: empty board + "Local mode" badge → Q4 sample →
Extract → exactly 6 tasks **and** the 4-step activity panel (0→18, 18→7,
7→6, 6→6) → drag a card To Do→Doing (verified: 5 To Do, 1 Doing) →
Markdown Summary shown. **Exactly 30.000 s**, 1280×800 H.264, 25 fps,
518,103 bytes, silent — verified with ffprobe; frames spot-checked
(empty board/Local mode, activity panel with all 4 steps, board with 6
cards, summary with 5 To Do / 1 Doing).

## Still needed from the user

1. **Deploy pick** — Render, Fly.io, or VPS — then a deployed URL to put
   in the submission.
2. **Fresh Google Cloud credits link from Discord** — for the credits proof
   and to test Gemini live mode (`GOOGLE_API_KEY`) end-to-end (ADK Tier (b)
   live run: the one untested piece of the agent pipeline).
3. **GCP Project ID** — needed for the Vertex AI Agent Engine step
   (`ANTIGRAVITY.md` §3); no cloud setup is possible without it.
4. **Demo video** — ✅ done (re-recorded): `demo/actionboard-demo-30s.mp4`, verified with ffprobe.
