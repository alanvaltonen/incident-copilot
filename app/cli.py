"""Command line for quick manual checks.

    python -m app.cli list
    python -m app.cli prompt inc-001     # show the exact prompt (no API call, free)
    python -m app.cli triage inc-001     # real API call
    python -m app.cli investigate inc-001  # triage + agent (real API calls)
"""
from __future__ import annotations

import argparse
import json
import sys

from app import store
from app.agent import investigate
from app.llm import LLMClient
from app.prompts import TRIAGE_SYSTEM
from app.triage import build_user_prompt, run_triage


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="incident-copilot")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("prompt", "triage", "investigate"):
        p = sub.add_parser(name)
        p.add_argument("incident_id")
    args = parser.parse_args()

    if args.cmd == "list":
        for inc in store.list_incidents():
            print(f"{inc['id']}  {inc['alert']['name']:<24} {inc['title']}")
        return

    incident = store.get_incident(args.incident_id)
    if args.cmd == "prompt":
        print("=== SYSTEM ===\n" + TRIAGE_SYSTEM + "\n=== USER ===\n" + build_user_prompt(incident))
        return

    llm = LLMClient()
    if args.cmd == "investigate":
        _investigate(incident, llm)
        return

    outcome = run_triage(incident, llm)
    truth = incident["ground_truth"]
    print(json.dumps(outcome.final.model_dump(), indent=2, ensure_ascii=False))
    for note in outcome.guardrail_notes:
        print(f"[guardrail] {note.rule}: {note.detail}")
    u = outcome.usage
    print(f"\n{u['input_tokens']} in / {u['output_tokens']} out tokens · ${u['cost_usd']:.5f} · {u['latency_s']} s")
    print(f"ground truth: {truth['severity']} · {truth['root_cause_category']} · {truth['root_cause_service']}")


def _investigate(incident: dict, llm: LLMClient) -> None:
    triage = run_triage(incident, llm)
    t = triage.final
    print(f"[triage] {t.severity} {t.affected_service} {t.probable_cause_category} · ${triage.usage['cost_usd']:.5f}")
    for event in investigate(incident, llm, triage=t, run_id=triage.run_id):
        if event["type"] == "tool_call":
            flag = " ERROR" if event["is_error"] else ""
            print(f"  step {event['step']}: {event['tool']}({json.dumps(event['input'], ensure_ascii=False)}){flag}")
        elif event["type"] == "error":
            print("[error]", event["message"])
        elif event["type"] == "final":
            print(json.dumps(event["investigation"], indent=2, ensure_ascii=False))
            for note in event["guardrail_notes"]:
                print(f"[guardrail] {note['rule']}: {note['detail']}")
            for p in event["proposals"]:
                print(f"[proposal] {p['id']} {p['action']} {p['service']} ({p['status']}): {p['reason']}")
            u = event["usage"]
            total = u["cost_usd"] + triage.usage["cost_usd"]
            print(f"\n{event['model_calls']} model calls · {event['tool_calls']} tool calls · "
                  f"{u['input_tokens']} in / {u['output_tokens']} out · agent ${u['cost_usd']:.5f} · "
                  f"total ${total:.5f} · {u['latency_s']:.1f} s")
    truth = incident["ground_truth"]
    print(f"ground truth: {truth['severity']} · {truth['root_cause_category']} · {truth['root_cause_service']}"
          f" · runbook {truth['expected_runbook']}")


if __name__ == "__main__":
    main()
