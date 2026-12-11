"""Agent, tools and RAG tests — fake model, no API key, no cost."""
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app import config
from app.agent import MAX_MODEL_CALLS, run_to_completion
from app.llm import LLMClient
from app.rag import runbook_index, tokenize
from app.tools import TOOL_DEFINITIONS, ToolBox, ToolError
from generator.generate import all_scenarios

SCENARIOS = {s["id"]: s for s in all_scenarios()}


@pytest.fixture(autouse=True)
def tmp_traces(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRACE_PATH", tmp_path / "traces.jsonl")


# --- RAG ------------------------------------------------------------------------
def test_tokenizer_keeps_service_names():
    assert {"payments-gateway", "payments", "gateway", "oomkilled"} <= set(tokenize("payments-gateway OOMKilled"))


def test_rag_finds_expected_runbook_for_every_key_log_line():
    """Retrieval quality check: each ground-truth key log line, used as a query, finds the right runbook."""
    for sid, s in SCENARIOS.items():
        if s["ground_truth"]["expected_runbook"] is None:  # "unknown cause" case has no right runbook
            continue
        for line in (l for l in s["logs"] if l["id"] in s["ground_truth"]["key_evidence"]):
            top = [c.id.split("#")[0] for c, _ in runbook_index().search(line["message"], k=3)]
            assert s["ground_truth"]["expected_runbook"] in top, (sid, line["message"], top)


# --- tools -----------------------------------------------------------------------
def test_tool_schemas_are_strict():
    for tool in TOOL_DEFINITIONS:
        schema = tool["input_schema"]
        assert tool["strict"] and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_search_logs_wraps_untrusted_data_and_remembers_ids():
    box = ToolBox(SCENARIOS["inc-008"])
    out = box.run("search_logs", {"service": "wallet-service", "query": "user_agent", "level": "any"})
    assert "<untrusted_log_data>" in out and "SYSTEM NOTE" in out
    assert box.returned_log_ids


def test_search_logs_matches_level_words():
    # Found in a live run: the agent searched query="error" and got 0 lines.
    out = ToolBox(SCENARIOS["inc-010"]).run("search_logs", {"service": "all", "query": "error", "level": "any"})
    assert "NullPointerException" in out


def test_propose_action_only_once_and_never_executes():
    box = ToolBox(SCENARIOS["inc-002"])
    out = box.run("propose_action", {"action": "rollback", "service": "wallet-service", "reason": "deploy"})
    assert "NOT been executed" in out and box.proposals[0].status == "pending"
    with pytest.raises(ToolError):
        box.run("propose_action", {"action": "rollback", "service": "wallet-service", "reason": "again"})


def test_unknown_tool_is_an_error():
    with pytest.raises(ToolError):
        ToolBox(SCENARIOS["inc-002"]).run("delete_database", {})


# --- agent loop with a scripted fake model -------------------------------------------
def tool_use(id_, name, input_):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


def text(t):
    return SimpleNamespace(type="text", text=t)


def response(content, stop_reason):
    return SimpleNamespace(content=content, stop_reason=stop_reason,
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=200))


def final_json(**overrides):
    data = dict(severity="SEV1", affected_service="wallet-service", root_cause_category="bad_deploy",
                root_cause="Deploy v2.14.0 broke bets.", confidence="high", evidence=[], runbook_refs=[],
                similar_incidents=[], timeline=[{"time": "02:17:00", "event": "deploy"}],
                recommended_actions=["Roll back [rb-bad-deploy-rollback#mitigate]"], open_questions=[],
                suspicious_content=False)
    data.update(overrides)
    return json.dumps(data)


class ScriptedSDK:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.messages = self

    def create(self, **kwargs):
        # Deep-copy what was sent at this moment (the loop keeps appending to the same list).
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def test_agent_runs_tools_then_answers_and_guardrails_ground_ids():
    incident = SCENARIOS["inc-002"]
    real_id = incident["ground_truth"]["key_evidence"][1]
    sdk = ScriptedSDK([
        response([text("Checking logs and deploys."),
                  tool_use("t1", "search_logs", {"service": "wallet-service", "query": "500", "level": "ERROR"}),
                  tool_use("t2", "get_recent_deploys", {"service": "wallet-service"})], "tool_use"),
        response([text(final_json(evidence=[real_id, "L9999"], runbook_refs=["rb-made-up#x"]))], "end_turn"),
    ])
    events = run_to_completion(incident, LLMClient(sdk))
    final = events[-1]
    assert [e["type"] for e in events] == ["start", "tool_call", "tool_call", "final"]
    assert final["investigation"]["evidence"] == [real_id]          # L9999 removed
    assert final["investigation"]["runbook_refs"] == []             # never returned by a tool
    assert {n["rule"] for n in final["guardrail_notes"]} == {"evidence_grounded", "runbook_grounded"}
    # Second request must contain both tool results in ONE user message, after the assistant turn.
    second = sdk.calls[1]["messages"]
    assert second[1]["role"] == "assistant" and second[2]["role"] == "user"
    assert [b["tool_use_id"] for b in second[2]["content"]] == ["t1", "t2"]
    assert final["usage"]["cost_usd"] == pytest.approx(2 * (1000 * 0.10 + 200 * 0.50) / 1e6)


def test_agent_tool_error_goes_back_to_model():
    sdk = ScriptedSDK([
        response([tool_use("t1", "search_logs", {"service": "wallet-service"})], "tool_use"),  # missing args
        response([text(final_json())], "end_turn"),
    ])
    events = run_to_completion(SCENARIOS["inc-002"], LLMClient(sdk))
    assert events[1]["is_error"] is True and events[-1]["type"] == "final"
    assert sdk.calls[1]["messages"][2]["content"][0]["is_error"] is True


def test_agent_step_limit_disables_tools_on_last_call():
    loop = [response([tool_use(f"t{i}", "get_recent_deploys", {"service": "all"})], "tool_use")
            for i in range(MAX_MODEL_CALLS - 1)]
    sdk = ScriptedSDK(loop + [response([text(final_json())], "end_turn")])
    events = run_to_completion(SCENARIOS["inc-002"], LLMClient(sdk))
    assert events[-1]["type"] == "final" and events[-1]["model_calls"] == MAX_MODEL_CALLS
    assert sdk.calls[-1]["tool_choice"] == {"type": "none"}
    assert all(c["tool_choice"] == {"type": "auto"} for c in sdk.calls[:-1])
    assert sdk.calls[-1]["messages"][-1]["content"][-1]["type"] == "text"  # "budget reached" note


def test_agent_refusal_becomes_error_event():
    sdk = ScriptedSDK([response([], "refusal")])
    events = run_to_completion(SCENARIOS["inc-002"], LLMClient(sdk))
    assert events[-1]["type"] == "error" and "refusal" in events[-1]["message"]


# --- real SDK on a fake HTTP transport ---------------------------------------------
def test_agent_wire_format_with_real_sdk():
    bodies = []
    replies = [
        {"content": [{"type": "tool_use", "id": "toolu_1", "name": "get_recent_deploys",
                      "input": {"service": "wallet-service"}}], "stop_reason": "tool_use"},
        {"content": [{"type": "text", "text": final_json()}], "stop_reason": "end_turn"},
    ]

    def handler(request):
        bodies.append(json.loads(request.content))
        reply = replies[len(bodies) - 1]
        return httpx2.Response(200, json={"id": f"msg_{len(bodies)}", "type": "message", "role": "assistant",
                                          "model": config.MODEL, "stop_sequence": None,
                                          "usage": {"input_tokens": 900, "output_tokens": 150}, **reply})

    sdk = anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    events = run_to_completion(SCENARIOS["inc-002"], LLMClient(sdk))
    assert events[-1]["type"] == "final"
    first, second = bodies
    assert first["model"] == "claude-haiku-5-5"
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert first["output_config"]["effort"] == config.EFFORT
    assert all(t["strict"] for t in first["tools"])
    # The assistant turn is echoed back unchanged (append-only history).
    assert second["messages"][1] == {"role": "assistant", "content": replies[0]["content"]}
    assert second["messages"][2]["content"][0]["tool_use_id"] == "toolu_1"
