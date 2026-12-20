"""Seed adapters for Schedule, Bus, and Cab backed by AlternativesCatalog."""

from rerouta.models.alternatives import AlternativeOption, AlternativesCatalog
from rerouta.models.enums import OptionType
from rerouta.ports.bus import Bus
from rerouta.ports.cab import Cab
from rerouta.ports.schedule import Schedule


class SeedSchedule(Schedule):
    """Train schedule lookup from seed alternatives.json."""

    def __init__(self, catalog: AlternativesCatalog) -> None:
        self._trains = [opt for opt in catalog.options if opt.type == OptionType.TRAIN]
        self._by_id = {opt.id: opt for opt in self._trains}

    def list_trains(self) -> list[AlternativeOption]:
        return list(self._trains)

    def get_train(self, train_id: str) -> AlternativeOption | None:
        return self._by_id.get(train_id)


class SeedBus(Bus):
    """Bus lookup from seed alternatives.json."""

    def __init__(self, catalog: AlternativesCatalog) -> None:
        self._buses = [opt for opt in catalog.options if opt.type == OptionType.BUS]

    def list_buses(self) -> list[AlternativeOption]:
        return list(self._buses)


class SeedCab(Cab):
    """Cab lookup from seed alternatives.json."""

    def __init__(self, catalog: AlternativesCatalog) -> None:
        self._cabs = [opt for opt in catalog.options if opt.type == OptionType.CAB]

    def list_cabs(self) -> list[AlternativeOption]:
        return list(self._cabs)
