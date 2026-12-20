import json
import os
from pathlib import Path
from typing import Any

import pytest
from rerouta import config
from rerouta.adapters.llm import BedrockRecoveryLLM
from rerouta.adapters.seed import SeedBus, SeedCab, SeedSchedule
from rerouta.models.enums import RecoveryStatus
from rerouta.models.envelope import Recovery
from rerouta.pipeline import build_demo_pipeline, run_tick
from rerouta.stages.recovery import RecoveryAgent
from rerouta.startup import load_seed


class _FakeBedrockClient:
    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeS3Client:
    def __init__(self) -> None:
        self.puts: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.puts.append(kwargs)
        return {"ETag": '"mock-etag"'}


def _converse_tool_response(
    tool_input: Any,
    *,
    input_tokens: int = 120,
    output_tokens: int = 45,
) -> dict[str, Any]:
    return {
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "toolUse": {
                            "toolUseId": "tu-1",
                            "name": "submit_recovery_plan",
                            "input": tool_input,
                        }
                    }
                ],
            }
        },
        "usage": {
            "inputTokens": input_tokens,
            "outputTokens": output_tokens,
            "totalTokens": input_tokens + output_tokens,
        },
    }


def _run_s3_with_client(
    client: _FakeBedrockClient,
    *,
    audit_log_path: Path | None = None,
    s3_bucket: str | None = None,
    s3_client: _FakeS3Client | None = None,
) -> tuple[Recovery, RecoveryAgent]:
    seed = load_seed()
    assert seed.alternatives is not None
    llm = BedrockRecoveryLLM(
        model_id="anthropic.claude-test",
        region="us-east-1",
        client=client,
    )
    agent = RecoveryAgent(
        schedule=SeedSchedule(seed.alternatives),
        bus=SeedBus(seed.alternatives),
        cab=SeedCab(seed.alternatives),
        llm=llm,
        audit_log_path=audit_log_path,
        s3_bucket=s3_bucket,
        s3_client=s3_client,
    )
    clock, adapter, monitor = build_demo_pipeline()
    run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    clock.advance()
    run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    clock.advance()
    s3 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s3.recovery, Recovery)
    return s3.recovery, agent


def test_bedrock_requires_model_id_and_region(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)

    with pytest.raises(ValueError, match="BEDROCK_MODEL_ID"):
        BedrockRecoveryLLM(region="us-east-1", client=object())

    with pytest.raises(ValueError, match="AWS_REGION"):
        BedrockRecoveryLLM(model_id="some-model", client=object())


def test_bedrock_good_response_logs_trace_and_audit(tmp_path: Path) -> None:
    good = _converse_tool_response(
        {
            "ordered_ids": ["TR-1500", "CAB-HWH-ASN", "TR-1830"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST", "TIGHT_MARGIN_WARNING"],
            "traveler_message": "Take TR-1500 as primary; CAB-HWH-ASN has a tight margin.",
        }
    )
    client = _FakeBedrockClient([good, good])
    audit_path = tmp_path / "audit.jsonl"

    r3, agent = _run_s3_with_client(client, audit_log_path=audit_path)
    assert r3.status == RecoveryStatus.PLAN_READY
    assert r3.primary_option is not None
    assert r3.primary_option.id == "TR-1500"
    assert len(r3.alternatives) == 2

    # Check Converse API args (temperature 0, toolConfig forced)
    call_kwargs = client.calls[-1]
    assert call_kwargs["inferenceConfig"]["temperature"] == 0.0
    assert call_kwargs["toolConfig"]["toolChoice"] == {
        "tool": {"name": "submit_recovery_plan"}
    }

    # Check trace includes model_id, region, latency_ms, token usage
    last_trace = agent.trace[-1]
    assert last_trace["model_id"] == "anthropic.claude-test"
    assert last_trace["region"] == "us-east-1"
    assert isinstance(last_trace["latency_ms"], float)
    assert last_trace["input_tokens"] == 120
    assert last_trace["output_tokens"] == 45
    assert last_trace["total_tokens"] == 165

    lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[-1])["llm_calls"][0]["total_tokens"] == 165


def test_bedrock_malformed_json_twice_escalates() -> None:
    good_s2 = _converse_tool_response(
        {
            "ordered_ids": ["TR-1310", "TR-1500"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-1310; margin is tight.",
        }
    )
    malformed = _converse_tool_response("{not valid json")
    client = _FakeBedrockClient([good_s2, malformed, malformed])

    r3, agent = _run_s3_with_client(client)
    assert r3.status == RecoveryStatus.ESCALATE
    assert len(agent.trace) == 3  # 1 for S2 + 2 failed attempts for S3
    assert "malformed JSON" in agent.trace[-1]["validation_error"]


def test_bedrock_unknown_id_twice_escalates() -> None:
    good_s2 = _converse_tool_response(
        {
            "ordered_ids": ["TR-1310", "TR-1500"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-1310; margin is tight.",
        }
    )
    bad_id = _converse_tool_response(
        {
            "ordered_ids": ["TR-NOPE"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-NOPE.",
        }
    )
    client = _FakeBedrockClient([good_s2, bad_id, bad_id])

    r3, agent = _run_s3_with_client(client)
    assert r3.status == RecoveryStatus.ESCALATE
    assert "unknown candidate id" in agent.trace[-1]["validation_error"]


def test_bedrock_invented_time_retries_and_succeeds_on_second_try(tmp_path: Path) -> None:
    good_s2 = _converse_tool_response(
        {
            "ordered_ids": ["TR-1310", "TR-1500"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-1310; margin is tight.",
        }
    )
    invented_time = _converse_tool_response(
        {
            "ordered_ids": ["TR-1500", "CAB-HWH-ASN"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Leave by 14:25 to catch TR-1500.",
        }
    )
    fixed = _converse_tool_response(
        {
            "ordered_ids": ["TR-1500", "CAB-HWH-ASN", "TR-1830"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST", "TIGHT_MARGIN_WARNING"],
            "traveler_message": "Take TR-1500; CAB-HWH-ASN has a tight margin.",
        }
    )
    client = _FakeBedrockClient([good_s2, invented_time, fixed])
    audit_path = tmp_path / "audit.jsonl"

    r3, agent = _run_s3_with_client(client, audit_log_path=audit_path)
    assert r3.status == RecoveryStatus.PLAN_READY
    assert r3.primary_option is not None
    assert r3.primary_option.id == "TR-1500"

    # Both the failed attempt and the successful retry are recorded in trace & audit log
    assert "invented time" in agent.trace[1]["validation_error"]
    assert "validation_error" not in agent.trace[2]
    lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(json.loads(lines[-1])["llm_calls"]) == 2


def test_bedrock_timeout_twice_escalates() -> None:
    good_s2 = _converse_tool_response(
        {
            "ordered_ids": ["TR-1310", "TR-1500"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-1310; margin is tight.",
        }
    )
    client = _FakeBedrockClient([good_s2, TimeoutError("timed out"), TimeoutError("timed out")])

    r3, agent = _run_s3_with_client(client)
    assert r3.status == RecoveryStatus.ESCALATE
    assert "timed out" in agent.trace[-1]["validation_error"]


def test_s3_audit_writer_puts_object_keyed_by_request_id() -> None:
    good = _converse_tool_response(
        {
            "ordered_ids": ["TR-1500", "CAB-HWH-ASN", "TR-1830"],
            "rationale_codes": ["EARLIEST_ARRIVAL_FIRST"],
            "traveler_message": "Take TR-1500; CAB-HWH-ASN has a tight margin.",
        }
    )
    client = _FakeBedrockClient([good, good])
    s3_client = _FakeS3Client()

    _r3, _agent = _run_s3_with_client(
        client,
        s3_bucket="rerouta-audit-bucket",
        s3_client=s3_client,
    )
    assert len(s3_client.puts) == 2
    put_s3 = s3_client.puts[1]
    assert put_s3["Bucket"] == "rerouta-audit-bucket"
    assert put_s3["Key"] == "J-001:C1:2026-12-20T10:30:00+05:30"
    body = json.loads(put_s3["Body"].decode("utf-8"))
    assert body["output"]["status"] == "PLAN_READY"
    assert len(body["llm_calls"]) == 1


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE") != "1",
    reason="Live Bedrock test requires RUN_LIVE=1",
)
def test_live_bedrock_recovery() -> None:
    llm = BedrockRecoveryLLM()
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
    assert s3.recovery.status in {RecoveryStatus.PLAN_READY, RecoveryStatus.ESCALATE}
