import json
from typing import Any

import pytest
from rerouta import config
from rerouta.adapters.llm import OpenRouterRecoveryLLM
from rerouta.adapters.seed import SeedBus, SeedCab, SeedSchedule
from rerouta.models.enums import RecoveryStatus
from rerouta.models.envelope import Recovery
from rerouta.pipeline import build_demo_pipeline, run_tick
from rerouta.stages.recovery import RecoveryAgent
from rerouta.startup import load_seed


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any], status_error: Exception | None = None) -> None:
        self._payload = payload
        self._status_error = status_error

    def raise_for_status(self) -> None:
        if self._status_error is not None:
            raise self._status_error

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeOpenRouterClient:
    def __init__(self, responses: list[_FakeHttpResponse]) -> None:
        self._responses = list(responses)
        self.models_called: list[str] = []

    def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> _FakeHttpResponse:
        _ = (url, headers)
        self.models_called.append(json["model"])
        return self._responses.pop(0)


def _tool_response(
    model_id: str,
    ordered_ids: list[str],
    message: str,
) -> _FakeHttpResponse:
    return _FakeHttpResponse(
        {
            "model": model_id,
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "type": "function",
                                "function": {
                                    "name": "submit_recovery_plan",
                                    "arguments": json.dumps(
                                        {
                                            "ordered_ids": ordered_ids,
                                            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
                                            "traveler_message": message,
                                        }
                                    ),
                                },
                            }
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 110, "completion_tokens": 35, "total_tokens": 145},
        }
    )


def test_openrouter_requires_api_key_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)

    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        OpenRouterRecoveryLLM(model="prime-intellect/intellect-4:free", client=object())

    with pytest.raises(ValueError, match="OPENROUTER_MODEL"):
        OpenRouterRecoveryLLM(api_key="sk-test", client=object())


def test_openrouter_falls_back_through_models_in_order() -> None:
    client = _FakeOpenRouterClient(
        [
            _FakeHttpResponse({}, status_error=RuntimeError("429 primary rate limited")),
            _FakeHttpResponse({}, status_error=RuntimeError("503 fallback 1 unavailable")),
            _tool_response(
                "openrouter/free",
                ["TR-1500", "CAB-HWH-ASN", "TR-1830"],
                "Take TR-1500; CAB-HWH-ASN has a tight margin.",
            ),
        ]
    )
    llm = OpenRouterRecoveryLLM(
        api_key="sk-test",
        model="prime-intellect/intellect-4:free",
        fallback_models=["nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter/free"],
        client=client,
    )
    seed = load_seed()
    assert seed.alternatives is not None
    agent = RecoveryAgent(
        schedule=SeedSchedule(seed.alternatives),
        bus=SeedBus(seed.alternatives),
        cab=SeedCab(seed.alternatives),
        llm=llm,
    )

    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    clock.advance()
    s3 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)

    assert isinstance(s3.recovery, Recovery)
    assert s3.recovery.status == RecoveryStatus.PLAN_READY
    assert client.models_called == [
        "prime-intellect/intellect-4:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "openrouter/free",
    ]
    assert agent.last_run_trace is not None
    assert agent.last_run_trace["provider"] == "openrouter"
    assert agent.trace[-1]["model_id"] == "openrouter/free"
    assert agent.trace[-1]["total_tokens"] == 145
