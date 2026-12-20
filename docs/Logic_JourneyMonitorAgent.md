First, split the work



Most of your list (A to G) is code, not LLM. The LLM should only do the small part that needs judgment.



| Handled by code | Handled by LLM |

|---|---|

| Watch list, run date, start/stop | Classify ambiguous status text (e.g. "regulated", "diverted via X") |

| Polling interval and backoff | Decide whether a change is \*meaningful\* when rules don't clearly cover it |

| Schema validation, broken data rejection | Judge whether two conflicting readings look plausible |

| Source failover, staleness math | Write the short `reason` for each event |

| Frozen data and jump detection (flags) | Set event priority when thresholds are borderline |

| Heartbeat timer, debounce | |

| All arithmetic (delay, buffer, time diff) | |



Why: the LLM is bad at date math and slow at polling. Code is cheap, testable, and predictable. The LLM sees only data that code has already cleaned.







1. Responsibility (one sentence)



The Monitor reports verified facts and meaningful changes about the tracked trains, and it does not judge connection risk, confidence, or recovery options.







2. How the agent understands the input



Code builds one compact context packet for each call. The agent never sees raw files.



```

packet = {

 connection:       { id, station, min\_transfer, boarding\_cutoff, arriving\_leg, departing\_leg },

 current:          latest accepted snapshot (arriving train) + departing\_train\_status,

 previous:         last accepted snapshot (for comparison),

 derived (by code): delay\_change, trend, staleness\_min, buffer\_min, minutes\_to\_departure, run\_date,

 flags (by code):   frozen, jump\_unconfirmed, source\_conflict, platform\_changed, status\_changed,

 phase:            PRE\_START | RUNNING | TRANSFER | DONE

}

```



How it reads the packet:

\- Phase tells it what kind of events matter right now.

\- Derived gives it numbers. It must use these and never recompute them.

\- Flags tell it what code already noticed. Its job is to judge them, not find them.







3. Missing data check



Code runs the check before the LLM. The LLM receives a `missing` list and decides how to report it.



| Missing field | What it breaks | Handling |

|---|---|---|

| `expected\_arrival\[station]` | Core ETA | Emit `DATA\_GAP`, keep last known value, mark `unknown` |

| `fetched\_at` | Staleness | Treat as unknown freshness, flag it |

| `platform` / `platform\_confirmed` | Platform events | Report "platform unknown", never guess |

| `last\_station\_crossed\_at` | "Is it moving?" | Flag `movement\_unverified` |

| `departing\_train\_status` | Connecting-train events | Emit `DATA\_GAP` for the departing train |

| `run\_date` / train start date | Wrong-day mix-up | Hard stop. See note below |



Important gap in your input: `journey.json` and the snapshots have no run start date. You said the same train number can run on two days at once. Add `run\_start\_date` to each leg and to each snapshot. Without it, the Monitor can track yesterday's train.



Rule: the agent never fills missing values. It reports "unknown" and moves on.



\# Relevant vs noise context



\- Relevant: the current connection pair, the latest accepted snapshot, the previous one, the derived numbers, and the flags.

\- Noise (code removes it): old snapshots beyond the previous one, other connections' data, raw rejected responses, `source: seed`, passenger name and PNR.

\- Isolation: one call handles one connection pair. For 3+ legs, code runs the agent once per pair, so contexts never mix.

\- Preserving across steps: code keeps a compact state summary (last accepted state, open events, last event sent). The agent gets this summary, not the full history.

\- Compression: older readings become one line, e.g. `delay: 10 → 35 → 65, trend: growing`.







4. Output fields



Returns:



```

{

 connection\_id,

 phase,

 events: \[{

   type,            // enum: DELAY\_CHANGE, BUFFER\_CROSSED, PLATFORM\_CHANGE, STATUS\_CHANGE,

                    //       DEPARTING\_TRAIN\_CHANGE, ARRIVED, DATA\_GAP, DATA\_BLACKOUT, JOURNEY\_INVALID

   priority,        // HIGH | NORMAL

   evidence,        // which input field(s) and values support it

   reason           // one short sentence

 }],

 wake\_downstream,   // true | false

 state\_summary      // compact facts only

}

```



Never returns:

\- Miss probability or "connection likely missed"

\- Confidence scores (Uncertainty Engine owns this)

\- Recovery suggestions, alternative trains, buses, or cabs

\- Any number not present in the packet

\- Advice to the passenger



Your sample data shows why: 13:15 arrival vs 13:00 departure is a clear miss, but the Monitor only reports "delay 65, buffer crossed". The Connection Risk agent decides what that means.







5. Stop and escalation conditions



Stop (normal):

\- Phase is `DONE` (journey complete or connection made)

\- Actual arrival is confirmed and the transfer phase is handed off

\- No meaningful change, and it is not a heartbeat tick



Escalate (wake downstream with HIGH priority):

\- Buffer crossed or connection under about 60 minutes with any meaningful change

\- Cancelled, diverted past the connection station, or short-terminated

\- `DATA\_BLACKOUT` (all sources down)

\- `JOURNEY\_INVALID` (passenger on the wrong train or missed leg 1). Go straight to Recovery.



Ask code to re-poll instead of deciding (once):

\- Jump flag is `unconfirmed`. The agent returns `NEEDS\_CONFIRMATION`. It does not emit a delay event on one reading.



Stop with error:

\- Required packet fields missing (run date), or the same input seen twice with no change.







6. Deterministic guardrails (enforced by code, not the prompt)



| Guardrail | Action |

|---|---|

| Output schema validation | Invalid JSON or wrong types: one retry, then return `MONITOR\_ERROR` and keep the last good state |

| Enum check | Unknown event `type` or `priority`: drop that event |

| Foreign field stripping | Any field outside the schema (e.g. `risk`, `recommendation`) is deleted by code |

| Evidence check | Every event must cite a field and value that exist in the packet. If not, drop it. This blocks hallucination |

| Number check | Any delay or time in the output must match the packet. If not, reject |

| Time format check | Only ISO 8601 with `+05:30` |

| Loop / step cap | Max 1 LLM call per tick, max 1 retry. Same output 3 ticks in a row with no input change: stop and log |

| Tool allow-list | Only `get\_train\_status(train\_no, run\_date, now)`. No other tools |

| Debounce | Code suppresses events under the delay threshold (e.g. under 5 min change) before the LLM sees them |

| Rate limit / backoff | Code controls polling. The agent cannot change intervals |

| Last-good-state rule | A rejected output never overwrites the stored state |







One design note



The frozen data rule in your list is the most important one for fog. "No update" is not "no change". Code should compute `staleness\_min` and the `frozen` flag, and the Monitor must report it as a data fact ("no new reading for 25 min"). It must not say "on time". Your snapshot 3 (25 minutes old) is the test case.



Rules the Monitor must follow

Match on both fields. A snapshot is used only if train\_no and run\_start\_date both equal the leg's values. Otherwise, discard it and log a warning.

Never silently fall back to "latest status for this train number". That is the exact bug you described.

Add the field to your Pydantic models as a required date type, with no default. A missing value should fail at startup.

Add a trap case to the seed data. Put a snapshot for the same train\_no with run\_start\_date: "2026-12-19" and a different delay. A test should prove the Monitor ignores it.

In production, run\_start\_date is not on the ticket directly. The ticket shows the journey date at your boarding station. Work back to the origin date using the train's schedule day offset at that station. Compute this in the adapter, not in the Monitor.

NTES running-status lookups need the start date as an input. This is why the field belongs in the normalized format.

# JourneyMonitor Output Format



Key idea
The Monitor sends one JSON object per connection, per tick. Downstream agents read facts only. The two consumers need different parts of it, so the output has separate sections for each.


- Connection Risk needs: ETAs, delay, buffer, platforms. These are the numbers for its math.

- Uncertainty Engine needs: how fresh the data is, how reliable it is, and which flags fired. This tells it how much to trust those numbers.

The Monitor does not compute risk or confidence. It only supplies the ingredients.



Output schema

```json

{

 "schema_version": "1.0",

 "journey_id": "J-001",

 "connection_id": "C1",

 "emitted_at": "2026-12-20T10:30:00+05:30",

 "phase": "RUNNING",

 "wake_downstream": true,

 "priority": "HIGH",



 "arriving_train": {

   "train_no": "12000",

   "run_start_date": "2026-12-20",

   "running_status": "RUNNING",

   "delay_minutes": 65,

   "delay_trend": "GROWING",

   "last_station": "KGP",

   "last_station_crossed_at": "2026-12-20T10:00:00+05:30",

   "scheduled_arrival": "2026-12-20T12:10:00+05:30",

   "expected_arrival": "2026-12-20T13:15:00+05:30",

   "arrival_is_actual": false,

   "platform": "14",

   "platform_confirmed": true,

   "platform_changed": true

 },



 "departing_train": {

   "train_no": "12001",

   "run_start_date": "2026-12-20",

   "running_status": "RUNNING",

   "delay_minutes": 0,

   "scheduled_departure": "2026-12-20T13:00:00+05:30",

   "expected_departure": "2026-12-20T13:00:00+05:30",

   "platform": "3",

   "platform_confirmed": true

 },



 "connection": {

   "station": "HWH",

   "min_transfer_minutes": 30,

   "boarding_cutoff_minutes": 5

 },



 "data_quality": {

   "source": "ntes",

   "fetched_at": "2026-12-20T10:05:00+05:30",

   "staleness_minutes": 25,

   "frozen": false,

   "jump_unconfirmed": false,

   "source_conflict": false,

   "movement_verified": true,

   "missing_fields": []

 },



 "events": [

   {

     "type": "BUFFER_CROSSED",

     "priority": "HIGH",

     "evidence": [

       {"field": "arriving_train.delay_minutes", "value": 65},

       {"field": "arriving_train.expected_arrival", "value": "2026-12-20T13:15:00+05:30"}

     ],

     "reason": "Expected arrival is after the departing train's scheduled departure."

   }

 ],



 "history_summary": "delay: 10 -> 35 -> 65, trend: growing"

}

```

Who uses what

| Section | Connection Risk uses | Uncertainty Engine uses |

||||

| `arriving_train.expected_arrival`, `delay_minutes` | Yes, core math | Yes, to check plausibility |

| `departing_train.*` | Yes (its delay, platform, cancel status) | Yes |

| `connection.*` | Yes (`min_transfer`, `boarding_cutoff`) | Yes (cutoff timing) |

| `platform`, `platform_confirmed`, `platform_changed` | Walking time risk | Platform change uncertainty |

| `data_quality.staleness_minutes` | No | Yes, main input |

| `data_quality.frozen`, `jump_unconfirmed`, `source_conflict` | No | Yes |

| `data_quality.movement_verified` | No | Yes ("is the train really moving?") |

| `data_quality.missing_fields` | Skip math if ETA missing | Lowers trust |

| `events[]` | Why it was woken | Context |

| `priority`, `wake_downstream` | Scheduling | Scheduling |







Design rules

- Every time is ISO 8601 with `+05:30`. No mixed formats.

- `null` means unknown. Never use `0` or an empty string for missing data. A delay of `0` means "on time". `null` means "we do not know". Mixing these is a serious bug.

- `arrival_is_actual` tells Connection Risk if the ETA is a prediction or a fact. When the train arrives, set it to `true` and move `phase` to `TRANSFER`.

- Enums only for `running_status`, `delay_trend`, `phase`, `priority`, event `type`. Free text appears only in `reason`.

- Code computes `delay_trend`, `staleness_minutes`, `platform_changed`, and all flags. The LLM does not produce these. Code merges them into the final object after validating the LLM's `events` and `reason`.

- Separate facts from events. The state sections (`arriving_train`, `departing_train`, `data_quality`) are always sent in full. `events` lists only what changed. Downstream agents can use the state without reading events.

| Field | Allowed values |

|||

| `phase` | `PRE_START`, `RUNNING`, `TRANSFER`, `DONE`, `INVALID` |

| `running_status` | `NOT_STARTED`, `RUNNING`, `CANCELLED`, `PARTIALLY_CANCELLED`, `DIVERTED`, `SHORT_TERMINATED`, `RESCHEDULED`, `TERMINATED`, `UNKNOWN` |

| `delay_trend` | `GROWING`, `RECOVERING`, `STABLE`, `UNKNOWN` |

| `priority` | `HIGH`, `NORMAL` |

| `event.type` | `DELAY_CHANGE`, `BUFFER_CROSSED`, `PLATFORM_CHANGE`, `STATUS_CHANGE`, `DEPARTING_TRAIN_CHANGE`, `ARRIVED`, `DATA_GAP`, `DATA_BLACKOUT`, `JOURNEY_INVALID`, `NEEDS_CONFIRMATION` |


What is not in this output

- No `miss_probability`, `risk_level`, or "likely missed". Connection Risk owns this.

- No `confidence` score. The Uncertainty Engine owns this.

- No recovery options, buses, or cabs.

- No numbers that are not in the input.


This matches the boundary from the last answer: the Monitor says "buffer crossed, data is 25 minutes old". Other agents decide what that means.

One problem to fix in your input

`staleness_minutes` is computed as `sim_time - fetched_at`. In production, use `now - fetched_at`, not `sim_time`. Keep `sim_time` only in the seed adapter, otherwise the demo and production will behave differently.



