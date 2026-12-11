"""Runs the REAL Anthropic SDK against a fake HTTP transport (no network, no cost).

Checks that the request we send is shaped the way the API expects and that the
SDK parses a structured-output response into our Pydantic model.
"""
import json

import anthropic
import httpx2 as httpx
import pytest

from app import config
from app.llm import LLMClient
from app.triage import run_triage
from generator.generate import all_scenarios

ANSWER = {
    "severity": "SEV1", "affected_service": "wallet-service", "summary": "500s after deploy v2.14.0.",
    "probable_cause_category": "bad_deploy", "probable_cause": "Deploy v2.14.0 introduced an NPE.",
    "confidence": "high", "evidence": ["L0072"], "next_steps": ["Roll back wallet-service"],
    "suspicious_content": False,
}


@pytest.fixture(autouse=True)
def tmp_traces(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRACE_PATH", tmp_path / "traces.jsonl")


def test_real_sdk_request_and_parse():
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["url"] = str(request.url)
        sent["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": config.MODEL,
            "content": [{"type": "text", "text": json.dumps(ANSWER)}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 2800, "output_tokens": 400},
        })

    sdk = anthropic.Anthropic(api_key="test-key", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    incident = next(s for s in all_scenarios() if s["id"] == "inc-002")
    outcome = run_triage(incident, LLMClient(sdk))

    body = sent["body"]
    assert sent["url"].endswith("/v1/messages")
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == config.EFFORT
    assert body["output_config"]["format"]["type"] == "json_schema"
    schema = body["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(ANSWER)
    assert "temperature" not in body and "thinking" not in body
    assert outcome.final.severity == "SEV1"
    assert outcome.usage["cost_usd"] == pytest.approx(2800 * 0.10 / 1e6 + 400 * 0.50 / 1e6)
