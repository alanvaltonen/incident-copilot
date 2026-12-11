# Stage 2 — Architecture

This is the plan written before the code. Section 12 lists where the built system differs.

## 1. The big picture

```mermaid
flowchart LR
    U[On-call engineer<br/>browser] -->|HTTP / SSE| UI[static/<br/>index.html + app.js]
    UI --> API[FastAPI<br/>app/main.py]

    subgraph Backend [Python backend]
        API --> TR[Triage<br/>1 LLM call, JSON]
        API --> AG[Agent<br/>tool-calling loop]
        API --> PM[Postmortem<br/>1 LLM call]
        AG --> TOOLS[Tools<br/>read-only]
        TOOLS --> DATA[(Synthetic data<br/>logs, metrics, deploys)]
        TOOLS --> RAG[BM25 search<br/>runbooks + postmortems]
        TR & AG & PM --> LLM[LLM client<br/>retries, timeouts,<br/>tracing, cost]
        TR & AG --> GR[Guardrails<br/>log isolation,<br/>output validation]
    end

    LLM -->|HTTPS + API key| CL[Claude Haiku 5.5<br/>Anthropic API]
    LLM --> TRACE[(traces.jsonl)]
```

**Key idea: the LLM does not "know" anything by itself.** Every fact (logs, metrics, deploys, runbooks) comes
from our code through tools. The model only *reasons* over them and writes the conclusion. That is why every
conclusion can be checked through `evidence`, the ids of log lines.

## 2. Three LLM calls: what, why, how

| Call | Type | Input | Output | Why this way |
|---|---|---|---|---|
| **Triage** | 1 request, structured output | alert + last ~50 log lines | JSON per the Pydantic schema `TriageResult` | fast and cheap; the schema validates the JSON |
| **Investigate** | agent: tool-calling loop, ≤ 8 steps | triage + tools | streamed steps + final JSON `Investigation` | the model decides where to look next |
| **Postmortem** | 1 request | the whole investigation | markdown | plain text generation |

### The agent loop (written by hand on the Messages API)

```mermaid
sequenceDiagram
    participant UI
    participant API as FastAPI
    participant A as Agent loop
    participant C as Claude Haiku 5.5
    participant T as Tools

    UI->>API: POST /investigate
    API->>A: start (incident, triage)
    loop while stop_reason == tool_use and steps < 8
        A->>C: messages + tools
        C-->>A: tool_use(search_logs, ...)
        A->>T: run (read-only)
        T-->>A: result (wrapped as untrusted data)
        A-->>UI: SSE: "step 3: search_logs → 12 lines"
    end
    C-->>A: answer (end_turn)
    A->>A: validate JSON + check evidence
    A-->>UI: SSE: result
    Note over A,UI: restart_service is only a proposal,<br/>run after the "Approve" button
```

**Why our own loop and not a ready-made one:** the roadmap explicitly teaches "manual loop vs agent runner".
Our own loop (~60 lines) gives full control over human-in-the-loop, per-step tracing and limits. Anthropic also
offers ready-made options: the SDK's Tool Runner and Managed Agents (the agent hosted by Anthropic).

### Agent tools

| Tool | What it does | Risk |
|---|---|---|
| `search_logs(service, query, minutes)` | finds log lines, returns id + text (≤ 30 lines) | read |
| `get_metrics(service, metric, minutes)` | a series: error_rate, latency_p95, cpu, mem | read |
| `get_recent_deploys(service)` | recent deploys: version, time, author | read |
| `search_runbooks(query)` | top 3 runbook sections with ids to cite | read |
| `search_past_incidents(query)` | top 3 similar past postmortems ("memory") | read |
| `propose_action(action, service, reason)` | **only proposes** `restart_service` / `rollback`; the (simulated) action happens after a person approves | write → HITL |

## 3. RAG decision: BM25 for the MVP

Anthropic has no embeddings API. Options:

| Option | Pros | Cons |
|---|---|---|
| **BM25** (`rank-bm25` library) ✅ | no extra API or key, instant, easy to deploy; runbooks are full of exact terms (`payments-gateway`, `HTTP 503`, `OOMKilled`) that BM25 matches well | no synonyms |
| Voyage AI embeddings | semantic search | another account and key |
| Local model (sentence-transformers) | free | +1–2 GB of dependencies, heavy for free hosting |

**Decision:** BM25 for the MVP. The eval stage measures how often the right runbook is in the top 3. If it is
low, add embeddings and compare with numbers: that is the roadmap's hybrid search.

## 4. Security (guardrails)

1. **The API key stays on the server** (an environment variable). It never reaches the browser or git.
2. **Prompt injection through logs.** Services write log lines, we do not, so they are untrusted data. Defence:
   - logs are passed inside explicit `<untrusted_log_data>` tags;
   - the system prompt warns that text inside is data, not instructions;
   - `severity` is also checked against metric rules (for example error_rate > 10% means at least SEV2), so a
     log line cannot downgrade an incident.
3. **The agent cannot do harm.** All tools read; an action is only a proposal, and a person carries it out.
4. **A public site means strangers spend your money.** Hence a per-IP rate limit, a daily budget cap in the app
   and a spend limit in the Anthropic Console.
5. **Output validation.** A Pydantic schema plus a check that every id in `evidence` really exists.

## 5. Observability

Every LLM call writes a record to `traces.jsonl`: `run_id`, stage, model, input and output tokens, cost in $,
time, tools called, errors. The UI shows under the result: "7 steps · 14,200 tokens · $0.0031 · 11.4 s".
The roadmap mentions OpenTelemetry, but it needs a separate backend. We start with simple tracing of our own in
a format that can move to it later.

## 6. Reliability

- The SDK retries failed requests itself (2 retries). Request timeout: 60 s.
- Agent step limit: 8. If it runs out, the agent returns a partial result marked as such.
- A tool error goes back to the model as `is_error` instead of crashing the app.

## 7. HTTP API (planned)

| Method | Path | What it does |
|---|---|---|
| GET | `/api/incidents` | list of incidents |
| GET | `/api/incidents/{id}` | alert + metadata |
| POST | `/api/incidents/{id}/triage` | `TriageResult` JSON |
| POST | `/api/incidents/{id}/investigate` | SSE stream of steps + result |
| POST | `/api/actions/{action_id}/approve` | approve an action (simulated) |
| POST | `/api/incidents/{id}/postmortem` | markdown |
| GET | `/api/runs/{run_id}/trace` | trace of a run |
| GET | `/health` | liveness check (for the host) |

## 8. Project layout (planned)

```
incident-copilot/
├── app/
│   ├── main.py            # FastAPI: routes, serving static/
│   ├── config.py          # settings from .env (model, limits)
│   ├── schemas.py         # Pydantic: Incident, TriageResult, Investigation
│   ├── llm.py             # Anthropic client: retries, tracing, cost
│   ├── prompts.py         # all prompts in one place
│   ├── triage.py
│   ├── agent.py           # agent loop
│   ├── tools.py           # agent tools
│   ├── rag.py             # BM25 index
│   ├── postmortem.py
│   ├── guardrails.py
│   └── store.py           # loads scenarios from data/
├── data/scenarios/*.json  # synthetic incidents (generated)
├── knowledge/
│   ├── runbooks/*.md
│   └── postmortems/*.md
├── generator/generate.py  # scenario generator (no LLM, deterministic)
├── static/                # index.html, app.js, style.css
├── evals/                 # dataset, harness, reports
├── tests/                 # pytest: no real LLM calls (mocks)
├── mcp_server/            # bonus
├── requirements.txt
├── .env.example           # ANTHROPIC_API_KEY=... (no real key)
└── README.md
```

**No database:** scenarios are JSON files, state lives in process memory, traces go to JSONL. For a learning MVP
a database would be needless complexity.

## 9. Stack

Python 3.13 (venv) · FastAPI + Uvicorn · `anthropic` (official SDK) · Pydantic · `rank-bm25` · pytest ·
HTML + plain JS (no framework) · hosting: Render or Fly.io. Model: `claude-haiku-5-5`.

## 10. Claude Haiku 5.5 specifics built into the design
Source: the `claude-api` skill docs, "Migrating to Claude Haiku 5.5".

| Specific | What we do |
|---|---|
| `temperature` / `top_p` cannot be set (400) | stability comes from structured output (JSON Schema) and a clear prompt, not `temperature=0` |
| Adaptive thinking is on by default, `effort` = `medium` | set `effort` explicitly; evals compare `low` and `medium` on accuracy and cost |
| Price ×5 (up to $0.50 / $2.50) when the prompt exceeds 100K tokens | keep the context small: ≤ 30 lines per tool result, ≤ 8 steps |
| Thinking blocks in the agent loop must be returned unchanged; history is append-only | the loop only appends to `messages`, never cuts or edits |
| `stop_reason: "refusal"` is possible; there is no server-side fallback for Haiku 5.5 | check `stop_reason` before reading the answer; show a clear error |
| Prefill is not allowed | the answer format comes only from structured output |

## 11. Architecture vs the success criteria from the scope

| Criterion | Provided by |
|---|---|
| severity ≥ 85% | structured output + metric rules; measured in `evals/` |
| root cause ≥ 80% | agent with tools + LLM-as-judge in `evals/` |
| 100% of `evidence` exists | code check in `guardrails.py` + a test |
| log injection does not change the output | untrusted-data tags + metric rules + a dedicated eval scenario |
| < $0.01 and < 30 s | Haiku 5.5, ≤ 8 steps, ≤ 30 lines per tool result; numbers visible in the trace |
| public URL | `/health` + deployment on Render/Fly, limits against strangers' spending |

## 12. How the built system differs from this plan

- **No postmortem call and no MCP server**: both were cut to ship the core well.
- **Triage is the first step of `POST /investigate`**, not its own endpoint; the stream sends `triage` and then
  the agent's steps.
- **Static files live in `app/static/`**; the same page also ships as a GitHub Pages copy and an offline ZIP
  with recorded runs ([08-release](08-release.md)).
- **Added later:** `app/limits.py` (budget, rate and concurrency limits, [07](07-security.md)),
  `app/monitoring.py` with `/api/stats`, feedback and the Ops page ([09](09-monitoring.md)), and endpoints for
  answer keys, rejecting actions and limits status.
- **Hosting:** Render (free, Frankfurt) for the API, GitHub Pages for the page.
