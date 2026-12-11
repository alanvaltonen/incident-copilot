"""Thin wrapper around the Anthropic SDK: retries/timeouts, cost and tracing.

Every LLM call in the app goes through `LLMClient`, so every call is traced
(tokens, cost, latency, stop reason) in one place — this is our observability.
"""
from __future__ import annotations

from collections.abc import Callable

import json
import time
from datetime import datetime, timezone
from typing import Any, TypeVar

from pydantic import BaseModel, TypeAdapter

from app import config

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The model did not produce a usable answer."""


def cost_usd(input_tokens: int, output_tokens: int, model: str | None = None) -> float:
    model = model or config.MODEL
    if model in config.OTHER_MODEL_PRICES:
        prices = config.OTHER_MODEL_PRICES[model]
    else:
        prices = config.PRICE_PER_MTOK_LONG if input_tokens > config.LONG_PROMPT_TOKENS else config.PRICE_PER_MTOK
    return round((input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000, 6)


def write_trace(record: dict) -> None:
    config.TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with config.TRACE_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def json_output_format(model: type[BaseModel]) -> dict:
    """JSON Schema for output_config.format, built the same way the SDK's messages.parse() does.

    Uses an internal SDK helper (pinned SDK version in requirements.txt); the wire test
    in tests/ fails loudly if a future SDK changes it.
    """
    from anthropic.lib._parse._transform import transformed_json_schema

    return {"type": "json_schema", "schema": transformed_json_schema(TypeAdapter(model))}


class LLMClient:
    def __init__(self, sdk_client: Any | None = None, on_spend: Callable[[float], None] | None = None) -> None:
        # The real SDK client is created lazily, so tests can run without an API key.
        self._sdk = sdk_client
        # Called with the cost of every billed call (also ones that end in an error), e.g. a daily budget.
        self._on_spend = on_spend

    @property
    def sdk(self) -> Any:
        if self._sdk is None:
            import anthropic

            # The SDK retries on 429/5xx/connection errors itself (max_retries).
            self._sdk = anthropic.Anthropic(timeout=config.REQUEST_TIMEOUT_S, max_retries=config.MAX_RETRIES)
        return self._sdk

    def _traced(self, method: str, *, stage: str, run_id: str, step: int | None, model: str | None = None,
                **kwargs: Any) -> tuple[Any, dict]:
        started = time.perf_counter()
        model = model or config.MODEL
        trace: dict = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run_id": run_id,
                       "stage": stage, "step": step, "model": model,
                       "effort": (kwargs.get("output_config") or {}).get("effort")}
        try:
            response = getattr(self.sdk.messages, method)(model=model, **kwargs)
            usage = {
                # The model that actually served the request (from the response, not our config).
                "model": getattr(response, "model", model),
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "cost_usd": cost_usd(response.usage.input_tokens, response.usage.output_tokens, model),
                "latency_s": round(time.perf_counter() - started, 2),
                "stop_reason": response.stop_reason,
            }
            trace.update(usage)
            tools_called = [b.name for b in response.content if getattr(b, "type", None) == "tool_use"]
            if tools_called:
                trace["tools_called"] = tools_called
            # Check stop_reason BEFORE reading content (refusal / truncated output).
            if response.stop_reason == "refusal":
                raise LLMError("The model declined this request (stop_reason=refusal).")
            if response.stop_reason == "max_tokens":
                raise LLMError("The answer was cut off (stop_reason=max_tokens); raise max_tokens.")
            trace["ok"] = True
            return response, usage
        except Exception as exc:
            trace.update(ok=False, error=f"{type(exc).__name__}: {exc}",
                         latency_s=round(time.perf_counter() - started, 2))
            raise
        finally:
            write_trace(trace)
            if self._on_spend and trace.get("cost_usd"):
                self._on_spend(trace["cost_usd"])

    def parse(self, *, stage: str, run_id: str, system: str, user: str, output_format: type[T],
              max_tokens: int = 8000, model: str | None = None, effort: str | None = None) -> tuple[T, dict]:
        """One structured-output call. Returns (validated object, usage dict)."""
        response, usage = self._traced(
            "parse", stage=stage, run_id=run_id, step=None, model=model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_format=output_format,
            output_config={"effort": effort or config.EFFORT},
        )
        if response.parsed_output is None:
            raise LLMError("The model returned no parsable JSON.")
        return response.parsed_output, usage

    def create(self, *, stage: str, run_id: str, step: int, **kwargs: Any) -> tuple[Any, dict]:
        """One raw Messages API call (used by the agent loop)."""
        return self._traced("create", stage=stage, run_id=run_id, step=step, **kwargs)
