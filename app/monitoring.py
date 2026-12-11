"""Production monitoring for the demo: what happened, what it cost, how good it looked.

Three signal groups, the same ones a real LLM service watches:
- traffic & reliability  runs started / completed / failed / aborted, refusals by reason, latency p50/p95
- cost                   USD and tokens per run and per day (the budget enforces, this observes)
- quality (online)       severity and cause mix, low-confidence share, guardrail triggers, prompt-injection
                         flags, proposals approved/rejected, and visitors' helpful / not-helpful votes

Stored as one small JSON file per UTC day in runtime/ (same lifetime as the spend file), plus one JSON log
line per event on stdout so the host's log viewer (Render > Logs) shows it. No IPs, no incident text,
no model output are kept: only counts, ids of the synthetic incidents and numbers.
"""
from __future__ import annotations

import json
import logging
import statistics
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("copilot")
if not log.handlers:                      # one JSON object per line on stdout
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

RECENT = 25          # last runs listed on the ops page
LATENCIES = 500      # per day, enough for p95


def _empty(day: str) -> dict:
    return {"day": day, "runs": Counter(), "refused": Counter(), "latency_s": [], "cost_usd": 0.0,
            "tokens_in": 0, "tokens_out": 0, "tool_calls": 0, "severity": Counter(), "category": Counter(),
            "confidence": Counter(), "guardrails": Counter(), "suspicious": 0, "proposals": Counter(),
            "feedback": Counter(), "recent": [], "alerts": []}


class Metrics:
    def __init__(self, path: Path, budget_usd: float, today=None, now=None):
        self.path, self.budget_usd = path, budget_usd
        self._today = today or (lambda: datetime.now(timezone.utc).date().isoformat())
        self._now = now or (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self._lock = threading.Lock()
        self._data = self._load()

    # ---------- storage ----------
    def _load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return _empty(self._today())
        data = _empty(raw.get("day", self._today()))
        for k, v in raw.items():
            data[k] = Counter(v) if isinstance(data.get(k), Counter) else v
        return data

    def _current(self) -> dict:
        if self._data["day"] != self._today():
            self._data = _empty(self._today())
        return self._data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data), encoding="utf-8")
        tmp.replace(self.path)

    def _event(self, name: str, **fields) -> None:
        log.info(json.dumps({"ts": self._now(), "event": name, **fields}, separators=(",", ":")))

    # ---------- recording ----------
    def run_started(self, run_id: str, incident_id: str) -> None:
        with self._lock:
            self._current()["runs"]["started"] += 1
            self._save()
        self._event("run_started", run_id=run_id, incident=incident_id)

    def run_finished(self, run_id: str, incident_id: str, outcome: str, latency_s: float, cost_usd: float,
                     tokens_in: int = 0, tokens_out: int = 0, final: dict | None = None) -> None:
        """outcome: completed | model_error | aborted (visitor left or connection dropped)."""
        inv = (final or {}).get("investigation") or {}
        with self._lock:
            d = self._current()
            d["runs"][outcome] += 1
            d["latency_s"] = (d["latency_s"] + [round(latency_s, 2)])[-LATENCIES:]
            d["cost_usd"] = round(d["cost_usd"] + cost_usd, 6)
            d["tokens_in"] += tokens_in
            d["tokens_out"] += tokens_out
            if final:
                d["tool_calls"] += final.get("tool_calls", 0)
                d["severity"][inv.get("severity", "?")] += 1
                d["category"][inv.get("root_cause_category", "?")] += 1
                d["confidence"][inv.get("confidence", "?")] += 1
                for note in final.get("guardrail_notes", []):
                    d["guardrails"][note.get("rule", "?")] += 1
                d["suspicious"] += bool(inv.get("suspicious_content"))
                d["proposals"]["made"] += len(final.get("proposals", []))
            d["recent"] = ([{"ts": self._now(), "run_id": run_id, "incident": incident_id, "outcome": outcome,
                             "severity": inv.get("severity"), "category": inv.get("root_cause_category"),
                             "confidence": inv.get("confidence"), "latency_s": round(latency_s, 1),
                             "cost_usd": round(cost_usd, 4)}] + d["recent"])[:RECENT]
            new_alerts = self._check_alerts(d)
            self._save()
        self._event("run_finished", run_id=run_id, incident=incident_id, outcome=outcome,
                    latency_s=round(latency_s, 2), cost_usd=round(cost_usd, 5),
                    severity=inv.get("severity"), category=inv.get("root_cause_category"))
        for alert in new_alerts:
            log.warning(json.dumps({"ts": self._now(), "event": "alert", **alert}, separators=(",", ":")))

    def refused(self, reason: str) -> None:
        """reason: rate_limit | busy | budget | access_code"""
        with self._lock:
            self._current()["refused"][reason] += 1
            self._save()
        self._event("refused", reason=reason)

    def proposal_decided(self, status: str) -> None:
        with self._lock:
            self._current()["proposals"][status] += 1
            self._save()
        self._event("proposal_decided", status=status)

    def feedback(self, run_id: str, helpful: bool) -> None:
        with self._lock:
            self._current()["feedback"]["helpful" if helpful else "not_helpful"] += 1
            self._save()
        self._event("feedback", run_id=run_id, helpful=helpful)

    # ---------- alerts (logged once per day each) ----------
    def _check_alerts(self, d: dict) -> list[dict]:
        rules = []
        if self.budget_usd and d["cost_usd"] >= 0.8 * self.budget_usd:
            rules.append(("budget_80", f"spent ${d['cost_usd']:.2f} of ${self.budget_usd:.2f} today"))
        finished = sum(d["runs"][k] for k in ("completed", "model_error"))
        if finished >= 5 and d["runs"]["model_error"] / finished > 0.2:
            rules.append(("error_rate", f"{d['runs']['model_error']} of {finished} runs failed today"))
        lat = d["latency_s"]
        if len(lat) >= 5 and _pct(lat, 95) > 60:
            rules.append(("slow", f"p95 latency {_pct(lat, 95):.0f} s today"))
        fired = {a["rule"] for a in d["alerts"]}
        new = [{"rule": r, "detail": t, "ts": self._now()} for r, t in rules if r not in fired]
        d["alerts"].extend(new)
        return new

    # ---------- read ----------
    def snapshot(self) -> dict:
        with self._lock:
            d = self._current()
            lat = list(d["latency_s"])
            completed = d["runs"]["completed"]
            votes = d["feedback"]["helpful"] + d["feedback"]["not_helpful"]
            return {
                "day": d["day"],
                "runs": dict(d["runs"]), "refused": dict(d["refused"]),
                "latency_s": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "n": len(lat)},
                "cost_usd": round(d["cost_usd"], 4),
                "cost_per_run_usd": round(d["cost_usd"] / completed, 4) if completed else None,
                "tokens": {"in": d["tokens_in"], "out": d["tokens_out"]},
                "tool_calls_per_run": round(d["tool_calls"] / completed, 1) if completed else None,
                "severity": dict(d["severity"]), "category": dict(d["category"]),
                "low_confidence_share": round(d["confidence"]["low"] / completed, 2) if completed else None,
                "guardrails": dict(d["guardrails"]), "suspicious_content": d["suspicious"],
                "proposals": dict(d["proposals"]),
                "feedback": {**dict(d["feedback"]),
                             "helpful_share": round(d["feedback"]["helpful"] / votes, 2) if votes else None},
                "alerts": list(d["alerts"]), "recent": list(d["recent"]),
            }


def _pct(values: list[float], p: int) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return round(statistics.quantiles(values, n=100, method="inclusive")[p - 1], 2)
