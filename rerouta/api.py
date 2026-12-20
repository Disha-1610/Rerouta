"""HTTP app: FastAPI endpoints, UI view model, and per-tick agent trace."""

import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from datetime import time as dt_time
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from rerouta import config
from rerouta.adapters.seed import SeedClock, UserInputAdapter
from rerouta.models.base import StrictModel
from rerouta.models.enums import ConfidenceLevel, RecoveryStatus, RiskLevel
from rerouta.models.envelope import (
    Envelope,
    Facts,
    Penalty,
    Recovery,
    RecoveryGate,
    Risk,
    Uncertainty,
)
from rerouta.models.timeline import DepartingTrainStatus
from rerouta.models.types import IST_OFFSET, IstDateTime, Number
from rerouta.pipeline import build_demo_pipeline, build_demo_recovery, reset, run_tick
from rerouta.stages.monitor import JourneyMonitor
from rerouta.stages.risk import compute_risk
from rerouta.stages.uncertainty import compute_uncertainty
from rerouta.startup import SeedData, load_seed


class HealthResponse(StrictModel):
    status: Literal["ok"]


class EtaBandView(StrictModel):
    earliest: IstDateTime
    expected: IstDateTime
    latest: IstDateTime


class ChangeView(StrictModel):
    kind: Literal["NONE", "RECOVERY_OPENED", "PLAN_CHANGED", "RECOVERY_CLOSED"]
    details: dict[str, Any] = Field(default_factory=dict)


class StateView(StrictModel):
    eta_band: EtaBandView | None
    boarding_closes_at: IstDateTime | None
    scheduled_departure: IstDateTime
    scheduled_arrival: IstDateTime
    p_miss: Number | None
    risk_level: RiskLevel
    data_age_minutes: Number | None
    confidence_level: ConfidenceLevel | None
    penalties: list[Penalty]
    change: ChangeView


class StateResponse(StrictModel):
    mode: Literal["REPLAY", "CUSTOM"] = "REPLAY"
    tick_index: int
    total_ticks: int
    can_advance: bool
    envelope: Envelope | None
    view: StateView | None
    trace: list["TraceStep"] = Field(default_factory=list)


class RouteOption(StrictModel):
    route_id: str
    label: str
    from_station: str
    connection_station: str
    to_station: str
    arriving_train_no: str
    departing_train_no: str
    default_min_transfer_minutes: int


class RoutesResponse(StrictModel):
    routes: list[RouteOption]


class CustomScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route_id: Annotated[str, Field(min_length=1)]
    train1_scheduled_arrival: dt_time
    train1_delay_minutes: Annotated[int, Field(ge=0, le=1440)]
    connecting_scheduled_departure: dt_time
    platform: str | None = None
    platform_changed: bool = False
    min_transfer_minutes: Annotated[int, Field(ge=0, le=180)] = 15
    data_age_minutes: Annotated[int, Field(ge=0, le=1440)] = 0

    @field_validator("train1_scheduled_arrival", "connecting_scheduled_departure", mode="before")
    @classmethod
    def _parse_hhmm(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                raise ValueError("time must not be empty")
            parts = text.split(":")
            if len(parts) not in {2, 3}:
                raise ValueError("time must be in HH:MM or HH:MM:SS format")
        return value


class _RateLimiter:
    """Simple per-IP sliding-window rate limiter."""

    def __init__(self, max_requests: int = 10, window_seconds: float = 60.0) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> bool:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self._window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self._max_requests:
            return False
        bucket.append(now)
        return True


class TraceStep(StrictModel):
    tick: int
    agent: Literal["Monitor", "Uncertainty", "Risk", "Recovery"]
    action: str
    status: str
    summary: str
    duration_ms: Number
    details: dict[str, Any] = Field(default_factory=dict)


class TraceResponse(StrictModel):
    tick: int
    steps: list[TraceStep]


def _build_view(envelope: Envelope, previous: Envelope | None) -> StateView:
    facts = envelope.facts
    uncertainty = envelope.uncertainty
    risk = envelope.risk

    eta_band: EtaBandView | None = None
    if (
        uncertainty is not None
        and uncertainty.eta_window is not None
        and uncertainty.eta_window.expected is not None
    ):
        expected = uncertainty.eta_window.expected
        eta_band = EtaBandView(
            earliest=expected - timedelta(minutes=uncertainty.eta_window.sigma_early_min),
            expected=expected,
            latest=expected + timedelta(minutes=uncertainty.eta_window.sigma_late_min),
        )

    boarding_closes_at = (
        facts.departing_train.expected_departure
        - timedelta(minutes=facts.connection.boarding_cutoff_minutes)
        if facts.departing_train.expected_departure is not None
        else None
    )

    change = _compute_change(envelope, previous)
    return StateView(
        eta_band=eta_band,
        boarding_closes_at=boarding_closes_at,
        scheduled_departure=facts.departing_train.scheduled_departure,
        scheduled_arrival=facts.arriving_train.scheduled_arrival,
        p_miss=risk.p_miss if risk is not None else None,
        risk_level=risk.risk_level if risk is not None else RiskLevel.UNKNOWN,
        data_age_minutes=facts.data_quality.staleness_minutes,
        confidence_level=uncertainty.confidence_level if uncertainty is not None else None,
        penalties=list(uncertainty.penalties) if uncertainty is not None else [],
        change=change,
    )


def _compute_change(envelope: Envelope, previous: Envelope | None) -> ChangeView:
    if previous is None:
        return ChangeView(kind="NONE", details={})

    prev_open = isinstance(previous.recovery, Recovery)
    curr_open = isinstance(envelope.recovery, Recovery)

    curr_risk = envelope.risk
    curr_primary = (
        envelope.recovery.primary_option.id
        if isinstance(envelope.recovery, Recovery) and envelope.recovery.primary_option is not None
        else None
    )
    prev_primary = (
        previous.recovery.primary_option.id
        if isinstance(previous.recovery, Recovery) and previous.recovery.primary_option is not None
        else None
    )
    rejected = (
        [item.model_dump(mode="json") for item in envelope.recovery.rejected_options]
        if isinstance(envelope.recovery, Recovery)
        else []
    )
    details: dict[str, Any] = {
        "risk_level": curr_risk.risk_level.value if curr_risk is not None else None,
        "p_miss": curr_risk.p_miss if curr_risk is not None else None,
        "primary_option_id": curr_primary,
        "previous_primary_option_id": prev_primary,
        "rejected_options": rejected,
    }

    if not prev_open and curr_open:
        return ChangeView(kind="RECOVERY_OPENED", details=details)
    if prev_open and not curr_open:
        return ChangeView(kind="RECOVERY_CLOSED", details=details)
    if curr_open and prev_open and curr_primary != prev_primary:
        return ChangeView(kind="PLAN_CHANGED", details=details)
    return ChangeView(kind="NONE", details=details)


def _build_trace(
    *,
    tick: int,
    envelope: Envelope,
    total_duration_ms: float,
    recovery_trace: dict[str, Any] | None,
) -> list[TraceStep]:
    facts = envelope.facts
    uncertainty = envelope.uncertainty
    risk = envelope.risk
    recovery = envelope.recovery

    age = facts.data_quality.staleness_minutes
    delay = facts.arriving_train.delay_minutes
    age_text = f"{age:g} min old" if age is not None else "unknown age"
    delay_text = f"{delay} min" if delay is not None else "unknown"

    steps: list[TraceStep] = [
        TraceStep(
            tick=tick,
            agent="Monitor",
            action="poll_and_detect",
            status="OK",
            summary=f"Delay is {delay_text}, data is {age_text}.",
            duration_ms=round(total_duration_ms * 0.2, 2),
            details={
                "delay_minutes": delay,
                "staleness_minutes": age,
                "platform_changed": facts.arriving_train.platform_changed,
                "events": [e.type.value for e in facts.events],
            },
        ),
        TraceStep(
            tick=tick,
            agent="Uncertainty",
            action="compute_eta_window",
            status="OK" if (uncertainty and uncertainty.can_compute) else "SKIPPED",
            summary=(
                f"Confidence is {uncertainty.confidence_level.value} ({uncertainty.confidence})."
                if uncertainty and uncertainty.can_compute and uncertainty.confidence_level
                else "Cannot compute uncertainty window."
            ),
            duration_ms=round(total_duration_ms * 0.1, 2),
            details={
                "confidence": uncertainty.confidence if uncertainty else None,
                "confidence_level": (
                    uncertainty.confidence_level.value
                    if uncertainty and uncertainty.confidence_level
                    else None
                ),
                "sigma_late_min": (
                    uncertainty.eta_window.sigma_late_min
                    if uncertainty and uncertainty.eta_window
                    else None
                ),
                "sigma_early_min": (
                    uncertainty.eta_window.sigma_early_min
                    if uncertainty and uncertainty.eta_window
                    else None
                ),
            },
        ),
        TraceStep(
            tick=tick,
            agent="Risk",
            action="assess_connection_risk",
            status="OK",
            summary=(
                f"Risk is {risk.risk_level.value} "
                f"(p_miss {risk.p_miss}, urgency {risk.urgency.value})."
                if risk is not None
                else "Risk not computed."
            ),
            duration_ms=round(total_duration_ms * 0.1, 2),
            details={
                "risk_level": risk.risk_level.value if risk else None,
                "p_miss": risk.p_miss if risk else None,
                "slack_minutes": risk.slack_minutes if risk else None,
                "urgency": risk.urgency.value if risk else None,
            },
        ),
    ]

    if isinstance(recovery, RecoveryGate) or recovery is None:
        urgency_val = risk.urgency.value if risk else "NONE"
        steps.append(
            TraceStep(
                tick=tick,
                agent="Recovery",
                action="check_gate",
                status="CLOSED",
                summary=f"Recovery gate closed (urgency {urgency_val}).",
                duration_ms=0.0,
                details={"gate": "CLOSED", "urgency": urgency_val},
            )
        )
        return steps

    urgency_val = risk.urgency.value if risk else "UNKNOWN"
    steps.append(
        TraceStep(
            tick=tick,
            agent="Recovery",
            action="check_gate",
            status="OPEN",
            summary=f"Recovery gate opened (urgency {urgency_val}).",
            duration_ms=0.0,
            details={"gate": "OPEN", "urgency": urgency_val},
        )
    )

    rejected = (
        recovery_trace.get("rejected", [])
        if recovery_trace is not None
        else [r.model_dump(mode="json") for r in recovery.rejected_options]
    )
    survivors = recovery_trace.get("survivors", []) if recovery_trace is not None else []
    steps.append(
        TraceStep(
            tick=tick,
            agent="Recovery",
            action="filter_candidates",
            status="OK",
            summary=(
                f"Kept {len(survivors)} candidate(s), rejected {len(rejected)}."
            ),
            duration_ms=round(total_duration_ms * 0.1, 2),
            details={"survivors": survivors, "rejected": rejected},
        )
    )

    llm_calls = recovery_trace.get("llm_calls", []) if recovery_trace is not None else []
    provider = recovery_trace.get("provider", "fake") if recovery_trace is not None else "fake"
    for call in llm_calls:
        call_error = call.get("validation_error")
        steps.append(
            TraceStep(
                tick=tick,
                agent="Recovery",
                action="llm_call",
                status="ERROR" if call_error else "OK",
                summary=(
                    f"LLM ({provider}) attempt {call.get('attempt', 1)} "
                    f"{'failed validation' if call_error else 'ranked candidates'}."
                ),
                duration_ms=float(call.get("latency_ms") or 0.0),
                details={"provider": provider, **call},
            )
        )
        steps.append(
            TraceStep(
                tick=tick,
                agent="Recovery",
                action="validate_output",
                status="FAILED" if call_error else "OK",
                summary=call_error or "LLM output passed grounding and schema checks.",
                duration_ms=0.0,
                details={"validation_error": call_error},
            )
        )

    primary_id = recovery.primary_option.id if recovery.primary_option is not None else None
    steps.append(
        TraceStep(
            tick=tick,
            agent="Recovery",
            action="final_output",
            status=recovery.status.value,
            summary=(
                f"Plan ready: primary option {primary_id}."
                if primary_id
                else f"Recovery finished with status {recovery.status.value}."
            ),
            duration_ms=round(total_duration_ms * 0.1, 2),
            details={
                "status": recovery.status.value,
                "primary_option_id": primary_id,
                "committed": recovery.committed,
            },
        )
    )
    return steps


def create_app(
    data_dir: Path | None = None,
    *,
    custom_rate_limit: int = 10,
) -> FastAPI:
    """Load seed data, wire the pipeline, and return the FastAPI app."""
    seed: SeedData = load_seed(data_dir)
    clock, adapter, monitor = build_demo_pipeline(data_dir)
    recovery_agent = build_demo_recovery(data_dir) if seed.alternatives is not None else None
    limiter = _RateLimiter(max_requests=custom_rate_limit, window_seconds=60.0)

    app = FastAPI(title="Rerouta")
    app.state.seed = seed
    app.state.tick_index = 0
    app.state.current_envelope = None
    app.state.current_view = None
    app.state.current_trace = []

    def _current_state(mode: Literal["REPLAY", "CUSTOM"] = "REPLAY") -> StateResponse:
        tick_idx: int = app.state.tick_index
        return StateResponse(
            mode=mode,
            tick_index=tick_idx,
            total_ticks=clock.total_ticks,
            can_advance=tick_idx < clock.total_ticks,
            envelope=app.state.current_envelope,
            view=app.state.current_view,
            trace=app.state.current_trace,
        )

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.get("/api/routes", response_model=RoutesResponse)
    def list_routes() -> RoutesResponse:
        conn = seed.journey.connections[0]
        arriving = seed.journey.leg(conn.arriving_leg)
        departing = seed.journey.leg(conn.departing_leg)
        return RoutesResponse(
            routes=[
                RouteOption(
                    route_id=seed.journey.journey_id,
                    label=f"{arriving.from_station} -> {conn.station} -> {departing.to_station}",
                    from_station=arriving.from_station,
                    connection_station=conn.station,
                    to_station=departing.to_station,
                    arriving_train_no=arriving.train_no,
                    departing_train_no=departing.train_no,
                    default_min_transfer_minutes=conn.min_transfer_minutes,
                )
            ]
        )

    @app.get("/api/state", response_model=StateResponse)
    def get_state() -> StateResponse:
        return _current_state("REPLAY")

    @app.post("/api/scenarios/custom", response_model=StateResponse)
    def run_custom_scenario(payload: CustomScenarioRequest, request: Request) -> StateResponse:
        client_ip = request.client.host if request.client is not None else "unknown"
        if not limiter.check(client_ip):
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded (max 10 custom runs per minute). Please wait.",
            )

        if payload.route_id != seed.journey.journey_id:
            raise HTTPException(status_code=422, detail=f"Unknown route_id: {payload.route_id!r}")

        conn = seed.journey.connections[0]
        arriving_leg = seed.journey.leg(conn.arriving_leg)
        departing_leg = seed.journey.leg(conn.departing_leg)
        base_date = arriving_leg.run_start_date

        ist_tz = timezone(IST_OFFSET)
        sched_arrival_dt = datetime.combine(
            base_date, payload.train1_scheduled_arrival, tzinfo=ist_tz
        )
        sched_dep_date = (
            base_date + timedelta(days=1)
            if payload.connecting_scheduled_departure < payload.train1_scheduled_arrival
            else base_date
        )
        sched_departure_dt = datetime.combine(
            sched_dep_date, payload.connecting_scheduled_departure, tzinfo=ist_tz
        )
        # Keep leg1 departure before arrival even if user chooses an early morning arrival
        sched_leg1_dep_dt = sched_arrival_dt - timedelta(hours=6)
        sched_leg2_arr_dt = sched_departure_dt + timedelta(hours=16)

        custom_journey = seed.journey.model_copy(
            update={
                "legs": [
                    arriving_leg.model_copy(
                        update={
                            "scheduled_departure": sched_leg1_dep_dt,
                            "scheduled_arrival": sched_arrival_dt,
                        }
                    ),
                    departing_leg.model_copy(
                        update={
                            "scheduled_departure": sched_departure_dt,
                            "scheduled_arrival": sched_leg2_arr_dt,
                        }
                    ),
                ],
                "connections": [
                    conn.model_copy(update={"min_transfer_minutes": payload.min_transfer_minutes})
                ],
            }
        )
        departing_status = DepartingTrainStatus(
            train_no=departing_leg.train_no,
            run_start_date=departing_leg.run_start_date,
            delay_minutes=0,
            expected_departure={conn.station: sched_departure_dt},
            platform=seed.timeline.departing_train_status.platform,
            platform_confirmed=True,
        )
        user_adapter = UserInputAdapter(
            train_no=arriving_leg.train_no,
            run_start_date=base_date,
            station=conn.station,
            scheduled_arrival_time=payload.train1_scheduled_arrival,
            delay_minutes=payload.train1_delay_minutes,
            data_age_minutes=payload.data_age_minutes,
            platform=payload.platform,
        )
        custom_clock = SeedClock([user_adapter.snapshot.sim_time])
        custom_monitor = JourneyMonitor(
            journey=custom_journey,
            train_data=user_adapter,
            clock=custom_clock,
            departing_status=departing_status,
        )

        started = time.monotonic()
        facts = Facts.model_validate(custom_monitor.tick())
        if payload.platform_changed:
            facts = facts.model_copy(
                update={
                    "arriving_train": facts.arriving_train.model_copy(
                        update={"platform_changed": True}
                    )
                }
            )
        uncertainty = Uncertainty.model_validate(compute_uncertainty(facts, config))
        risk = Risk.model_validate(compute_risk(facts, uncertainty, config))

        request_id = (
            f"CUSTOM:{facts.journey_id}:{facts.connection_id}:"
            f"{int(time.time() * 1000)}"
        )
        preliminary = Envelope.model_validate(
            {
                "request_id": request_id,
                "facts": facts,
                "uncertainty": uncertainty,
                "risk": risk,
                "recovery": RecoveryGate(gate="CLOSED"),
            }
        )

        recovery_trace: dict[str, Any] | None = None
        if risk.risk_level == RiskLevel.SAFE:
            recovery_section: Recovery | RecoveryGate = RecoveryGate(gate="CLOSED")
        elif recovery_agent is None:
            recovery_section = RecoveryGate(gate="CLOSED")
        else:
            try:
                raw_recovery = recovery_agent.run(preliminary, config)
                recovery_section = (
                    Recovery.model_validate(raw_recovery)
                    if isinstance(raw_recovery, Recovery)
                    else RecoveryGate.model_validate(raw_recovery)
                )
                recovery_trace = recovery_agent.last_run_trace
            except Exception:
                recovery_section = Recovery(
                    status=RecoveryStatus.ESCALATE,
                    mode=None,
                    committed=False,
                    primary_option=None,
                    alternatives=[],
                    leave_station_at=None,
                    confidence_used=uncertainty.confidence_level,
                    traveler_message=(
                        "Recovery suggestions unavailable right now. "
                        "Risk assessment completed above."
                    ),
                    rationale_codes=["RECOVERY_UNAVAILABLE"],
                    missing_fields=[],
                    rejected_options=[],
                )

        envelope = Envelope.model_validate(
            {
                "request_id": request_id,
                "facts": facts,
                "uncertainty": uncertainty,
                "risk": risk,
                "recovery": recovery_section,
            }
        )
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        view = _build_view(envelope, None)
        trace = _build_trace(
            tick=1,
            envelope=envelope,
            total_duration_ms=duration_ms,
            recovery_trace=recovery_trace,
        )
        return StateResponse(
            mode="CUSTOM",
            tick_index=1,
            total_ticks=1,
            can_advance=False,
            envelope=envelope,
            view=view,
            trace=trace,
        )

    @app.post("/api/simulate-next", response_model=StateResponse)
    def simulate_next() -> StateResponse:
        if app.state.tick_index >= clock.total_ticks:
            raise HTTPException(
                status_code=409,
                detail="No more snapshots to simulate. Call POST /api/reset to restart.",
            )

        if app.state.tick_index > 0:
            clock.advance()

        started = time.monotonic()
        previous: Envelope | None = app.state.current_envelope
        envelope = run_tick(clock, adapter, monitor, config, recovery_agent=recovery_agent)
        duration_ms = round((time.monotonic() - started) * 1000, 2)

        app.state.tick_index += 1
        app.state.current_envelope = envelope
        app.state.current_view = _build_view(envelope, previous)
        app.state.current_trace = _build_trace(
            tick=app.state.tick_index,
            envelope=envelope,
            total_duration_ms=duration_ms,
            recovery_trace=recovery_agent.last_run_trace if recovery_agent is not None else None,
        )
        return _current_state()

    @app.post("/api/reset", response_model=StateResponse)
    def reset_demo() -> StateResponse:
        reset(clock, monitor, recovery_agent=recovery_agent)
        app.state.tick_index = 0
        app.state.current_envelope = None
        app.state.current_view = None
        app.state.current_trace = []
        return _current_state()

    @app.get("/api/trace", response_model=TraceResponse)
    def get_trace() -> TraceResponse:
        return TraceResponse(tick=app.state.tick_index, steps=app.state.current_trace)

    ui_dir = Path(__file__).resolve().parent / "ui"
    if ui_dir.is_dir():
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")

    return app
