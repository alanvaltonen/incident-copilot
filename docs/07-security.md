# Stage 7 — Protection before the public deploy

Threat: a public link to a page that spends money on our API key. Anyone (or a bot) can click "Investigate"
in a loop. Goal: the worst case is a known, small bill, and the app keeps working for normal visitors.

## Layers (`app/limits.py`, wired in `app/main.py`)

| Layer | Default | What it stops | Response |
|---|---|---|---|
| Access code (optional) | off | strangers, when the link must stay private | 401 + form in the page |
| Daily budget | $1.00 / UTC day | **any** traffic pattern from exceeding the bill | 503, "resets at 00:00 UTC" |
| Rate limit per IP | 5 runs / 10 min | one visitor or bot hammering | 429 + `Retry-After` |
| Concurrency | 2 runs at once | bursts, server overload | 429 "busy" |

- All checks run **before** any model call, so a refused request costs nothing.
- Spend is counted from the real token usage of **every** billed call, also calls that end in a refusal or error
  (`LLMClient(on_spend=...)`), and persisted to `runtime/spend.json` so a restart does not reset it.
- A run starts only if `spent + reserve ≤ budget` (reserve = worst case of one run, $0.02), and at most 2 runs are in
  flight, so the day's overshoot is bounded at about $0.04.
- Client IP: `X-Forwarded-For` is trusted only with `TRUST_PROXY=1` (behind Render/Fly); otherwise a visitor could
  fake the header to dodge the limit.

## Browser hardening

Content-Security-Policy (only own scripts/styles, no inline code, no framing), `X-Frame-Options: DENY`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. The page has no inline script or style (tested).
Data from the model and logs is inserted with `textContent` only, never `innerHTML`, so a log line cannot inject HTML.

## Already in place from earlier stages

Prompt-injection defence (logs wrapped as untrusted data, escaped; severity floor; grounding guardrails),
read-only tools, actions only proposed and never executed, system prompt and ground truth never sent to the browser,
API key only in `.env` / host secrets.

## Not covered here (owner actions and known limits)

- **Set a monthly spend limit in the Anthropic Console** — it protects the key itself, also from other apps.
- Limits live in one process; several instances would each have their own counters (fine for one small instance).
- On hosts with an ephemeral disk the spend file resets on redeploy; the Console limit covers that gap.

Tests: `tests/test_limits.py` (12 tests). Total: 53 passing.
