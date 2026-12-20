"""Seed-only clock that steps through snapshot sim_time values."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Self

from rerouta.models.timeline import Timeline
from rerouta.ports.clock import Clock


class SeedClock(Clock):
    """Advance through distinct snapshot timestamps for demo replay."""

    def __init__(self, times: Sequence[datetime]) -> None:
        unique_sorted = tuple(sorted(set(times)))
        if not unique_sorted:
            raise ValueError("SeedClock requires at least one timestamp")
        self._times = unique_sorted
        self._index = 0

    @classmethod
    def from_timeline(
        cls,
        timeline: Timeline,
        *,
        train_no: str,
        run_start_date: date,
    ) -> Self:
        """Build a clock from the snapshots matching a single train run."""
        times = [
            snap.sim_time
            for snap in timeline.snapshots
            if snap.train_no == train_no and snap.run_start_date == run_start_date
        ]
        return cls(times)

    def now(self) -> datetime:
        """Return the active snapshot's sim_time."""
        return self._times[self._index]

    @property
    def total_ticks(self) -> int:
        """Total number of distinct snapshot timestamps."""
        return len(self._times)

    @property
    def has_next(self) -> bool:
        """Whether another snapshot timestamp remains."""
        return self._index + 1 < len(self._times)

    def advance(self) -> datetime:
        """Move to the next snapshot timestamp, staying at the last one if already there."""
        if self.has_next:
            self._index += 1
        return self.now()

    def reset(self) -> datetime:
        """Return to the first snapshot timestamp."""
        self._index = 0
        return self.now()
