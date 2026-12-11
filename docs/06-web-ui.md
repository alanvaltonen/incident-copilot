# Stage 6 — Web UI

**Run locally:** `.venv\Scripts\python -m uvicorn app.main:app --port 8000` → http://127.0.0.1:8000

## What was built

- `app/main.py` — FastAPI: incidents list/detail (no logs, no ground truth), `POST /api/incidents/{id}/investigate`
  streamed as **Server-Sent Events** (triage → each tool call → final), approve/reject of the proposed action
  (simulated, recorded in memory, executes nothing), per-run trace, answer key for the demo, `/health`, API docs at `/api/docs`.
- `app/static/` — one page in plain HTML/CSS/JS (no build step): alert rail, incident sheet with an error-rate chart
  and the alert onset marked, live investigation log, result "tag" with severity, cause, the proposed action with
  Approve/Reject, evidence lines you can expand, timeline, runbook refs, run cost/tokens, and an answer-key comparison.
- `tests/test_api.py` — 6 API tests with fake triage/agent (no API key): SSE order, the system prompt never reaches the
  browser, evidence ids resolve to real log lines, approve once then 409, errors stream as events. 41 tests in total.

## Design process (impeccable skill)

PRODUCT.md (users: on-call engineer + interviewer; English UI; desktop first) → three directions offered →
chosen: **triage tag** (severity as a colour-coded tear-off strip). Recorded in `.impeccable/surfaces/` and `DESIGN.md`.
Design detector: 0 findings after removing one decorative texture.

## Verified

- Live run in the browser on inc-008: 5 tool calls streamed, SEV1 bad_deploy, $0.0032, 15 s.
- Approve/Reject and answer key checked against a local server with fake LLM (no cost).
- 375 px mobile: no horizontal scroll; console: no errors.

## Known limits (next stages)

In-memory state (a restart forgets runs and decisions); no rate limit or daily budget cap yet — required before the
public deploy; postmortem generation not built yet.
