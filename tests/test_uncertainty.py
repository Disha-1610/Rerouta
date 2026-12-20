from copy import deepcopy

import pytest
from rerouta import config
from rerouta.adapters.seed import SeedAdapter, SeedClock
from rerouta.models.enums import ConfidenceLevel, Phase
from rerouta.models.envelope import Envelope, Facts
from rerouta.stages.monitor import JourneyMonitor
from rerouta.stages.uncertainty import compute_uncertainty
from rerouta.startup import load_seed


def _demo_facts() -> list[Facts]:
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
    results: list[Facts] = []
    for _ in range(3):
        results.append(monitor.tick())
        if clock.has_next:
            clock.advance()
    return results


def test_uncertainty_demo_snapshots_match_expected() -> None:
    s1_facts, s2_facts, s3_facts = _demo_facts()

    u1 = compute_uncertainty(s1_facts, config)
    assert u1.can_compute is True
    assert u1.eta_window is not None
    # S1 ETA is 12:10 (250 min from 08:00), staleness 0.5 -> sigma = 5 + 25 + 0.25 = 30.25
    assert u1.eta_window.sigma_late_min == pytest.approx(30.25, abs=0.1)
    assert u1.eta_window.sigma_early_min == pytest.approx(24.2, abs=0.1)
    assert u1.confidence == pytest.approx(0.89, abs=0.01)
    assert u1.confidence_level == ConfidenceLevel.HIGH
    assert u1.departing_sigma_min == 3.0
    assert [(p.code, p.factor) for p in u1.penalties] == [
        ("STALE", 0.99),
        ("PLATFORM_UNCONFIRMED", 0.9),
    ]

    u2 = compute_uncertainty(s2_facts, config)
    assert u2.can_compute is True
    assert u2.eta_window is not None
    assert u2.eta_window.sigma_late_min == pytest.approx(32.0, abs=0.1)
    assert u2.eta_window.sigma_early_min == pytest.approx(12.3, abs=0.1)
    assert u2.confidence == pytest.approx(1.0, abs=0.01)
    assert u2.confidence_level == ConfidenceLevel.HIGH
    assert [p.code for p in u2.penalties] == ["STALE"]

    u3 = compute_uncertainty(s3_facts, config)
    assert u3.can_compute is True
    assert u3.eta_window is not None
    assert u3.eta_window.sigma_late_min == pytest.approx(44.2, abs=0.1)
    assert u3.eta_window.sigma_early_min == pytest.approx(17.0, abs=0.1)
    assert u3.confidence == pytest.approx(0.66, abs=0.01)
    assert u3.confidence_level == ConfidenceLevel.MEDIUM
    assert [(p.code, p.factor) for p in u3.penalties] == [("STALE", 0.66)]

    # Envelope accepts both facts and uncertainty.
    Envelope.model_validate({"facts": s3_facts, "uncertainty": u3})


def test_uncertainty_does_not_mutate_input_facts() -> None:
    s1_facts, _, _ = _demo_facts()
    before = deepcopy(s1_facts)

    _ = compute_uncertainty(s1_facts, config)

    assert s1_facts == before


def test_uncertainty_hard_gates() -> None:
    s1_facts, _, _ = _demo_facts()

    null_eta = s1_facts.model_copy(
        update={
            "arriving_train": s1_facts.arriving_train.model_copy(update={"expected_arrival": None})
        }
    )
    res_null = compute_uncertainty(null_eta, config)
    assert res_null.can_compute is False
    assert res_null.confidence is None
    assert res_null.confidence_level is None
    assert res_null.eta_window is None
    assert res_null.departing_sigma_min is None
    assert res_null.penalties == []

    done_facts = s1_facts.model_copy(update={"phase": Phase.DONE})
    res_done = compute_uncertainty(done_facts, config)
    assert res_done.can_compute is False

    invalid_facts = s1_facts.model_copy(update={"phase": Phase.INVALID})
    res_invalid = compute_uncertainty(invalid_facts, config)
    assert res_invalid.can_compute is False

    actual_facts = s1_facts.model_copy(
        update={
            "arriving_train": s1_facts.arriving_train.model_copy(update={"arrival_is_actual": True})
        }
    )
    res_actual = compute_uncertainty(actual_facts, config)
    assert res_actual.can_compute is True
    assert res_actual.confidence == 1.0
    assert res_actual.confidence_level == ConfidenceLevel.HIGH
    assert res_actual.eta_window is not None
    assert res_actual.eta_window.sigma_late_min == 0.0
    assert res_actual.eta_window.sigma_early_min == 0.0
    assert res_actual.penalties == []


def test_uncertainty_null_staleness_and_all_flag_penalties() -> None:
    _, s2_facts, _ = _demo_facts()
    # Base S2 has minutes_to_arrival=195, staleness=None -> sigma = 5 + 19.5 + 20 = 44.5
    # Plus frozen(15) + jump(10) + source_conflict(10) = 79.5
    # GROWING: sigma_late = 79.5 * 1.3 = 103.35, sigma_early = 79.5 * 0.5 = 39.75
    flagged = s2_facts.model_copy(
        update={
            "arriving_train": s2_facts.arriving_train.model_copy(
                update={"platform_confirmed": False}
            ),
            "data_quality": s2_facts.data_quality.model_copy(
                update={
                    "staleness_minutes": None,
                    "frozen": True,
                    "jump_unconfirmed": True,
                    "source_conflict": True,
                    "movement_verified": False,
                    "missing_fields": ["fetched_at"],
                }
            ),
        }
    )

    u = compute_uncertainty(flagged, config)
    assert u.can_compute is True
    assert u.eta_window is not None
    assert u.eta_window.sigma_late_min == 103.35
    assert u.eta_window.sigma_early_min == 39.75

    expected_conf = round(0.5 * 0.6 * 0.7 * 0.6 * 0.7 * 0.8 * 0.9, 2)
    assert u.confidence == expected_conf
    assert u.confidence_level == ConfidenceLevel.LOW
    assert [(p.code, p.factor) for p in u.penalties] == [
        ("STALE_UNKNOWN", 0.5),
        ("FROZEN", 0.6),
        ("JUMP_UNCONFIRMED", 0.7),
        ("SOURCE_CONFLICT", 0.6),
        ("NOT_MOVING_VERIFIED", 0.7),
        ("MISSING_FIELDS", 0.8),
        ("PLATFORM_UNCONFIRMED", 0.9),
    ]
