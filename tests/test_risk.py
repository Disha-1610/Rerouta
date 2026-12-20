from copy import deepcopy
from datetime import timedelta

import pytest
from rerouta import config
from rerouta.adapters.seed import SeedAdapter, SeedClock
from rerouta.models.enums import ConfidenceLevel, RiskLevel, RunningStatus, Urgency
from rerouta.models.envelope import Envelope, Facts, Uncertainty
from rerouta.stages.monitor import JourneyMonitor
from rerouta.stages.risk import _lookup_urgency, compute_risk
from rerouta.stages.uncertainty import compute_uncertainty
from rerouta.startup import load_seed


def _demo_facts_and_uncertainty() -> list[tuple[Facts, Uncertainty]]:
    seed = load_seed()
    clock = SeedClock.from_timeline(
        seed.timeline,
        train_no=config.ARRIVING_TRAIN_NO,
        run_start_date=config.RUN_START_DATE,
    )
    monitor = JourneyMonitor(
        journey=seed.journey,
        train_data=SeedAdapter(seed.timeline),
        clock=clock,
        departing_status=seed.timeline.departing_train_status,
    )
    pairs: list[tuple[Facts, Uncertainty]] = []
    for _ in range(3):
        facts = monitor.tick()
        uncertainty = compute_uncertainty(facts, config)
        pairs.append((facts, uncertainty))
        if clock.has_next:
            clock.advance()
    return pairs


def test_risk_demo_snapshots_match_expected() -> None:
    (f1, u1), (f2, u2), (f3, u3) = _demo_facts_and_uncertainty()

    r1 = compute_risk(f1, u1, config)
    assert r1.slack_minutes == 15.0
    assert r1.p_miss == pytest.approx(0.311, abs=0.005)
    assert r1.risk_level == RiskLevel.WATCH
    assert r1.urgency == Urgency.WATCH
    assert r1.minutes_until_boarding_closes == 295.0
    assert r1.stable is False
    assert r1.reason_codes == []

    r2 = compute_risk(f2, u2, config)
    assert r2.slack_minutes == -25.0
    assert r2.p_miss == pytest.approx(0.976, abs=0.005)
    assert r2.risk_level == RiskLevel.LIKELY_MISS
    assert r2.urgency == Urgency.ACT_NOW
    assert r2.minutes_until_boarding_closes == 205.0
    assert r2.stable is True
    assert r2.reason_codes == ["BUFFER_NEGATIVE", "DELAY_GROWING", "PLATFORM_CHANGED"]

    r3 = compute_risk(f3, u3, config)
    assert r3.slack_minutes == -50.0
    assert r3.p_miss == pytest.approx(0.998, abs=0.005)
    assert r3.risk_level == RiskLevel.LIKELY_MISS
    assert r3.urgency == Urgency.ACT_NOW
    assert r3.minutes_until_boarding_closes == 145.0
    assert r3.stable is True
    assert r3.reason_codes == ["BUFFER_NEGATIVE", "DELAY_GROWING"]

    Envelope.model_validate({"facts": f3, "uncertainty": u3, "risk": r3})


def test_s1_is_pinned_to_watch() -> None:
    (f1, u1), _, _ = _demo_facts_and_uncertainty()
    r1 = compute_risk(f1, u1, config)
    assert r1.risk_level == RiskLevel.WATCH


def test_risk_does_not_mutate_inputs() -> None:
    (f1, u1), _, _ = _demo_facts_and_uncertainty()
    f_before = deepcopy(f1)
    u_before = deepcopy(u1)

    _ = compute_risk(f1, u1, config)

    assert f1 == f_before
    assert u1 == u_before


def test_risk_special_cases() -> None:
    (f1, u1), _, _ = _demo_facts_and_uncertainty()

    # 1a. null ETA -> UNKNOWN (never SAFE)
    null_eta_facts = f1.model_copy(
        update={
            "arriving_train": f1.arriving_train.model_copy(update={"expected_arrival": None})
        }
    )
    null_eta_unc = compute_uncertainty(null_eta_facts, config)
    r_null = compute_risk(null_eta_facts, null_eta_unc, config)
    assert r_null.risk_level == RiskLevel.UNKNOWN
    assert r_null.p_miss is None
    assert r_null.urgency == Urgency.NONE

    # 1b. can_compute False -> UNKNOWN
    r_cant = compute_risk(f1, u1.model_copy(update={"can_compute": False}), config)
    assert r_cant.risk_level == RiskLevel.UNKNOWN

    # 2. Departing train CANCELLED -> BROKEN (skips math)
    cancelled_facts = f1.model_copy(
        update={
            "departing_train": f1.departing_train.model_copy(
                update={"running_status": RunningStatus.CANCELLED}
            )
        }
    )
    r_broken = compute_risk(cancelled_facts, u1, config)
    assert r_broken.risk_level == RiskLevel.BROKEN
    assert r_broken.p_miss is None
    assert r_broken.slack_minutes is None
    assert r_broken.urgency == Urgency.ACT_NOW

    # 3. arrival_is_actual and now > boarding_closes -> MISSED (and minutes floored at 0)
    assert f1.departing_train.expected_departure is not None
    after_cutoff = f1.departing_train.expected_departure + timedelta(minutes=5)
    missed_facts = f1.model_copy(
        update={
            "emitted_at": after_cutoff,
            "arriving_train": f1.arriving_train.model_copy(update={"arrival_is_actual": True}),
        }
    )
    missed_unc = compute_uncertainty(missed_facts, config)
    r_missed = compute_risk(missed_facts, missed_unc, config)
    assert r_missed.risk_level == RiskLevel.MISSED
    assert r_missed.minutes_until_boarding_closes == 0.0
    assert r_missed.urgency == Urgency.ACT_NOW

    # 4. arrival_is_actual and slack >= 0 -> SAFE
    actual_safe_facts = f1.model_copy(
        update={
            "arriving_train": f1.arriving_train.model_copy(update={"arrival_is_actual": True})
        }
    )
    actual_safe_unc = compute_uncertainty(actual_safe_facts, config)
    r_safe = compute_risk(actual_safe_facts, actual_safe_unc, config)
    assert r_safe.risk_level == RiskLevel.SAFE
    assert r_safe.p_miss == 0.0
    assert r_safe.urgency == Urgency.NONE


@pytest.mark.parametrize(
    ("risk_level", "confidence_level", "expected_urgency"),
    [
        (RiskLevel.SAFE, ConfidenceLevel.HIGH, Urgency.NONE),
        (RiskLevel.SAFE, ConfidenceLevel.MEDIUM, Urgency.NONE),
        (RiskLevel.SAFE, ConfidenceLevel.LOW, Urgency.WATCH),
        (RiskLevel.WATCH, ConfidenceLevel.HIGH, Urgency.WATCH),
        (RiskLevel.WATCH, ConfidenceLevel.MEDIUM, Urgency.WATCH),
        (RiskLevel.WATCH, ConfidenceLevel.LOW, Urgency.PREPARE),
        (RiskLevel.AT_RISK, ConfidenceLevel.HIGH, Urgency.PREPARE),
        (RiskLevel.AT_RISK, ConfidenceLevel.MEDIUM, Urgency.PREPARE),
        (RiskLevel.AT_RISK, ConfidenceLevel.LOW, Urgency.PREPARE),
        (RiskLevel.LIKELY_MISS, ConfidenceLevel.HIGH, Urgency.ACT_NOW),
        (RiskLevel.LIKELY_MISS, ConfidenceLevel.MEDIUM, Urgency.ACT_NOW),
        (RiskLevel.LIKELY_MISS, ConfidenceLevel.LOW, Urgency.PREPARE),
    ],
)
def test_urgency_table_all_cells(
    risk_level: RiskLevel,
    confidence_level: ConfidenceLevel,
    expected_urgency: Urgency,
) -> None:
    assert _lookup_urgency(risk_level, confidence_level) == expected_urgency


def test_low_confidence_on_likely_miss_gives_prepare_via_compute_risk() -> None:
    _, _, (f3, u3) = _demo_facts_and_uncertainty()
    low_u3 = u3.model_copy(update={"confidence": 0.4, "confidence_level": ConfidenceLevel.LOW})
    r3 = compute_risk(f3, low_u3, config)
    assert r3.risk_level == RiskLevel.LIKELY_MISS
    assert r3.urgency == Urgency.PREPARE
    assert "LOW_CONFIDENCE" in r3.reason_codes
