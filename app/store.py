"""Loads synthetic scenarios from data/scenarios/."""
from __future__ import annotations

import json
from functools import lru_cache

from app.config import DATA_DIR


@lru_cache(maxsize=1)
def _all() -> dict[str, dict]:
    scenarios = {}
    for path in sorted(DATA_DIR.glob("*.json")):
        s = json.loads(path.read_text(encoding="utf-8"))
        scenarios[s["id"]] = s
    return scenarios


def list_incidents() -> list[dict]:
    """Public view: no logs, no ground truth."""
    return [{"id": s["id"], "title": s["title"], "alert": s["alert"]} for s in _all().values()]


def get_incident(incident_id: str) -> dict:
    try:
        return _all()[incident_id]
    except KeyError:
        raise KeyError(f"unknown incident {incident_id!r}") from None


def public_view(incident: dict) -> dict:
    """Everything except the ground truth — the model must never see it."""
    return {k: v for k, v in incident.items() if k != "ground_truth"}
