"""Triage: one structured-output call + guardrails."""
from __future__ import annotations

import json
import uuid

from app import config
from app.guardrails import apply_triage_guardrails, escape_untrusted
from app.llm import LLMClient
from app.prompts import TRIAGE_SYSTEM, TRIAGE_USER_TEMPLATE
from app.schemas import TriageOutcome, TriageResult


def select_logs(incident: dict) -> list[dict]:
    """Context engineering: all WARN/ERROR lines (capped) + the most recent INFO lines.

    130 lines of mostly healthy traffic would waste tokens and distract the model.
    """
    logs = incident["logs"]
    problems = [line for line in logs if line["level"] in ("WARN", "ERROR")][-config.TRIAGE_MAX_WARN_ERROR_LINES:]
    info = [line for line in logs if line["level"] == "INFO"][-config.TRIAGE_MAX_INFO_LINES:]
    return sorted(problems + info, key=lambda line: (line["ts"], line["id"]))


def format_metrics(incident: dict) -> str:
    alerted = incident["alert"]["service"]
    rows = []
    for metric, series in incident["metrics"][alerted].items():
        rows.append(f"{alerted} {metric}: " + " ".join(f"{v:g}" for v in series))
    for service, metrics in incident["metrics"].items():
        if service != alerted:
            rows.append(f"{service} error_rate_pct peak: {max(metrics['error_rate_pct']):g}")
    return "\n".join(rows)


def build_user_prompt(incident: dict) -> str:
    log_text = "\n".join(
        f"{line['id']} {line['ts'][11:19]} {line['service']} {line['level']} {escape_untrusted(line['message'])}"
        for line in select_logs(incident)
    )
    return TRIAGE_USER_TEMPLATE.format(
        alert=json.dumps(incident["alert"], indent=2),
        minutes=incident["window"]["minutes"],
        metrics=format_metrics(incident),
        logs=log_text,
    )


def run_triage(incident: dict, llm: LLMClient, run_id: str | None = None) -> TriageOutcome:
    run_id = run_id or uuid.uuid4().hex[:12]
    model_result, usage = llm.parse(
        stage="triage", run_id=run_id, system=TRIAGE_SYSTEM,
        user=build_user_prompt(incident), output_format=TriageResult,
    )
    final, notes = apply_triage_guardrails(model_result, incident)
    return TriageOutcome(run_id=run_id, incident_id=incident["id"], model_result=model_result,
                         final=final, guardrail_notes=notes, usage=usage)
