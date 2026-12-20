"""User-input adapter behind the TrainData port for CUSTOM scenario mode."""

from datetime import date, datetime, time, timedelta, timezone

from rerouta.models.enums import RunningStatus, Source
from rerouta.models.timeline import Snapshot
from rerouta.models.types import IST_OFFSET
from rerouta.ports.train_data import TrainData


class UserInputAdapter(TrainData):
    """Builds one Snapshot from user-supplied timings in the same shape as seed JSON."""

    def __init__(
        self,
        *,
        train_no: str,
        run_start_date: date,
        station: str,
        scheduled_arrival_time: time,
        delay_minutes: int,
        data_age_minutes: int = 0,
        platform: str | None = None,
        now: datetime | None = None,
    ) -> None:
        sched_arrival_dt = datetime.combine(
            run_start_date,
            scheduled_arrival_time,
            tzinfo=timezone(IST_OFFSET),
        )
        expected_arrival_dt = sched_arrival_dt + timedelta(minutes=delay_minutes)
        sim_time = now if now is not None else sched_arrival_dt - timedelta(minutes=90)
        fetched_at = sim_time - timedelta(minutes=data_age_minutes)

        self._snapshot = Snapshot(
            sim_time=sim_time,
            train_no=train_no,
            run_start_date=run_start_date,
            fetched_at=fetched_at,
            source=Source.SEED,
            running_status=RunningStatus.RUNNING,
            last_station="BLS",
            last_station_crossed_at=fetched_at - timedelta(minutes=10),
            delay_minutes=delay_minutes,
            next_stoppage="KGP",
            expected_arrival={station: expected_arrival_dt},
            platform={station: platform} if platform else None,
            platform_confirmed=bool(platform),
        )

    @property
    def snapshot(self) -> Snapshot:
        """Return the built snapshot."""
        return self._snapshot

    def get_train_status(
        self,
        train_no: str,
        run_start_date: date,
        now: datetime,
    ) -> Snapshot | None:
        """Return the user-supplied snapshot if train_no, run_start_date, and sim_time match."""
        if (
            self._snapshot.train_no == train_no
            and self._snapshot.run_start_date == run_start_date
            and self._snapshot.sim_time <= now
        ):
            return self._snapshot
        return None
