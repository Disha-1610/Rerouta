from datetime import date, datetime, timedelta, timezone

import pytest
from rerouta import config
from rerouta.adapters.seed import SeedAdapter, SeedClock
from rerouta.api import create_app
from rerouta.startup import load_seed

IST = timezone(timedelta(hours=5, minutes=30))


def test_create_app_starts_with_default_seed_data() -> None:
    app = create_app()

    assert app.state.seed.journey.journey_id == "J-001"
    assert len(app.state.seed.timeline.snapshots) == 4


def test_seed_adapter_returns_snapshots_1_2_3_in_order_via_clock() -> None:
    seed = load_seed()
    adapter = SeedAdapter(seed.timeline)
    clock = SeedClock.from_timeline(
        seed.timeline,
        train_no=config.ARRIVING_TRAIN_NO,
        run_start_date=config.RUN_START_DATE,
    )

    snap1 = adapter.get_train_status(
        config.ARRIVING_TRAIN_NO,
        config.RUN_START_DATE,
        clock.now(),
    )
    assert snap1 is not None
    assert snap1.delay_minutes == 0
    assert snap1.expected_arrival == {"HWH": datetime(2026, 12, 20, 12, 10, tzinfo=IST)}
    assert clock.has_next is True

    clock.advance()
    snap2 = adapter.get_train_status(
        config.ARRIVING_TRAIN_NO,
        config.RUN_START_DATE,
        clock.now(),
    )
    assert snap2 is not None
    assert snap2.delay_minutes == 35
    assert snap2.expected_arrival == {"HWH": datetime(2026, 12, 20, 12, 45, tzinfo=IST)}
    assert clock.has_next is True

    clock.advance()
    snap3 = adapter.get_train_status(
        config.ARRIVING_TRAIN_NO,
        config.RUN_START_DATE,
        clock.now(),
    )
    assert snap3 is not None
    assert snap3.delay_minutes == 65
    assert snap3.expected_arrival == {"HWH": datetime(2026, 12, 20, 13, 15, tzinfo=IST)}
    assert clock.has_next is False

    # Advancing past the end stays on the final snapshot timestamp.
    assert clock.advance() == snap3.sim_time
    assert clock.reset() == snap1.sim_time


def test_trap_snapshot_is_never_returned_for_2026_12_20() -> None:
    seed = load_seed()
    adapter = SeedAdapter(seed.timeline)

    # Even before the first 2026-12-20 snapshot, the 2026-12-19 trap snapshot must not match.
    early = datetime(2026, 12, 20, 7, 0, tzinfo=IST)
    assert adapter.get_train_status("12000", date(2026, 12, 20), early) is None

    # At any time on 2026-12-20, delay 120 from 2026-12-19 is never returned.
    for hour in (8, 9, 10, 11, 12):
        now = datetime(2026, 12, 20, hour, 30, tzinfo=IST)
        snap = adapter.get_train_status("12000", date(2026, 12, 20), now)
        if snap is not None:
            assert snap.run_start_date == date(2026, 12, 20)
            assert snap.delay_minutes != 120


def test_unknown_train_returns_none() -> None:
    seed = load_seed()
    adapter = SeedAdapter(seed.timeline)

    now = datetime(2026, 12, 20, 10, 30, tzinfo=IST)
    assert adapter.get_train_status("99999", date(2026, 12, 20), now) is None
    assert adapter.get_train_status("12001", date(2026, 12, 20), now) is None


def test_seed_clock_has_only_three_steps_and_excludes_trap() -> None:
    seed = load_seed()
    clock = SeedClock.from_timeline(
        seed.timeline,
        train_no=config.ARRIVING_TRAIN_NO,
        run_start_date=config.RUN_START_DATE,
    )

    steps = [clock.now()]
    while clock.has_next:
        steps.append(clock.advance())

    assert len(steps) == 3
    assert all(step.date() == config.RUN_START_DATE for step in steps)


def test_seed_clock_rejects_empty_times() -> None:
    with pytest.raises(ValueError, match="at least one timestamp"):
        SeedClock([])
