"""Cab port for road alternatives."""

from typing import Protocol

from rerouta.models.alternatives import AlternativeOption


class Cab(Protocol):
    def list_cabs(self) -> list[AlternativeOption]:
        """Return available cab options."""
