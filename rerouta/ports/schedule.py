"""Schedule port for alternative trains."""

from typing import Protocol

from rerouta.models.alternatives import AlternativeOption


class Schedule(Protocol):
    def list_trains(self) -> list[AlternativeOption]:
        """Return available train options."""

    def get_train(self, train_id: str) -> AlternativeOption | None:
        """Look up a single train by id, or None if missing."""
