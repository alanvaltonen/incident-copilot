"""Tools the investigation agent can call.

All tools only READ data, except `propose_action`, which only RECORDS a proposal:
a human must approve it in the UI. The agent itself can never change anything.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from app.guardrails import escape_untrusted
from app.rag import postmortem_index, runbook_index
from app.rag import tokenize
from app.schemas import ProposedAction

SERVICES = ["wallet-service", "payments-gateway", "player-account", "game-session"]
METRICS = ["error_rate_pct", "latency_p95_ms", "cpu_pct", "mem_pct", "disk_pct"]
ACTIONS = ["rollback", "restart_service", "failover_psp", "scale_up"]
MAX_LOG_LINES = 30


def _schema(properties: dict) -> dict:
    # strict tools: every property required, no extra properties.
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


TOOL_DEFINITIONS = [
    {
        "name": "search_logs",
        "description": ("Search log lines of the incident window. Returns up to 30 matching lines with ids "
                        "(cite them as evidence). `query` words are matched case-insensitively; all words must "
                        "match. Use an empty query to get the latest lines."),
        "strict": True,
        "input_schema": _schema({
            "service": {"type": "string", "enum": SERVICES + ["all"]},
            "query": {"type": "string"},
            "level": {"type": "string", "enum": ["any", "WARN", "ERROR"]},
        }),
    },
    {
        "name": "get_metrics",
        "description": "Per-minute values of one metric for one service over the 30-minute window, with baseline and peak.",
        "strict": True,
        "input_schema": _schema({
            "service": {"type": "string", "enum": SERVICES},
            "metric": {"type": "string", "enum": METRICS},
        }),
    },
    {
        "name": "get_recent_deploys",
        "description": "Latest deploy (version, time, author) of a service, or of all services.",
        "strict": True,
        "input_schema": _schema({"service": {"type": "string", "enum": SERVICES + ["all"]}}),
    },
    {
        "name": "search_runbooks",
        "description": "Search internal runbooks. Returns the top 3 sections with ids like 'rb-psp-timeouts#mitigate'.",
        "strict": True,
        "input_schema": _schema({"query": {"type": "string"}}),
    },
    {
        "name": "search_past_incidents",
        "description": "Search postmortems of past incidents for similar cases and lessons learned.",
        "strict": True,
        "input_schema": _schema({"query": {"type": "string"}}),
    },
    {
        "name": "propose_action",
        "description": ("Propose a remediation action for a human to approve. It is NOT executed by you and you "
                        "must not claim it was done. Propose at most one action, only when the evidence supports it."),
        "strict": True,
        "input_schema": _schema({
            "action": {"type": "string", "enum": ACTIONS},
            "service": {"type": "string", "enum": SERVICES},
            "reason": {"type": "string"},
        }),
    },
]


def _matches(words: list[str], text: str) -> bool:
    """All query words must appear (as tokens or substrings) in level + service + message."""
    tokens, lower = set(tokenize(text)), text.lower()
    return all(w in tokens or w in lower for w in words)


class ToolError(Exception):
    """Returned to the model as an error result instead of crashing the loop."""


@dataclass
class ToolBox:
    """Tool implementations bound to one incident; remembers what was returned (for grounding checks)."""

    incident: dict
    returned_log_ids: set[str] = field(default_factory=set)
    returned_runbook_ids: set[str] = field(default_factory=set)
    returned_incident_ids: set[str] = field(default_factory=set)
    proposals: list[ProposedAction] = field(default_factory=list)

    def run(self, name: str, args: dict) -> str:
        handler = getattr(self, f"_{name}", None)
        if handler is None or name not in {t["name"] for t in TOOL_DEFINITIONS}:
            raise ToolError(f"unknown tool {name!r}")
        return handler(**args)

    # --- read-only tools -----------------------------------------------------
    def _search_logs(self, service: str, query: str, level: str) -> str:
        words = tokenize(query)
        lines = [
            line for line in self.incident["logs"]
            if (service == "all" or line["service"] == service)
            and (level == "any" or line["level"] == level)
            and _matches(words, f"{line['level']} {line['service']} {line['message']}")
        ]
        total = len(lines)
        lines = lines[-MAX_LOG_LINES:]
        self.returned_log_ids.update(line["id"] for line in lines)
        body = "\n".join(f"{line['id']} {line['ts'][11:19]} {line['service']} {line['level']} "
                         f"{escape_untrusted(line['message'])}" for line in lines)
        shown = f"showing last {len(lines)} of {total} matching lines"
        return f"{shown}\n<untrusted_log_data>\n{body or '(no matching lines)'}\n</untrusted_log_data>"

    def _get_metrics(self, service: str, metric: str) -> str:
        series = self.incident["metrics"][service][metric]
        baseline = sum(series[:10]) / 10
        return json.dumps({"service": service, "metric": metric, "minute_0": self.incident["window"]["start"],
                           "baseline_first_10_min": round(baseline, 2), "peak": max(series),
                           "values": series})

    def _get_recent_deploys(self, service: str) -> str:
        deploys = [d for d in self.incident["deploys"] if service == "all" or d["service"] == service]
        return json.dumps({"incident_window_start": self.incident["window"]["start"], "deploys": deploys})

    def _search_runbooks(self, query: str) -> str:
        hits = runbook_index().search(query, k=3)
        self.returned_runbook_ids.update(c.id for c, _ in hits)
        return json.dumps([{"id": c.id, "title": c.title, "text": c.text} for c, _ in hits]) if hits \
            else "no matching runbook sections"

    def _search_past_incidents(self, query: str) -> str:
        hits = postmortem_index().search(query, k=2)
        self.returned_incident_ids.update(c.id for c, _ in hits)
        return json.dumps([{"id": c.id, "title": c.title, "text": c.text} for c, _ in hits]) if hits \
            else "no similar past incidents"

    # --- the only "write" tool: records a proposal, executes nothing ------------
    def _propose_action(self, action: str, service: str, reason: str) -> str:
        if self.proposals:
            raise ToolError("an action was already proposed; at most one proposal per investigation")
        proposal = ProposedAction(id=f"act_{uuid.uuid4().hex[:8]}", action=action, service=service, reason=reason)
        self.proposals.append(proposal)
        return (f"Proposal {proposal.id} recorded with status 'pending'. It has NOT been executed; "
                f"a human will approve or reject it.")
