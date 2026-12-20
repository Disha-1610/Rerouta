"""Recovery stage (code-only orchestration + LLM ranking/message)."""

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import boto3

from rerouta import config
from rerouta.models.alternatives import AlternativeOption
from rerouta.models.enums import (
    ConfidenceLevel,
    OptionType,
    RecoveryMode,
    RecoveryStatus,
    Urgency,
)
from rerouta.models.envelope import (
    Envelope,
    Recovery,
    RecoveryGate,
    RecoveryOption,
    RejectedOption,
)
from rerouta.ports.bus import Bus
from rerouta.ports.cab import Cab
from rerouta.ports.llm import LLM
from rerouta.ports.schedule import Schedule

_ALLOWED_LLM_KEYS = frozenset({"ordered_ids", "rationale_codes", "traveler_message"})
_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\b")
_CURRENCY_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+)", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b\d{3,6}\b")


@dataclass(frozen=True)
class _Survivor:
    id: str
    type: OptionType
    departs_at: datetime
    arrives_at: datetime
    price_inr: int
    seats_available: int
    reliability: float
    margin_minutes: int
    flags: tuple[str, ...]

    def to_llm_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type.value,
            "departs_at": self.departs_at.isoformat(timespec="seconds"),
            "arrives_at": self.arrives_at.isoformat(timespec="seconds"),
            "price_inr": self.price_inr,
            "seats_available": self.seats_available,
            "reliability": self.reliability,
            "margin_minutes": self.margin_minutes,
            "flags": list(self.flags),
        }

    def to_recovery_option(self) -> RecoveryOption:
        return RecoveryOption(
            type=self.type,
            id=self.id,
            departs_at=self.departs_at,
            arrives_at=self.arrives_at,
            price_inr=self.price_inr,
            margin_minutes=self.margin_minutes,
            flags=list(self.flags),
        )


class RecoveryAgent:
    """Runs gated recovery with deterministic filtering, grounding, limits, and caching."""

    def __init__(
        self,
        *,
        schedule: Schedule,
        bus: Bus,
        cab: Cab,
        llm: LLM,
        audit_log_path: Path | None = None,
        s3_bucket: str | None = None,
        s3_client: Any = None,
    ) -> None:
        self._schedule = schedule
        self._bus = bus
        self._cab = cab
        self._llm = llm
        self._audit_log_path = audit_log_path
        self._s3_bucket = s3_bucket if s3_bucket is not None else os.environ.get("AUDIT_S3_BUCKET")
        self._s3_client = s3_client
        self._cache: dict[str, Recovery] = {}
        self.trace: list[dict[str, Any]] = []
        self.last_run_trace: dict[str, Any] | None = None

    def reset(self) -> None:
        """Clear cached results and trace for a fresh replay."""
        self._cache.clear()
        self.trace.clear()
        self.last_run_trace = None

    def run(
        self,
        envelope: Envelope,
        cfg: Any = config,
    ) -> Recovery | RecoveryGate:
        """Evaluate gate, validate slice, filter candidates, rank via LLM, and return Recovery."""
        risk = envelope.risk
        if risk is None or risk.urgency not in {Urgency.PREPARE, Urgency.ACT_NOW}:
            return RecoveryGate(gate="CLOSED")

        request_id = envelope.request_id or (
            f"{envelope.facts.journey_id}:{envelope.facts.connection_id}:"
            f"{envelope.facts.emitted_at.isoformat(timespec='seconds')}"
        )
        if request_id in self._cache:
            return self._cache[request_id]

        started_at = time.monotonic()
        input_slice, missing, confidence_used, confidence_defaulted = _extract_slice(envelope)
        if missing:
            result = Recovery(
                status=RecoveryStatus.INPUT_INVALID,
                mode=None,
                committed=False,
                primary_option=None,
                alternatives=[],
                leave_station_at=None,
                confidence_used=confidence_used,
                traveler_message="Required recovery input fields are missing or invalid.",
                rationale_codes=["INPUT_INVALID"],
                missing_fields=missing,
                rejected_options=[],
            )
            self._record_audit(request_id, input_slice, [], [], result)
            self._cache[request_id] = result
            return result

        urgency = risk.urgency
        mode = RecoveryMode.COMMIT if urgency == Urgency.ACT_NOW else RecoveryMode.PREPARE
        expected_arrival = envelope.facts.arriving_train.expected_arrival
        assert expected_arrival is not None
        leave_station_at = expected_arrival + timedelta(minutes=cfg.EXIT_MINUTES)

        input_slice["mode"] = mode.value
        input_slice["confidence_defaulted"] = confidence_defaulted

        raw_options, onward_lookup = self._gather_options(cfg)
        survivors, rejected = _filter_candidates(
            raw_options=raw_options,
            onward_lookup=onward_lookup,
            station=envelope.facts.connection.station,
            leave_station_at=leave_station_at,
            cfg=cfg,
        )
        top_survivors = sorted(
            survivors,
            key=lambda item: (item.arrives_at, item.price_inr),
        )[: cfg.MAX_RECOVERY_CANDIDATES]

        if not top_survivors:
            result = Recovery(
                status=RecoveryStatus.NO_OPTION,
                mode=mode,
                committed=False,
                primary_option=None,
                alternatives=[],
                leave_station_at=leave_station_at,
                confidence_used=confidence_used,
                traveler_message="No reachable recovery options with available seats were found.",
                rationale_codes=["NO_SURVIVING_CANDIDATES"],
                missing_fields=[],
                rejected_options=rejected,
            )
            self._record_audit(request_id, input_slice, [], rejected, result)
            self._cache[request_id] = result
            return result

        compressed = [item.to_llm_dict() for item in top_survivors]
        by_id = {item.id: item for item in top_survivors}
        result, llm_calls = self._rank_with_llm(
            input_slice=input_slice,
            compressed=compressed,
            by_id=by_id,
            mode=mode,
            confidence_used=confidence_used,
            leave_station_at=leave_station_at,
            rejected=rejected,
            started_at=started_at,
            cfg=cfg,
        )
        self._record_audit(request_id, input_slice, compressed, rejected, result, llm_calls)
        self._cache[request_id] = result
        return result

    def _gather_options(
        self,
        cfg: Any,
    ) -> tuple[list[AlternativeOption], dict[str, AlternativeOption]]:
        seen_calls: set[str] = set()
        tool_calls = 0
        trains: list[AlternativeOption] = []
        buses: list[AlternativeOption] = []
        cabs: list[AlternativeOption] = []

        for tool_name, fn in (
            ("schedule.list_trains", self._schedule.list_trains),
            ("bus.list_buses", self._bus.list_buses),
            ("cab.list_cabs", self._cab.list_cabs),
        ):
            if tool_calls >= cfg.MAX_TOOL_CALLS or tool_name in seen_calls:
                break
            seen_calls.add(tool_name)
            tool_calls += 1
            result = fn()
            if tool_name == "schedule.list_trains":
                trains = result
            elif tool_name == "bus.list_buses":
                buses = result
            else:
                cabs = result

        onward_ids = {
            opt.onward_train_id
            for opt in (*buses, *cabs)
            if opt.onward_train_id is not None
        }
        onward_lookup: dict[str, AlternativeOption] = {}
        for train_id in sorted(onward_ids):
            call_key = f"schedule.get_train:{train_id}"
            if tool_calls < cfg.MAX_TOOL_CALLS and call_key not in seen_calls:
                seen_calls.add(call_key)
                tool_calls += 1
                found = self._schedule.get_train(train_id)
            else:
                found = next((t for t in trains if t.id == train_id), None)
            if found is not None:
                onward_lookup[train_id] = found

        direct_trains = [t for t in trains if t.id not in onward_ids]
        return [*direct_trains, *buses, *cabs], onward_lookup

    def _rank_with_llm(
        self,
        *,
        input_slice: dict[str, Any],
        compressed: list[dict[str, Any]],
        by_id: dict[str, _Survivor],
        mode: RecoveryMode,
        confidence_used: ConfidenceLevel,
        leave_station_at: datetime,
        rejected: list[RejectedOption],
        started_at: float,
        cfg: Any,
    ) -> tuple[Recovery, list[dict[str, Any]]]:
        validation_error: str | None = None
        max_attempts = min(cfg.MAX_LLM_TURNS, 1 + cfg.MAX_VALIDATION_RETRIES)
        llm_calls: list[dict[str, Any]] = []

        for attempt in range(1, max_attempts + 1):
            if (time.monotonic() - started_at) > cfg.RECOVERY_TIMEOUT_SECONDS:
                break
            estimated_tokens = len(json.dumps({"slice": input_slice, "c": compressed})) // 4
            if estimated_tokens > cfg.RECOVERY_TOKEN_CAP:
                break

            try:
                raw = self._llm.rank_candidates(
                    input_slice,
                    compressed,
                    validation_error=validation_error,
                )
            except Exception as exc:
                validation_error = f"LLM call failed: {exc}"
                call_meta = _build_call_trace(self._llm, attempt, error=validation_error)
                llm_calls.append(call_meta)
                self.trace.append(call_meta)
                continue

            cleaned = {k: v for k, v in raw.items() if k in _ALLOWED_LLM_KEYS}
            ordered_ids = cleaned.get("ordered_ids")
            rationale_codes = cleaned.get("rationale_codes")
            message = cleaned.get("traveler_message")

            validation_error = _validate_llm_output(
                ordered_ids=ordered_ids,
                message=message,
                by_id=by_id,
            )
            if validation_error is not None:
                call_meta = _build_call_trace(self._llm, attempt, error=validation_error)
                llm_calls.append(call_meta)
                self.trace.append(call_meta)
                continue

            call_meta = _build_call_trace(self._llm, attempt, error=None)
            llm_calls.append(call_meta)
            self.trace.append(call_meta)

            assert isinstance(ordered_ids, list)
            assert isinstance(message, str)
            ranked = [by_id[item_id].to_recovery_option() for item_id in ordered_ids]
            if confidence_used == ConfidenceLevel.HIGH:
                primary: RecoveryOption | None = ranked[0]
                alternatives = ranked[1:2]
            elif confidence_used == ConfidenceLevel.MEDIUM:
                primary = ranked[0]
                alternatives = ranked[1:3]
            else:
                primary = None
                alternatives = ranked[:2]

            committed = (
                mode == RecoveryMode.COMMIT and confidence_used != ConfidenceLevel.LOW
            )
            codes = (
                [str(code) for code in rationale_codes]
                if isinstance(rationale_codes, list)
                else []
            )
            return (
                Recovery(
                    status=RecoveryStatus.PLAN_READY,
                    mode=mode,
                    committed=committed,
                    primary_option=primary,
                    alternatives=alternatives,
                    leave_station_at=leave_station_at,
                    confidence_used=confidence_used,
                    traveler_message=message.strip(),
                    rationale_codes=codes,
                    missing_fields=[],
                    rejected_options=rejected,
                ),
                llm_calls,
            )

        return (
            Recovery(
                status=RecoveryStatus.ESCALATE,
                mode=mode,
                committed=False,
                primary_option=None,
                alternatives=[],
                leave_station_at=leave_station_at,
                confidence_used=confidence_used,
                traveler_message=(
                    "Recovery suggestions unavailable automatically; please check station options."
                ),
                rationale_codes=["GROUNDING_OR_LIMIT_FAILURE"],
                missing_fields=[],
                rejected_options=rejected,
            ),
            llm_calls,
        )

    def _record_audit(
        self,
        request_id: str,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        rejected: list[RejectedOption],
        output: Recovery,
        llm_calls: list[dict[str, Any]] | None = None,
    ) -> None:
        record = {
            "request_id": request_id,
            "input_slice": input_slice,
            "candidates": candidates,
            "rejected_options": [item.model_dump(mode="json") for item in rejected],
            "llm_calls": llm_calls or [],
            "output": output.model_dump(mode="json"),
        }
        if self._audit_log_path is not None:
            self._audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        self.last_run_trace = {
            "request_id": request_id,
            "provider": _provider_name(self._llm),
            "survivors": [item["id"] for item in candidates],
            "rejected": record["rejected_options"],
            "llm_calls": llm_calls or [],
            "output_status": output.status.value,
        }
        if self._s3_bucket:
            client = self._s3_client or boto3.client("s3")
            client.put_object(
                Bucket=self._s3_bucket,
                Key=request_id,
                Body=json.dumps(record).encode("utf-8"),
                ContentType="application/json",
            )


def _extract_slice(
    envelope: Envelope,
) -> tuple[dict[str, Any], list[str], ConfidenceLevel, bool]:
    facts = envelope.facts
    risk = envelope.risk
    uncertainty = envelope.uncertainty

    missing: list[str] = []
    if risk is None or risk.p_miss is None or not 0.0 <= risk.p_miss <= 1.0:
        missing.append("risk.p_miss")
    if (
        risk is None
        or risk.minutes_until_boarding_closes is None
        or risk.minutes_until_boarding_closes < 0
    ):
        missing.append("risk.minutes_until_boarding_closes")
    if facts.arriving_train.expected_arrival is None:
        missing.append("facts.arriving_train.expected_arrival")
    if not facts.connection.station:
        missing.append("facts.connection.station")
    if not facts.arriving_train.train_no:
        missing.append("facts.arriving_train.train_no")
    if not facts.departing_train.train_no:
        missing.append("facts.departing_train.train_no")

    confidence_defaulted = False
    if uncertainty is None or uncertainty.confidence_level is None:
        confidence_used = ConfidenceLevel.LOW
        confidence_defaulted = True
    else:
        confidence_used = uncertainty.confidence_level

    expected_arrival_str = (
        facts.arriving_train.expected_arrival.isoformat(timespec="seconds")
        if facts.arriving_train.expected_arrival is not None
        else None
    )
    input_slice: dict[str, Any] = {
        "urgency": risk.urgency.value if risk is not None else None,
        "p_miss": risk.p_miss if risk is not None else None,
        "minutes_until_boarding_closes": (
            risk.minutes_until_boarding_closes if risk is not None else None
        ),
        "confidence_level": confidence_used.value,
        "station": facts.connection.station,
        "arriving_train_no": facts.arriving_train.train_no,
        "departing_train_no": facts.departing_train.train_no,
        "expected_arrival": expected_arrival_str,
    }
    return input_slice, missing, confidence_used, confidence_defaulted


def _filter_candidates(
    *,
    raw_options: list[AlternativeOption],
    onward_lookup: dict[str, AlternativeOption],
    station: str,
    leave_station_at: datetime,
    cfg: Any,
) -> tuple[list[_Survivor], list[RejectedOption]]:
    survivors: list[_Survivor] = []
    rejected: list[RejectedOption] = []

    for option in raw_options:
        if option.from_station != station:
            rejected.append(RejectedOption(id=option.id, reason_code="WRONG_PICKUP_STATION"))
            continue
        if option.departs_at < leave_station_at:
            rejected.append(
                RejectedOption(id=option.id, reason_code="DEPARTS_BEFORE_YOU_CAN_LEAVE")
            )
            continue
        if option.seats_available <= 0:
            rejected.append(RejectedOption(id=option.id, reason_code="NO_SEATS"))
            continue

        arrives_at = option.arrives_at
        if option.type in {OptionType.BUS, OptionType.CAB} and option.onward_train_id is not None:
            onward = onward_lookup.get(option.onward_train_id)
            if onward is None:
                rejected.append(RejectedOption(id=option.id, reason_code="ONWARD_TRAIN_UNKNOWN"))
                continue
            if option.arrives_at + timedelta(minutes=cfg.ONWARD_BUFFER_MINUTES) > onward.departs_at:
                rejected.append(RejectedOption(id=option.id, reason_code="ONWARD_TRAIN_MISSED"))
                continue
            arrives_at = onward.arrives_at

        margin_minutes = int((option.departs_at - leave_station_at).total_seconds() // 60)
        flags = ("TIGHT_MARGIN",) if margin_minutes < cfg.TIGHT_MARGIN_MINUTES else ()

        survivors.append(
            _Survivor(
                id=option.id,
                type=option.type,
                departs_at=option.departs_at,
                arrives_at=arrives_at,
                price_inr=option.price_inr,
                seats_available=option.seats_available,
                reliability=option.reliability,
                margin_minutes=margin_minutes,
                flags=flags,
            )
        )

    return survivors, rejected


def _provider_name(llm: LLM) -> str:
    name = llm.__class__.__name__
    if name == "BedrockRecoveryLLM":
        return "bedrock"
    if name == "OpenRouterRecoveryLLM":
        return "openrouter"
    return "fake"


def _build_call_trace(llm: LLM, attempt: int, *, error: str | None) -> dict[str, Any]:
    base = getattr(llm, "last_call_trace", None)
    entry: dict[str, Any] = dict(base) if isinstance(base, dict) else {}
    entry["attempt"] = attempt
    if error is not None:
        entry["validation_error"] = error
    return entry


def _validate_llm_output(
    *,
    ordered_ids: Any,
    message: Any,
    by_id: dict[str, _Survivor],
) -> str | None:
    if not isinstance(ordered_ids, list) or not ordered_ids:
        return "ordered_ids must be a non-empty list"
    unknown_ids = [item for item in ordered_ids if item not in by_id]
    if unknown_ids:
        return f"unknown candidate id(s): {', '.join(map(str, unknown_ids))}"
    if not isinstance(message, str) or not message.strip():
        return "traveler_message must be a non-empty string"
    if len(message.strip()) > 280:
        return "traveler_message exceeds 280 characters"

    allowed_times = {
        dt.strftime("%H:%M")
        for s in by_id.values()
        for dt in (s.departs_at, s.arrives_at)
    }
    for found_time in _TIME_RE.findall(message):
        if found_time not in allowed_times:
            return f"invented time in traveler_message: {found_time}"

    allowed_amounts = {str(s.price_inr) for s in by_id.values()} | {
        str(s.margin_minutes) for s in by_id.values()
    }
    stripped_msg = message
    for candidate_id in by_id:
        stripped_msg = stripped_msg.replace(candidate_id, "")
    for raw_amt in _CURRENCY_RE.findall(stripped_msg):
        normalized = raw_amt.replace(",", "")
        if normalized not in allowed_amounts:
            return f"invented amount in traveler_message: {raw_amt}"
    for raw_num in _NUMBER_RE.findall(stripped_msg):
        if raw_num not in allowed_amounts:
            return f"invented number in traveler_message: {raw_num}"

    return None
