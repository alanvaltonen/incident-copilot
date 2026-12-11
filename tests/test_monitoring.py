"""Monitoring: every run has one recorded end, refusals are counted, stats hold no private data."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main
from app.limits import Concurrency, DailyBudget, RateLimiter
from app.llm import LLMError
from app.monitoring import Metrics
from tests.test_api import events, fake_investigate, fake_triage


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "run_triage", fake_triage)
    monkeypatch.setattr(main, "investigate", fake_investigate)
    monkeypatch.setattr(main, "llm_factory", lambda: object())
    monkeypatch.setattr(main, "rate_limiter", RateLimiter(2, 600))
    monkeypatch.setattr(main, "concurrency", Concurrency(2))
    monkeypatch.setattr(main, "budget", DailyBudget(1.0, 0.02, tmp_path / "spend.json"))
    monkeypatch.setattr(main, "metrics", Metrics(tmp_path / "metrics.json", 1.0))
    return TestClient(main.app)


def test_completed_run_is_measured(api):
    evs = events(api.post("/api/incidents/inc-001/investigate"))
    s = api.get("/api/stats").json()
    assert s["runs"] == {"started": 1, "completed": 1}
    assert s["severity"] == {"SEV2": 1} and s["category"] == {"external_provider": 1}
    assert s["proposals"] == {"made": 1} and s["latency_s"]["n"] == 1
    # fake triage $0.0001 + fake agent $0.001
    assert s["cost_usd"] == pytest.approx(0.0011, abs=1e-6)
    assert s["recent"][0]["run_id"] == evs[0]["run_id"] and s["recent"][0]["outcome"] == "completed"


def test_model_error_and_refusals_are_counted(api, monkeypatch):
    def broken(*a, **k):
        raise LLMError("upstream down")
    monkeypatch.setattr(main, "run_triage", broken)
    events(api.post("/api/incidents/inc-001/investigate"))
    events(api.post("/api/incidents/inc-001/investigate"))
    assert api.post("/api/incidents/inc-001/investigate").status_code == 429     # 2 per window
    s = api.get("/api/stats").json()
    assert s["runs"] == {"started": 2, "model_error": 2} and s["refused"] == {"rate_limit": 1}


def test_feedback_once_per_completed_run(api):
    run_id = events(api.post("/api/incidents/inc-001/investigate"))[0]["run_id"]
    assert api.post(f"/api/runs/{run_id}/feedback", json={"helpful": True}).json() == {"recorded": True}
    assert api.post(f"/api/runs/{run_id}/feedback", json={"helpful": False}).status_code == 409
    assert api.post("/api/runs/nope/feedback", json={"helpful": True}).status_code == 404
    assert api.get("/api/stats").json()["feedback"] == {"helpful": 1, "helpful_share": 1.0}


def test_proposal_decisions_are_counted(api):
    events(api.post("/api/incidents/inc-001/investigate"))
    api.post("/api/actions/act_test1/approve")
    assert api.get("/api/stats").json()["proposals"] == {"made": 1, "approved": 1}


def test_stats_hold_no_text_or_ips(api):
    events(api.post("/api/incidents/inc-001/investigate", headers={"X-Forwarded-For": "203.0.113.9"}))
    blob = json.dumps(api.get("/api/stats").json())
    assert "203.0.113" not in blob and "testclient" not in blob
    assert "PayFast outage" not in blob and "secret prompt" not in blob


def test_alerts_fire_once_and_day_rolls_over(tmp_path, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("copilot"), "handlers", [caplog.handler])
    day = ["2026-12-11"]
    m = Metrics(tmp_path / "m.json", budget_usd=0.01, today=lambda: day[0])
    for _ in range(3):
        m.run_finished("r", "inc-001", "completed", 70.0, 0.004)
    s = m.snapshot()
    assert [a["rule"] for a in s["alerts"]] == ["budget_80"]          # $0.012 >= 80% of $0.01, logged once
    assert sum('"event":"alert"' in r.getMessage() for r in caplog.records) == 1
    assert Metrics(tmp_path / "m.json", 0.01, today=lambda: day[0]).snapshot()["cost_usd"] == 0.012  # persisted
    day[0] = "2026-12-12"
    assert m.snapshot()["runs"] == {} and m.snapshot()["alerts"] == []


def test_aborted_run_is_recorded(api, monkeypatch):
    """A visitor closing the tab mid-run still leaves one end record."""
    from app.main import _stream_run
    from app import store
    gen = _stream_run(store.get_incident("inc-001"))
    next(gen)          # triage_start
    gen.close()        # client gone
    assert api.get("/api/stats").json()["runs"] == {"started": 1, "aborted": 1}
