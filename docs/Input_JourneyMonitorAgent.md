



Files you need for the Journey Monitor



1 `journey.json`: the passenger's trip (static).

2 `train_status_timeline.json`: train status snapshots over time (replayed in the demo).



(`alternatives.json` for trains, buses and cabs belongs to the Recovery Agent, not the Monitor.)



1. `journey.json`



{
  "journey_id": "J-001",
  "passenger": { "name": "Demo Passenger", "pnr": "1234567890" },
  "legs": [
    {
      "leg_id": "L1",
      "train_no": "12000",
      "run_start_date": "2026-12-20",
      "train_name": "Sample Express A",
      "from_station": "BBS",
      "to_station": "HWH",
      "scheduled_departure": "2026-12-20T06:00:00+05:30",
      "scheduled_arrival": "2026-12-20T12:10:00+05:30"
    },
    {
      "leg_id": "L2",
      "train_no": "12001",
      "run_start_date": "2026-12-20",
      "train_name": "Sample Express B",
      "from_station": "HWH",
      "to_station": "NDLS",
      "scheduled_departure": "2026-12-20T13:00:00+05:30",
      "scheduled_arrival": "2026-12-21T05:00:00+05:30"
    }
  ],
  "connections": [
    {
      "connection_id": "C1",
      "arriving_leg": "L1",
      "departing_leg": "L2",
      "station": "HWH",
      "min_transfer_minutes": 30,
      "boarding_cutoff_minutes": 5
    }
  ]
}

Required fields:



| Field | Why it is needed |

|---|---|

| `train_no` | Key to look up live status |

| `from_station`, `to_station` | Station codes (use codes, not names) |

| `scheduled_departure`, `scheduled_arrival` | Baseline to measure delay against |

| `connections[].station` | Where the transfer happens |

| `min_transfer_minutes` | Walking and platform-change time. Used by the Connection Risk agent |

| `boarding_cutoff_minutes` | Last moment you can board before departure. Used by the Uncertainty Engine |



2. `train_status_timeline.json`



Each entry is one snapshot, like one call to NTES at one moment.



{
  "journey_id": "J-001",
  "snapshots": [
    {
      "sim_time": "2026-12-20T08:00:00+05:30",
      "train_no": "12000",
      "run_start_date": "2026-12-20",
      "fetched_at": "2026-12-20T07:59:30+05:30",
      "source": "seed",
      "running_status": "RUNNING",
      "last_station": "BLS",
      "last_station_crossed_at": "2026-12-20T07:50:00+05:30",
      "delay_minutes": 10,
      "next_stoppage": "KGP",
      "expected_arrival": { "HWH": "2026-12-20T12:20:00+05:30" },
      "platform": { "HWH": "9" },
      "platform_confirmed": false
    },
    {
      "sim_time": "2026-12-20T09:30:00+05:30",
      "train_no": "12000",
      "run_start_date": "2026-12-20",
      "fetched_at": "2026-12-20T09:29:45+05:30",
      "source": "seed",
      "running_status": "RUNNING",
      "last_station": "BLS",
      "last_station_crossed_at": "2026-12-20T09:15:00+05:30",
      "delay_minutes": 35,
      "next_stoppage": "KGP",
      "expected_arrival": { "HWH": "2026-12-20T12:45:00+05:30" },
      "platform": { "HWH": "14" },
      "platform_confirmed": true
    },
    {
      "sim_time": "2026-12-20T10:30:00+05:30",
      "train_no": "12000",
      "run_start_date": "2026-12-20",
      "fetched_at": "2026-12-20T10:05:00+05:30",
      "source": "seed",
      "running_status": "RUNNING",
      "last_station": "KGP",
      "last_station_crossed_at": "2026-12-20T10:00:00+05:30",
      "delay_minutes": 65,
      "next_stoppage": "HWH",
      "expected_arrival": { "HWH": "2026-12-20T13:15:00+05:30" },
      "platform": { "HWH": "14" },
      "platform_confirmed": true
    }
  ],
  "departing_train_status": {
    "train_no": "12001",
    "run_start_date": "2026-12-20",
    "delay_minutes": 0,
    "expected_departure": { "HWH": "2026-12-20T13:00:00+05:30" },
    "platform": { "HWH": "3" },
    "platform_confirmed": true
  }
}


Required fields and what they feed:



| Field | Used by |

|---|---|

| `sim_time` | Demo clock. The monitor returns the latest snapshot where `sim_time <= now` (seed only, remove in production) |

| `fetched_at` | Uncertainty Engine. `sim_time - fetched_at` = how stale the data is. Notice snapshot 3 is 25 minutes old |

| `source` | `"seed"` or `"ntes"`. Useful for logs |

| `delay_minutes` | Connection Risk math |

| `expected_arrival` (per station) | Connection Risk math. This is the key number |

| `platform` + `platform_confirmed` | Uncertainty Engine (platform change risk) |

| `last_station` + `last_station_crossed_at` | Uncertainty Engine (is the train really moving?) |

| `running_status` | Detect cancelled, diverted or terminated trains |



Why this timeline tells a story



- Snapshot 1: small delay, connection is safe.

- Snapshot 2: delay grows and the platform changes. Risk goes up.

- Snapshot 3: the data is stale and the delay is big. The Uncertainty Engine shows low confidence, the Connection Risk shows connection likely missed, and the Recovery Agent triggers. That is your "wow" moment.



Check the math: expected arrival 13:15 vs departure 13:00 is already a miss. So the Monitor only reports facts. The decision comes from the other agents.



Rules to keep it production-safe



- The Monitor calls one interface, for example `get_train_status(train_no, now)`.

- Two adapters implement it: `SeedAdapter` (reads these files) and `NtesAdapter` (scrapes or calls NTES, then converts to this same shape).

- All times are ISO 8601 with `+05:30`. No mixed formats.

- Validate both files with Pydantic models. A bad seed file should fail loudly at startup, not silently in the demo.

- Do not fine-tune a model to read NTES. Write a normal parser that outputs this schema. It is cheaper, testable and predictable. Use an LLM only if the page layout is too messy for a parser.



The train numbers, times and delays above are made-up sample values. Replace them with real train numbers and timings before you record the demo.

