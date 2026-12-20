"""OpenRouter Chat Completions adapter with tool calling and fallback models."""

import json
import os
import time
from typing import Any

import httpx

from rerouta.adapters.llm.bedrock import RATIONALE_ENUM, _boldness_rule
from rerouta.adapters.llm.prompts import load_recovery_prompt
from rerouta.ports.llm import LLM

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_TOOL_NAME = "submit_recovery_plan"


class OpenRouterRecoveryLLM(LLM):
    """Calls OpenRouter chat completions with forced tool output and ordered fallbacks."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        fallback_models: list[str] | None = None,
        client: Any = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY", "")
        resolved_model = model if model is not None else os.environ.get("OPENROUTER_MODEL", "")
        if not resolved_key or resolved_key == "your_key":
            raise ValueError("OPENROUTER_API_KEY environment variable is required")
        if not resolved_model:
            raise ValueError("OPENROUTER_MODEL environment variable is required")

        if fallback_models is None:
            raw_fallbacks = os.environ.get("OPENROUTER_FALLBACK_MODELS", "")
            fallbacks = [item.strip() for item in raw_fallbacks.split(",") if item.strip()]
        else:
            fallbacks = list(fallback_models)

        self.api_key = resolved_key
        self.models = [resolved_model, *[m for m in fallbacks if m != resolved_model]]
        self._client = client
        self._system_prompt = load_recovery_prompt()
        self.calls: int = 0
        self.last_call_trace: dict[str, Any] | None = None

    def rank_candidates(
        self,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        *,
        validation_error: str | None = None,
    ) -> dict[str, Any]:
        self.calls += 1
        user_payload: dict[str, Any] = {
            "input_slice": input_slice,
            "mode": input_slice.get("mode"),
            "boldness_rule": _boldness_rule(input_slice.get("confidence_level")),
            "candidates": candidates,
        }
        if validation_error:
            user_payload["validation_error"] = validation_error

        tools = [
            {
                "type": "function",
                "function": {
                    "name": _TOOL_NAME,
                    "description": "Submit the ranked recovery plan.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "ordered_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 1,
                            },
                            "rationale_codes": {
                                "type": "array",
                                "items": {"type": "string", "enum": list(RATIONALE_ENUM)},
                            },
                            "traveler_message": {
                                "type": "string",
                                "maxLength": 280,
                            },
                        },
                        "required": ["ordered_ids", "rationale_codes", "traveler_message"],
                    },
                },
            }
        ]

        last_exc: Exception | None = None
        for model_id in self.models:
            started = time.monotonic()
            try:
                data = self._post_chat(
                    model_id=model_id,
                    user_payload=user_payload,
                    tools=tools,
                )
                latency_ms = round((time.monotonic() - started) * 1000, 2)
                usage = data.get("usage", {})
                trace_entry: dict[str, Any] = {
                    "model_id": data.get("model", model_id),
                    "region": "openrouter",
                    "latency_ms": latency_ms,
                    "input_tokens": usage.get("prompt_tokens"),
                    "output_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                }
                parsed = _extract_tool_args(data)
                trace_entry["raw_output"] = parsed
                self.last_call_trace = trace_entry
                return parsed
            except Exception as exc:
                latency_ms = round((time.monotonic() - started) * 1000, 2)
                self.last_call_trace = {
                    "model_id": model_id,
                    "region": "openrouter",
                    "latency_ms": latency_ms,
                    "input_tokens": None,
                    "output_tokens": None,
                    "total_tokens": None,
                    "error": str(exc),
                }
                last_exc = exc

        assert last_exc is not None
        raise last_exc

    def _post_chat(
        self,
        *,
        model_id: str,
        user_payload: dict[str, Any],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        body = {
            "model": model_id,
            "temperature": 0.0,
            "max_tokens": 1024,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": json.dumps(user_payload)},
            ],
            "tools": tools,
            "tool_choice": {"type": "function", "function": {"name": _TOOL_NAME}},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self._client is not None:
            response = self._client.post(_OPENROUTER_URL, headers=headers, json=body)
        else:
            response = httpx.post(_OPENROUTER_URL, headers=headers, json=body, timeout=25.0)
        response.raise_for_status()
        return response.json()


def _extract_tool_args(data: dict[str, Any]) -> dict[str, Any]:
    choices = data.get("choices", [])
    message = choices[0].get("message", {}) if choices else {}
    tool_calls = message.get("tool_calls", [])
    for call in tool_calls:
        fn = call.get("function", {}) if isinstance(call, dict) else {}
        if fn.get("name") == _TOOL_NAME:
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                parsed = json.loads(raw_args)
            elif isinstance(raw_args, dict):
                parsed = raw_args
            else:
                raise ValueError("missing tool call arguments")
            if not isinstance(parsed, dict):
                raise ValueError("tool call arguments must be a JSON object")
            return parsed
    raise ValueError("missing submit_recovery_plan tool call in OpenRouter response")
