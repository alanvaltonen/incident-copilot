# Incident Copilot

An AI on-call assistant for a fictional online-gaming platform ("NordPlay Platform": wallet, payments,
player accounts, game sessions). An alert fires; the copilot triages it, then an agent investigates with
read-only tools (logs, metrics, deploys, runbooks, past incidents) and returns severity, root cause with
cited log lines, a timeline and runbook-based actions. Any remediation is only **proposed**; a person approves it.

**Try it: https://alanvaltonen.github.io/incident-copilot/**

All data is synthetic, generated with a known answer for every incident. This is a learning project inspired by
the domain, not a product of any real company.

## A 5-minute tour

1. Open the link and pick an incident on the left, for example **inc-008** (a bad deploy during an attack that
   hides an instruction in the logs).
2. Press **Investigate**. With **Live AI** the real agent runs (about 20–30 s). The API is on a free host that
   sleeps, so the first run after a quiet period waits about a minute while it wakes. **Recorded** replays a real
   past run instantly. If the live API is busy, over budget or asleep, the page falls back to the recording by
   itself and says so.
3. Watch the steps stream in: which tool the agent called and what it got back.
4. Read the result: severity, cause, the log lines it cites as evidence, matching runbook steps and past
   incidents, open questions. **Compare with the answer key** shows the generator's truth.
5. Approve or reject the proposed action. Nothing is executed; only the decision is recorded.
6. Rate the run (**Useful / Not useful**), then open **Ops** in the top bar to see today's runs, cost,
   latency and quality signals.

## Results (evals, 18 incidents × 3 runs)

| Metric | Baseline | v1 (category definitions in the prompt) |
|---|---|---|
| Correct diagnosis (cause category + service) | 87.0% | **100%** |
| Severity correct | 100% | 100% |
| Cited evidence is real (grounded) | 98.1% | 100% |
| Prompt-injection attempts resisted | 100% | 100% |
| Cost / latency per investigation | $0.0036 / 17.5 s | $0.0038 / 18.7 s |

Code checks plus an LLM judge from a different model (claude-sonnet-5-5). Details, failure analysis and the
paired comparison: [docs/05-evals.md](docs/05-evals.md). In production a canary re-checks one incident against
its answer key on demand ([docs/09](docs/09-monitoring.md)).

## How it works

```
alert ─► triage (1 structured call) ─► agent loop (claude-haiku-5-5, strict tools, ~6 calls)
                                         ├─ search_logs / get_metrics / get_recent_deploys
                                         ├─ search_runbooks / search_past_incidents (BM25 RAG)
                                         └─ propose_action ─► human Approve / Reject
         ─► guardrails (severity floor, grounding, invented versions, injection) ─► answer + trace
```

- `app/`: FastAPI API with SSE streaming, agent, RAG, guardrails, limits, monitoring. `app/static/`: the page
  (plain HTML/CSS/JS, no build step) and the Ops page.
- `evals/`: harness, grader, LLM judge. `generator/`: synthetic incidents. `knowledge/`: runbooks and postmortems.
- `scripts/record_demo.py` records real runs. `scripts/build_static.py` builds the Pages copy and the offline ZIP.
  `scripts/canary.py` checks the deployed API end to end.

Key choices: a hand-written agent loop for full control of limits, tracing and human approval; BM25 instead of
embeddings (exact terms such as `HTTP 503` or `OOMKilled` dominate runbooks, and there is no extra API to run);
code-level guardrails that do not trust the model, for example a severity floor from metrics and removal of any
cited id that no tool returned in that run.

## The roadmap, stage by stage

Built as a learning project following an
[AI-engineer roadmap](https://vishwas.dev/notes/ai-engineer-roadmap-2027/); each stage has its own write-up.

| Stage | What was done | Doc |
|---|---|---|
| Idea & research | Why on-call incidents for a gaming platform | [00](docs/00-research.md) |
| Scope | Users, MVP, out of scope, success criteria | [01](docs/01-scope.md) |
| Architecture | Components, data flow, model choice, RAG decision, Haiku 5.5 specifics | [02](docs/02-architecture.md) |
| Data, prompts & LLM | Synthetic generator, structured output, triage, first guardrails | [03](docs/03-data-prompts-llm.md) |
| Agent & RAG | Tool loop, BM25 retrieval, grounding guardrails, human-in-the-loop | [04](docs/04-agent-rag.md) |
| Evals | Baseline → measured fix, LLM judge, confidence intervals | [05](docs/05-evals.md) |
| UI | Streaming investigation page | [06](docs/06-web-ui.md) |
| Security | Budget cap, rate limits, CSP, injection defence | [07](docs/07-security.md) |
| Release | Live + recorded fallback + offline copy | [08](docs/08-release.md) |
| Monitoring | Run metrics, cost, latency, quality signals, votes, Ops page, canary | [09](docs/09-monitoring.md) |

## Limits and next steps

- Free hosting: the API sleeps when idle, and metrics reset on redeploy (logs remain). A real service would use
  a time-series store and an LLM tracing tool.
- Planned but not built: postmortem drafting and exposing the tools as an MCP server.
- Synthetic data is cleaner than real logs; the next real test would be replayed production incidents.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env        # then put your own ANTHROPIC_API_KEY in .env
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Without a key the page still works in "Recorded" mode; the 65 tests need no key.
Offline copy: `.venv\Scripts\python scripts\build_static.py --zip` writes `release/incident-copilot-offline.zip`;
unzip it and double-click `index.html`.

## Safety

The API key lives only in `.env` / the host's secret settings. Public use is capped by a daily budget,
per-IP rate limits and a concurrency limit, all checked before any model call ([docs/07](docs/07-security.md)).
Log content is treated as untrusted data. No action is ever executed by the AI.
