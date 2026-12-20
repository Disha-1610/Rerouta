import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from rerouta import config
from rerouta.adapters.llm import FakeRecoveryLLM
from rerouta.adapters.seed import SeedBus, SeedCab, SeedSchedule
from rerouta.models.alternatives import AlternativesCatalog
from rerouta.models.enums import ConfidenceLevel, RecoveryMode, RecoveryStatus
from rerouta.models.envelope import Recovery, RecoveryGate
from rerouta.pipeline import build_demo_pipeline, run_tick
from rerouta.ports.llm import LLM
from rerouta.stages.recovery import RecoveryAgent
from rerouta.startup import load_seed

IST = timezone(timedelta(hours=5, minutes=30))


class _UnknownIdLLM(LLM):
    def __init__(self) -> None:
        self.calls = 0

    def rank_candidates(
        self,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        *,
        validation_error: str | None = None,
    ) -> dict[str, Any]:
        _ = (input_slice, candidates, validation_error)
        self.calls += 1
        return {
            "ordered_ids": ["TR-HALLUCINATED"],
            "rationale_codes": ["MADE_UP"],
            "traveler_message": "Take train TR-HALLUCINATED.",
            "p_miss": 0.99,
            "slack_minutes": -50,
        }


class _ForeignFieldLLM(FakeRecoveryLLM):
    def rank_candidates(
        self,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        *,
        validation_error: str | None = None,
    ) -> dict[str, Any]:
        out = super().rank_candidates(
            input_slice, candidates, validation_error=validation_error
        )
        out["p_miss"] = 0.99
        out["slack"] = -50
        out["facts"] = {"leaked": True}
        return out


def _make_agent(
    *,
    llm: LLM | None = None,
    audit_log_path: Path | None = None,
    catalog: AlternativesCatalog | None = None,
) -> RecoveryAgent:
    if catalog is None:
        seed = load_seed()
        assert seed.alternatives is not None
        catalog = seed.alternatives
    return RecoveryAgent(
        schedule=SeedSchedule(catalog),
        bus=SeedBus(catalog),
        cab=SeedCab(catalog),
        llm=llm or FakeRecoveryLLM(),
        audit_log_path=audit_log_path,
    )


def test_s1_gate_closed_recovery_not_called() -> None:
    llm = FakeRecoveryLLM()
    agent = _make_agent(llm=llm)
    clock, adapter, monitor = build_demo_pipeline()

    env = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(env.recovery, RecoveryGate)
    assert env.recovery.gate == "CLOSED"
    assert llm.calls == 0


def test_s2_and_s3_recovery_plans_and_rejections(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    llm = FakeRecoveryLLM()
    agent = _make_agent(llm=llm, audit_log_path=audit_path)
    clock, adapter, monitor = build_demo_pipeline()

    # S1: gate CLOSED
    s1 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s1.recovery, RecoveryGate)
    assert s1.recovery.gate == "CLOSED"

    # S2: leave_station_at 12:55, HIGH confidence -> primary TR-1310 + 1 alternative
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s2.recovery, Recovery)
    r2 = s2.recovery
    assert r2.status == RecoveryStatus.PLAN_READY
    assert r2.mode == RecoveryMode.COMMIT
    assert r2.committed is True
    assert r2.leave_station_at == datetime(2026, 12, 20, 12, 55, tzinfo=IST)
    assert r2.primary_option is not None
    assert r2.primary_option.id == "TR-1310"
    assert r2.primary_option.margin_minutes == 15
    assert r2.primary_option.flags == ["TIGHT_MARGIN"]
    assert len(r2.alternatives) == 1

    # S3: leave_station_at 13:25, MEDIUM confidence -> TR-1310 rejected, primary TR-1500 + 2 alts
    clock.advance()
    s3 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s3.recovery, Recovery)
    r3 = s3.recovery
    assert r3.status == RecoveryStatus.PLAN_READY
    assert r3.mode == RecoveryMode.COMMIT
    assert r3.committed is True
    assert r3.leave_station_at == datetime(2026, 12, 20, 13, 25, tzinfo=IST)
    assert r3.primary_option is not None
    assert r3.primary_option.id == "TR-1500"
    assert r3.primary_option.margin_minutes == 95
    assert r3.primary_option.flags == []
    assert len(r3.alternatives) == 2
    # Road option CAB-HWH-ASN uses its first departure (13:30 - 13:25 = 5 min) -> TIGHT_MARGIN
    assert r3.alternatives[0].id == "CAB-HWH-ASN"
    assert r3.alternatives[0].margin_minutes == 5
    assert r3.alternatives[0].flags == ["TIGHT_MARGIN"]

    rejected_map = {item.id: item.reason_code for item in r3.rejected_options}
    assert rejected_map["TR-1310"] == "DEPARTS_BEFORE_YOU_CAN_LEAVE"
    assert rejected_map["TR-1430-SDAH"] == "WRONG_PICKUP_STATION"
    assert rejected_map["TR-1400"] == "NO_SEATS"
    assert rejected_map["BUS-HWH-ASN"] == "ONWARD_TRAIN_MISSED"

    # Audit log recorded S2 and S3
    lines = audit_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[1])["request_id"] == s3.request_id


def test_missing_field_returns_input_invalid_and_skips_llm() -> None:
    llm = FakeRecoveryLLM()
    agent = _make_agent(llm=llm)
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)

    broken_env = s2.model_copy(
        update={
            "request_id": "J-001:C1:missing-eta",
            "facts": s2.facts.model_copy(
                update={
                    "arriving_train": s2.facts.arriving_train.model_copy(
                        update={"expected_arrival": None}
                    )
                }
            ),
        }
    )
    calls_before = llm.calls
    res = agent.run(broken_env, config)
    assert isinstance(res, Recovery)
    assert res.status == RecoveryStatus.INPUT_INVALID
    assert "facts.arriving_train.expected_arrival" in res.missing_fields
    assert llm.calls == calls_before


def test_missing_confidence_defaults_to_low_and_not_committed() -> None:
    agent = _make_agent()
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert s2.uncertainty is not None

    no_conf_env = s2.model_copy(
        update={
            "request_id": "J-001:C1:no-conf",
            "uncertainty": s2.uncertainty.model_copy(update={"confidence_level": None}),
        }
    )
    res = agent.run(no_conf_env, config)
    assert isinstance(res, Recovery)
    assert res.status == RecoveryStatus.PLAN_READY
    assert res.confidence_used == ConfidenceLevel.LOW
    assert res.committed is False
    assert res.primary_option is None
    assert len(res.alternatives) == 2


def test_no_candidates_returns_no_option() -> None:
    empty_catalog = AlternativesCatalog.model_validate_json(
        json.dumps(
            {
                "note": "Sample with no valid HWH options",
                "options": [
                    {
                        "id": "TR-FULL",
                        "type": "train",
                        "from": "HWH",
                        "to": "NDLS",
                        "departs_at": "2026-12-20T15:00:00+05:30",
                        "arrives_at": "2026-12-21T08:15:00+05:30",
                        "price_inr": 2000,
                        "seats_available": 0,
                        "reliability": 0.9,
                    }
                ],
            }
        )
    )
    llm = FakeRecoveryLLM()
    agent = _make_agent(llm=llm, catalog=empty_catalog)
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s2.recovery, Recovery)
    assert s2.recovery.status == RecoveryStatus.NO_OPTION
    assert s2.recovery.rejected_options[0].reason_code == "NO_SEATS"
    assert llm.calls == 0


def test_unknown_id_from_llm_is_rejected_and_escalates() -> None:
    llm = _UnknownIdLLM()
    agent = _make_agent(llm=llm)
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s2.recovery, Recovery)
    assert s2.recovery.status == RecoveryStatus.ESCALATE
    assert llm.calls == 2  # 1 initial + 1 retry


def test_same_request_id_twice_uses_cache_and_calls_llm_once() -> None:
    llm = FakeRecoveryLLM()
    agent = _make_agent(llm=llm)
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert llm.calls == 1

    again = agent.run(s2, config)
    assert again == s2.recovery
    assert llm.calls == 1


def test_output_never_contains_p_miss_slack_or_upstream_fields() -> None:
    agent = _make_agent(llm=_ForeignFieldLLM())
    clock, adapter, monitor = build_demo_pipeline()
    clock.advance()
    s2 = run_tick(clock, adapter, monitor, config, recovery_agent=agent)
    assert isinstance(s2.recovery, Recovery)
    serialized = json.dumps(s2.recovery.model_dump(mode="json"))
    assert "p_miss" not in serialized
    assert "slack" not in serialized
    assert "facts" not in serialized
    assert "uncertainty" not in serialized
