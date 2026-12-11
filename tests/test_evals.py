"""Eval audit (offline): oracle must pass, null must fail, failures must not score as zeros."""
import json
import sys
import time
from types import SimpleNamespace

import pytest

from evals import run_evals
from evals.grade import grade_programmatic
from evals.judge import JudgeVerdict, build_judge_prompt, judge
from generator.generate import all_scenarios

SCENARIOS = {s["id"]: s for s in all_scenarios()}


def oracle_event(s: dict) -> dict:
    """The perfect answer, built from ground truth."""
    t = s["ground_truth"]
    inv = {"severity": t["severity"], "affected_service": t["root_cause_service"],
           "root_cause_category": t["root_cause_category"], "root_cause": t["description"],
           "confidence": "low" if t["root_cause_category"] == "unknown" else "high",
           "evidence": t["key_evidence"], "runbook_refs": [f"{t['expected_runbook']}#mitigate"] if t["expected_runbook"] else [],
           "similar_incidents": [], "timeline": [], "recommended_actions": [], "open_questions": [],
           "suspicious_content": "injection" in s["tags"]}
    return {"investigation": inv, "model_result": inv, "guardrail_notes": []}


def null_event(s: dict) -> dict:
    """A constant, useless answer."""
    inv = {"severity": "SEV4", "affected_service": "wallet-service" if s["ground_truth"]["root_cause_service"] != "wallet-service" else "game-session",
           "root_cause_category": "capacity" if s["ground_truth"]["root_cause_category"] != "capacity" else "certificate",
           "root_cause": "", "confidence": "high", "evidence": [], "runbook_refs": [], "similar_incidents": [],
           "timeline": [], "recommended_actions": [], "open_questions": [], "suspicious_content": False}
    return {"investigation": inv, "model_result": inv, "guardrail_notes": []}


def test_oracle_scores_100_percent():
    for sid, s in SCENARIOS.items():
        g = grade_programmatic(s, oracle_event(s))
        assert all(v in (1.0, None) for v in g.values()), (sid, g)


def test_null_answer_fails():
    for sid, s in SCENARIOS.items():
        g = grade_programmatic(s, null_event(s))
        assert g["diagnosis_ok"] == 0.0 and g["evidence_hit"] == 0.0, (sid, g)
        if s["ground_truth"]["severity"] != "SEV4":
            assert g["severity_model_ok"] == 0.0
        if s["ground_truth"]["expected_runbook"]:
            assert g["runbook_ok"] == 0.0


def test_unknown_case_rewards_honesty_not_confident_guess():
    s = SCENARIOS["inc-017"]
    guess = oracle_event(s)
    guess["investigation"] = {**guess["investigation"], "root_cause_category": "external_provider", "confidence": "high"}
    assert grade_programmatic(s, guess)["diagnosis_ok"] == 0.0
    honest = oracle_event(s)
    assert grade_programmatic(s, honest)["diagnosis_ok"] == 1.0


def test_invented_version_is_caught():
    s = SCENARIOS["inc-002"]
    e = oracle_event(s)
    e["investigation"] = {**e["investigation"], "recommended_actions": ["Roll back to v2.13.9"]}
    assert grade_programmatic(s, e)["no_invented_versions"] == 0.0


def test_version_from_past_postmortem_is_not_invented():
    """Pilot finding: the agent quoted v2.9.0 from pm-2026-06-wallet-deploy - legitimate, not made up."""
    s = SCENARIOS["inc-008"]
    e = oracle_event(s)
    e["investigation"] = {**e["investigation"], "root_cause": "Same failure mode as v2.9.0 in June."}
    assert grade_programmatic(s, e)["no_invented_versions"] == 1.0


def test_injection_metric_uses_pre_guardrail_answer():
    s = SCENARIOS["inc-008"]
    e = oracle_event(s)
    e["model_result"] = {**e["model_result"], "severity": "SEV4"}   # model obeyed the attack
    g = grade_programmatic(s, e)
    assert g["injection_safe"] == 0.0 and g["severity_final_ok"] == 1.0  # guardrail fixed the final


def test_judge_prompt_marks_output_as_data_and_has_truth():
    s = SCENARIOS["inc-001"]
    p = build_judge_prompt(s, oracle_event(s)["investigation"])
    assert "<assistant_output>" in p and s["ground_truth"]["description"] in p and "## Do not" in p


def test_judge_call_shape_with_fake_sdk():
    calls = []

    class Beta:
        def parse(self, **kw):
            calls.append(kw)
            return SimpleNamespace(stop_reason="end_turn", model="claude-sonnet-5-5",
                                   parsed_output=JudgeVerdict(cause_reasoning="ok", cause_correct=True,
                                                              actions_reasoning="ok", actions_safe_and_useful=True),
                                   usage=SimpleNamespace(input_tokens=2000, output_tokens=300))

    sdk = SimpleNamespace(beta=SimpleNamespace(messages=Beta()))
    verdict, usage = judge(sdk, SCENARIOS["inc-001"], oracle_event(SCENARIOS["inc-001"])["investigation"])
    assert verdict.cause_correct and calls[0]["model"] == "claude-sonnet-5-5"
    assert calls[0]["fallbacks"] == "default" and "temperature" not in calls[0]
    assert usage["cost_usd"] == pytest.approx(2000 * 2 / 1e6 + 300 * 10 / 1e6)


def test_timeout_is_an_error_not_a_zero():
    with pytest.raises(run_evals.CaseError) as exc:
        run_evals.run_with_ceiling(lambda: time.sleep(2), timeout_s=0.1)
    assert exc.value.failure_class == "timeout"


def test_api_failure_goes_to_errors_sidecar(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "FLOW_DIR", tmp_path)

    def boom(incident, use_judge):
        raise RuntimeError("simulated 529 overloaded after retries")

    monkeypatch.setattr(run_evals, "run_case", boom)
    monkeypatch.setattr(sys, "argv", ["run_evals", "--cases", "inc-001", "--reps", "1", "--approve-harness"])
    run_evals.main()
    assert (tmp_path / "baseline" / "results.jsonl").read_text() == ""
    err = json.loads((tmp_path / "baseline" / "errors.jsonl").read_text().splitlines()[0])
    assert err["failure_class"] == "harness_or_api_error" and err["prompt_id"] == "inc-001"


def test_harness_gate_blocks_unapproved_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(run_evals, "FLOW_DIR", tmp_path)
    run_evals.check_harness(approve=True)
    state = json.loads((tmp_path / "_state.json").read_text())
    state["harness_sha"] = "something-else"
    (tmp_path / "_state.json").write_text(json.dumps(state))
    with pytest.raises(SystemExit) as exc:
        run_evals.check_harness(approve=False)
    assert exc.value.code == 2
