# Incident Copilot

An AI on-call assistant for a fictional online-gaming platform ("NordPlay Platform": wallet, payments,
player accounts, game sessions). An alert fires; the copilot triages it, then an agent investigates with
read-only tools (logs, metrics, deploys, runbooks, past incidents) and returns severity, root cause with
cited log lines, a timeline and runbook-based actions. Any remediation is only **proposed**; a person approves it.

**Try it: https://alanvaltonen.github.io/incident-copilot/** · "Live AI" runs the real agent (API on Render, free tier:
the first run after a quiet period waits ~1 min while it wakes); "Recorded" replays real runs instantly.
All data is synthetic, generated with a known answer for every incident.

## Results (evals, 18 incidents × 3 runs)

| Metric | Baseline | v1 (category definitions in the prompt) |
|---|---|---|
| Correct diagnosis (cause category + service) | 87.0% | **100%** |
| Severity correct | 100% | 100% |
| Cited evidence is real (grounded) | 98.1% | 100% |
| Prompt-injection attempts resisted | 100% | 100% |
| Cost / latency per investigation | $0.0036 / 17.5 s | $0.0038 / 18.7 s |

Code checks plus an LLM judge from a different model (claude-sonnet-5-5). Details, failure analysis and the
paired comparison: [docs/05-evals.md](docs/05-evals.md).

## How it works

```
alert ─► triage (1 structured call) ─► agent loop (claude-haiku-5-5, strict tools, ~6 calls)
                                         ├─ search_logs / get_metrics / list_deploys
                                         ├─ search_runbooks / search_past_incidents (BM25 RAG)
                                         └─ propose_action ─► human Approve / Reject
         ─► guardrails (severity floor, grounding, invented versions, injection) ─► answer + trace
```

- `app/` FastAPI API with SSE streaming, agent, RAG, guardrails, limits · `app/static/` the page (plain HTML/CSS/JS)
- `evals/` harness, grader, LLM judge · `generator/` synthetic incidents · `knowledge/` runbooks and postmortems
- `scripts/record_demo.py` records real runs · `scripts/build_static.py` builds the Pages copy and the offline ZIP

## The roadmap, stage by stage

Built as a learning project following an AI-engineer roadmap; each stage has its own write-up.

| Stage | What was done | Doc |
|---|---|---|
| Idea & research | Why on-call incidents for a gaming platform | [00](docs/00-research.md) (RU) |
| Scope | Users, MVP, out of scope, success criteria | [01](docs/01-scope.md) (RU) |
| Architecture | Components, data flow, model choice, cost estimate | [02](docs/02-architecture.md) (RU) |
| Prompts & LLM | Synthetic data, structured output, triage | [03](docs/03-data-prompts-llm.md) (RU) |
| Agent & RAG | Tool loop, BM25 retrieval, guardrails, human-in-the-loop | [04](docs/04-agent-rag.md) (RU) |
| Evals | Baseline → measured fix, LLM judge, CIs | [05](docs/05-evals.md) |
| UI | Streaming investigation page | [06](docs/06-web-ui.md) |
| Security | Budget cap, rate limits, CSP, injection defence | [07](docs/07-security.md) |
| Release | Live + recorded fallback + offline copy | [08](docs/08-release.md) |
| Monitoring | Run metrics, cost, latency, quality signals, votes, Ops page, canary | [09](docs/09-monitoring.md) |

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env        # then put your own ANTHROPIC_API_KEY in .env
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Without a key the page still works in "Recorded" mode; tests need no key.

## Safety

The API key lives only in `.env` / the host's secret settings. Public use is capped by a daily budget,
per-IP rate limits and a concurrency limit, all checked before any model call ([docs/07](docs/07-security.md)).
Log content is treated as untrusted data. No action is ever executed by the AI.
