"""The investigation agent: our own tool-calling loop on the Messages API.

    model -> tool_use -> we run the tool -> tool_result -> model -> ... -> final JSON

`investigate()` is a generator of events, so the UI can stream each step live.
The message history is append-only: we never edit or drop earlier turns
(Haiku 5.5 thinking blocks stay valid only if the history before them is unchanged).
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

from pydantic import ValidationError

from app import config
from app.guardrails import apply_investigation_guardrails
from app.llm import LLMClient, LLMError, json_output_format
from app.prompts import AGENT_LAST_STEP, AGENT_SYSTEM, AGENT_TASK_TEMPLATE, AGENT_TRIAGE_HINT
from app.schemas import Investigation, TriageResult
from app.tools import TOOL_DEFINITIONS, ToolBox, ToolError

MAX_MODEL_CALLS = 8      # hard stop condition of the loop
PREVIEW_CHARS = 300


def build_task(incident: dict, triage: TriageResult | None) -> str:
    hint = ""
    if triage is not None:
        hint = AGENT_TRIAGE_HINT.format(severity=triage.severity, service=triage.affected_service,
                                        cause=triage.probable_cause_category, probable_cause=triage.probable_cause)
    return AGENT_TASK_TEMPLATE.format(alert=json.dumps(incident["alert"], indent=2), triage=hint)


def _block(b: Any, key: str, default: Any = None) -> Any:
    return b.get(key, default) if isinstance(b, dict) else getattr(b, key, default)


def transcript(messages: list[dict], final_text: str) -> list[dict]:
    """Conversation in the eval-report trace format (system/user/assistant/tool_call/tool_result turns)."""
    turns: list[dict] = [{"role": "system", "content": AGENT_SYSTEM}]
    for msg in messages:
        content = msg["content"]
        if isinstance(content, str):
            turns.append({"role": msg["role"], "content": content})
            continue
        thinking = ""
        for b in content:
            kind = _block(b, "type")
            if kind == "thinking":
                thinking += _block(b, "thinking", "") or ""
            elif kind == "text":
                turns.append({"role": msg["role"], "content": _block(b, "text", "")})
            elif kind == "tool_use":
                turn = {"role": "tool_call", "name": _block(b, "name"),
                        "content": json.dumps(dict(_block(b, "input", {})), indent=2, ensure_ascii=False)}
                if thinking:
                    turn["thinking"], thinking = thinking, ""
                turns.append(turn)
            elif kind == "tool_result":
                turns.append({"role": "tool_result", "content": str(_block(b, "content", ""))})
    turns.append({"role": "assistant", "content": final_text})
    return turns


def _add_usage(total: dict, usage: dict) -> None:
    for key in ("input_tokens", "output_tokens", "cost_usd", "latency_s"):
        total[key] = round(total.get(key, 0) + usage[key], 6)
    total.setdefault("models", [])
    if usage.get("model") and usage["model"] not in total["models"]:
        total["models"].append(usage["model"])


def investigate(incident: dict, llm: LLMClient, triage: TriageResult | None = None,
                run_id: str | None = None, max_model_calls: int = MAX_MODEL_CALLS) -> Iterator[dict]:
    run_id = run_id or uuid.uuid4().hex[:12]
    toolbox = ToolBox(incident)
    messages: list[dict] = [{"role": "user", "content": build_task(incident, triage)}]
    total: dict = {}
    output_format = json_output_format(Investigation)
    tool_calls = 0
    yield {"type": "start", "run_id": run_id, "incident_id": incident["id"]}

    for call in range(1, max_model_calls + 1):
        last_call = call == max_model_calls
        try:
            response, usage = llm.create(
                stage="investigate", run_id=run_id, step=call,
                max_tokens=8000, system=AGENT_SYSTEM, messages=messages, tools=TOOL_DEFINITIONS,
                # On the last call tools stay defined (history contains tool_use blocks) but are disabled.
                tool_choice={"type": "none"} if last_call else {"type": "auto"},
                output_config={"effort": config.EFFORT, "format": output_format},
            )
        except LLMError as exc:
            yield {"type": "error", "message": str(exc), "usage": total}
            return
        _add_usage(total, usage)

        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in (b for b in response.content if b.type == "tool_use"):
                tool_calls += 1
                try:
                    output, is_error = toolbox.run(block.name, dict(block.input)), False
                except (ToolError, TypeError, KeyError) as exc:
                    # Tool errors go back to the model; they do not crash the loop.
                    output, is_error = f"Error: {exc}", True
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": output,
                                "is_error": is_error})
                yield {"type": "tool_call", "step": call, "tool": block.name, "input": dict(block.input),
                       "is_error": is_error, "preview": output[:PREVIEW_CHARS]}
            if call + 1 == max_model_calls:
                results.append({"type": "text", "text": AGENT_LAST_STEP})
            messages.append({"role": "user", "content": results})
            continue

        # end_turn: the last text block is the final JSON answer.
        texts = [b.text for b in response.content if b.type == "text"]
        try:
            model_result = Investigation.model_validate_json(texts[-1])
        except (IndexError, ValidationError) as exc:
            yield {"type": "error", "message": f"final answer is not valid JSON: {exc}", "usage": total}
            return
        final, notes = apply_investigation_guardrails(
            model_result, incident, toolbox.returned_log_ids, toolbox.returned_runbook_ids,
            toolbox.returned_incident_ids)
        yield {"type": "final", "run_id": run_id, "investigation": final.model_dump(),
               "model_result": model_result.model_dump(), "guardrail_notes": [n.model_dump() for n in notes],
               "proposals": [p.model_dump() for p in toolbox.proposals],
               "model_calls": call, "tool_calls": tool_calls, "usage": total,
               "transcript": transcript(messages, texts[-1])}
        return

    yield {"type": "error", "message": "loop ended without a final answer", "usage": total}


def run_to_completion(incident: dict, llm: LLMClient, triage: TriageResult | None = None,
                      run_id: str | None = None) -> list[dict]:
    return list(investigate(incident, llm, triage=triage, run_id=run_id))
