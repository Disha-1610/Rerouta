"""One envelope. Each stage adds a section and does not edit earlier ones."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from rerouta.models.base import StrictModel
from rerouta.models.enums import (
    ConfidenceLevel,
    DelayTrend,
    EventType,
    OptionType,
    Phase,
    Priority,
    RecoveryMode,
    RecoveryStatus,
    RiskLevel,
    RunningStatus,
    Source,
    Urgency,
)
from rerouta.models.types import IstDateTime, Number, StationCode, TrainNo


class Evidence(StrictModel):
    field: Annotated[str, Field(min_length=1)]
    value: bool | int | float | str | None


class MonitorEvent(StrictModel):
    type: EventType
    priority: Priority
    evidence: list[Evidence]
    reason: Annotated[str, Field(min_length=1)]


class ArrivingTrain(StrictModel):
    train_no: TrainNo
    run_start_date: date
    running_status: RunningStatus
    delay_minutes: int | None
    delay_trend: DelayTrend
    last_station: StationCode | None
    last_station_crossed_at: IstDateTime | None
    scheduled_arrival: IstDateTime
    expected_arrival: IstDateTime | None
    arrival_is_actual: bool
    platform: str | None
    platform_confirmed: bool | None
    platform_changed: bool


class DepartingTrain(StrictModel):
    train_no: TrainNo
    run_start_date: date
    running_status: RunningStatus
    delay_minutes: int | None
    scheduled_departure: IstDateTime
    expected_departure: IstDateTime | None
    platform: str | None
    platform_confirmed: bool | None


class ConnectionFacts(StrictModel):
    station: StationCode
    min_transfer_minutes: Annotated[int, Field(ge=0)]
    boarding_cutoff_minutes: Annotated[int, Field(ge=0)]


class DataQuality(StrictModel):
    source: Source
    fetched_at: IstDateTime | None
    staleness_minutes: Number | None
    frozen: bool
    jump_unconfirmed: bool
    source_conflict: bool
    movement_verified: bool
    missing_fields: list[str]


class Facts(StrictModel):
    schema_version: Annotated[str, Field(pattern=r"^1\.0$")]
    journey_id: Annotated[str, Field(min_length=1)]
    connection_id: Annotated[str, Field(min_length=1)]
    emitted_at: IstDateTime
    phase: Phase
    wake_downstream: bool
    priority: Priority
    arriving_train: ArrivingTrain
    departing_train: DepartingTrain
    connection: ConnectionFacts
    data_quality: DataQuality
    events: list[MonitorEvent]
    history_summary: Annotated[str, Field(min_length=1)]


class Penalty(StrictModel):
    code: Annotated[str, Field(min_length=1)]
    factor: Number


class EtaWindow(StrictModel):
    expected: IstDateTime | None
    sigma_late_min: Number
    sigma_early_min: Number


class Uncertainty(StrictModel):
    can_compute: bool
    confidence: Number | None
    confidence_level: ConfidenceLevel | None
    eta_window: EtaWindow | None
    departing_sigma_min: Number | None
    penalties: list[Penalty]

    @model_validator(mode="after")
    def confidence_in_range(self) -> Self:
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        return self


class Risk(StrictModel):
    risk_level: RiskLevel
    p_miss: Number | None
    slack_minutes: Number | None
    urgency: Urgency
    minutes_until_boarding_closes: Number | None
    stable: bool | None
    reason_codes: list[str]

    @model_validator(mode="after")
    def p_miss_in_range(self) -> Self:
        if self.p_miss is not None and not 0.0 <= self.p_miss <= 1.0:
            raise ValueError("p_miss must be between 0 and 1")
        return self


class RecoveryOption(StrictModel):
    type: OptionType
    id: Annotated[str, Field(min_length=1)]
    departs_at: IstDateTime
    arrives_at: IstDateTime
    price_inr: Annotated[int, Field(ge=0)] | None = None
    margin_minutes: int | None = None
    flags: list[str] = Field(default_factory=list)


class RejectedOption(StrictModel):
    id: Annotated[str, Field(min_length=1)]
    reason_code: Annotated[str, Field(min_length=1)]


class Recovery(StrictModel):
    status: RecoveryStatus
    mode: RecoveryMode | None = None
    committed: bool = False
    primary_option: RecoveryOption | None = None
    alternatives: Annotated[list[RecoveryOption], Field(max_length=2)]
    leave_station_at: IstDateTime | None = None
    confidence_used: ConfidenceLevel | None = None
    traveler_message: Annotated[str, Field(min_length=1)] | None = None
    rationale_codes: list[str]
    missing_fields: list[str]
    rejected_options: list[RejectedOption] = Field(default_factory=list)


class RecoveryGate(StrictModel):
    gate: Literal["OPEN", "CLOSED"]


class Envelope(StrictModel):
    request_id: Annotated[str, Field(min_length=1)] | None = None
    facts: Facts
    uncertainty: Uncertainty | None = None
    risk: Risk | None = None
    recovery: Recovery | RecoveryGate | None = None
