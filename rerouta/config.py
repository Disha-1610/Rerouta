"""Every tuning number used by the pipeline.

These values are guesses for the demo. They are not fitted to railway data.
"""

from datetime import date
from pathlib import Path

# The only route. Startup rejects any other journey.
JOURNEY_ID = "J-001"
ARRIVING_TRAIN_NO = "12000"
DEPARTING_TRAIN_NO = "12001"
ARRIVING_FROM = "BBS"
CONNECTION_STATION = "HWH"
DESTINATION = "NDLS"
RUN_START_DATE = date(2026, 12, 20)

# Slack.
# min_transfer_minutes already includes walking and platform time.
# boarding_cutoff_minutes is subtracted from the departure only.
# This extra walk is added only when the arriving platform changed.
EXTRA_WALK_IF_PLATFORM_CHANGED_MINUTES = 5

# Uncertainty window. Added together, then split into late and early sides.
SIGMA_BASE_MINUTES = 5.0
SIGMA_PER_MINUTE_TO_ARRIVAL = 0.1
SIGMA_PER_STALENESS_MINUTE = 0.5
SIGMA_FROZEN_MINUTES = 15.0
SIGMA_JUMP_UNCONFIRMED_MINUTES = 10.0
SIGMA_SOURCE_CONFLICT_MINUTES = 10.0
SIGMA_STALE_UNKNOWN_MINUTES = 20.0
SIGMA_LATE_GROWING_FACTOR = 1.3
SIGMA_LATE_OTHER_FACTOR = 1.0
SIGMA_EARLY_GROWING_FACTOR = 0.5
SIGMA_EARLY_OTHER_FACTOR = 0.8

# Confidence starts at 1 and is multiplied by each penalty that applies.
STALENESS_CONFIDENCE_SCALE_MINUTES = 60.0
PENALTY_FROZEN = 0.6
PENALTY_JUMP_UNCONFIRMED = 0.7
PENALTY_SOURCE_CONFLICT = 0.6
PENALTY_NOT_MOVING_VERIFIED = 0.7
PENALTY_MISSING_FIELDS = 0.8
PENALTY_PLATFORM_UNCONFIRMED = 0.9
PENALTY_STALE_UNKNOWN = 0.5
CONFIDENCE_HIGH_MIN = 0.75
CONFIDENCE_MEDIUM_MIN = 0.5

# Fixed spread assumed for the departing train inside p_miss.
DEPARTING_SIGMA_MINUTES = 3.0

# p_miss bands. The higher band owns the shared edge, and LIKELY_MISS is strict.
# SAFE: p < 0.10
# WATCH: 0.10 <= p < 0.35
# AT_RISK: 0.35 <= p <= 0.70
# LIKELY_MISS: p > 0.70
P_MISS_WATCH_MIN = 0.10
P_MISS_AT_RISK_MIN = 0.35
P_MISS_LIKELY_MISS_ABOVE = 0.70

# How far the stable check nudges the ETA, in sigmas.
STABLE_SIGMA_STEPS = 1.0

# Recovery. leave_station_at = expected_arrival + EXIT_MINUTES.
EXIT_MINUTES = 10
TIGHT_MARGIN_MINUTES = 30
ONWARD_BUFFER_MINUTES = 30
MAX_RECOVERY_CANDIDATES = 5
MAX_TOOL_CALLS = 4
MAX_LLM_TURNS = 3
MAX_VALIDATION_RETRIES = 1
MAX_ALTERNATIVES = 2
# The recovery doc requires a cap and does not give a number. These two are guesses.
RECOVERY_TOKEN_CAP = 8000
RECOVERY_TIMEOUT_SECONDS = 30.0

# Monitor. Changes smaller than this are not events. The 60 is the "about 60 minutes" wake rule.
DELAY_CHANGE_MIN_MINUTES = 5
WAKE_WITHIN_MINUTES = 60
FROZEN_STALENESS_MINUTES = 20
JUMP_UNCONFIRMED_DELTA_MINUTES = 45


def default_data_dir() -> Path:
    return Path(__file__).resolve().parent / "data"
