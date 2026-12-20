"""Pydantic models for recovery alternatives (trains, buses, cabs)."""

from typing import Annotated, Self

from pydantic import ConfigDict, Field, model_validator

from rerouta.models.base import StrictModel
from rerouta.models.enums import OptionType
from rerouta.models.types import IstDateTime, Number, StationCode


class AlternativeOption(StrictModel):
    model_config = ConfigDict(strict=True, extra="forbid", populate_by_name=True)

    id: Annotated[str, Field(min_length=1)]
    type: OptionType
    from_station: StationCode = Field(alias="from")
    to: StationCode
    departs_at: IstDateTime
    arrives_at: IstDateTime
    price_inr: Annotated[int, Field(ge=0)]
    seats_available: Annotated[int, Field(ge=0)]
    reliability: Number
    onward_train_id: Annotated[str, Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def validate_times_and_reliability(self) -> Self:
        if self.arrives_at <= self.departs_at:
            raise ValueError("arrives_at must be after departs_at")
        if not 0.0 <= self.reliability <= 1.0:
            raise ValueError("reliability must be between 0 and 1")
        return self


class AlternativesCatalog(StrictModel):
    note: Annotated[str, Field(min_length=1)]
    options: Annotated[list[AlternativeOption], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = [opt.id for opt in self.options]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate alternative option id")
        return self
