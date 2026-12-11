# Stage 9 — Monitoring

Evals (stage 5) measure quality before release on a fixed set. Monitoring answers the questions after release:
is it up, is it fast, what does it cost, and does it still look right on real traffic?

## Signals (`app/monitoring.py`)

| Group | Signal | Why it matters |
|---|---|---|
| Traffic & reliability | runs started / completed / model_error / aborted; refusals by reason (rate limit, busy, budget, access code) | every start has exactly one recorded end, so failures cannot hide |
| Latency | p50 / p95 per day | the agent loop has a time budget; p95 shows the slow tail |
| Cost | USD and tokens per day and per run | the budget enforces a cap; this shows the trend before the cap bites |
| Quality, online | severity and cause mix, low-confidence share, guardrail triggers, prompt-injection flags | a shift against the eval baseline is the first sign of drift |
| Human signals | proposals approved / rejected, "Useful / Not useful" votes per live run | the only direct read of whether people trust the output |

Every event is also one JSON log line on stdout, visible in Render > Logs:
`{"ts":…,"event":"run_finished","run_id":…,"incident":"inc-006","outcome":"completed","latency_s":18.4,"cost_usd":0.0042,…}`

## Alerts

Logged once per day each as `"event":"alert"`: spend over 80% of the daily budget, more than 20% of runs failing
(after 5 runs), p95 latency over 60 s. They go to the log only: e-mail or Slack would need another service,
and for a demo the Ops page and the canary cover it.

## Ops page

`/static/ops.html` (link "Ops" in the top bar): today's tiles, distributions and the last 25 runs, refreshed every
30 s from `GET /api/stats`. Public on purpose: it shows the reviewer the service is observed. It holds counts and
numbers only: no IP addresses, no incident text, no model output (tested).

## Canary

`scripts/canary.py` runs one real investigation on the deployed API and checks severity and cause category against
the answer key, evidence present and time under 120 s. `/health` only proves the process is up; the canary proves the
product works: it fails on a revoked key, an exhausted budget, a broken deploy or a quality drop.
GitHub Actions workflow `canary` (manual: Actions > canary > Run workflow; weekly schedule ready, commented out,
about $0.02 a month). A failing run e-mails the repository owner.

## Limits

- Free tier: the metrics file lives on an ephemeral disk, so a redeploy or restart starts the day's counters again.
  Render's logs keep the per-event lines. A real service would ship these to a time-series store
  (Prometheus/Grafana, Datadog) and keep traces in an LLM tracing tool (Langfuse, LangSmith).
- Aborted runs record the triage cost only; the agent's spend for a run cut off mid-way is in the daily budget,
  which counts every billed call.

Tests: `tests/test_monitoring.py` (completed run measured, model errors and refusals counted, one vote per run,
proposal decisions, no IPs or text in stats, alerts fire once and the day rolls over, a run the visitor
leaves is recorded as aborted). Total 65 tests.
