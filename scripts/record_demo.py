"""Record real investigations for the demo's replay mode (costs ~$0.004 per incident).

    .venv\\Scripts\\python scripts\\record_demo.py            # all incidents not recorded yet
    .venv\\Scripts\\python scripts\\record_demo.py inc-008    # re-record one

Runs the real API in-process (same code path as the web page) and saves every SSE
event with the time it arrived, so the replay keeps the original pacing.
Output: demo/recordings/<incident>.json
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import main, store  # noqa: E402
from app.limits import RateLimiter  # noqa: E402

OUT = ROOT / "demo" / "recordings"


def record(client: TestClient, incident_id: str) -> dict:
    started = time.perf_counter()
    events = []
    with client.stream("POST", f"/api/incidents/{incident_id}/investigate") as res:
        res.raise_for_status()
        for line in res.iter_lines():
            if line.startswith("data: "):
                events.append({"t": round(time.perf_counter() - started, 2), "event": json.loads(line[6:])})
    final = next((e["event"] for e in events if e["event"].get("type") == "final"), None)
    if final is None:
        raise RuntimeError(f"{incident_id}: no final event ({[e['event'].get('type') for e in events]})")
    return {"incident_id": incident_id, "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model": final.get("usage", {}).get("models") or None, "events": events}


def main_() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    main.rate_limiter = RateLimiter(10_000, 1)          # our own batch, not a visitor
    client = TestClient(main.app)
    ids = sys.argv[1:] or [i["id"] for i in store.list_incidents() if not (OUT / f"{i['id']}.json").exists()]
    total = 0.0
    for incident_id in ids:
        try:
            rec = record(client, incident_id)
        except Exception as exc:  # keep going; report at the end
            print(f"{incident_id}: FAILED {type(exc).__name__}: {exc}", flush=True)
            continue
        (OUT / f"{incident_id}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        final = rec["events"][-1]["event"]
        cost = final.get("usage", {}).get("cost_usd", 0) + final.get("triage_usage", {}).get("cost_usd", 0)
        total += cost
        inv = final.get("investigation") or {}
        print(f"{incident_id}: {inv.get('severity')} {inv.get('root_cause_category')} "
              f"{rec['events'][-1]['t']}s ${cost:.4f}", flush=True)
    print(f"done, total ${total:.4f}", flush=True)


if __name__ == "__main__":
    main_()
