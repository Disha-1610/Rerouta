"""Schema samples for startup tests.

Snapshot 1 uses the delay from AGENTS.md (0 minutes, ETA 12:10). That overrides
the 10-minute delay in Input_JourneyMonitorAgent.md. The other fields match that doc.
"""

from copy import deepcopy
from typing import Any


def journey() -> dict[str, Any]:
    return {
        "journey_id": "J-001",
        "passenger": {"name": "Demo Passenger", "pnr": "1234567890"},
        "legs": [
            {
                "leg_id": "L1",
                "train_no": "12000",
                "run_start_date": "2026-12-20",
                "train_name": "Sample Express A",
                "from_station": "BBS",
                "to_station": "HWH",
                "scheduled_departure": "2026-12-20T06:00:00+05:30",
                "scheduled_arrival": "2026-12-20T12:10:00+05:30",
            },
            {
                "leg_id": "L2",
                "train_no": "12001",
                "run_start_date": "2026-12-20",
                "train_name": "Sample Express B",
                "from_station": "HWH",
                "to_station": "NDLS",
                "scheduled_departure": "2026-12-20T13:00:00+05:30",
                "scheduled_arrival": "2026-12-21T05:00:00+05:30",
            },
        ],
        "connections": [
            {
                "connection_id": "C1",
                "arriving_leg": "L1",
                "departing_leg": "L2",
                "station": "HWH",
                "min_transfer_minutes": 30,
                "boarding_cutoff_minutes": 5,
            }
        ],
    }


def _snapshot(
    *,
    sim_time: str,
    fetched_at: str,
    delay_minutes: int | None,
    expected_arrival: str | None,
    platform: str | None,
    platform_confirmed: bool | None,
    last_station: str,
    last_station_crossed_at: str,
    next_stoppage: str,
    run_start_date: str = "2026-12-20",
) -> dict[str, Any]:
    return {
        "sim_time": sim_time,
        "train_no": "12000",
        "run_start_date": run_start_date,
        "fetched_at": fetched_at,
        "source": "seed",
        "running_status": "RUNNING",
        "last_station": last_station,
        "last_station_crossed_at": last_station_crossed_at,
        "delay_minutes": delay_minutes,
        "next_stoppage": next_stoppage,
        "expected_arrival": None if expected_arrival is None else {"HWH": expected_arrival},
        "platform": None if platform is None else {"HWH": platform},
        "platform_confirmed": platform_confirmed,
    }


def timeline() -> dict[str, Any]:
    return {
        "journey_id": "J-001",
        "snapshots": [
            _snapshot(
                sim_time="2026-12-20T08:00:00+05:30",
                fetched_at="2026-12-20T07:59:30+05:30",
                delay_minutes=0,
                expected_arrival="2026-12-20T12:10:00+05:30",
                platform="9",
                platform_confirmed=False,
                last_station="BLS",
                last_station_crossed_at="2026-12-20T07:50:00+05:30",
                next_stoppage="KGP",
            ),
            _snapshot(
                sim_time="2026-12-20T09:30:00+05:30",
                fetched_at="2026-12-20T09:29:45+05:30",
                delay_minutes=35,
                expected_arrival="2026-12-20T12:45:00+05:30",
                platform="14",
                platform_confirmed=True,
                last_station="BLS",
                last_station_crossed_at="2026-12-20T09:15:00+05:30",
                next_stoppage="KGP",
            ),
            _snapshot(
                sim_time="2026-12-20T10:30:00+05:30",
                fetched_at="2026-12-20T10:05:00+05:30",
                delay_minutes=65,
                expected_arrival="2026-12-20T13:15:00+05:30",
                platform="14",
                platform_confirmed=True,
                last_station="KGP",
                last_station_crossed_at="2026-12-20T10:00:00+05:30",
                next_stoppage="HWH",
            ),
        ],
        "departing_train_status": {
            "train_no": "12001",
            "run_start_date": "2026-12-20",
            "delay_minutes": 0,
            "expected_departure": {"HWH": "2026-12-20T13:00:00+05:30"},
            "platform": {"HWH": "3"},
            "platform_confirmed": True,
        },
    }


def trap_snapshot() -> dict[str, Any]:
    """Same train number, previous run date, different delay. The monitor must ignore it later."""
    return _snapshot(
        sim_time="2026-12-19T08:00:00+05:30",
        fetched_at="2026-12-19T07:59:00+05:30",
        delay_minutes=120,
        expected_arrival="2026-12-19T14:10:00+05:30",
        platform="1",
        platform_confirmed=False,
        last_station="BLS",
        last_station_crossed_at="2026-12-19T07:40:00+05:30",
        next_stoppage="KGP",
        run_start_date="2026-12-19",
    )


def facts() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "journey_id": "J-001",
        "connection_id": "C1",
        "emitted_at": "2026-12-20T10:30:00+05:30",
        "phase": "RUNNING",
        "wake_downstream": True,
        "priority": "HIGH",
        "arriving_train": {
            "train_no": "12000",
            "run_start_date": "2026-12-20",
            "running_status": "RUNNING",
            "delay_minutes": 65,
            "delay_trend": "GROWING",
            "last_station": "KGP",
            "last_station_crossed_at": "2026-12-20T10:00:00+05:30",
            "scheduled_arrival": "2026-12-20T12:10:00+05:30",
            "expected_arrival": "2026-12-20T13:15:00+05:30",
            "arrival_is_actual": False,
            "platform": "14",
            "platform_confirmed": True,
            "platform_changed": True,
        },
        "departing_train": {
            "train_no": "12001",
            "run_start_date": "2026-12-20",
            "running_status": "RUNNING",
            "delay_minutes": 0,
            "scheduled_departure": "2026-12-20T13:00:00+05:30",
            "expected_departure": "2026-12-20T13:00:00+05:30",
            "platform": "3",
            "platform_confirmed": True,
        },
        "connection": {
            "station": "HWH",
            "min_transfer_minutes": 30,
            "boarding_cutoff_minutes": 5,
        },
        "data_quality": {
            "source": "ntes",
            "fetched_at": "2026-12-20T10:05:00+05:30",
            "staleness_minutes": 25,
            "frozen": False,
            "jump_unconfirmed": False,
            "source_conflict": False,
            "movement_verified": True,
            "missing_fields": [],
        },
        "events": [
            {
                "type": "BUFFER_CROSSED",
                "priority": "HIGH",
                "evidence": [{"field": "arriving_train.delay_minutes", "value": 65}],
                "reason": "Expected arrival is after the departing train's scheduled departure.",
            }
        ],
        "history_summary": "delay: 0 -> 35 -> 65, trend: growing",
    }


def without(document: dict[str, Any], *path: str | int) -> dict[str, Any]:
    """Return a deep copy with one nested key removed."""
    copied = deepcopy(document)
    cursor: Any = copied
    for key in path[:-1]:
        cursor = cursor[key]
    del cursor[path[-1]]
    return copied
