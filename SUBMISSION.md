# ActionBoard — Submission Package

**Project:** ActionBoard
**Repo:** https://github.com/UsmanXTech/actionboard (branch `main`, commit `b8b72eb`)
**Event:** GDG DevFest Buildathon — "Agents of Change"
**Checked:** 1 Dec 2026 (~03:15 PKT)

## What it is

ActionBoard turns messy meeting notes into a persistent Kanban task board.
Paste or upload a meeting transcript and a single extraction agent pulls out
structured tasks — title, owner, due date, priority — onto a three-column
board (To Do / Doing / Done). Tasks can be edited, moved, deleted, and
exported as a Markdown summary. Everything persists in SQLite.

- **Agent:** one extraction agent. Gemini 2.5 Flash when `GEMINI_API_KEY` is
  set; a heuristic extractor otherwise (works fully with no key).
- **Stack:** FastAPI + SQLite (standard-library `sqlite3`), Material 3 UI
  (single-page static frontend), pytest suite.
- **Run:** `./run.sh` (uvicorn, port 8000, honours `PORT` env var), or
  `docker compose up` (Dockerfile + `docker-compose.yml` included).

## Submission checklist

| Item | Status |
|---|---|
| Public repo (main, commit `b8b72eb`) | ✅ Ready |
| Automated tests — 63/63 green | ✅ Ready (suite green per project state; re-run owned by the parallel test agent) |
| Demo video (30-second script in `DEMO.md`: Q4 sample → exactly 6 tasks) | ⏳ In progress — being recorded by a parallel agent into `~/workspace/actionboard/demo/`. Checked 1 Dec ~03:15 PKT: **no `demo/` directory and no `.mp4` exists yet** |
| Deployed link | ❌ BLOCKED — pending the user's deploy pick: Render / Fly.io / VPS |
| Google Cloud credits proof | ❌ BLOCKED — pending the user's fresh Discord credits link |

## Honest scope notes

- **Not deployed.** No public URL exists yet; nothing in this package claims
  otherwise.
- **Gemini live mode is NOT tested.** No API key exists in this environment;
  all verification below ran in heuristic mode. The Gemini path activates
  from `GEMINI_API_KEY` (see `.env.example`) but has not been exercised
  end-to-end here.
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
  `CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]`.
- `.env.example` — present and sane: `GEMINI_API_KEY` placeholder,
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
2. **`sh -c` without `exec` in the Dockerfile CMD.** `sh` stays PID 1 and
   forwards signals poorly; container stop can take the full 10 s timeout.
   Minor — consider `CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]`.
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

## Fresh-boot smoke test (1 Dec 2026, port 18082, isolated DB)

Server started with `ACTIONBOARD_DB=/tmp/actionboard-smoke.db`
(isolated from the parallel test agent's live server on port 8000):

| Step | Result |
|---|---|
| `GET /api/health` | ✅ 200 — `{"status": "ok", "mode": "heuristic"}` |
| `POST /api/extract-file` with `samples/q4_launch_sync.txt` | ✅ 200 — **6 tasks**, heuristic mode, matching `DEMO.md` exactly (titles, owners, priorities; due dates shift with the run day as documented, e.g. "tomorrow" → 2026-12-02) |
| `POST /api/tasks` (one manual task) | ✅ 201 — id 7, `source_mode: manual` |
| `GET /api/tasks` before restart | ✅ 7 tasks |
| Stop server, restart on the same DB | ✅ Health 200 again |
| `GET /api/tasks` after restart | ✅ **7/7 tasks persisted** (ids 1–7; 6 heuristic + 1 manual) |
| Cleanup | ✅ Server stopped, port 18082 free, isolated `/tmp` DB and scratch files deleted |

## Still needed from the user

1. **Deploy pick** — Render, Fly.io, or VPS — then a deployed URL to put
   in the submission.
2. **Fresh Google Cloud credits link from Discord** — for the credits proof
   and to test Gemini live mode (`GEMINI_API_KEY`) end-to-end.
3. **Demo video** — confirm the `.mp4` lands in
   `~/workspace/actionboard/demo/` and re-check this file's status line.
