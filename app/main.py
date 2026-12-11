"""HTTP API + static web UI.

    uvicorn app.main:app --reload        (then open http://127.0.0.1:8000)

The investigation is streamed with Server-Sent Events (SSE): one `data: {json}` line per
agent step, so the page can show tool calls while the agent is still working.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import hmac

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from app import config, store
from app.agent import investigate
from app.limits import Concurrency, DailyBudget, RateLimiter
from app.monitoring import Metrics
from app.llm import LLMClient, LLMError
from app.triage import run_triage

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Incident Copilot", docs_url="/api/docs", redoc_url=None)

# --- protection of the public demo (app/limits.py); tests replace these objects ---
rate_limiter = RateLimiter(config.RATE_LIMIT_RUNS, config.RATE_LIMIT_WINDOW_S)
concurrency = Concurrency(config.MAX_CONCURRENT_RUNS)
budget = DailyBudget(config.DAILY_BUDGET_USD, config.RUN_RESERVE_USD, config.SPEND_PATH)
metrics = Metrics(config.METRICS_PATH, config.DAILY_BUDGET_USD)


def _real_llm() -> LLMClient:
    # Every billed model call is added to today's spend, including calls that end in an error.
    return LLMClient(on_spend=lambda cost: budget.add(cost))


# Tests replace this with a fake; in production it builds the real Anthropic client.
llm_factory: Callable[[], LLMClient] = _real_llm

if config.CORS_ORIGINS:
    # Only the listed origins, only what the page uses; no cookies, so no credentials.
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type", "X-Demo-Code"], max_age=600)

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not request.url.path.startswith("/api/docs") and request.url.path != "/openapi.json":
        response.headers["Content-Security-Policy"] = CSP   # the Swagger page loads its own CDN scripts
    return response


def client_ip(request: Request) -> str:
    if config.TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

# In-memory state of runs and proposals. Fine for a single-instance demo; a restart forgets it.
_runs: dict[str, dict] = {}
_proposals: dict[str, dict] = {}
_lock = threading.Lock()


def _incident_or_404(incident_id: str) -> dict:
    try:
        return store.get_incident(incident_id)
    except KeyError:
        raise HTTPException(404, f"unknown incident {incident_id}") from None


def _summary(incident: dict) -> dict:
    """What the on-call engineer sees before investigating. No logs, no ground truth."""
    alerted = incident["alert"]["service"]
    series = incident["metrics"][alerted]
    return {
        "id": incident["id"], "title": incident["title"], "tags": incident["tags"],
        "alert": incident["alert"], "window": incident["window"],
        "alerted_metrics": series,
        "error_peaks": {svc: max(m["error_rate_pct"]) for svc, m in incident["metrics"].items()},
        "deploys": incident["deploys"],
        "log_lines": len(incident["logs"]),
    }


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": config.MODEL}


@app.get("/api/incidents")
def list_incidents() -> list[dict]:
    out = []
    for item in store.list_incidents():
        inc = store.get_incident(item["id"])
        out.append({"id": inc["id"], "title": inc["title"], "alert": inc["alert"], "tags": inc["tags"]})
    return out


@app.get("/api/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict:
    return _summary(_incident_or_404(incident_id))


@app.get("/api/incidents/{incident_id}/answer-key")
def answer_key(incident_id: str) -> dict:
    """The eval ground truth. Only the page shows it, after a run, for the demo; the model never sees it."""
    return _incident_or_404(incident_id)["ground_truth"]


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def _stream(incident: dict, release: Callable[[], None]) -> Iterator[str]:
    try:
        yield from _stream_run(incident)
    finally:
        release()


def _cost(*usages: dict | None) -> tuple[float, int, int]:
    us = [u or {} for u in usages]
    return (sum(u.get("cost_usd", 0) for u in us), sum(u.get("input_tokens", 0) for u in us),
            sum(u.get("output_tokens", 0) for u in us))


def _stream_run(incident: dict) -> Iterator[str]:
    """Wraps the run so every start has exactly one recorded end: completed, model_error or aborted."""
    run_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    end = {"outcome": "aborted", "usage": (0.0, 0, 0), "final": None}
    metrics.run_started(run_id, incident["id"])
    try:
        yield from _run_events(incident, run_id, end)
    finally:   # also runs when the visitor closes the tab mid-run (GeneratorExit)
        cost, tin, tout = end["usage"]
        metrics.run_finished(run_id, incident["id"], end["outcome"], time.perf_counter() - started, cost,
                             tin, tout, end["final"])


def _run_events(incident: dict, run_id: str, end: dict) -> Iterator[str]:
    llm = llm_factory()
    budget.count_run()
    with _lock:
        _runs[run_id] = {"incident_id": incident["id"], "status": "running"}
    yield _sse({"type": "triage_start", "run_id": run_id})
    try:
        triage = run_triage(incident, llm, run_id=run_id)
    except LLMError as exc:
        _runs[run_id]["status"] = "error"
        end["outcome"] = "model_error"
        yield _sse({"type": "error", "stage": "triage", "message": str(exc)})
        return
    end["usage"] = _cost(triage.usage)
    yield _sse({"type": "triage", "result": triage.final.model_dump(),
                "guardrail_notes": [n.model_dump() for n in triage.guardrail_notes], "usage": triage.usage})

    logs_by_id = {line["id"]: line for line in incident["logs"]}
    for event in investigate(incident, llm, triage=triage.final, run_id=run_id):
        if event["type"] == "final":
            event = {k: v for k, v in event.items() if k != "transcript"}
            event["evidence_lines"] = {i: logs_by_id[i] for i in event["investigation"]["evidence"] if i in logs_by_id}
            event["triage_usage"] = triage.usage
            with _lock:
                for p in event["proposals"]:
                    _proposals[p["id"]] = {**p, "run_id": run_id, "incident_id": incident["id"]}
                _runs[run_id]["status"] = "done"
            end.update(outcome="completed", usage=_cost(triage.usage, event.get("usage")), final=event)
        elif event["type"] == "error":
            _runs[run_id]["status"] = "error"
            end.update(outcome="model_error", usage=_cost(triage.usage, event.get("usage")))
        yield _sse(event)


@app.get("/api/limits")
def limits() -> dict:
    """What the page shows about the demo's limits (no secrets)."""
    return {**budget.status(), "runs_per_window": config.RATE_LIMIT_RUNS,
            "window_minutes": config.RATE_LIMIT_WINDOW_S // 60, "access_code_required": bool(config.DEMO_ACCESS_CODE)}


@app.post("/api/incidents/{incident_id}/investigate")
def investigate_incident(incident_id: str, request: Request,
                         x_demo_code: str | None = Header(default=None)) -> StreamingResponse:
    incident = _incident_or_404(incident_id)
    # Checks from cheapest to most important; none of them costs an API call.
    if config.DEMO_ACCESS_CODE and not hmac.compare_digest((x_demo_code or "").encode(), config.DEMO_ACCESS_CODE.encode()):
        metrics.refused("access_code")
        raise HTTPException(401, "This demo needs an access code. Ask the owner for one.")
    if not budget.can_start_run():
        metrics.refused("budget")
        raise HTTPException(503, "Today's demo budget is used up. It resets at 00:00 UTC.",
                            headers={"Retry-After": "3600"})
    wait = rate_limiter.hit(client_ip(request))
    if wait:
        metrics.refused("rate_limit")
        raise HTTPException(429, f"Too many investigations from your address. Try again in {int(wait)} s.",
                            headers={"Retry-After": str(int(wait))})
    if not concurrency.try_acquire():
        metrics.refused("busy")
        raise HTTPException(429, "The server is busy with other investigations. Try again in about 20 s.",
                            headers={"Retry-After": "20"})

    once = threading.Lock()

    def release() -> None:          # called by the stream's end AND by the background task; runs once
        if once.acquire(blocking=False):
            concurrency.release()

    return StreamingResponse(_stream(incident, release), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                             background=BackgroundTask(release))


def _decide(action_id: str, status: str) -> dict:
    with _lock:
        proposal = _proposals.get(action_id)
        if proposal is None:
            raise HTTPException(404, f"unknown action {action_id}")
        if proposal["status"] != "pending":
            raise HTTPException(409, f"action already {proposal['status']}")
        proposal["status"] = status
    metrics.proposal_decided(status)
    with _lock:
        return {**proposal, "executed": False,
                "note": "Demo: the decision is recorded; nothing is executed against any system."}


@app.post("/api/actions/{action_id}/approve")
def approve(action_id: str) -> dict:
    return _decide(action_id, "approved")


@app.post("/api/actions/{action_id}/reject")
def reject(action_id: str) -> dict:
    return _decide(action_id, "rejected")


class Feedback(BaseModel):
    helpful: bool


@app.post("/api/runs/{run_id}/feedback")
def run_feedback(run_id: str, body: Feedback) -> dict:
    """One vote per completed live run: the online quality signal next to the offline evals."""
    with _lock:
        run = _runs.get(run_id)
        if run is None or run["status"] != "done":
            raise HTTPException(404, f"unknown or unfinished run {run_id}")
        if "feedback" in run:
            raise HTTPException(409, "feedback for this run is already recorded")
        run["feedback"] = body.helpful
    metrics.feedback(run_id, body.helpful)
    return {"recorded": True}


@app.get("/api/stats")
def stats() -> dict:
    """Today's aggregated monitoring (counts, cost, latency, quality signals). No IPs, no incident text."""
    return {**metrics.snapshot(), "budget": budget.status()}


@app.get("/api/runs/{run_id}/trace")
def run_trace(run_id: str) -> list[dict]:
    """Per-call trace (stage, tokens, cost, latency) from traces.jsonl."""
    if run_id not in _runs:
        raise HTTPException(404, f"unknown run {run_id}")
    if not config.TRACE_PATH.exists():
        return []
    rows = (json.loads(line) for line in config.TRACE_PATH.read_text(encoding="utf-8").splitlines() if line.strip())
    return [r for r in rows if r.get("run_id") == run_id]


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
