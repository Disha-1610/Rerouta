"""Journey Monitor stage (code-only, no LLM).

Builds the compact MonitorPacket and emits a validated Facts section.
"""

from dataclasses import dataclass
from datetime import datetime

from rerouta import config
from rerouta.models.enums import (
    DelayTrend,
    EventType,
    Phase,
    Priority,
    RunningStatus,
    Source,
)
from rerouta.models.envelope import (
    ArrivingTrain,
    ConnectionFacts,
    DataQuality,
    DepartingTrain,
    Evidence,
    Facts,
    MonitorEvent,
)
from rerouta.models.journey import Connection, Journey, Leg
from rerouta.models.timeline import DepartingTrainStatus, Snapshot
from rerouta.ports.clock import Clock
from rerouta.ports.train_data import TrainData


@dataclass(frozen=True)
class MonitorDerived:
    delay_change: int | None
    delay_trend: DelayTrend
    staleness_minutes: float | None
    buffer_minutes: int | None
    minutes_to_departure: int | None
    run_date: str


@dataclass(frozen=True)
class MonitorFlags:
    frozen: bool
    jump_unconfirmed: bool
    source_conflict: bool
    platform_changed: bool
    status_changed: bool
    movement_verified: bool


@dataclass(frozen=True)
class MonitorPacket:
    connection: ConnectionFacts
    current: Snapshot
    previous: Snapshot | None
    departing_status: DepartingTrainStatus | None
    derived: MonitorDerived
    flags: MonitorFlags
    phase: Phase
    missing_fields: tuple[str, ...]


class JourneyMonitor:
    """Stateful monitor for one connection pair. Keeps only the last snapshot and history."""

    def __init__(
        self,
        *,
        journey: Journey,
        train_data: TrainData,
        clock: Clock,
        departing_status: DepartingTrainStatus | None,
        connection_index: int = 0,
    ) -> None:
        self._journey = journey
        self._train_data = train_data
        self._clock = clock
        self._departing_status = departing_status
        self._connection: Connection = journey.connections[connection_index]
        self._arriving_leg: Leg = journey.leg(self._connection.arriving_leg)
        self._departing_leg: Leg = journey.leg(self._connection.departing_leg)

        self._last_snapshot: Snapshot | None = None
        self._delay_history: list[int] = []
        self._last_event_summary: str | None = None

    @property
    def last_snapshot(self) -> Snapshot | None:
        return self._last_snapshot

    @property
    def last_event_summary(self) -> str | None:
        return self._last_event_summary

    def reset(self) -> None:
        """Clear monitor state so replay can restart from snapshot 1."""
        self._last_snapshot = None
        self._delay_history.clear()
        self._last_event_summary = None

    def tick(self) -> Facts:
        """Poll TrainData at clock.now(), build the packet, and emit Facts."""
        now = self._clock.now()
        snapshot = self._train_data.get_train_status(
            self._arriving_leg.train_no,
            self._arriving_leg.run_start_date,
            now,
        )
        if snapshot is None:
            return self._build_blackout_facts(now)

        is_duplicate = self._last_snapshot is not None and snapshot == self._last_snapshot
        previous = self._last_snapshot
        packet = self._build_packet(
            now=now,
            current=snapshot,
            previous=previous,
            is_duplicate=is_duplicate,
        )

        if is_duplicate:
            events: list[MonitorEvent] = []
            wake_downstream = False
        else:
            events = self._build_events(packet)
            wake_downstream = self._last_snapshot is None or len(events) > 0
            self._last_snapshot = snapshot
            if snapshot.delay_minutes is not None:
                self._delay_history.append(snapshot.delay_minutes)
            self._last_event_summary = ", ".join(event.type.value for event in events) or "INITIAL"

        priority = (
            Priority.HIGH
            if any(event.priority == Priority.HIGH for event in events)
            else Priority.NORMAL
        )
        return self._build_facts(
            now=now,
            packet=packet,
            events=events,
            wake_downstream=wake_downstream,
            priority=priority,
        )

    def _build_packet(
        self,
        *,
        now: datetime,
        current: Snapshot,
        previous: Snapshot | None,
        is_duplicate: bool,
    ) -> MonitorPacket:
        station = self._connection.station
        expected_arrival = (
            current.expected_arrival.get(station) if current.expected_arrival is not None else None
        )
        departing_expected = self._departing_expected_departure(station)

        staleness_minutes = (
            (now - current.fetched_at).total_seconds() / 60
            if current.fetched_at is not None
            else None
        )

        delay_change = _compute_delay_change(current, previous, is_duplicate=is_duplicate)
        delay_trend = _compute_delay_trend(delay_change, has_previous=previous is not None)

        buffer_minutes = (
            int((departing_expected - expected_arrival).total_seconds() // 60)
            if expected_arrival is not None and departing_expected is not None
            else None
        )
        minutes_to_departure = (
            int((departing_expected - now).total_seconds() // 60)
            if departing_expected is not None
            else None
        )

        current_platform = current.platform.get(station) if current.platform is not None else None
        prev_platform = (
            previous.platform.get(station)
            if previous is not None and previous.platform is not None
            else None
        )
        platform_changed = (
            not is_duplicate
            and previous is not None
            and current_platform is not None
            and prev_platform is not None
            and current_platform != prev_platform
        )
        status_changed = (
            not is_duplicate
            and previous is not None
            and current.running_status != previous.running_status
        )
        frozen = (
            previous is not None
            and current.last_station_crossed_at is not None
            and previous.last_station_crossed_at is not None
            and current.last_station_crossed_at == previous.last_station_crossed_at
            and staleness_minutes is not None
            and staleness_minutes > config.FROZEN_STALENESS_MINUTES
        )
        jump_unconfirmed = (
            delay_change is not None
            and abs(delay_change) > config.JUMP_UNCONFIRMED_DELTA_MINUTES
        )

        missing_fields = _collect_missing_fields(
            current=current,
            expected_arrival=expected_arrival,
            current_platform=current_platform,
            departing_status=self._departing_status,
        )
        phase = _determine_phase(current, station=station)

        return MonitorPacket(
            connection=ConnectionFacts(
                station=station,
                min_transfer_minutes=self._connection.min_transfer_minutes,
                boarding_cutoff_minutes=self._connection.boarding_cutoff_minutes,
            ),
            current=current,
            previous=previous,
            departing_status=self._departing_status,
            derived=MonitorDerived(
                delay_change=delay_change,
                delay_trend=delay_trend,
                staleness_minutes=staleness_minutes,
                buffer_minutes=buffer_minutes,
                minutes_to_departure=minutes_to_departure,
                run_date=self._arriving_leg.run_start_date.isoformat(),
            ),
            flags=MonitorFlags(
                frozen=frozen,
                jump_unconfirmed=jump_unconfirmed,
                source_conflict=False,
                platform_changed=platform_changed,
                status_changed=status_changed,
                movement_verified=current.last_station_crossed_at is not None,
            ),
            phase=phase,
            missing_fields=missing_fields,
        )

    def _build_events(self, packet: MonitorPacket) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        station = self._connection.station
        current = packet.current
        previous = packet.previous

        expected_arrival = (
            current.expected_arrival.get(station) if current.expected_arrival is not None else None
        )
        if expected_arrival is None:
            events.append(
                MonitorEvent(
                    type=EventType.DATA_GAP,
                    priority=Priority.HIGH,
                    evidence=[Evidence(field="arriving_train.expected_arrival", value=None)],
                    reason="Expected arrival at the transfer station is unknown.",
                )
            )
        if self._departing_status is None:
            events.append(
                MonitorEvent(
                    type=EventType.DATA_GAP,
                    priority=Priority.NORMAL,
                    evidence=[Evidence(field="departing_train", value=None)],
                    reason="Departing train status is unavailable.",
                )
            )

        if previous is None:
            return events

        if packet.flags.status_changed:
            events.append(
                MonitorEvent(
                    type=EventType.STATUS_CHANGE,
                    priority=Priority.HIGH,
                    evidence=[
                        Evidence(
                            field="arriving_train.running_status",
                            value=current.running_status.value,
                        )
                    ],
                    reason=f"Arriving train status changed to {current.running_status.value}.",
                )
            )

        if (
            packet.derived.delay_change is not None
            and abs(packet.derived.delay_change) >= config.DELAY_CHANGE_MIN_MINUTES
        ):
            events.append(
                MonitorEvent(
                    type=EventType.DELAY_CHANGE,
                    priority=Priority.NORMAL,
                    evidence=[
                        Evidence(
                            field="arriving_train.delay_minutes",
                            value=current.delay_minutes,
                        )
                    ],
                    reason=(
                        f"Delay changed by {packet.derived.delay_change:+d} minutes "
                        f"to {current.delay_minutes} minutes."
                    ),
                )
            )

        if packet.flags.platform_changed:
            new_platform = current.platform.get(station) if current.platform is not None else None
            events.append(
                MonitorEvent(
                    type=EventType.PLATFORM_CHANGE,
                    priority=Priority.NORMAL,
                    evidence=[Evidence(field="arriving_train.platform", value=new_platform)],
                    reason=f"Arrival platform at {station} changed to {new_platform}.",
                )
            )

        departing_expected = self._departing_expected_departure(station)
        prev_expected = (
            previous.expected_arrival.get(station)
            if previous.expected_arrival is not None
            else None
        )
        crossed_now = (
            expected_arrival is not None
            and departing_expected is not None
            and expected_arrival > departing_expected
        )
        crossed_before = (
            prev_expected is not None
            and departing_expected is not None
            and prev_expected > departing_expected
        )
        if crossed_now and not crossed_before:
            events.append(
                MonitorEvent(
                    type=EventType.BUFFER_CROSSED,
                    priority=Priority.HIGH,
                    evidence=[
                        Evidence(
                            field="arriving_train.delay_minutes",
                            value=current.delay_minutes,
                        ),
                        Evidence(
                            field="arriving_train.expected_arrival",
                            value=expected_arrival.isoformat(timespec="seconds"),
                        ),
                    ],
                    reason="Expected arrival is after the departing train's scheduled departure.",
                )
            )

        return events

    def _build_facts(
        self,
        *,
        now: datetime,
        packet: MonitorPacket,
        events: list[MonitorEvent],
        wake_downstream: bool,
        priority: Priority,
    ) -> Facts:
        station = self._connection.station
        current = packet.current
        expected_arrival = (
            current.expected_arrival.get(station) if current.expected_arrival is not None else None
        )
        arrival_is_actual = (
            current.running_status == RunningStatus.TERMINATED and current.last_station == station
        )

        history_parts = " -> ".join(str(delay) for delay in self._delay_history)
        trend_label = packet.derived.delay_trend.value.lower()
        history_summary = (
            f"delay: {history_parts}, trend: {trend_label}"
            if history_parts
            else f"delay: unknown, trend: {trend_label}"
        )

        return Facts(
            schema_version="1.0",
            journey_id=self._journey.journey_id,
            connection_id=self._connection.connection_id,
            emitted_at=now,
            phase=packet.phase,
            wake_downstream=wake_downstream,
            priority=priority,
            arriving_train=ArrivingTrain(
                train_no=current.train_no,
                run_start_date=current.run_start_date,
                running_status=current.running_status,
                delay_minutes=current.delay_minutes,
                delay_trend=packet.derived.delay_trend,
                last_station=current.last_station,
                last_station_crossed_at=current.last_station_crossed_at,
                scheduled_arrival=self._arriving_leg.scheduled_arrival,
                expected_arrival=expected_arrival,
                arrival_is_actual=arrival_is_actual,
                platform=current.platform.get(station) if current.platform is not None else None,
                platform_confirmed=current.platform_confirmed,
                platform_changed=packet.flags.platform_changed,
            ),
            departing_train=self._build_departing_train(station),
            connection=packet.connection,
            data_quality=DataQuality(
                source=current.source,
                fetched_at=current.fetched_at,
                staleness_minutes=packet.derived.staleness_minutes,
                frozen=packet.flags.frozen,
                jump_unconfirmed=packet.flags.jump_unconfirmed,
                source_conflict=packet.flags.source_conflict,
                movement_verified=packet.flags.movement_verified,
                missing_fields=list(packet.missing_fields),
            ),
            events=events,
            history_summary=history_summary,
        )

    def _build_blackout_facts(self, now: datetime) -> Facts:
        station = self._connection.station
        return Facts(
            schema_version="1.0",
            journey_id=self._journey.journey_id,
            connection_id=self._connection.connection_id,
            emitted_at=now,
            phase=Phase.RUNNING,
            wake_downstream=True,
            priority=Priority.HIGH,
            arriving_train=ArrivingTrain(
                train_no=self._arriving_leg.train_no,
                run_start_date=self._arriving_leg.run_start_date,
                running_status=RunningStatus.UNKNOWN,
                delay_minutes=None,
                delay_trend=DelayTrend.UNKNOWN,
                last_station=None,
                last_station_crossed_at=None,
                scheduled_arrival=self._arriving_leg.scheduled_arrival,
                expected_arrival=None,
                arrival_is_actual=False,
                platform=None,
                platform_confirmed=None,
                platform_changed=False,
            ),
            departing_train=self._build_departing_train(station),
            connection=ConnectionFacts(
                station=station,
                min_transfer_minutes=self._connection.min_transfer_minutes,
                boarding_cutoff_minutes=self._connection.boarding_cutoff_minutes,
            ),
            data_quality=DataQuality(
                source=Source.SEED,
                fetched_at=None,
                staleness_minutes=None,
                frozen=False,
                jump_unconfirmed=False,
                source_conflict=False,
                movement_verified=False,
                missing_fields=[
                    "expected_arrival",
                    "fetched_at",
                    "platform",
                    "last_station_crossed_at",
                ],
            ),
            events=[
                MonitorEvent(
                    type=EventType.DATA_BLACKOUT,
                    priority=Priority.HIGH,
                    evidence=[Evidence(field="arriving_train.expected_arrival", value=None)],
                    reason="No train status snapshot is available for this run.",
                )
            ],
            history_summary="delay: unknown, trend: unknown",
        )

    def _build_departing_train(self, station: str) -> DepartingTrain:
        status = self._departing_status
        if status is None:
            return DepartingTrain(
                train_no=self._departing_leg.train_no,
                run_start_date=self._departing_leg.run_start_date,
                running_status=RunningStatus.UNKNOWN,
                delay_minutes=None,
                scheduled_departure=self._departing_leg.scheduled_departure,
                expected_departure=None,
                platform=None,
                platform_confirmed=None,
            )
        return DepartingTrain(
            train_no=status.train_no,
            run_start_date=status.run_start_date,
            running_status=status.running_status or RunningStatus.RUNNING,
            delay_minutes=status.delay_minutes,
            scheduled_departure=self._departing_leg.scheduled_departure,
            expected_departure=(
                status.expected_departure.get(station)
                if status.expected_departure is not None
                else None
            ),
            platform=status.platform.get(station) if status.platform is not None else None,
            platform_confirmed=status.platform_confirmed,
        )

    def _departing_expected_departure(self, station: str) -> datetime | None:
        if (
            self._departing_status is not None
            and self._departing_status.expected_departure is not None
        ):
            return self._departing_status.expected_departure.get(station)
        return self._departing_leg.scheduled_departure


def _compute_delay_change(
    current: Snapshot,
    previous: Snapshot | None,
    *,
    is_duplicate: bool,
) -> int | None:
    if is_duplicate:
        return 0
    if (
        previous is None
        or current.delay_minutes is None
        or previous.delay_minutes is None
    ):
        return None
    return current.delay_minutes - previous.delay_minutes


def _compute_delay_trend(delay_change: int | None, *, has_previous: bool) -> DelayTrend:
    if not has_previous or delay_change is None:
        return DelayTrend.UNKNOWN
    if delay_change >= config.DELAY_CHANGE_MIN_MINUTES:
        return DelayTrend.GROWING
    if delay_change <= -config.DELAY_CHANGE_MIN_MINUTES:
        return DelayTrend.RECOVERING
    return DelayTrend.STABLE


def _collect_missing_fields(
    *,
    current: Snapshot,
    expected_arrival: datetime | None,
    current_platform: str | None,
    departing_status: DepartingTrainStatus | None,
) -> tuple[str, ...]:
    missing: list[str] = []
    if expected_arrival is None:
        missing.append("expected_arrival")
    if current.fetched_at is None:
        missing.append("fetched_at")
    if current_platform is None or current.platform_confirmed is None:
        missing.append("platform")
    if current.last_station_crossed_at is None:
        missing.append("last_station_crossed_at")
    if departing_status is None:
        missing.append("departing_train_status")
    return tuple(missing)


def _determine_phase(current: Snapshot, *, station: str) -> Phase:
    if current.running_status == RunningStatus.NOT_STARTED:
        return Phase.PRE_START
    if current.running_status in {
        RunningStatus.CANCELLED,
        RunningStatus.DIVERTED,
        RunningStatus.SHORT_TERMINATED,
    }:
        return Phase.INVALID
    if current.running_status == RunningStatus.TERMINATED and current.last_station == station:
        return Phase.TRANSFER
    return Phase.RUNNING
