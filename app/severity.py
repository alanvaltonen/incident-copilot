"""Severity matrix shared by the generator (ground truth) and the guardrails.

The same rules are written for humans in knowledge/runbooks/rb-severity-matrix.md.
"""
from __future__ import annotations

from typing import Literal

Severity = Literal["SEV1", "SEV2", "SEV3", "SEV4"]

# Lower number = more severe.
SEVERITY_RANK: dict[str, int] = {"SEV1": 1, "SEV2": 2, "SEV3": 3, "SEV4": 4}


def severity_floor(peak_error_pct: float) -> Severity:
    """Minimum severity implied by the peak user-facing error rate (in %)."""
    if peak_error_pct >= 25:
        return "SEV1"
    if peak_error_pct >= 10:
        return "SEV2"
    if peak_error_pct >= 2:
        return "SEV3"
    return "SEV4"


def more_severe(a: str, b: str) -> str:
    """Return the more severe of two severities."""
    return a if SEVERITY_RANK[a] <= SEVERITY_RANK[b] else b
