"""Seed JSON adapter behind the TrainData port."""

from datetime import date, datetime

from rerouta.models.timeline import Snapshot, Timeline
from rerouta.ports.train_data import TrainData


class SeedAdapter(TrainData):
    """Replay snapshots from a validated Timeline."""

    def __init__(self, timeline: Timeline) -> None:
        self._snapshots = tuple(timeline.snapshots)

    def get_train_status(
        self,
        train_no: str,
        run_start_date: date,
        now: datetime,
    ) -> Snapshot | None:
        """Return the latest snapshot with sim_time <= now matching train_no and run_start_date."""
        matches = [
            snap
            for snap in self._snapshots
            if snap.train_no == train_no
            and snap.run_start_date == run_start_date
            and snap.sim_time <= now
        ]
        if not matches:
            return None
        return max(matches, key=lambda snap: snap.sim_time)
