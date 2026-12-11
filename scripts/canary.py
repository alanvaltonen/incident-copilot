"""Canary: one real investigation against the deployed API, checked against the answer key.

    python scripts/canary.py https://<service>.onrender.com [inc-008]

/health only says the process is up. The canary checks the thing users care about: the agent still
reaches the right diagnosis (severity + cause category) within a time limit. It catches a revoked key,
an exhausted budget, a model change that hurts quality, or a broken deploy. Cost: one run, about $0.004.
Exit code 0 = pass, 1 = wrong or failed answer, 2 = service unreachable.
"""
from __future__ import annotations

import json
import os
import sys
import time

import httpx

MAX_RUN_S = 120


def wake(base: str, client: httpx.Client) -> bool:
    """A sleeping free-tier service needs up to a minute; poll /health for up to 2 minutes."""
    for _ in range(12):
        try:
            if client.get(f"{base}/health", timeout=20).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(10)
    return False


def run(base: str, incident_id: str, client: httpx.Client) -> tuple[dict | None, list[str], float]:
    started, types, final = time.perf_counter(), [], None
    with client.stream("POST", f"{base}/api/incidents/{incident_id}/investigate", timeout=MAX_RUN_S) as res:
        if res.status_code != 200:
            res.read()
            raise RuntimeError(f"investigate answered {res.status_code}: {res.text[:200]}")
        for line in res.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                types.append(ev["type"])
                if ev["type"] == "final":
                    final = ev
                elif ev["type"] == "error":
                    raise RuntimeError(f"model error: {ev.get('message')}")
    return final, types, time.perf_counter() - started


def main() -> int:
    base = sys.argv[1].rstrip("/")
    incident_id = sys.argv[2] if len(sys.argv) > 2 else "inc-008"
    lines: list[str] = []
    with httpx.Client() as client:
        if not wake(base, client):
            print(f"FAIL: {base}/health did not answer within 2 minutes")
            return 2
        key = client.get(f"{base}/api/incidents/{incident_id}/answer-key", timeout=30).json()
        try:
            final, types, seconds = run(base, incident_id, client)
        except Exception as exc:  # report, do not crash: the summary is the product here
            print(f"FAIL: {exc}")
            return 1
    inv = final["investigation"]
    cost = final["usage"]["cost_usd"] + final.get("triage_usage", {}).get("cost_usd", 0)
    checks = {
        "severity": inv["severity"] == key["severity"],
        "cause category": inv["root_cause_category"] == key["root_cause_category"],
        "evidence cited": bool(inv["evidence"]),
        f"under {MAX_RUN_S} s": seconds < MAX_RUN_S,
    }
    lines.append(f"Canary {incident_id} on {base}: {'PASS' if all(checks.values()) else 'FAIL'}")
    lines.append(f"- answer: {inv['severity']} / {inv['root_cause_category']} / confidence {inv['confidence']}"
                 f" (expected {key['severity']} / {key['root_cause_category']})")
    lines.append(f"- {final['tool_calls']} tool calls, {seconds:.1f} s, ${cost:.4f}")
    lines += [f"- {'ok ' if ok else 'BAD'} {name}" for name, ok in checks.items()]
    report = "\n".join(lines)
    print(report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report + "\n")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
