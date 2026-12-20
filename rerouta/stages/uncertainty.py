"""Uncertainty Engine stage (pure function, code-only).

Turns Monitor facts and data-quality flags into an ETA uncertainty window and confidence level.
"""

import math
from typing import Any

from rerouta import config
from rerouta.models.enums import ConfidenceLevel, DelayTrend, Phase
from rerouta.models.envelope import EtaWindow, Facts, Penalty, Uncertainty


def compute_uncertainty(facts: Facts, cfg: Any = config) -> Uncertainty:
    """Compute the uncertainty section from Monitor Facts without modifying facts."""
    expected_arrival = facts.arriving_train.expected_arrival
    if facts.phase in {Phase.INVALID, Phase.DONE} or expected_arrival is None:
        return Uncertainty(
            can_compute=False,
            confidence=None,
            confidence_level=None,
            eta_window=None,
            departing_sigma_min=None,
            penalties=[],
        )

    if facts.arriving_train.arrival_is_actual:
        return Uncertainty(
            can_compute=True,
            confidence=1.0,
            confidence_level=ConfidenceLevel.HIGH,
            eta_window=EtaWindow(
                expected=expected_arrival,
                sigma_late_min=0.0,
                sigma_early_min=0.0,
            ),
            departing_sigma_min=cfg.DEPARTING_SIGMA_MINUTES,
            penalties=[],
        )

    dq = facts.data_quality
    minutes_to_arrival = (expected_arrival - facts.emitted_at).total_seconds() / 60

    sigma = cfg.SIGMA_BASE_MINUTES + cfg.SIGMA_PER_MINUTE_TO_ARRIVAL * minutes_to_arrival
    if dq.staleness_minutes is not None:
        sigma += cfg.SIGMA_PER_STALENESS_MINUTE * dq.staleness_minutes
    else:
        sigma += cfg.SIGMA_STALE_UNKNOWN_MINUTES

    if dq.frozen:
        sigma += cfg.SIGMA_FROZEN_MINUTES
    if dq.jump_unconfirmed:
        sigma += cfg.SIGMA_JUMP_UNCONFIRMED_MINUTES
    if dq.source_conflict:
        sigma += cfg.SIGMA_SOURCE_CONFLICT_MINUTES

    is_growing = facts.arriving_train.delay_trend == DelayTrend.GROWING
    sigma_late = sigma * (
        cfg.SIGMA_LATE_GROWING_FACTOR if is_growing else cfg.SIGMA_LATE_OTHER_FACTOR
    )
    sigma_early = sigma * (
        cfg.SIGMA_EARLY_GROWING_FACTOR if is_growing else cfg.SIGMA_EARLY_OTHER_FACTOR
    )

    confidence = 1.0
    penalties: list[Penalty] = []

    def penalize(code: str, factor: float) -> None:
        nonlocal confidence
        confidence *= factor
        penalties.append(Penalty(code=code, factor=round(factor, 2)))

    if dq.staleness_minutes is not None:
        penalize(
            "STALE",
            math.exp(-dq.staleness_minutes / cfg.STALENESS_CONFIDENCE_SCALE_MINUTES),
        )
    else:
        penalize("STALE_UNKNOWN", cfg.PENALTY_STALE_UNKNOWN)

    if dq.frozen:
        penalize("FROZEN", cfg.PENALTY_FROZEN)
    if dq.jump_unconfirmed:
        penalize("JUMP_UNCONFIRMED", cfg.PENALTY_JUMP_UNCONFIRMED)
    if dq.source_conflict:
        penalize("SOURCE_CONFLICT", cfg.PENALTY_SOURCE_CONFLICT)
    if not dq.movement_verified:
        penalize("NOT_MOVING_VERIFIED", cfg.PENALTY_NOT_MOVING_VERIFIED)
    if dq.missing_fields:
        penalize("MISSING_FIELDS", cfg.PENALTY_MISSING_FIELDS)
    if not facts.arriving_train.platform_confirmed:
        penalize("PLATFORM_UNCONFIRMED", cfg.PENALTY_PLATFORM_UNCONFIRMED)

    confidence_level = _map_confidence_level(confidence, cfg)
    return Uncertainty(
        can_compute=True,
        confidence=round(confidence, 2),
        confidence_level=confidence_level,
        eta_window=EtaWindow(
            expected=expected_arrival,
            sigma_late_min=round(sigma_late, 2),
            sigma_early_min=round(sigma_early, 2),
        ),
        departing_sigma_min=cfg.DEPARTING_SIGMA_MINUTES,
        penalties=penalties,
    )


def _map_confidence_level(confidence: float, cfg: Any) -> ConfidenceLevel:
    if confidence >= cfg.CONFIDENCE_HIGH_MIN:
        return ConfidenceLevel.HIGH
    if confidence >= cfg.CONFIDENCE_MEDIUM_MIN:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.LOW
