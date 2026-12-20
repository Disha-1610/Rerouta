"""Train status lookup. Match train number and run start date together."""

from datetime import date, datetime
from typing import Protocol

from rerouta.models.timeline import Snapshot


class TrainData(Protocol):
    def get_train_status(
        self,
        train_no: str,
        run_start_date: date,
        now: datetime,
    ) -> Snapshot | None:
        """Latest snapshot for this train and this run date at `now`.

        Return None when nothing matches. Do not substitute another day.
        """
