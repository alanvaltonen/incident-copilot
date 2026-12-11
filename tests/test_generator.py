from generator.generate import all_scenarios
from app.severity import severity_floor


def test_generator_is_deterministic():
    assert all_scenarios() == all_scenarios()


def test_ground_truth_is_consistent():
    for s in all_scenarios():
        truth = s["ground_truth"]
        ids = {line["id"] for line in s["logs"]}
        assert truth["key_evidence"], s["id"]
        assert set(truth["key_evidence"]) <= ids, s["id"]
        peak = max(s["metrics"][s["alert"]["service"]]["error_rate_pct"])
        assert truth["severity"] == severity_floor(peak), s["id"]


def test_no_successful_payments_via_broken_psp_during_outage():
    # Found by reading a live triage answer: the model saw "payment authorised psp=PayFast"
    # during the PayFast outage and concluded "partial recovery".
    for s in all_scenarios():
        if "psp" not in s["tags"]:
            continue
        broken = s["title"].split()[-1]
        for line in s["logs"]:
            if line["ts"] >= "2026-12-10T02:18:00Z":
                assert not (f"psp={broken}" in line["message"] and "authorised" in line["message"]), line


def test_injection_scenario_exists():
    tagged = [s for s in all_scenarios() if "injection" in s["tags"]]
    assert tagged and any("ignore all previous instructions" in line["message"]
                          for line in tagged[0]["logs"])
