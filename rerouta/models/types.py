"""JSON types shared by the seed files and the envelope."""

import re
from datetime import datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BeforeValidator, PlainSerializer

IST_OFFSET = timedelta(hours=5, minutes=30)
_STATION = re.compile(r"[A-Z]{2,5}")
_TRAIN_NO = re.compile(r"\d{4,5}")


def _require_ist(value: datetime) -> datetime:
    if value.utcoffset() != IST_OFFSET:
        raise ValueError("timestamp must be ISO 8601 with offset +05:30")
    return value


def _serialize_ist(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


IstDateTime = Annotated[
    AwareDatetime,
    AfterValidator(_require_ist),
    PlainSerializer(_serialize_ist, when_used="json"),
]


def _station_code(value: str) -> str:
    if not _STATION.fullmatch(value):
        raise ValueError("station code must be 2 to 5 uppercase letters")
    return value


StationCode = Annotated[str, AfterValidator(_station_code)]


def _train_no(value: str) -> str:
    if not _TRAIN_NO.fullmatch(value):
        raise ValueError("train_no must be 4 or 5 digits")
    return value


TrainNo = Annotated[str, AfterValidator(_train_no)]


def _number(value: object) -> float:
    # Strict mode would reject a JSON integer for a float field.
    # Booleans are ints, so they are rejected on purpose.
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("expected a number")
    return float(value)


Number = Annotated[float, BeforeValidator(_number)]


def require_station_keys(mapping: dict[str, object] | None, field_name: str) -> None:
    if mapping is None:
        return
    for key in mapping:
        if not _STATION.fullmatch(key):
            raise ValueError(f"{field_name} key {key!r} must be a station code")
