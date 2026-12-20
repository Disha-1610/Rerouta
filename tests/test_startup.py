import json
from pathlib import Path

import pytest
from rerouta import config
from rerouta.api import create_app
from rerouta.errors import SeedDataError
from rerouta.startup import load_seed

from tests.payloads import journey, timeline, trap_snapshot, without


def write_seed(directory: Path, journey_payload: dict, timeline_payload: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "journey.json").write_text(json.dumps(journey_payload), encoding="utf-8")
    (directory / "train_status_timeline.json").write_text(
        json.dumps(timeline_payload), encoding="utf-8"
    )


def test_valid_seed_loads_and_the_app_starts(tmp_path: Path) -> None:
    write_seed(tmp_path, journey(), timeline())

    seed = load_seed(tmp_path)
    app = create_app(tmp_path)

    assert seed.journey.journey_id == "J-001"
    assert seed.timeline.snapshots[0].delay_minutes == 0
    assert app.state.seed.journey.connections[0].station == "HWH"


def test_missing_seed_file_fails_startup(tmp_path: Path) -> None:
    with pytest.raises(SeedDataError, match="journey.json"):
        load_seed(tmp_path)
    with pytest.raises(SeedDataError, match="journey.json"):
        create_app(tmp_path)


def test_invalid_json_fails_startup(tmp_path: Path) -> None:
    write_seed(tmp_path, journey(), timeline())
    (tmp_path / "journey.json").write_text("{", encoding="utf-8")
    with pytest.raises(SeedDataError, match="not valid JSON"):
        load_seed(tmp_path)


def test_missing_run_start_date_fails_startup(tmp_path: Path) -> None:
    write_seed(tmp_path, without(journey(), "legs", 0, "run_start_date"), timeline())
    with pytest.raises(SeedDataError, match="run_start_date"):
        create_app(tmp_path)


def test_missing_snapshot_run_start_date_fails_startup(tmp_path: Path) -> None:
    payload = timeline()
    del payload["snapshots"][0]["run_start_date"]
    write_seed(tmp_path, journey(), payload)
    with pytest.raises(SeedDataError, match="run_start_date"):
        load_seed(tmp_path)


def test_wrong_route_fails_startup(tmp_path: Path) -> None:
    payload = journey()
    payload["legs"][0]["to_station"] = "CNB"
    payload["connections"][0]["station"] = "CNB"
    write_seed(tmp_path, payload, timeline())
    with pytest.raises(SeedDataError, match="HWH"):
        load_seed(tmp_path)


def test_trap_snapshot_is_accepted_at_startup(tmp_path: Path) -> None:
    payload = timeline()
    payload["snapshots"].append(trap_snapshot())
    write_seed(tmp_path, journey(), payload)

    seed = load_seed(tmp_path)

    trap = [
        item for item in seed.timeline.snapshots if item.run_start_date.isoformat() == "2026-12-19"
    ]
    assert len(trap) == 1
    assert trap[0].train_no == "12000"
    assert trap[0].delay_minutes == 120


def test_snapshot_for_an_unknown_train_fails_startup(tmp_path: Path) -> None:
    payload = timeline()
    payload["snapshots"][0]["train_no"] = "99999"
    write_seed(tmp_path, journey(), payload)
    with pytest.raises(SeedDataError, match="99999"):
        load_seed(tmp_path)


def test_journey_id_mismatch_fails_startup(tmp_path: Path) -> None:
    payload = timeline()
    payload["journey_id"] = "J-002"
    write_seed(tmp_path, journey(), payload)
    with pytest.raises(SeedDataError, match="journey_id"):
        load_seed(tmp_path)


def test_departing_status_must_match_the_leg(tmp_path: Path) -> None:
    payload = timeline()
    payload["departing_train_status"]["run_start_date"] = "2026-12-19"
    write_seed(tmp_path, journey(), payload)
    with pytest.raises(SeedDataError, match="departing_train_status"):
        load_seed(tmp_path)


def test_config_holds_the_named_guesses() -> None:
    assert config.DEPARTING_SIGMA_MINUTES == 3.0
    assert config.EXTRA_WALK_IF_PLATFORM_CHANGED_MINUTES == 5
    assert config.EXIT_MINUTES == 10
    assert config.SIGMA_PER_MINUTE_TO_ARRIVAL == 0.1
    assert config.SIGMA_PER_STALENESS_MINUTE == 0.5
    assert config.SIGMA_FROZEN_MINUTES == 15
    assert config.PENALTY_FROZEN == 0.6
    assert config.P_MISS_WATCH_MIN == 0.10
    assert config.P_MISS_AT_RISK_MIN == 0.35
    assert config.P_MISS_LIKELY_MISS_ABOVE == 0.70
    assert config.default_data_dir().name == "data"
