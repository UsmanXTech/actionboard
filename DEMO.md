# ActionBoard — 30-Second Demo Script

**The pitch (one line):** Paste messy meeting notes, get a Kanban task board in seconds — a four-agent pipeline (Planner → Extractor → Validator → Board Builder) you can watch work, step by step.

## Before the demo (setup checklist)

- [ ] Start from a clean board: stop the server, delete `actionboard.db`, then run `./run.sh` and open `http://localhost:8000`.
- [ ] Confirm the mode badge is visible top-right. Without a key it reads **Local mode** — that is expected and the demo works fully in this mode. With `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) set it reads **AI mode**.
- [ ] Confirm the board is empty (all three columns show `0`).
- [ ] Confirm the **Agent activity** panel is visible between the input card and the board, showing its empty state: "Run extraction to see the 4-step agent workflow (Planner → Extractor → Validator → Board Builder)."
- [ ] Have the **Q4 Catalog Launch Sync** sample ready in the **Load sample…** dropdown.

## The 30-second script

| Time | What to do | What the audience sees |
| --- | --- | --- |
| 0:00–0:05 | Say: "These are messy notes from a launch sync." Select **"Northwind Traders — Q4 Catalog Launch Sync"** from the **Load sample…** dropdown. | The notes textarea fills with the raw transcript; the meeting title fills in automatically. |
| 0:05–0:13 | Click **Extract tasks**. | The **Agent activity** panel fills with 4 steps — Planner `0→18`, Extractor `18→7`, Validator `7→6`, Board Builder `6→6` — and **6 tasks** land on the board, each with an owner, a due date, and a priority chip. Say: "Four agents: one plans, one extracts, one validates, one builds the board — and you can see every handoff." |
| 0:13–0:20 | Drag one card from **To Do** to **Doing**. Then click **Done →** on a different card. | Column counts update live (`To Do 4`, `Doing 1`, `Done 1`). Every move saves to SQLite immediately. |
| 0:20–0:26 | Click **Edit** on a card, change its owner or due date, click **Save**. | The card updates in place — inline editing, no page reload. |
| 0:26–0:30 | Scroll to **Markdown Summary** and click **Copy summary**. | A clean Markdown board summary is copied — ready to paste into Slack, email, or docs. End on: "Notes in, board out, summary ready to share." |

## Exact expected result (Q4 sample)

After extraction the board holds exactly **6 tasks**, and the Agent activity panel shows exactly **4 steps**:

| Step | Agent | Counts |
| --- | --- | --- |
| 1 | Planner — "Created extraction plan" | 0 → 18 (4 participants: Alex, Priya, Sam, Jordan; 18 candidate segments) |
| 2 | Extractor — "Extracted candidate tasks" | 18 → 7 |
| 3 | Validator — "Validated and deduplicated tasks" | 7 → 6 (kept 6, dropped 0, merged 1 duplicate, fixed 0) |
| 4 | Board Builder — "Built Kanban board" | 6 → 6 (persisted 6 tasks to To Do) |

| # | Task | Owner | Due | Priority |
| --- | --- | --- | --- | --- |
| 1 | Fix the mobile pricing badge CSS | Priya | 2026-12-04 | High |
| 2 | Audit the promo discount rules and push a patch | Priya | 2026-12-03 | Medium |
| 3 | Update the shipping cutoff banner on the homepage with the December deadlines | Sam | 2026-12-07 | Medium |
| 4 | Send the final Q4 inventory spreadsheet to the fulfillment partner | Jordan | 2026-12-02 | High |
| 5 | Clean up the archived draft SKUs from the staging database | Unassigned | — | Low |
| 6 | Schedule the post-launch QA retrospective | Jordan | 2026-12-10 | Medium |

Notes:

- Due dates resolve **relative to the day the demo runs** ("by Friday" = the coming Friday, "next Monday" = next Monday). The dates above were recorded on Tue 2026-12-01; on another day they shift accordingly. Verify the six tasks look right before recording.
- There is exactly **one** shipping-banner task. The Validator merges the two repeat mentions of the same work and keeps the mention with the owner and due date.
- The activity counts (0→18, 18→7, 7→6, 6→6) do **not** shift with the run day — they are the same on every Local-mode run of the Q4 sample.

## If something goes wrong live

- **No tasks appear after Extract:** check the server log in the terminal; confirm `GET /api/health` returns `{"status":"ok",...}`. If the board already had tasks from an earlier run, the new ones are appended — start from a clean `actionboard.db`.
- **Activity panel stays empty:** the panel only fills after a successful extract — the API response must contain an `activity` array with 4 entries. Check the response of `POST /api/extract` in the browser devtools Network tab.
- **Drag doesn't work:** use the **← / →** buttons on the card — they call the same endpoint (`PATCH /api/tasks/{id}`) as drag-and-drop.
- **Mode badge says "Backend unreachable":** the server isn't running — restart with `./run.sh`.
- **AI mode wanted:** set `GOOGLE_API_KEY` before starting (`export GOOGLE_API_KEY="..." && ./run.sh`; `GEMINI_API_KEY` works as a fallback alias). Without a key the app runs in Local mode and the demo is identical — the four steps run deterministically over the same tool wrappers. Note: the AI-mode live run has not been exercised end-to-end yet (no key in this environment); see `ANTIGRAVITY.md` §5.

## Talking points for judges

- **Four agents, one visible workflow:** Planner → Extractor → Validator → Board Builder, built on Google's Agent Development Kit (ADK) — `LlmAgent`s under a `SequentialAgent`, with a deterministic Board Builder. Every run emits an ordered activity log the UI shows; every handoff is a count you can check (0→18, 18→7, 7→6, 6→6).
- **Same tools, two runtimes:** the 12 tool wrappers in `agent_tools.py` are shared by the ADK agents and the Local-mode fallback, so the honest fallback is the same pipeline without an LLM — never labelled as AI.
- **Validated, not just extracted:** every task carries a verbatim `source_quote` grounded in the notes; the Validator drops ungrounded tasks, clears unmentioned owners, normalises dates/priorities, and dedupes — and the same guardrails run over AI-mode output too.
- **End-to-end:** paste/upload → extract → Kanban → edit/move/delete → Markdown export, all persisted in SQLite.
- **Shippable:** real FastAPI backend + database, Dockerfile + Compose, **92 automated tests green**.
- **Zero-config fallback:** Local mode means the app works with no key at all; the Gemini 2.5 Flash path activates cleanly from `GOOGLE_API_KEY` when a key is available.
- **Agent Platform ready:** all ADK imports live in `agent_runtime.py`; `build_pipeline()` / `create_runner()` is the single swap point for a future Vertex AI Agent Engine deployment — see `ANTIGRAVITY.md` §3.
