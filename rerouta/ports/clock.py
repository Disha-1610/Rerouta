"""Clock used for staleness.

The seed adapter overrides this so `now` is the active snapshot's sim_time.
sim_time does not leave that adapter.
"""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Timezone-aware current time."""
