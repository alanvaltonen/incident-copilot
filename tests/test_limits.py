"""Protection of the public demo: rate limit, concurrency, daily budget, access code, headers."""
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config, main
from app.limits import Concurrency, DailyBudget, RateLimiter
from app.monitoring import Metrics
from app.llm import LLMClient, LLMError
from tests.test_api import events, fake_investigate, fake_triage


# ---------- units ----------
def test_rate_limiter_sliding_window():
    now = [0.0]
    rl = RateLimiter(2, 60, clock=lambda: now[0])
    assert rl.hit("a") == 0 and rl.hit("a") == 0
    assert rl.hit("a") == pytest.approx(60)          # third within the window: wait
    assert rl.hit("b") == 0                          # other clients are not affected
    now[0] = 61
    assert rl.hit("a") == 0                          # window slid


def test_concurrency_limit():
    c = Concurrency(1)
    assert c.try_acquire() and not c.try_acquire()
    c.release()
    assert c.try_acquire()


def test_budget_persists_resets_daily_and_keeps_reserve(tmp_path):
    day = ["2026-12-11"]
    b = DailyBudget(1.0, 0.02, tmp_path / "s.json", today=lambda: day[0])
    b.add(0.5)
    assert DailyBudget(1.0, 0.02, tmp_path / "s.json", today=lambda: day[0]).status()["spent_usd"] == 0.5  # survives restart
    b.add(0.48)
    assert b.can_start_run()                         # 0.98 spent + 0.02 reserve = exactly the limit: allowed
    b.add(0.001)
    assert not b.can_start_run()                     # one more run could now cross the limit
    day[0] = "2026-12-12"
    assert b.can_start_run() and b.status()["spent_usd"] == 0


def test_llm_client_reports_spend_even_when_the_call_fails():
    spent = []
    response = SimpleNamespace(model="claude-haiku-5-5", stop_reason="refusal", content=[],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=1000))
    sdk = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: response))
    with pytest.raises(LLMError):
        LLMClient(sdk_client=sdk, on_spend=spent.append).create(stage="t", run_id="r", step=1, max_tokens=10,
                                                               messages=[])
    assert spent == [pytest.approx(1000 * 0.1 / 1e6 + 1000 * 0.5 / 1e6)]   # a refusal is still billed


# ---------- API ----------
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


def test_rate_limit_returns_429_with_retry_after(api):
    assert api.post("/api/incidents/inc-001/investigate").status_code == 200
    assert api.post("/api/incidents/inc-001/investigate").status_code == 200
    r = api.post("/api/incidents/inc-001/investigate")
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0 and "Too many" in r.json()["detail"]


def test_budget_exhausted_refuses_before_any_model_call(api, monkeypatch):
    main.budget.add(0.99)
    called = []
    monkeypatch.setattr(main, "run_triage", lambda *a, **k: called.append(1))
    r = api.post("/api/incidents/inc-001/investigate")
    assert r.status_code == 503 and "budget" in r.json()["detail"] and called == []


def test_concurrency_slot_is_released_after_each_stream(api):
    for _ in range(2):          # limit is 2 per IP; each run must give its slot back
        assert len(events(api.post("/api/incidents/inc-001/investigate"))) == 5
    main.concurrency.try_acquire(); main.concurrency.try_acquire()   # both slots free again
    main.concurrency.release(); main.concurrency.release()


def test_busy_server_returns_429(api, monkeypatch):
    monkeypatch.setattr(main, "concurrency", Concurrency(1))
    main.concurrency.try_acquire()               # someone else's run in flight
    r = api.post("/api/incidents/inc-001/investigate")
    assert r.status_code == 429 and "busy" in r.json()["detail"]


def test_access_code(api, monkeypatch):
    monkeypatch.setattr(config, "DEMO_ACCESS_CODE", "nordplay-demo")
    assert api.post("/api/incidents/inc-001/investigate").status_code == 401
    assert api.post("/api/incidents/inc-001/investigate", headers={"X-Demo-Code": "wrong"}).status_code == 401
    assert api.post("/api/incidents/inc-001/investigate", headers={"X-Demo-Code": "nordplay-demo"}).status_code == 200
    assert api.get("/api/limits").json()["access_code_required"] is True


def test_forwarded_ip_only_trusted_behind_proxy(monkeypatch):
    req = SimpleNamespace(headers={"x-forwarded-for": "203.0.113.7, 10.0.0.1"}, client=SimpleNamespace(host="10.0.0.1"))
    monkeypatch.setattr(config, "TRUST_PROXY", False)
    assert main.client_ip(req) == "10.0.0.1"         # a visitor cannot dodge the limit with a fake header
    monkeypatch.setattr(config, "TRUST_PROXY", True)
    assert main.client_ip(req) == "203.0.113.7"


def test_security_headers_and_limits_endpoint(api):
    r = api.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    lim = api.get("/api/limits").json()
    assert lim["limit_usd"] == 1.0 and lim["available"] is True and "spent_usd" in lim
    assert "content-security-policy" not in api.get("/api/docs").headers   # Swagger needs its CDN


def test_page_has_no_inline_script_or_style():
    """CSP forbids inline code, so the page must not rely on it."""
    html = (main.STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "style=" not in html and "onclick" not in html
