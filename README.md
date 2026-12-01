# ActionBoard

**ActionBoard** turns messy meeting notes or transcripts into a persistent Kanban task board (`To Do`, `Doing`, `Done`) with one input and one visible result. Built for the **GDG DevFest 2026 "Agents of Change" Buildathon**.

## Features

- **Four-Agent Pipeline (Google ADK)**: Planner → Extractor → Validator (ADK `LlmAgent`s, Gemini 2.5 Flash) → Board Builder (deterministic persistence), with an ordered activity log shown in the UI. Uses **Gemini 2.5 Flash** when `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) is set, or a transparent local **Local mode** fallback when unset — the same four steps over the same tool wrappers, never labelled as AI. See `ANTIGRAVITY.md`.
- **Multiple Input Paths**: Paste notes directly, pick from 3 built-in sample transcripts (`samples/`), or upload a `.txt` file.
- **Material 3 Kanban Board**: Drag-and-drop cards between `To Do`, `Doing`, and `Done`, move cards with quick buttons, edit task fields inline, add tasks manually, or delete tasks.
- **SQLite Persistence**: All tasks are stored in `actionboard.db` using Python's standard-library `sqlite3`.
- **Markdown Export**: Live Markdown summary preview with one-click **Copy summary** and **Download .md**.

## Quick Start

```bash
./run.sh
```

`run.sh` creates `.venv` if needed, installs dependencies from `requirements.txt`, and starts the FastAPI server at `http://localhost:8000`.

### Optional: Enable Gemini AI Extraction

By default (with no API key), ActionBoard runs in **Local mode** and labels the UI accordingly. To use the Gemini 2.5 Flash agent pipeline:

```bash
export GOOGLE_API_KEY="your-gemini-api-key"   # GEMINI_API_KEY also works
./run.sh
```

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Serves the web frontend |
| `GET` | `/api/health` | Returns `{"status": "ok", "mode": "gemini" \| "heuristic"}` |
| `GET` | `/api/samples` | Lists the 3 sample transcripts from `samples/` |
| `POST` | `/api/extract` | Body `{"notes": "...", "meeting_title": "..."}` — extracts & saves tasks |
| `POST` | `/api/extract-file` | Multipart `.txt` upload (`file`, optional `meeting_title`) — extracts & saves tasks |
| `GET` | `/api/tasks` | Lists all persisted tasks from SQLite |
| `POST` | `/api/tasks` | Creates a single task manually |
| `PATCH` | `/api/tasks/{id}` | Updates `title`, `owner`, `due_date`, `priority`, or `status` |
| `DELETE` | `/api/tasks/{id}` | Deletes a task |
| `GET` | `/api/summary` | Returns live Markdown summary JSON (`{"markdown": "...", "counts": {...}, "total": ...}`) |

## Testing

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
```

92 automated tests cover every API endpoint, the extractor (all due-date forms, edge cases, near-duplicate deduping), the summary generator, Kanban status transitions, the 4-step ADK workflow (per-agent steps, handoffs, mocked-LLM runs), and the activity-log contract.

## Project Structure

```text
actionboard/
├── app.py              # FastAPI server, endpoints, static serving
├── db.py               # Standard-library sqlite3 persistence (actionboard.db)
├── extractor.py        # Heuristic helpers + mode selection (GOOGLE_API_KEY / GEMINI_API_KEY)
├── agent_tools.py      # 12 tool wrappers shared by ADK agents and Local mode
├── agent_runtime.py    # All google.adk imports; 3 LlmAgents + SequentialAgent; build_pipeline()/create_runner()
├── workflow.py         # 4-step orchestrator (Planner → Extractor → Validator → Board Builder) + activity log
├── ANTIGRAVITY.md      # Agent workflow, Antigravity provenance, Agent Platform integration point, blockers
├── IMPLEMENTATION_PLAN.md # ADK-based implementation plan
├── summary.py          # Markdown board summary generator
├── requirements.txt    # fastapi, uvicorn, requests, python-multipart, google-adk==2.15.1
├── requirements-dev.txt # pytest, httpx (tests only)
├── run.sh              # Venv setup + server launch on ${PORT:-8000}
├── Dockerfile          # Production image (python:3.12-slim, non-root)
├── docker-compose.yml  # App + persistent volume for /data
├── .env.example        # GOOGLE_API_KEY (primary) / GEMINI_API_KEY (alias) / PORT / ACTIONBOARD_DB template
├── DEMO.md             # 30-second demo script + checklist
├── README.md
├── tests/              # pytest suite (API, extractor, Kanban)
├── samples/
│   ├── q4_launch_sync.txt
│   ├── warehouse_ops_standup.txt
│   └── customer_support_retro.txt
└── static/
    ├── index.html
    ├── styles.css
    └── app.js
```

## 30-Second Demo

See **[DEMO.md](DEMO.md)** for the full script and checklist. The short version:

1. Start the app with `./run.sh` and open `http://localhost:8000`.
2. Select **"Northwind Traders — Q4 Catalog Launch Sync"** from the **Load sample…** dropdown and click **Extract tasks** — 6 tasks land on the board with owners, due dates, and priorities.
3. Drag one card from **To Do** to **Doing**, click **Edit** on another, and click **Done →** on a third.
4. Scroll to **Markdown Summary** and click **Copy summary** or **Download .md**.

## Deployment

**Persistent data:** SQLite lives at `/data/actionboard.db` inside the container, backed by a named volume — tasks survive restarts and redeploys. **PORT:** hosts set `PORT` and the app honors it (default `8000`). **GEMINI_API_KEY:** set it in the host dashboard for AI extraction mode; without it the app still works in heuristic mode.

### (a) Render (free tier, Dockerfile deploy)

```bash
# Push this repo to GitHub, then in the Render dashboard:
# New → Web Service → pick the repo → Runtime: Docker
# (Render builds the Dockerfile; no build/start command needed.)
# Environment → add GOOGLE_API_KEY (optional; GEMINI_API_KEY also works) — PORT is set by Render automatically.
# Add a persistent disk: Disks → Add Disk, mount path /data, size 1 GB.
```

### (b) Fly.io

```bash
fly launch          # pick the Dockerfile when asked; do NOT deploy yet
fly volumes create actionboard-data --size 1   # free allowance covers 1 GB total
fly secrets set GEMINI_API_KEY="your-gemini-api-key"   # optional; skip for heuristic mode
fly deploy
```

Fly sets `PORT` automatically; the app listens on it. The volume must be mounted at `/data` (see `fly.toml` — add `[[mounts]] source = "actionboard-data" destination = "/data"` if `fly launch` did not create it).

### (c) Any plain VPS with Docker Compose

```bash
git clone <your-repo-url> && cd actionboard
cp .env.example .env   # optional: set GOOGLE_API_KEY in .env, or leave it unset
docker compose up -d --build
# Open http://<your-server-ip>:8000
docker compose logs -f   # to watch the server
docker compose down      # stops it; data stays in the actionboard-data volume
```
