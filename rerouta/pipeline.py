"""Runs Monitor, then Uncertainty, then Risk, then Recovery."""

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from weakref import WeakKeyDictionary

from rerouta import config
from rerouta.adapters.llm import BedrockRecoveryLLM, FakeRecoveryLLM, OpenRouterRecoveryLLM
from rerouta.adapters.seed import (
    SeedAdapter,
    SeedBus,
    SeedCab,
    SeedClock,
    SeedSchedule,
)
from rerouta.models.enums import Urgency
from rerouta.models.envelope import Envelope, Facts, Recovery, RecoveryGate, Risk, Uncertainty
from rerouta.ports.clock import Clock
from rerouta.ports.train_data import TrainData
from rerouta.stages.monitor import JourneyMonitor
from rerouta.stages.recovery import RecoveryAgent
from rerouta.stages.risk import compute_risk
from rerouta.stages.uncertainty import compute_uncertainty
from rerouta.startup import load_seed

_TICK_CACHE: WeakKeyDictionary[JourneyMonitor, dict[datetime, Envelope]] = WeakKeyDictionary()
_DEFAULT_RECOVERY: RecoveryAgent | None = None


def build_demo_recovery(
    data_dir: Path | None = None,
    *,
    audit_log_path: Path | None = None,
) -> RecoveryAgent:
    """Build a RecoveryAgent wired to seed adapters and fake or Bedrock LLM."""
    seed = load_seed(data_dir)
    if seed.alternatives is None:
        raise ValueError("alternatives.json is required to build RecoveryAgent")
    provider = os.environ.get("LLM_PROVIDER", "fake").strip().lower()
    if provider == "fake":
        llm = FakeRecoveryLLM()
    elif provider == "openrouter":
        llm = OpenRouterRecoveryLLM()
    elif provider == "bedrock":
        llm = BedrockRecoveryLLM()
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER: {provider!r}")
    return RecoveryAgent(
        schedule=SeedSchedule(seed.alternatives),
        bus=SeedBus(seed.alternatives),
        cab=SeedCab(seed.alternatives),
        llm=llm,
        audit_log_path=audit_log_path,
    )


def build_demo_pipeline(
    data_dir: Path | None = None,
) -> tuple[SeedClock, SeedAdapter, JourneyMonitor]:
    """Load seed data and wire SeedClock, SeedAdapter, and JourneyMonitor."""
    seed = load_seed(data_dir)
    clock = SeedClock.from_timeline(
        seed.timeline,
        train_no=config.ARRIVING_TRAIN_NO,
        run_start_date=config.RUN_START_DATE,
    )
    adapter = SeedAdapter(seed.timeline)
    monitor = JourneyMonitor(
        journey=seed.journey,
        train_data=adapter,
        clock=clock,
        departing_status=seed.timeline.departing_train_status,
    )
    return clock, adapter, monitor


def run_tick(
    clock: Clock,
    adapter: TrainData,
    monitor: JourneyMonitor,
    cfg: Any = config,
    *,
    recovery_agent: RecoveryAgent | None = None,
) -> Envelope:
    """Run Monitor -> Uncertainty -> Risk -> Recovery and validate each stage."""
    global _DEFAULT_RECOVERY
    _ = adapter  # Adapter is wired into monitor; kept in signature for stage orchestration.
    now = clock.now()
    monitor_cache = _TICK_CACHE.get(monitor)
    if recovery_agent is None and monitor_cache is not None and now in monitor_cache:
        return monitor_cache[now]

    facts = Facts.model_validate(monitor.tick())
    uncertainty = Uncertainty.model_validate(compute_uncertainty(facts, cfg))
    risk = Risk.model_validate(compute_risk(facts, uncertainty, cfg))

    gate_value: Literal["OPEN", "CLOSED"] = (
        "OPEN" if risk.urgency in {Urgency.PREPARE, Urgency.ACT_NOW} else "CLOSED"
    )
    request_id = (
        f"{facts.journey_id}:{facts.connection_id}:{facts.emitted_at.isoformat(timespec='seconds')}"
    )

    preliminary = Envelope.model_validate(
        {
            "request_id": request_id,
            "facts": facts,
            "uncertainty": uncertainty,
            "risk": risk,
            "recovery": RecoveryGate(gate=gate_value),
        }
    )

    if gate_value == "CLOSED":
        recovery_section: Recovery | RecoveryGate = RecoveryGate(gate="CLOSED")
    else:
        agent = recovery_agent
        if agent is None:
            if _DEFAULT_RECOVERY is None:
                _DEFAULT_RECOVERY = build_demo_recovery()
            agent = _DEFAULT_RECOVERY
        raw_recovery = agent.run(preliminary, cfg)
        recovery_section = (
            Recovery.model_validate(raw_recovery)
            if isinstance(raw_recovery, Recovery)
            else RecoveryGate.model_validate(raw_recovery)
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
    if recovery_agent is None:
        _TICK_CACHE.setdefault(monitor, {})[now] = envelope
    return envelope


def reset(
    clock: SeedClock,
    monitor: JourneyMonitor,
    recovery_agent: RecoveryAgent | None = None,
) -> None:
    """Reset clock, monitor, recovery cache, and tick cache to restart from snapshot 1."""
    _TICK_CACHE.pop(monitor, None)
    clock.reset()
    monitor.reset()
    if recovery_agent is not None:
        recovery_agent.reset()
    elif _DEFAULT_RECOVERY is not None:
        _DEFAULT_RECOVERY.reset()
