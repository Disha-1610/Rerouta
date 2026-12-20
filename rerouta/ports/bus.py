"""Bus port for road alternatives."""

from typing import Protocol

from rerouta.models.alternatives import AlternativeOption


class Bus(Protocol):
    def list_buses(self) -> list[AlternativeOption]:
        """Return available bus options."""
