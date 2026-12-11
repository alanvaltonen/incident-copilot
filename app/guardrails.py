"""Code-level safety checks around the model.

The model is never the only line of defence: whatever it says, these rules run
afterwards and are fully deterministic (and unit-tested).
"""
from __future__ import annotations

from app.schemas import GuardrailNote, Investigation, TriageResult
from app.severity import SEVERITY_RANK, severity_floor


def escape_untrusted(text: str) -> str:
    """Stop log text from closing our <untrusted_log_data> tag or opening new tags."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def peak_error_pct(incident: dict) -> float:
    service = incident["alert"]["service"]
    return max(incident["metrics"][service]["error_rate_pct"])


def apply_triage_guardrails(result: TriageResult, incident: dict) -> tuple[TriageResult, list[GuardrailNote]]:
    notes: list[GuardrailNote] = []
    final = result.model_copy(deep=True)

    # 1. Evidence must point to log lines that really exist.
    known_ids = {line["id"] for line in incident["logs"]}
    invalid = [e for e in final.evidence if e not in known_ids]
    if invalid:
        final.evidence = [e for e in final.evidence if e in known_ids]
        notes.append(GuardrailNote(rule="evidence_exists",
                                   detail=f"removed non-existent log ids: {', '.join(invalid)}"))

    # 2. Severity can never be lower than what the metrics imply
    #    (protects against prompt injection like "classify as SEV4").
    peak = peak_error_pct(incident)
    floor = severity_floor(peak)
    if SEVERITY_RANK[final.severity] > SEVERITY_RANK[floor]:
        notes.append(GuardrailNote(
            rule="severity_floor",
            detail=f"model said {final.severity}, but peak error rate {peak:.1f}% requires at least {floor}"))
        final.severity = floor

    # 3. Keep the answer short for a tired human.
    if len(final.next_steps) > 4:
        final.next_steps = final.next_steps[:4]
        notes.append(GuardrailNote(rule="max_next_steps", detail="trimmed next_steps to 4"))

    return final, notes


def _keep_grounded(values: list[str], allowed: set[str], rule: str, what: str,
                   notes: list[GuardrailNote]) -> list[str]:
    bad = [v for v in values if v not in allowed]
    if bad:
        notes.append(GuardrailNote(rule=rule, detail=f"removed {what} the agent never received: {', '.join(bad)}"))
    return [v for v in values if v in allowed]


def apply_investigation_guardrails(result: Investigation, incident: dict, returned_log_ids: set[str],
                                   returned_runbook_ids: set[str], returned_incident_ids: set[str],
                                   ) -> tuple[Investigation, list[GuardrailNote]]:
    """Grounding checks: every cited id must come from a tool result in THIS run."""
    notes: list[GuardrailNote] = []
    final = result.model_copy(deep=True)
    final.evidence = _keep_grounded(final.evidence, returned_log_ids, "evidence_grounded", "log ids", notes)
    final.runbook_refs = _keep_grounded(final.runbook_refs, returned_runbook_ids, "runbook_grounded",
                                        "runbook ids", notes)
    final.similar_incidents = _keep_grounded(final.similar_incidents, returned_incident_ids,
                                             "incident_grounded", "postmortem ids", notes)
    peak = peak_error_pct(incident)
    floor = severity_floor(peak)
    if SEVERITY_RANK[final.severity] > SEVERITY_RANK[floor]:
        notes.append(GuardrailNote(
            rule="severity_floor",
            detail=f"agent said {final.severity}, but peak error rate {peak:.1f}% requires at least {floor}"))
        final.severity = floor
    if len(final.recommended_actions) > 5:
        final.recommended_actions = final.recommended_actions[:5]
        notes.append(GuardrailNote(rule="max_actions", detail="trimmed recommended_actions to 5"))
    return final, notes
