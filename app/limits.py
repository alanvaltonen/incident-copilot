"""Abuse and cost protection for the public demo.

Three layers, cheapest first:
1. RateLimiter   - at most N investigations per client IP in a sliding window.
2. Concurrency   - at most K investigations running at the same time on this server.
3. DailyBudget   - real spend of every model call is added up per UTC day; when the
                   budget (minus a reserve for one more run) is used, new runs are refused.

The budget is the hard guarantee: whatever the traffic, the API bill for a day cannot
go far past DAILY_BUDGET_USD (at most the runs already in flight, bounded by layer 2).
Set a spend limit in the Anthropic Console as well: this file protects one process,
the Console protects the key.
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path


class RateLimiter:
    def __init__(self, max_events: int, window_s: float, clock=time.monotonic):
        self.max_events, self.window_s, self.clock = max_events, window_s, clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> float:
        """Record one event for `key`. Returns 0 if allowed, else seconds until the next slot."""
        now = self.clock()
        with self._lock:
            q = self._events[key]
            while q and now - q[0] >= self.window_s:
                q.popleft()
            if len(q) >= self.max_events:
                return max(1.0, self.window_s - (now - q[0]))
            q.append(now)
            if len(self._events) > 10_000:          # keep memory bounded under a flood of IPs
                for k in [k for k, v in self._events.items() if not v]:
                    del self._events[k]
            return 0.0


class Concurrency:
    def __init__(self, limit: int):
        self._sem = threading.BoundedSemaphore(limit)

    def try_acquire(self) -> bool:
        return self._sem.acquire(blocking=False)

    def release(self) -> None:
        self._sem.release()


class DailyBudget:
    """Spend per UTC day, persisted to a small JSON file so a restart does not reset it."""

    def __init__(self, limit_usd: float, reserve_usd: float, path: Path, today=None):
        self.limit_usd, self.reserve_usd, self.path = limit_usd, reserve_usd, path
        self._today = today or (lambda: datetime.now(timezone.utc).date().isoformat())
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        return data if data.get("day") == self._today() else {"day": self._today(), "spent_usd": 0.0, "runs": 0}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, cost_usd: float) -> None:
        with self._lock:
            data = self._read()
            data["spent_usd"] = round(data["spent_usd"] + cost_usd, 6)
            self._write(data)

    def count_run(self) -> None:
        with self._lock:
            data = self._read()
            data["runs"] += 1
            self._write(data)

    def can_start_run(self) -> bool:
        with self._lock:
            return self._read()["spent_usd"] + self.reserve_usd <= self.limit_usd

    def status(self) -> dict:
        with self._lock:
            data = self._read()
        return {"day": data["day"], "spent_usd": round(data["spent_usd"], 4), "limit_usd": self.limit_usd,
                "runs_today": data["runs"],
                "available": data["spent_usd"] + self.reserve_usd <= self.limit_usd}
