# ActionBoard — 30-Second Demo Script

**The pitch (one line):** Paste messy meeting notes, get a Kanban task board in seconds — one agent, one click, one visible result.

## Before the demo (setup checklist)

- [ ] Start from a clean board: stop the server, delete `actionboard.db`, then run `./run.sh` and open `http://localhost:8000`.
- [ ] Confirm the mode badge is visible top-right. Without `GEMINI_API_KEY` it reads **Heuristic mode** — that is expected and the demo works fully in this mode. With a key it reads **AI mode — Gemini 2.5 Flash**.
- [ ] Confirm the board is empty (all three columns show `0`).
- [ ] Have the **Q4 Catalog Launch Sync** sample ready in the **Load sample…** dropdown.

## The 30-second script

| Time | What to do | What the audience sees |
| --- | --- | --- |
| 0:00–0:05 | Say: "These are messy notes from a launch sync." Select **"Northwind Traders — Q4 Catalog Launch Sync"** from the **Load sample…** dropdown. | The notes textarea fills with the raw transcript; the meeting title fills in automatically. |
| 0:05–0:12 | Click **Extract tasks**. | The agent extracts **6 tasks** onto the board — each with an owner, a due date, and a priority chip. Say: "The agent found the owners, the deadlines, and the priorities — no manual triage." |
| 0:12–0:20 | Drag one card from **To Do** to **Doing**. Then click **Done →** on a different card. | Column counts update live (`To Do 4`, `Doing 1`, `Done 1`). Every move saves to SQLite immediately. |
| 0:20–0:26 | Click **Edit** on a card, change its owner or due date, click **Save**. | The card updates in place — inline editing, no page reload. |
| 0:26–0:30 | Scroll to **Markdown Summary** and click **Copy summary**. | A clean Markdown board summary is copied — ready to paste into Slack, email, or docs. End on: "Notes in, board out, summary ready to share." |

## Exact expected result (Q4 sample)

After extraction the board holds exactly **6 tasks**:

| # | Task | Owner | Due | Priority |
| --- | --- | --- | --- | --- |
| 1 | Fix the mobile pricing badge CSS | Priya | 2026-12-04 | High |
| 2 | Audit the promo discount rules and push a patch | Priya | 2026-12-03 | Medium |
| 3 | Update the shipping cutoff banner on the homepage with the December deadlines | Sam | 2026-12-07 | Medium |
| 4 | Send the final Q4 inventory spreadsheet to the fulfillment partner | Jordan | 2026-12-01 | High |
| 5 | Clean up the archived draft SKUs from the staging database | Unassigned | — | Low |
| 6 | Schedule the post-launch QA retrospective | Jordan | 2026-12-10 | Medium |

Notes:

- Due dates resolve **relative to the day the demo runs** ("by Friday" = the coming Friday, "next Monday" = next Monday). The dates above were recorded on Mon 2026-11-30; on another day they shift accordingly. Verify the six tasks look right before recording.
- There is exactly **one** shipping-banner task. The extractor dedupes repeat mentions of the same work (the transcript mentions the banner twice) and keeps the mention with the owner and due date.

## If something goes wrong live

- **No tasks appear after Extract:** check the server log in the terminal; confirm `GET /api/health` returns `{"status":"ok",...}`. If the board already had tasks from an earlier run, the new ones are appended — start from a clean `actionboard.db`.
- **Drag doesn't work:** use the **← / →** buttons on the card — they call the same endpoint (`PATCH /api/tasks/{id}`) as drag-and-drop.
- **Mode badge says "Backend unreachable":** the server isn't running — restart with `./run.sh`.
- **AI mode wanted:** set `GEMINI_API_KEY` before starting (`export GEMINI_API_KEY="..." && ./run.sh`). Without it the app runs in heuristic mode and the demo is identical.

## Talking points for judges

- **Agent at the core:** one extraction agent turns unstructured prose into structured work (title, owner, due date, priority). No agent, no board.
- **End-to-end:** paste/upload → extract → Kanban → edit/move/delete → Markdown export, all persisted in SQLite.
- **Shippable:** real FastAPI backend + database, Dockerfile + Compose, 63 automated tests green.
- **Zero-config fallback:** the heuristic extractor means the app works with no key at all; the Gemini 2.5 Flash path activates cleanly from `GEMINI_API_KEY` when credits are available.
