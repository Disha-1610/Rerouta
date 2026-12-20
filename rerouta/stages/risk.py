"""Connection Risk stage (pure function, code-only).

Computes slack, miss probability, risk band, urgency, stability, and reason codes.
"""

import math
from datetime import timedelta
from statistics import NormalDist
from typing import Any

from rerouta import config
from rerouta.models.enums import ConfidenceLevel, DelayTrend, RiskLevel, RunningStatus, Urgency
from rerouta.models.envelope import Facts, Risk, Uncertainty

_URGENCY_HIGH_OR_MEDIUM: dict[RiskLevel, Urgency] = {
    RiskLevel.SAFE: Urgency.NONE,
    RiskLevel.WATCH: Urgency.WATCH,
    RiskLevel.AT_RISK: Urgency.PREPARE,
    RiskLevel.LIKELY_MISS: Urgency.ACT_NOW,
}

_URGENCY_LOW: dict[RiskLevel, Urgency] = {
    RiskLevel.SAFE: Urgency.WATCH,
    RiskLevel.WATCH: Urgency.PREPARE,
    RiskLevel.AT_RISK: Urgency.PREPARE,
    RiskLevel.LIKELY_MISS: Urgency.PREPARE,
}


def compute_risk(facts: Facts, uncertainty: Uncertainty, cfg: Any = config) -> Risk:
    """Compute the risk section from Facts and Uncertainty without modifying either."""
    expected_departure = facts.departing_train.expected_departure
    boarding_closes = (
        expected_departure - timedelta(minutes=facts.connection.boarding_cutoff_minutes)
        if expected_departure is not None
        else None
    )
    minutes_until_boarding_closes = (
        max(0.0, round((boarding_closes - facts.emitted_at).total_seconds() / 60, 2))
        if boarding_closes is not None
        else None
    )

    # 1. Cannot compute or missing ETA -> UNKNOWN
    expected_arrival = facts.arriving_train.expected_arrival
    if (
        not uncertainty.can_compute
        or expected_arrival is None
        or uncertainty.eta_window is None
        or boarding_closes is None
    ):
        return Risk(
            risk_level=RiskLevel.UNKNOWN,
            p_miss=None,
            slack_minutes=None,
            urgency=Urgency.NONE,
            minutes_until_boarding_closes=minutes_until_boarding_closes,
            stable=None,
            reason_codes=[],
        )

    # 2. Departing train CANCELLED -> BROKEN (skip math)
    if facts.departing_train.running_status == RunningStatus.CANCELLED:
        return Risk(
            risk_level=RiskLevel.BROKEN,
            p_miss=None,
            slack_minutes=None,
            urgency=Urgency.ACT_NOW,
            minutes_until_boarding_closes=minutes_until_boarding_closes,
            stable=None,
            reason_codes=["DEPARTING_CANCELLED"],
        )

    extra_walk = (
        cfg.EXTRA_WALK_IF_PLATFORM_CHANGED_MINUTES
        if facts.arriving_train.platform_changed
        else 0
    )
    transfer_needed = facts.connection.min_transfer_minutes + extra_walk
    slack = round(
        (boarding_closes - expected_arrival).total_seconds() / 60 - transfer_needed,
        2,
    )

    # 3. Arrival is actual and now > boarding_closes -> MISSED
    if facts.arriving_train.arrival_is_actual and facts.emitted_at > boarding_closes:
        return Risk(
            risk_level=RiskLevel.MISSED,
            p_miss=1.0,
            slack_minutes=slack,
            urgency=Urgency.ACT_NOW,
            minutes_until_boarding_closes=minutes_until_boarding_closes,
            stable=True,
            reason_codes=_collect_reason_codes(facts, uncertainty, slack),
        )

    # 4. Arrival is actual and slack >= 0 -> SAFE
    if facts.arriving_train.arrival_is_actual and slack >= 0:
        return Risk(
            risk_level=RiskLevel.SAFE,
            p_miss=0.0,
            slack_minutes=slack,
            urgency=_lookup_urgency(RiskLevel.SAFE, uncertainty.confidence_level),
            minutes_until_boarding_closes=minutes_until_boarding_closes,
            stable=True,
            reason_codes=_collect_reason_codes(facts, uncertainty, slack),
        )

    sigma_late = uncertainty.eta_window.sigma_late_min
    sigma_early = uncertainty.eta_window.sigma_early_min
    departing_sigma = (
        uncertainty.departing_sigma_min
        if uncertainty.departing_sigma_min is not None
        else cfg.DEPARTING_SIGMA_MINUTES
    )

    p_miss, risk_level = _evaluate_p_miss(
        slack=slack,
        sigma_late=sigma_late,
        sigma_early=sigma_early,
        departing_sigma=departing_sigma,
        cfg=cfg,
    )
    urgency = _lookup_urgency(risk_level, uncertainty.confidence_level)

    # Stability: does the band stay the same when ETA moves by +sigma_late and -sigma_early?
    _, band_late = _evaluate_p_miss(
        slack=slack - sigma_late * cfg.STABLE_SIGMA_STEPS,
        sigma_late=sigma_late,
        sigma_early=sigma_early,
        departing_sigma=departing_sigma,
        cfg=cfg,
    )
    _, band_early = _evaluate_p_miss(
        slack=slack + sigma_early * cfg.STABLE_SIGMA_STEPS,
        sigma_late=sigma_late,
        sigma_early=sigma_early,
        departing_sigma=departing_sigma,
        cfg=cfg,
    )
    stable = band_late == risk_level and band_early == risk_level

    return Risk(
        risk_level=risk_level,
        p_miss=p_miss,
        slack_minutes=slack,
        urgency=urgency,
        minutes_until_boarding_closes=minutes_until_boarding_closes,
        stable=stable,
        reason_codes=_collect_reason_codes(facts, uncertainty, slack),
    )


def _evaluate_p_miss(
    *,
    slack: float,
    sigma_late: float,
    sigma_early: float,
    departing_sigma: float,
    cfg: Any,
) -> tuple[float, RiskLevel]:
    sigma = sigma_late if slack >= 0 else sigma_early
    sigma_total = math.sqrt(sigma**2 + departing_sigma**2)
    if sigma_total == 0:
        p_miss = 1.0 if slack < 0 else 0.0
    else:
        p_miss = round(NormalDist(mu=slack, sigma=sigma_total).cdf(0), 3)
    return p_miss, _band_for_p_miss(p_miss, cfg)


def _band_for_p_miss(p_miss: float, cfg: Any) -> RiskLevel:
    if p_miss < cfg.P_MISS_WATCH_MIN:
        return RiskLevel.SAFE
    if p_miss < cfg.P_MISS_AT_RISK_MIN:
        return RiskLevel.WATCH
    if p_miss <= cfg.P_MISS_LIKELY_MISS_ABOVE:
        return RiskLevel.AT_RISK
    return RiskLevel.LIKELY_MISS


def _lookup_urgency(risk_level: RiskLevel, confidence_level: ConfidenceLevel | None) -> Urgency:
    table = (
        _URGENCY_LOW
        if confidence_level in {ConfidenceLevel.LOW, None}
        else _URGENCY_HIGH_OR_MEDIUM
    )
    return table[risk_level]


def _collect_reason_codes(facts: Facts, uncertainty: Uncertainty, slack: float) -> list[str]:
    codes: list[str] = []
    if slack < 0:
        codes.append("BUFFER_NEGATIVE")
    if facts.arriving_train.delay_trend == DelayTrend.GROWING:
        codes.append("DELAY_GROWING")
    if facts.arriving_train.platform_changed:
        codes.append("PLATFORM_CHANGED")
    if uncertainty.confidence_level == ConfidenceLevel.LOW:
        codes.append("LOW_CONFIDENCE")
    return codes
