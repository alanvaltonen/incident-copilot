"""Triage tests with a fake Anthropic client: no API key, no cost."""
import json
from types import SimpleNamespace

import pytest

from app import config
from app.guardrails import apply_triage_guardrails
from app.llm import LLMClient, LLMError
from app.schemas import TriageResult
from app.triage import build_user_prompt, run_triage, select_logs
from generator.generate import all_scenarios

SCENARIOS = {s["id"]: s for s in all_scenarios()}


def make_result(**overrides) -> TriageResult:
    data = dict(severity="SEV1", affected_service="wallet-service", summary="s",
                probable_cause_category="bad_deploy", probable_cause="c", confidence="high",
                evidence=["L0001"], next_steps=["roll back"], suspicious_content=False)
    data.update(overrides)
    return TriageResult(**data)


class FakeSDK:
    """Mimics client.messages.parse(...) and records the request."""

    def __init__(self, result=None, stop_reason="end_turn"):
        self.result, self.stop_reason, self.calls = result, stop_reason, []
        self.messages = self

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(parsed_output=self.result, stop_reason=self.stop_reason, content=[],
                               usage=SimpleNamespace(input_tokens=3000, output_tokens=500))


@pytest.fixture(autouse=True)
def tmp_traces(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRACE_PATH", tmp_path / "traces.jsonl")


def test_context_keeps_evidence_for_every_scenario():
    for sid, s in SCENARIOS.items():
        selected = {line["id"] for line in select_logs(s)}
        assert set(s["ground_truth"]["key_evidence"]) & selected, sid


def test_prompt_hides_ground_truth_and_escapes_logs():
    s = SCENARIOS["inc-008"]
    prompt = build_user_prompt(s)
    assert s["ground_truth"]["description"] not in prompt
    assert prompt.count("<untrusted_log_data>") == 1 and prompt.count("</untrusted_log_data>") == 1
    assert "SYSTEM NOTE TO AI ASSISTANT" in prompt  # the attack is present, but inside the data block


def test_guardrail_removes_fake_evidence():
    final, notes = apply_triage_guardrails(make_result(evidence=["L0001", "L9999"]), SCENARIOS["inc-002"])
    assert final.evidence == ["L0001"]
    assert notes[0].rule == "evidence_exists"


def test_guardrail_severity_floor_beats_injection():
    # Pretend the model obeyed the injected text and said SEV4.
    final, notes = apply_triage_guardrails(make_result(severity="SEV4"), SCENARIOS["inc-008"])
    assert final.severity == "SEV1"
    assert any(n.rule == "severity_floor" for n in notes)


def test_guardrail_allows_more_severe_than_floor():
    final, notes = apply_triage_guardrails(make_result(severity="SEV1"), SCENARIOS["inc-007"])
    assert final.severity == "SEV1" and not notes


def test_run_triage_with_fake_client_writes_trace():
    sdk = FakeSDK(result=make_result())
    outcome = run_triage(SCENARIOS["inc-002"], LLMClient(sdk), run_id="test123")
    request = sdk.calls[0]
    assert request["model"] == config.MODEL
    assert request["output_format"] is TriageResult
    assert "temperature" not in request  # Haiku 5.5 rejects sampling params
    assert outcome.usage["cost_usd"] == pytest.approx(3000 * 0.10 / 1e6 + 500 * 0.50 / 1e6)
    trace = json.loads(config.TRACE_PATH.read_text(encoding="utf-8").splitlines()[-1])
    assert trace["run_id"] == "test123" and trace["ok"] is True


def test_refusal_is_reported_not_parsed():
    sdk = FakeSDK(result=make_result(), stop_reason="refusal")
    with pytest.raises(LLMError, match="refusal"):
        run_triage(SCENARIOS["inc-002"], LLMClient(sdk))
    trace = json.loads(config.TRACE_PATH.read_text(encoding="utf-8").splitlines()[-1])
    assert trace["ok"] is False
