import json
from datetime import datetime, timedelta, timezone

from rerouta import config
from rerouta.adapters.seed import SeedAdapter, SeedClock
from rerouta.models.enums import DelayTrend, EventType, Phase, Priority
from rerouta.models.envelope import Envelope, Facts
from rerouta.models.journey import Journey
from rerouta.models.timeline import Timeline
from rerouta.stages.monitor import JourneyMonitor
from rerouta.startup import load_seed

from tests.payloads import _snapshot, journey, timeline

IST = timezone(timedelta(hours=5, minutes=30))


def _build_demo_monitor() -> tuple[JourneyMonitor, SeedClock]:
    seed = load_seed()
    adapter = SeedAdapter(seed.timeline)
    clock = SeedClock.from_timeline(
        seed.timeline,
        train_no=config.ARRIVING_TRAIN_NO,
        run_start_date=config.RUN_START_DATE,
    )
    monitor = JourneyMonitor(
        journey=seed.journey,
        train_data=adapter,
        clock=clock,
        departing_status=seed.timeline.departing_train_status,
    )
    return monitor, clock


def test_monitor_all_three_demo_snapshots() -> None:
    monitor, clock = _build_demo_monitor()

    s1 = monitor.tick()
    clock.advance()
    s2 = monitor.tick()
    clock.advance()
    s3 = monitor.tick()

    # Phase & arrival_is_actual
    for facts in (s1, s2, s3):
        assert facts.phase == Phase.RUNNING
        assert facts.arriving_train.arrival_is_actual is False
        assert facts.data_quality.frozen is False
        assert facts.data_quality.jump_unconfirmed is False
        assert facts.data_quality.source_conflict is False
        assert facts.data_quality.missing_fields == []

    # S1 checks
    assert s1.arriving_train.delay_minutes == 0
    assert s1.arriving_train.delay_trend == DelayTrend.UNKNOWN
    assert s1.arriving_train.platform_changed is False
    assert s1.data_quality.staleness_minutes == 0.5
    assert s1.events == []
    assert s1.wake_downstream is True
    assert s1.history_summary == "delay: 0, trend: unknown"

    # S2 checks
    assert s2.arriving_train.delay_minutes == 35
    assert s2.arriving_train.delay_trend == DelayTrend.GROWING
    assert s2.arriving_train.platform_changed is True
    assert s2.data_quality.staleness_minutes == 0.25
    assert [e.type for e in s2.events] == [EventType.DELAY_CHANGE, EventType.PLATFORM_CHANGE]
    assert s2.wake_downstream is True
    assert s2.history_summary == "delay: 0 -> 35, trend: growing"

    # S3 checks
    assert s3.arriving_train.delay_minutes == 65
    assert s3.arriving_train.delay_trend == DelayTrend.GROWING
    assert s3.arriving_train.platform_changed is False
    assert s3.data_quality.staleness_minutes == 25.0
    assert [e.type for e in s3.events] == [EventType.DELAY_CHANGE, EventType.BUFFER_CROSSED]
    assert s3.events[1].priority == Priority.HIGH
    assert s3.priority == Priority.HIGH
    assert s3.wake_downstream is True
    assert s3.history_summary == "delay: 0 -> 35 -> 65, trend: growing"


def test_monitor_output_validates_and_has_no_risk_or_confidence_fields() -> None:
    monitor, clock = _build_demo_monitor()

    for _ in range(3):
        facts = monitor.tick()
        raw = facts.model_dump(mode="json")
        serialized = json.dumps(raw)
        # Round-trip through Facts and Envelope JSON validation
        Facts.model_validate_json(serialized)
        Envelope.model_validate_json(json.dumps({"facts": raw}))
        assert "p_miss" not in serialized
        assert "risk_level" not in serialized
        assert "confidence" not in serialized

        for time_str in (
            raw["emitted_at"],
            raw["arriving_train"]["scheduled_arrival"],
            raw["arriving_train"]["expected_arrival"],
            raw["arriving_train"]["last_station_crossed_at"],
            raw["departing_train"]["scheduled_departure"],
            raw["departing_train"]["expected_departure"],
            raw["data_quality"]["fetched_at"],
        ):
            assert time_str.endswith("+05:30")

        if clock.has_next:
            clock.advance()


def test_monitor_ignores_trap_snapshot() -> None:
    monitor, clock = _build_demo_monitor()
    for _ in range(3):
        facts = monitor.tick()
        assert facts.arriving_train.run_start_date == config.RUN_START_DATE
        assert facts.arriving_train.delay_minutes != 120
        if clock.has_next:
            clock.advance()


def test_duplicate_input_emits_no_new_event() -> None:
    monitor, _clock = _build_demo_monitor()

    first = monitor.tick()
    assert first.wake_downstream is True

    second = monitor.tick()
    assert second.events == []
    assert second.wake_downstream is False
    assert second.priority == Priority.NORMAL
    assert second.history_summary == "delay: 0, trend: stable"


def test_null_expected_arrival_emits_data_gap() -> None:
    tl_payload = timeline()
    tl_payload["snapshots"] = [
        _snapshot(
            sim_time="2026-12-20T08:00:00+05:30",
            fetched_at="2026-12-20T07:59:30+05:30",
            delay_minutes=None,
            expected_arrival=None,
            platform="9",
            platform_confirmed=False,
            last_station="BLS",
            last_station_crossed_at="2026-12-20T07:50:00+05:30",
            next_stoppage="KGP",
        )
    ]
    j = Journey.model_validate_json(json.dumps(journey()))
    tl = Timeline.model_validate_json(json.dumps(tl_payload))
    adapter = SeedAdapter(tl)
    clock = SeedClock([datetime(2026, 12, 20, 8, 0, tzinfo=IST)])
    monitor = JourneyMonitor(
        journey=j,
        train_data=adapter,
        clock=clock,
        departing_status=tl.departing_train_status,
    )

    facts = monitor.tick()
    assert facts.arriving_train.expected_arrival is None
    assert facts.arriving_train.delay_minutes is None
    assert "expected_arrival" in facts.data_quality.missing_fields
    assert [e.type for e in facts.events] == [EventType.DATA_GAP]
    assert facts.events[0].priority == Priority.HIGH


def test_frozen_and_jump_unconfirmed_flags_trigger_above_thresholds() -> None:
    tl_payload = timeline()
    tl_payload["snapshots"] = [
        _snapshot(
            sim_time="2026-12-20T08:00:00+05:30",
            fetched_at="2026-12-20T07:59:30+05:30",
            delay_minutes=0,
            expected_arrival="2026-12-20T12:10:00+05:30",
            platform="9",
            platform_confirmed=True,
            last_station="BLS",
            last_station_crossed_at="2026-12-20T07:50:00+05:30",
            next_stoppage="KGP",
        ),
        _snapshot(
            sim_time="2026-12-20T09:00:00+05:30",
            fetched_at="2026-12-20T08:30:00+05:30",
            delay_minutes=50,
            expected_arrival="2026-12-20T13:00:00+05:30",
            platform="9",
            platform_confirmed=True,
            last_station="BLS",
            last_station_crossed_at="2026-12-20T07:50:00+05:30",
            next_stoppage="KGP",
        ),
    ]
    j = Journey.model_validate_json(json.dumps(journey()))
    tl = Timeline.model_validate_json(json.dumps(tl_payload))
    adapter = SeedAdapter(tl)
    clock = SeedClock.from_timeline(
        tl, train_no=config.ARRIVING_TRAIN_NO, run_start_date=config.RUN_START_DATE
    )
    monitor = JourneyMonitor(
        journey=j,
        train_data=adapter,
        clock=clock,
        departing_status=tl.departing_train_status,
    )

    monitor.tick()
    clock.advance()
    s2 = monitor.tick()

    assert s2.data_quality.staleness_minutes == 30
    assert s2.data_quality.frozen is True
    assert s2.data_quality.jump_unconfirmed is True
