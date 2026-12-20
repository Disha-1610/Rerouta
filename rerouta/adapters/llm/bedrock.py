"""Bedrock Converse API adapter for Recovery ranking."""

import json
import os
import time
from typing import Any

import boto3

from rerouta.adapters.llm.prompts import load_recovery_prompt
from rerouta.ports.llm import LLM

RATIONALE_ENUM = (
    "EARLIEST_ARRIVAL_FIRST",
    "FASTEST_SURVIVOR",
    "TIGHT_MARGIN_WARNING",
    "BACKUP_INCLUDED",
    "LOW_CONFIDENCE_OPTIONS_ONLY",
    "ROAD_PLUS_TRAIN_BRIDGE",
)

_TOOL_NAME = "submit_recovery_plan"


def _boldness_rule(confidence_level: str | None) -> str:
    if confidence_level == "HIGH":
        return "HIGH: commit to 1 primary option with 1 backup alternative."
    if confidence_level == "MEDIUM":
        return "MEDIUM: 1 primary option plus 2 alternatives, stating the trade-off."
    return "LOW: no single commitment; give choices and state the situation may change."


class BedrockRecoveryLLM(LLM):
    """Calls Amazon Bedrock Converse API with forced tool-use structured output."""

    def __init__(
        self,
        *,
        model_id: str | None = None,
        region: str | None = None,
        client: Any = None,
    ) -> None:
        resolved_model = (
            model_id if model_id is not None else os.environ.get("BEDROCK_MODEL_ID", "")
        )
        resolved_region = region if region is not None else os.environ.get("AWS_REGION", "")
        if not resolved_model:
            raise ValueError("BEDROCK_MODEL_ID environment variable is required")
        if not resolved_region:
            raise ValueError("AWS_REGION environment variable is required")

        self.model_id = resolved_model
        self.region = resolved_region
        self._client = client or boto3.client("bedrock-runtime", region_name=resolved_region)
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

        tool_config = {
            "tools": [
                {
                    "toolSpec": {
                        "name": _TOOL_NAME,
                        "description": "Submit the ranked recovery plan.",
                        "inputSchema": {
                            "json": {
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
                            }
                        },
                    }
                }
            ],
            "toolChoice": {"tool": {"name": _TOOL_NAME}},
        }

        started = time.monotonic()
        try:
            response = self._client.converse(
                modelId=self.model_id,
                system=[{"text": self._system_prompt}],
                messages=[{"role": "user", "content": [{"text": json.dumps(user_payload)}]}],
                inferenceConfig={"temperature": 0.0, "maxTokens": 1024},
                toolConfig=tool_config,
            )
        except Exception as exc:
            latency_ms = round((time.monotonic() - started) * 1000, 2)
            self.last_call_trace = {
                "model_id": self.model_id,
                "region": self.region,
                "latency_ms": latency_ms,
                "input_tokens": None,
                "output_tokens": None,
                "total_tokens": None,
                "error": str(exc),
            }
            raise

        latency_ms = round((time.monotonic() - started) * 1000, 2)
        usage = response.get("usage", {})
        trace_entry: dict[str, Any] = {
            "model_id": self.model_id,
            "region": self.region,
            "latency_ms": latency_ms,
            "input_tokens": usage.get("inputTokens"),
            "output_tokens": usage.get("outputTokens"),
            "total_tokens": usage.get("totalTokens"),
        }

        content = response.get("output", {}).get("message", {}).get("content", [])
        tool_input: Any = None
        for block in content:
            tool_use = block.get("toolUse") if isinstance(block, dict) else None
            if isinstance(tool_use, dict) and tool_use.get("name") == _TOOL_NAME:
                tool_input = tool_use.get("input")
                break

        if isinstance(tool_input, str):
            try:
                tool_input = json.loads(tool_input)
            except json.JSONDecodeError as exc:
                trace_entry["raw_output"] = tool_input
                trace_entry["error"] = f"malformed JSON: {exc}"
                self.last_call_trace = trace_entry
                raise ValueError(trace_entry["error"]) from exc

        if not isinstance(tool_input, dict):
            trace_entry["raw_output"] = tool_input
            trace_entry["error"] = "missing structured toolUse output"
            self.last_call_trace = trace_entry
            raise ValueError(trace_entry["error"])

        trace_entry["raw_output"] = tool_input
        self.last_call_trace = trace_entry
        return tool_input
