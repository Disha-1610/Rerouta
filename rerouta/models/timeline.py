"""Replay file: status snapshots plus the connecting train's status."""

from datetime import date
from typing import Annotated, Self

from pydantic import Field, model_validator

from rerouta.models.base import StrictModel
from rerouta.models.enums import RunningStatus, Source
from rerouta.models.types import IstDateTime, StationCode, TrainNo, require_station_keys


class Snapshot(StrictModel):
    sim_time: IstDateTime
    train_no: TrainNo
    run_start_date: date
    fetched_at: IstDateTime | None
    source: Source
    running_status: RunningStatus
    last_station: StationCode | None
    last_station_crossed_at: IstDateTime | None
    delay_minutes: int | None
    next_stoppage: StationCode | None
    expected_arrival: dict[StationCode, IstDateTime] | None
    platform: dict[StationCode, str] | None
    platform_confirmed: bool | None

    @model_validator(mode="after")
    def station_maps(self) -> Self:
        require_station_keys(self.expected_arrival, "expected_arrival")
        require_station_keys(self.platform, "platform")
        return self


class DepartingTrainStatus(StrictModel):
    train_no: TrainNo
    run_start_date: date
    delay_minutes: int | None
    expected_departure: dict[StationCode, IstDateTime] | None
    platform: dict[StationCode, str] | None
    platform_confirmed: bool | None
    running_status: RunningStatus | None = None

    @model_validator(mode="after")
    def station_maps(self) -> Self:
        require_station_keys(self.expected_departure, "expected_departure")
        require_station_keys(self.platform, "platform")
        return self


class Timeline(StrictModel):
    journey_id: Annotated[str, Field(min_length=1)]
    snapshots: Annotated[list[Snapshot], Field(min_length=1)]
    departing_train_status: DepartingTrainStatus
