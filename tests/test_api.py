"""HTTP API tests. No API key needed: triage and the agent are replaced with fakes."""
import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.limits import Concurrency, DailyBudget, RateLimiter
from app.monitoring import Metrics
from app.llm import LLMError
from app.schemas import TriageOutcome, TriageResult

TRIAGE = TriageResult(severity="SEV2", affected_service="payments-gateway", summary="s",
                      probable_cause_category="external_provider", probable_cause="PayFast down", confidence="high",
                      evidence=["L0076"], next_steps=[], suspicious_content=False)


def fake_triage(incident, llm, run_id=None):
    return TriageOutcome(run_id=run_id, incident_id=incident["id"], model_result=TRIAGE, final=TRIAGE,
                         guardrail_notes=[], usage={"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.0001,
                                                    "latency_s": 1.0})


def fake_investigate(incident, llm, triage=None, run_id=None):
    yield {"type": "start", "run_id": run_id, "incident_id": incident["id"]}
    yield {"type": "tool_call", "step": 1, "tool": "search_logs", "input": {"service": "all"}, "is_error": False,
           "preview": "showing 3"}
    inv = {"severity": "SEV2", "affected_service": "payments-gateway", "root_cause_category": "external_provider",
           "root_cause": "PayFast outage", "confidence": "high", "evidence": [incident["logs"][0]["id"]],
           "runbook_refs": [], "similar_incidents": [], "timeline": [], "recommended_actions": [],
           "open_questions": [], "suspicious_content": False}
    yield {"type": "final", "run_id": run_id, "investigation": inv, "model_result": inv, "guardrail_notes": [],
           "proposals": [{"id": "act_test1", "action": "failover_psp", "service": "payments-gateway",
                          "reason": "r", "status": "pending"}],
           "model_calls": 2, "tool_calls": 1, "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.001,
                                                        "latency_s": 2.0},
           "transcript": [{"role": "system", "content": "secret prompt"}]}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "run_triage", fake_triage)
    monkeypatch.setattr(main, "investigate", fake_investigate)
    monkeypatch.setattr(main, "llm_factory", lambda: object())
    # Fresh limits per test; the budget file lives in a temp dir, never in the real runtime/.
    monkeypatch.setattr(main, "rate_limiter", RateLimiter(100, 600))
    monkeypatch.setattr(main, "concurrency", Concurrency(2))
    monkeypatch.setattr(main, "budget", DailyBudget(1.0, 0.02, tmp_path / "spend.json"))
    monkeypatch.setattr(main, "metrics", Metrics(tmp_path / "metrics.json", 1.0))
    main._proposals.clear()
    return TestClient(main.app)


def events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_list_and_detail_hide_ground_truth_and_logs(client):
    items = client.get("/api/incidents").json()
    assert len(items) == 18 and "ground_truth" not in items[0]
    detail = client.get("/api/incidents/inc-001").json()
    assert "ground_truth" not in detail and "logs" not in detail
    assert len(detail["alerted_metrics"]["error_rate_pct"]) == 30
    assert client.get("/api/incidents/nope").status_code == 404


def test_investigate_streams_triage_steps_and_final(client):
    r = client.post("/api/incidents/inc-001/investigate")
    assert r.headers["content-type"].startswith("text/event-stream")
    evs = events(r)
    assert [e["type"] for e in evs] == ["triage_start", "triage", "start", "tool_call", "final"]
    final = evs[-1]
    assert "transcript" not in final                       # system prompt is not sent to the browser
    assert final["evidence_lines"]["L0001"]["message"]     # evidence ids resolved to real lines


def test_triage_failure_is_an_error_event(client, monkeypatch):
    def boom(*a, **k):
        raise LLMError("refusal")
    monkeypatch.setattr(main, "run_triage", boom)
    evs = events(client.post("/api/incidents/inc-001/investigate"))
    assert evs[-1] == {"type": "error", "stage": "triage", "message": "refusal"}


def test_approve_once_then_conflict(client):
    client.post("/api/incidents/inc-001/investigate")
    ok = client.post("/api/actions/act_test1/approve")
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["executed"] is False
    assert client.post("/api/actions/act_test1/reject").status_code == 409
    assert client.post("/api/actions/act_unknown/approve").status_code == 404


def test_reject(client):
    client.post("/api/incidents/inc-001/investigate")
    assert client.post("/api/actions/act_test1/reject").json()["status"] == "rejected"


def test_page_health_and_answer_key(client):
    assert "Incident Copilot" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/incidents/inc-001/answer-key").json()["severity"] == "SEV2"
