"""Enums from the monitor, uncertainty, risk, and recovery docs."""

from enum import StrEnum


class RunningStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    RUNNING = "RUNNING"
    CANCELLED = "CANCELLED"
    PARTIALLY_CANCELLED = "PARTIALLY_CANCELLED"
    DIVERTED = "DIVERTED"
    SHORT_TERMINATED = "SHORT_TERMINATED"
    RESCHEDULED = "RESCHEDULED"
    TERMINATED = "TERMINATED"
    UNKNOWN = "UNKNOWN"


class DelayTrend(StrEnum):
    GROWING = "GROWING"
    RECOVERING = "RECOVERING"
    STABLE = "STABLE"
    UNKNOWN = "UNKNOWN"


class Phase(StrEnum):
    PRE_START = "PRE_START"
    RUNNING = "RUNNING"
    TRANSFER = "TRANSFER"
    DONE = "DONE"
    INVALID = "INVALID"


class Priority(StrEnum):
    HIGH = "HIGH"
    NORMAL = "NORMAL"


class EventType(StrEnum):
    DELAY_CHANGE = "DELAY_CHANGE"
    BUFFER_CROSSED = "BUFFER_CROSSED"
    PLATFORM_CHANGE = "PLATFORM_CHANGE"
    STATUS_CHANGE = "STATUS_CHANGE"
    DEPARTING_TRAIN_CHANGE = "DEPARTING_TRAIN_CHANGE"
    ARRIVED = "ARRIVED"
    DATA_GAP = "DATA_GAP"
    DATA_BLACKOUT = "DATA_BLACKOUT"
    JOURNEY_INVALID = "JOURNEY_INVALID"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"


class Source(StrEnum):
    SEED = "seed"
    NTES = "ntes"


class RiskLevel(StrEnum):
    SAFE = "SAFE"
    WATCH = "WATCH"
    AT_RISK = "AT_RISK"
    LIKELY_MISS = "LIKELY_MISS"
    BROKEN = "BROKEN"
    MISSED = "MISSED"
    UNKNOWN = "UNKNOWN"


class Urgency(StrEnum):
    NONE = "NONE"
    WATCH = "WATCH"
    PREPARE = "PREPARE"
    ACT_NOW = "ACT_NOW"


class ConfidenceLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class RecoveryStatus(StrEnum):
    PLAN_READY = "PLAN_READY"
    NO_OPTION = "NO_OPTION"
    INPUT_INVALID = "INPUT_INVALID"
    ESCALATE = "ESCALATE"


class RecoveryMode(StrEnum):
    PREPARE = "PREPARE"
    COMMIT = "COMMIT"


class OptionType(StrEnum):
    TRAIN = "train"
    BUS = "bus"
    CAB = "cab"
