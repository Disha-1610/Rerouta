"""Static journey file: legs and the connection between them."""

from datetime import date
from typing import Annotated, Self

from pydantic import Field, model_validator

from rerouta.models.base import StrictModel
from rerouta.models.types import IstDateTime, StationCode, TrainNo


class Passenger(StrictModel):
    name: Annotated[str, Field(min_length=1)]
    pnr: Annotated[str, Field(min_length=1)]


class Leg(StrictModel):
    leg_id: Annotated[str, Field(min_length=1)]
    train_no: TrainNo
    run_start_date: date
    train_name: Annotated[str, Field(min_length=1)]
    from_station: StationCode
    to_station: StationCode
    scheduled_departure: IstDateTime
    scheduled_arrival: IstDateTime

    @model_validator(mode="after")
    def arrival_after_departure(self) -> Self:
        if self.scheduled_arrival <= self.scheduled_departure:
            raise ValueError("scheduled_arrival must be after scheduled_departure")
        return self


class Connection(StrictModel):
    connection_id: Annotated[str, Field(min_length=1)]
    arriving_leg: Annotated[str, Field(min_length=1)]
    departing_leg: Annotated[str, Field(min_length=1)]
    station: StationCode
    min_transfer_minutes: Annotated[int, Field(ge=0)]
    boarding_cutoff_minutes: Annotated[int, Field(ge=0)]


class Journey(StrictModel):
    journey_id: Annotated[str, Field(min_length=1)]
    passenger: Passenger
    legs: Annotated[list[Leg], Field(min_length=1)]
    connections: Annotated[list[Connection], Field(min_length=1)]

    @model_validator(mode="after")
    def legs_resolve(self) -> Self:
        leg_ids = [leg.leg_id for leg in self.legs]
        if len(leg_ids) != len(set(leg_ids)):
            raise ValueError("duplicate leg_id")
        known = set(leg_ids)
        connection_ids = [item.connection_id for item in self.connections]
        if len(connection_ids) != len(set(connection_ids)):
            raise ValueError("duplicate connection_id")
        for item in self.connections:
            missing = [
                leg_id for leg_id in (item.arriving_leg, item.departing_leg) if leg_id not in known
            ]
            if missing:
                joined = ", ".join(missing)
                raise ValueError(
                    f"connection {item.connection_id} references a missing leg: {joined}"
                )
            if item.arriving_leg == item.departing_leg:
                raise ValueError(f"connection {item.connection_id} must use two different legs")
        return self

    def leg(self, leg_id: str) -> Leg:
        for item in self.legs:
            if item.leg_id == leg_id:
                return item
        raise KeyError(leg_id)
