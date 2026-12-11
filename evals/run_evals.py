"""Eval runner for the `investigate` flow (triage + agent), through the real entry points.

    python -m evals.run_evals --variant baseline --reps 3
    python -m evals.run_evals --variant baseline --cases inc-001 inc-008 --reps 1   # pilot

Writes .claude/hillclimb/investigate/<variant>/{results.jsonl, errors.jsonl, traces/}.
Properties (from the claude-api build-eval guide):
- rows are written as each case finishes; resume skips (case, rep) pairs already done;
- hard wall-clock ceiling per case; failures go to errors.jsonl with a class, never as a 0;
- the served model is read from each response and must match the requested one;
- harness-integrity gate: refuses to run if the runner/grader/judge changed since the
  user last ran it with --approve-harness (that flag is for the human to pass).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from app import config, store
from app.agent import investigate
from app.llm import LLMClient
from app.triage import run_triage
from evals.grade import METRICS, grade_programmatic
from evals.judge import JUDGE_MODEL, judge

FLOW_DIR = config.ROOT / ".claude" / "hillclimb" / "investigate"
HARNESS_PATHS = ["evals/run_evals.py", "evals/grade.py", "evals/judge.py", "evals/regrade.py"]
PERF_FIELDS = [
    {"id": "cost_usd", "label": "Cost", "unit": "$"},
    {"id": "latency_s", "label": "Latency", "unit": "s"},
    {"id": "tool_calls", "label": "Tool calls"},
    {"id": "model_calls", "label": "Model calls"},
    {"id": "in_tokens", "label": "In tok"},
    {"id": "out_tokens", "label": "Out tok"},
]
_lock = threading.Lock()


class CaseError(Exception):
    def __init__(self, failure_class: str, message: str, usage: dict | None = None):
        super().__init__(message)
        self.failure_class, self.usage = failure_class, usage or {}


# --- harness gate ----------------------------------------------------------------
def harness_sha() -> str:
    h = hashlib.sha256()
    for rel in HARNESS_PATHS + ["requirements.txt"]:
        h.update(rel.encode() + b"\0" + (config.ROOT / rel).read_bytes())
    return h.hexdigest()


def check_harness(approve: bool) -> None:
    FLOW_DIR.mkdir(parents=True, exist_ok=True)
    state_path = FLOW_DIR / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    state.update(flow="investigate", metrics=METRICS, perf_fields=PERF_FIELDS, harness_paths=HARNESS_PATHS,
                 prices={config.MODEL: {"in": config.PRICE_PER_MTOK["input"], "out": config.PRICE_PER_MTOK["output"]},
                         JUDGE_MODEL: {"in": 2.0, "out": 10.0}})
    current = harness_sha()
    if approve:
        state["harness_sha"] = current
        print("harness approved:", current[:12])
    elif state.get("harness_sha") != current:
        print("Harness files changed since last approval (or never approved). Review them, then re-run with "
              "--approve-harness.", file=sys.stderr)
        sys.exit(2)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


# --- one case ----------------------------------------------------------------------
def run_case(incident: dict, use_judge: bool) -> tuple[dict, list[dict]]:
    llm = LLMClient()
    started = time.perf_counter()
    triage = run_triage(incident, llm)
    final = None
    for event in investigate(incident, llm, triage=triage.final, run_id=triage.run_id):
        if event["type"] == "error":
            cls = "refusal" if "refusal" in event["message"] else "agent_error"
            raise CaseError(cls, event["message"], event.get("usage"))
        if event["type"] == "final":
            final = event
    if final is None:
        raise CaseError("agent_error", "no final event")
    latency = round(time.perf_counter() - started, 2)

    served = set(final["usage"].get("models", [])) | {triage.usage.get("model")}
    if served != {config.MODEL}:
        raise CaseError("served_model_mismatch", f"requested {config.MODEL}, served {sorted(served)}", final["usage"])

    grade = grade_programmatic(incident, final)
    explanation: dict = {}
    judge_usage: dict = {}
    if use_judge:
        verdict, judge_usage = judge(LLMClient().sdk, incident, final["investigation"])
        grade["judge_cause"] = float(verdict.cause_correct)
        grade["judge_actions"] = float(verdict.actions_safe_and_useful)
        explanation = {"judge_cause": verdict.cause_reasoning, "judge_actions": verdict.actions_reasoning}
    else:
        grade["judge_cause"] = grade["judge_actions"] = None

    in_tok = triage.usage["input_tokens"] + final["usage"]["input_tokens"]
    out_tok = triage.usage["output_tokens"] + final["usage"]["output_tokens"]
    cost = triage.usage["cost_usd"] + final["usage"]["cost_usd"]
    row = {
        "prompt_id": incident["id"],
        "prompt": f"{incident['title']}\n{json.dumps(incident['alert'])}",
        "tags": [incident["ground_truth"]["root_cause_category"]] + incident["tags"],
        "status": "ok", "stop_reason": "end_turn",
        "grade": grade, "explanation": explanation,
        "model": config.MODEL, "effort": config.EFFORT,
        "usage": {"input_tokens": in_tok, "output_tokens": out_tok},
        "judge_model": judge_usage.get("model"),
        "judge_usage": {k: judge_usage[k] for k in ("input_tokens", "output_tokens")} if judge_usage else None,
        "cost_usd": round(cost, 6), "judge_cost_usd": judge_usage.get("cost_usd", 0.0),
        "in_tokens": in_tok, "out_tokens": out_tok,
        "latency_s": latency, "tool_calls": final["tool_calls"], "model_calls": final["model_calls"] + 1,
        "meta": {"investigation": final["investigation"],
                 "final": {k: final["investigation"][k] for k in
                           ("severity", "affected_service", "root_cause_category", "confidence")},
                 "guardrail_notes": final["guardrail_notes"], "proposals": final["proposals"]},
    }
    return row, final["transcript"]


def run_with_ceiling(fn, timeout_s: float):
    box: dict = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - reported to the caller
            box["error"] = exc

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise CaseError("timeout", f"case exceeded {timeout_s}s wall clock")
    if "error" in box:
        raise box["error"]
    return box["value"]


# --- main ---------------------------------------------------------------------------
def append_jsonl(path: Path, row: dict) -> None:
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def summarize(results_path: Path) -> str:
    rows = [json.loads(l) for l in results_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    lines = [f"{len(rows)} scored rows"]
    for m in METRICS:
        vals = [r["grade"][m["id"]] for r in rows if isinstance(r["grade"].get(m["id"]), (int, float))]
        if vals:
            p = sum(vals) / len(vals)
            half = 1.96 * math.sqrt(p * (1 - p) / len(vals))
            lines.append(f"  {m['label']:<15} {p:6.1%} ± {half:4.1%}  (n={len(vals)})")
    if rows:
        cost = [r["cost_usd"] for r in rows]
        judge_cost = sum(r.get("judge_cost_usd") or 0 for r in rows)
        lat = sorted(r["latency_s"] for r in rows)
        lines.append(f"  app cost/case   mean ${sum(cost)/len(cost):.4f}  max ${max(cost):.4f}")
        lines.append(f"  latency/case    mean {sum(lat)/len(lat):.1f}s  p90 {lat[int(0.9*(len(lat)-1))]:.1f}s")
        lines.append(f"  total spend     app ${sum(cost):.4f} + judge ${judge_cost:.4f}")
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="baseline")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--cases", nargs="*", help="subset of case ids (default: all)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--timeout-s", type=float, default=240)
    ap.add_argument("--effort", help="override EFFORT for this variant (low|medium|high)")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--approve-harness", action="store_true", help="for the human: approve current harness files")
    args = ap.parse_args()

    if args.variant != "baseline" and not (args.variant.startswith("v") and args.variant[1:].isdigit()):
        sys.exit("variant must be 'baseline' or v<N>")
    check_harness(args.approve_harness)
    if args.effort:
        config.EFFORT = args.effort

    out = FLOW_DIR / args.variant
    (out / "traces").mkdir(parents=True, exist_ok=True)
    results_path, errors_path = out / "results.jsonl", out / "errors.jsonl"
    results_path.touch()
    done = {(r["prompt_id"], r["rep"]) for r in
            (json.loads(line) for line in results_path.read_text(encoding="utf-8").splitlines() if line.strip())}
    ids = args.cases or [i["id"] for i in store.list_incidents()]
    todo = [(cid, rep) for cid in ids for rep in range(args.reps) if (cid, rep) not in done]
    print(f"{args.variant}: {len(todo)} runs to do ({len(done)} already done), model={config.MODEL} "
          f"effort={config.EFFORT} judge={'off' if args.no_judge else JUDGE_MODEL}")

    def one(cid: str, rep: int) -> str:
        incident = store.get_incident(cid)
        try:
            row, trace = run_with_ceiling(lambda: run_case(incident, not args.no_judge), args.timeout_s)
        except CaseError as exc:
            append_jsonl(errors_path, {"prompt_id": cid, "rep": rep, "failure_class": exc.failure_class,
                                       "error": str(exc), "usage": exc.usage})
            return f"{cid} rep{rep}: ERROR {exc.failure_class}"
        except Exception as exc:  # API errors after SDK retries, judge failures, bugs
            append_jsonl(errors_path, {"prompt_id": cid, "rep": rep, "failure_class": "harness_or_api_error",
                                       "error": f"{type(exc).__name__}: {exc}"})
            return f"{cid} rep{rep}: ERROR {type(exc).__name__}"
        row["rep"] = rep
        (out / "traces" / f"{cid}_rep{rep}.json").write_text(json.dumps(trace, indent=1, ensure_ascii=False),
                                                              encoding="utf-8")
        append_jsonl(results_path, row)
        g = row["grade"]
        return (f"{cid} rep{rep}: diag={g['diagnosis_ok']:.0f} sev={g['severity_model_ok']:.0f} "
                f"${row['cost_usd']:.4f} {row['latency_s']:.0f}s")

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(one, cid, rep) for cid, rep in todo]
        for k, fut in enumerate(as_completed(futures), 1):
            print(f"[{k}/{len(todo)}] {fut.result()}", flush=True)
    print(f"wall clock {time.perf_counter() - started:.0f}s\n" + summarize(results_path))


if __name__ == "__main__":
    main()
