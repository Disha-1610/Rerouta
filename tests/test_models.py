import json
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError
from rerouta.models.envelope import Envelope, Risk
from rerouta.models.journey import Journey
from rerouta.models.timeline import Snapshot, Timeline

from tests.payloads import facts, journey, timeline, without


def load[T: BaseModel](model: type[T], payload: object) -> T:
    return model.model_validate_json(json.dumps(payload))


def test_journey_and_timeline_match_the_seed_schema() -> None:
    loaded_journey = load(Journey, journey())
    loaded_timeline = load(Timeline, timeline())

    assert loaded_journey.legs[0].run_start_date.isoformat() == "2026-12-20"
    assert loaded_timeline.snapshots[0].delay_minutes == 0
    assert loaded_timeline.snapshots[0].expected_arrival["HWH"].isoformat() == (
        "2026-12-20T12:10:00+05:30"
    )
    assert loaded_timeline.snapshots[2].delay_minutes == 65
    dumped = loaded_timeline.model_dump(mode="json")
    assert dumped["snapshots"][2]["fetched_at"] == "2026-12-20T10:05:00+05:30"


def test_missing_run_start_date_fails_validation() -> None:
    with pytest.raises(ValidationError, match="run_start_date"):
        load(Journey, without(journey(), "legs", 0, "run_start_date"))


def test_timestamp_must_use_ist_offset() -> None:
    payload = journey()
    payload["legs"][0]["scheduled_arrival"] = "2026-12-20T12:10:00+00:00"
    with pytest.raises(ValidationError, match=r"\+05:30"):
        load(Journey, payload)


def test_empty_string_is_not_a_stand_in_for_unknown_delay() -> None:
    payload = timeline()
    payload["snapshots"][0]["delay_minutes"] = ""
    with pytest.raises(ValidationError, match="delay_minutes"):
        load(Timeline, payload)


def test_null_delay_means_unknown() -> None:
    payload = timeline()
    payload["snapshots"][0]["delay_minutes"] = None
    loaded = load(Timeline, payload)
    assert loaded.snapshots[0].delay_minutes is None


def test_unknown_field_is_rejected() -> None:
    payload = timeline()
    payload["snapshots"][0]["recommendation"] = "wait"
    with pytest.raises(ValidationError, match="recommendation"):
        load(Timeline, payload)


def test_omitted_snapshot_field_fails() -> None:
    payload = timeline()
    del payload["snapshots"][0]["fetched_at"]
    with pytest.raises(ValidationError, match="fetched_at"):
        load(Timeline, payload)


def test_connection_leg_must_exist() -> None:
    payload = journey()
    payload["connections"][0]["departing_leg"] = "L9"
    with pytest.raises(ValidationError, match="L9"):
        load(Journey, payload)


def test_envelope_holds_facts_and_rejects_prose_risk_labels() -> None:
    envelope = load(Envelope, {"facts": facts()})
    assert envelope.uncertainty is None
    assert envelope.risk is None
    dumped = json.loads(envelope.model_dump_json())
    assert dumped["facts"]["emitted_at"] == "2026-12-20T10:30:00+05:30"

    risk = {
        "risk_level": "will miss",
        "p_miss": 0.9,
        "slack_minutes": -50,
        "urgency": "ACT_NOW",
        "minutes_until_boarding_closes": 145,
        "stable": True,
        "reason_codes": ["BUFFER_NEGATIVE"],
    }
    with pytest.raises(ValidationError):
        load(Risk, risk)


def test_p_miss_outside_zero_to_one_fails() -> None:
    risk = {
        "risk_level": "LIKELY_MISS",
        "p_miss": 1.2,
        "slack_minutes": -50,
        "urgency": "ACT_NOW",
        "minutes_until_boarding_closes": 145,
        "stable": True,
        "reason_codes": [],
    }
    with pytest.raises(ValidationError, match="p_miss"):
        load(Risk, risk)


def test_envelope_rejects_fields_outside_the_schema() -> None:
    payload = {"facts": facts(), "recommendation": "take a cab"}
    with pytest.raises(ValidationError, match="recommendation"):
        load(Envelope, payload)


def test_snapshot_json_rejects_a_bare_integer_platform() -> None:
    raw: dict[str, Any] = timeline()
    raw["snapshots"][0]["platform"] = {"HWH": 9}
    with pytest.raises(ValidationError):
        load(Snapshot, raw["snapshots"][0])
