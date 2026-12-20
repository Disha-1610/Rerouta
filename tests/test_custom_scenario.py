from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from rerouta.adapters.seed import UserInputAdapter
from rerouta.api import create_app
from rerouta.models.timeline import Snapshot

IST = timezone(timedelta(hours=5, minutes=30))


def test_user_input_adapter_matches_seed_snapshot_schema() -> None:
    adapter = UserInputAdapter(
        train_no="12000",
        run_start_date=date(2026, 12, 20),
        station="HWH",
        scheduled_arrival_time=time(12, 10),
        delay_minutes=35,
        data_age_minutes=15,
        platform="14",
    )
    snap = adapter.snapshot
    # Round-trip through Snapshot model to confirm exact schema parity with seed JSON
    Snapshot.model_validate_json(snap.model_dump_json())

    assert snap.expected_arrival == {"HWH": datetime(2026, 12, 20, 12, 45, tzinfo=IST)}
    assert snap.platform == {"HWH": "14"}
    assert snap.platform_confirmed is True
    assert snap.sim_time - snap.fetched_at == timedelta(minutes=15)  # type: ignore[operator]

    # Matches only when train_no, run_start_date, and sim_time <= now all match
    assert adapter.get_train_status("12000", date(2026, 12, 20), snap.sim_time) == snap
    assert adapter.get_train_status("12000", date(2026, 12, 19), snap.sim_time) is None
    assert adapter.get_train_status("99999", date(2026, 12, 20), snap.sim_time) is None
    assert (
        adapter.get_train_status(
            "12000", date(2026, 12, 20), snap.sim_time - timedelta(minutes=1)
        )
        is None
    )


def test_routes_endpoint_returns_seeded_route() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/routes")
    assert resp.status_code == 200
    routes = resp.json()["routes"]
    assert len(routes) == 1
    assert routes[0]["route_id"] == "J-001"
    assert routes[0]["label"] == "BBS -> HWH -> NDLS"


@pytest.mark.parametrize(
    "bad_payload",
    [
        {
            "route_id": "J-001",
            "train1_scheduled_arrival": "not-a-time",
            "train1_delay_minutes": 10,
            "connecting_scheduled_departure": "13:00",
        },
        {
            "route_id": "J-001",
            "train1_scheduled_arrival": "12:10",
            "train1_delay_minutes": -5,
            "connecting_scheduled_departure": "13:00",
        },
        {
            "route_id": "J-001",
            "train1_scheduled_arrival": "12:10",
            "train1_delay_minutes": 1500,
            "connecting_scheduled_departure": "13:00",
        },
        {
            "route_id": "J-001",
            "train1_scheduled_arrival": "12:10",
            "train1_delay_minutes": 10,
            "connecting_scheduled_departure": "13:00",
            "data_age_minutes": 2000,
        },
        {
            "route_id": "J-001",
            "train1_scheduled_arrival": "12:10",
            "train1_delay_minutes": 10,
            "connecting_scheduled_departure": "13:00",
            "min_transfer_minutes": 300,
        },
        {
            "route_id": "UNKNOWN-ROUTE",
            "train1_scheduled_arrival": "12:10",
            "train1_delay_minutes": 10,
            "connecting_scheduled_departure": "13:00",
        },
    ],
)
def test_custom_scenario_validation_returns_422(bad_payload: dict) -> None:
    client = TestClient(create_app())
    resp = client.post("/api/scenarios/custom", json=bad_payload)
    assert resp.status_code == 422


def test_custom_scenario_midnight_rollover() -> None:
    client = TestClient(create_app())
    resp = client.post(
        "/api/scenarios/custom",
        json={
            "route_id": "J-001",
            "train1_scheduled_arrival": "23:30",
            "train1_delay_minutes": 90,
            "connecting_scheduled_departure": "00:30",
            "min_transfer_minutes": 15,
            "data_age_minutes": 0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "CUSTOM"
    # 23:30 + 90m -> 01:00 next day; 00:30 < 23:30 -> 00:30 next day
    assert (
        body["envelope"]["facts"]["arriving_train"]["expected_arrival"]
        == "2026-12-21T01:00:00+05:30"
    )
    assert (
        body["envelope"]["facts"]["departing_train"]["scheduled_departure"]
        == "2026-12-21T00:30:00+05:30"
    )
    assert body["envelope"]["risk"]["risk_level"] == "LIKELY_MISS"


def test_recovery_agent_is_not_called_for_safe_case() -> None:
    with patch("rerouta.stages.recovery.agent.RecoveryAgent.run") as mock_run:
        client = TestClient(create_app())
        resp = client.post(
            "/api/scenarios/custom",
            json={
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 0,
                "connecting_scheduled_departure": "13:30",
                "min_transfer_minutes": 15,
                "data_age_minutes": 0,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["envelope"]["risk"]["risk_level"] == "SAFE"
        assert resp.json()["envelope"]["recovery"] == {"gate": "CLOSED"}
        mock_run.assert_not_called()


@pytest.mark.parametrize(
    ("preset_payload", "expected_risk"),
    [
        (
            {
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 0,
                "connecting_scheduled_departure": "13:30",
                "min_transfer_minutes": 15,
                "data_age_minutes": 0,
                "platform": "4",
                "platform_changed": False,
            },
            "SAFE",
        ),
        (
            {
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 5,
                "connecting_scheduled_departure": "13:00",
                "min_transfer_minutes": 15,
                "data_age_minutes": 0,
                "platform": "9",
                "platform_changed": False,
            },
            "SAFE",
        ),
        (
            {
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 45,
                "connecting_scheduled_departure": "13:00",
                "min_transfer_minutes": 20,
                "data_age_minutes": 5,
                "platform": "14",
                "platform_changed": True,
            },
            "LIKELY_MISS",
        ),
        (
            {
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 70,
                "connecting_scheduled_departure": "13:00",
                "min_transfer_minutes": 30,
                "data_age_minutes": 0,
                "platform": "14",
                "platform_changed": False,
            },
            "LIKELY_MISS",
        ),
        (
            {
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 25,
                "connecting_scheduled_departure": "13:00",
                "min_transfer_minutes": 15,
                "data_age_minutes": 60,
                "platform": "9",
                "platform_changed": False,
            },
            "AT_RISK",
        ),
    ],
)
def test_all_five_presets_produce_expected_risk_levels(
    preset_payload: dict, expected_risk: str
) -> None:
    client = TestClient(create_app())
    resp = client.post("/api/scenarios/custom", json=preset_payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "CUSTOM"
    assert body["envelope"]["risk"]["risk_level"] == expected_risk


def test_custom_scenario_rate_limit_returns_429() -> None:
    client = TestClient(create_app(custom_rate_limit=2))
    payload = {
        "route_id": "J-001",
        "train1_scheduled_arrival": "12:10",
        "train1_delay_minutes": 0,
        "connecting_scheduled_departure": "13:30",
    }
    assert client.post("/api/scenarios/custom", json=payload).status_code == 200
    assert client.post("/api/scenarios/custom", json=payload).status_code == 200
    r3 = client.post("/api/scenarios/custom", json=payload)
    assert r3.status_code == 429
    assert "Rate limit exceeded" in r3.json()["detail"]


def test_custom_scenario_handles_recovery_failure_gracefully() -> None:
    with patch(
        "rerouta.stages.recovery.agent.RecoveryAgent.run",
        side_effect=RuntimeError("upstream LLM down"),
    ):
        client = TestClient(create_app())
        resp = client.post(
            "/api/scenarios/custom",
            json={
                "route_id": "J-001",
                "train1_scheduled_arrival": "12:10",
                "train1_delay_minutes": 65,
                "connecting_scheduled_departure": "13:00",
                "min_transfer_minutes": 30,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["envelope"]["risk"]["risk_level"] == "LIKELY_MISS"
        assert body["envelope"]["recovery"]["status"] == "ESCALATE"
        msg = body["envelope"]["recovery"]["traveler_message"]
        assert "Recovery suggestions unavailable" in msg


def test_startup_fails_when_openrouter_key_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_MODEL", "prime-intellect/intellect-4:free")
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        create_app()
