"""Load seed JSON. Invalid data raises SeedDataError before the app serves traffic."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from rerouta import config
from rerouta.errors import SeedDataError
from rerouta.models.alternatives import AlternativesCatalog
from rerouta.models.journey import Journey, Leg
from rerouta.models.timeline import Timeline


@dataclass(frozen=True)
class SeedData:
    journey: Journey
    timeline: Timeline
    alternatives: AlternativesCatalog | None = None


def load_seed(data_dir: Path | None = None) -> SeedData:
    directory = data_dir if data_dir is not None else config.default_data_dir()
    journey_path = directory / "journey.json"
    timeline_path = directory / "train_status_timeline.json"
    missing = [path.name for path in (journey_path, timeline_path) if not path.is_file()]
    if missing:
        names = ", ".join(missing)
        raise SeedDataError(f"Missing seed file(s): {names}")

    journey = _read_model(journey_path, Journey)
    timeline = _read_model(timeline_path, Timeline)
    _require_demo_route(journey)
    _require_timeline_matches(journey, timeline)

    alternatives_path = directory / "alternatives.json"
    if data_dir is None and not alternatives_path.is_file():
        raise SeedDataError("Missing seed file(s): alternatives.json")
    alternatives = (
        _read_model(alternatives_path, AlternativesCatalog)
        if alternatives_path.is_file()
        else None
    )
    return SeedData(journey=journey, timeline=timeline, alternatives=alternatives)


def _read_model[T](path: Path, model: type[T]) -> T:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SeedDataError(f"Could not read {path.name}: {exc}") from exc
    try:
        return model.model_validate_json(text)
    except json.JSONDecodeError as exc:
        raise SeedDataError(f"{path.name} is not valid JSON: {exc}") from exc
    except ValidationError as exc:
        if any(err["type"] == "json_invalid" for err in exc.errors()):
            raise SeedDataError(f"{path.name} is not valid JSON: {exc}") from exc
        raise SeedDataError(f"{path.name} failed validation: {exc}") from exc


def _require_demo_route(journey: Journey) -> None:
    if journey.journey_id != config.JOURNEY_ID:
        raise SeedDataError(f"journey_id must be {config.JOURNEY_ID}")
    if len(journey.legs) != 2 or len(journey.connections) != 1:
        raise SeedDataError("Seed must be the one BBS -> HWH -> NDLS journey")

    connection = journey.connections[0]
    if connection.station != config.CONNECTION_STATION:
        raise SeedDataError("connection station must be HWH")

    arriving = journey.leg(connection.arriving_leg)
    departing = journey.leg(connection.departing_leg)
    if not _is_arriving_leg(arriving):
        raise SeedDataError("arriving leg must be train 12000 BBS -> HWH on 2026-12-20")
    if not _is_departing_leg(departing):
        raise SeedDataError("departing leg must be train 12001 HWH -> NDLS on 2026-12-20")


def _is_arriving_leg(leg: Leg) -> bool:
    return (
        leg.train_no == config.ARRIVING_TRAIN_NO
        and leg.run_start_date == config.RUN_START_DATE
        and leg.from_station == config.ARRIVING_FROM
        and leg.to_station == config.CONNECTION_STATION
    )


def _is_departing_leg(leg: Leg) -> bool:
    return (
        leg.train_no == config.DEPARTING_TRAIN_NO
        and leg.run_start_date == config.RUN_START_DATE
        and leg.from_station == config.CONNECTION_STATION
        and leg.to_station == config.DESTINATION
    )


def _require_timeline_matches(journey: Journey, timeline: Timeline) -> None:
    if timeline.journey_id != journey.journey_id:
        raise SeedDataError("timeline journey_id does not match journey.json")

    leg_trains = {leg.train_no for leg in journey.legs}
    for snapshot in timeline.snapshots:
        if snapshot.train_no not in leg_trains:
            raise SeedDataError(f"snapshot train {snapshot.train_no} is not on this journey")

    connection = journey.connections[0]
    departing = journey.leg(connection.departing_leg)
    status = timeline.departing_train_status
    if status.train_no != departing.train_no or status.run_start_date != departing.run_start_date:
        raise SeedDataError("departing_train_status does not match the departing leg")
