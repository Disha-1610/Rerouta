import json
from copy import deepcopy
from pathlib import Path

from rerouta import config
from rerouta.cli import main as cli_main
from rerouta.models.enums import ConfidenceLevel, RecoveryStatus, RiskLevel, Urgency
from rerouta.models.envelope import Envelope, Recovery, RecoveryGate
from rerouta.pipeline import build_demo_pipeline, reset, run_tick
from rerouta.stages.risk import compute_risk
from rerouta.stages.uncertainty import compute_uncertainty

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _run_all_three() -> list[Envelope]:
    clock, adapter, monitor = build_demo_pipeline()
    envelopes: list[Envelope] = []
    while True:
        envelopes.append(run_tick(clock, adapter, monitor, config))
        if not clock.has_next:
            break
        clock.advance()
    return envelopes


def test_golden_envelopes_match_fixtures() -> None:
    envelopes = _run_all_three()
    assert len(envelopes) == 3

    for index, envelope in enumerate(envelopes, start=1):
        fixture_path = FIXTURES_DIR / f"envelope_s{index}.json"
        expected = json.loads(fixture_path.read_text(encoding="utf-8"))
        assert envelope.model_dump(mode="json") == expected


def test_pipeline_table_values() -> None:
    s1, s2, s3 = _run_all_three()

    # S1: confidence_level HIGH, risk WATCH, urgency WATCH, gate CLOSED
    assert s1.uncertainty is not None
    assert s1.risk is not None
    assert isinstance(s1.recovery, RecoveryGate)
    assert s1.uncertainty.confidence_level == ConfidenceLevel.HIGH
    assert s1.risk.risk_level == RiskLevel.WATCH
    assert s1.risk.urgency == Urgency.WATCH
    assert s1.recovery.gate == "CLOSED"

    # S2: sigma_late 32.01, sigma_early 12.31, LIKELY_MISS, ACT_NOW, recovery PLAN_READY
    assert s2.uncertainty is not None
    assert s2.uncertainty.eta_window is not None
    assert s2.risk is not None
    assert isinstance(s2.recovery, Recovery)
    assert s2.uncertainty.eta_window.sigma_late_min == 32.01
    assert s2.uncertainty.eta_window.sigma_early_min == 12.31
    assert s2.risk.risk_level == RiskLevel.LIKELY_MISS
    assert s2.risk.urgency == Urgency.ACT_NOW
    assert s2.recovery.status == RecoveryStatus.PLAN_READY

    # S3: sigma_late 44.2, sigma_early 17.0, confidence 0.66 MEDIUM, p_miss 0.998, ACT_NOW
    assert s3.uncertainty is not None
    assert s3.uncertainty.eta_window is not None
    assert s3.risk is not None
    assert isinstance(s3.recovery, Recovery)
    assert s3.uncertainty.eta_window.sigma_late_min == 44.2
    assert s3.uncertainty.eta_window.sigma_early_min == 17.0
    assert s3.uncertainty.confidence == 0.66
    assert s3.uncertainty.confidence_level == ConfidenceLevel.MEDIUM
    assert s3.risk.p_miss == 0.998
    assert s3.risk.urgency == Urgency.ACT_NOW
    assert s3.recovery.status == RecoveryStatus.PLAN_READY


def test_earlier_sections_never_edited_by_later_stages() -> None:
    clock, _adapter, monitor = build_demo_pipeline()
    for _ in range(3):
        facts = monitor.tick()
        facts_before = deepcopy(facts.model_dump(mode="json"))

        uncertainty = compute_uncertainty(facts, config)
        uncertainty_before = deepcopy(uncertainty.model_dump(mode="json"))
        assert facts.model_dump(mode="json") == facts_before

        _risk = compute_risk(facts, uncertainty, config)
        assert facts.model_dump(mode="json") == facts_before
        assert uncertainty.model_dump(mode="json") == uncertainty_before

        if clock.has_next:
            clock.advance()


def test_same_tick_run_twice_gives_identical_envelope() -> None:
    clock, adapter, monitor = build_demo_pipeline()

    first = run_tick(clock, adapter, monitor, config)
    second = run_tick(clock, adapter, monitor, config)
    assert first == second
    assert first.request_id == second.request_id

    clock.advance()
    s2_first = run_tick(clock, adapter, monitor, config)
    s2_second = run_tick(clock, adapter, monitor, config)
    assert s2_first == s2_second
    assert s2_first.request_id == s2_second.request_id


def test_reset_then_rerun_gives_identical_output() -> None:
    clock, adapter, monitor = build_demo_pipeline()

    first_run = []
    while True:
        first_run.append(run_tick(clock, adapter, monitor, config).model_dump(mode="json"))
        if not clock.has_next:
            break
        clock.advance()

    reset(clock, monitor)

    second_run = []
    while True:
        second_run.append(run_tick(clock, adapter, monitor, config).model_dump(mode="json"))
        if not clock.has_next:
            break
        clock.advance()

    assert second_run == first_run


def test_cli_all_prints_three_envelopes(capsys: object) -> None:
    exit_code = cli_main(["--all"])
    assert exit_code == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    parsed = json.loads(captured.out)
    assert len(parsed) == 3
    assert parsed[2]["request_id"] == "J-001:C1:2026-12-20T10:30:00+05:30"


def test_cli_step_prints_one_envelope_per_enter(monkeypatch: object, capsys: object) -> None:
    prompts: list[str] = []

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        return ""

    monkeypatch.setattr("builtins.input", fake_input)  # type: ignore[attr-defined]
    exit_code = cli_main(["--step"])
    assert exit_code == 0
    assert len(prompts) == 2
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert "J-001:C1:2026-12-20T08:00:00+05:30" in captured.out
    assert "J-001:C1:2026-12-20T09:30:00+05:30" in captured.out
    assert "J-001:C1:2026-12-20T10:30:00+05:30" in captured.out
