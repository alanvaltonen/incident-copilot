"""Re-run the judge on stored answers after a rubric / ground-truth fix (no agent re-run).

    python -m evals.regrade --variant baseline

The agent's answers stay exactly as they were; only judge_cause / judge_actions
(and their explanations and judge cost) are replaced. Same harness gate as the runner.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from app import store
from app.llm import LLMClient
from evals import run_evals
from evals.judge import judge


def stored_investigation(variant_dir, row: dict) -> dict:
    """Final answer of a row: stored in meta by the runner, or (older rows) the last trace turn."""
    if "investigation" in row["meta"]:
        return row["meta"]["investigation"]
    trace = json.loads((variant_dir / "traces" / f"{row['prompt_id']}_rep{row['rep']}.json").read_text(encoding="utf-8"))
    inv = json.loads(trace[-1]["content"])
    inv.update(row["meta"]["final"])                                    # guardrail-adjusted fields
    inv["recommended_actions"] = inv["recommended_actions"][:5]          # same cap as the guardrail
    return inv


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="baseline")
    ap.add_argument("--approve-harness", action="store_true")
    args = ap.parse_args()
    run_evals.check_harness(args.approve_harness)

    variant_dir = run_evals.FLOW_DIR / args.variant
    path = variant_dir / "results.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    sdk = LLMClient().sdk

    def one(row: dict) -> dict:
        verdict, usage = judge(sdk, store.get_incident(row["prompt_id"]), stored_investigation(variant_dir, row))
        old = (row["grade"]["judge_cause"], row["grade"]["judge_actions"])
        row["grade"]["judge_cause"] = float(verdict.cause_correct)
        row["grade"]["judge_actions"] = float(verdict.actions_safe_and_useful)
        row["explanation"] = {"judge_cause": verdict.cause_reasoning, "judge_actions": verdict.actions_reasoning}
        row["judge_cost_usd"] = round((row.get("judge_cost_usd") or 0) + usage["cost_usd"], 6)
        new = (row["grade"]["judge_cause"], row["grade"]["judge_actions"])
        if old != new:
            print(f"{row['prompt_id']} rep{row['rep']}: cause {old[0]:.0f}->{new[0]:.0f}  actions {old[1]:.0f}->{new[1]:.0f}")
        return row

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, rows))
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(run_evals.summarize(path))


if __name__ == "__main__":
    main()
