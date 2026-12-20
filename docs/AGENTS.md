# Rerouta build rules

Rerouta watches a connecting train journey, estimates the risk of missing the connection under uncertain data, and plans a recovery when the connection is lost. This is a hackathon demo (WeMakeDevs AWS) built with production boundaries.

## Read first

- Read every file in `/docs` before writing code.
- If two docs still conflict after the decisions below, stop and list the conflict. Do not pick silently.

## Resolved decisions (these override the docs)

1. **One route only:** BBS -> HWH (train 12000, run_start_date 2026-12-20), then HWH -> NDLS (train 12001). Kanpur and Tundla are removed. Never add other routes.
2. **Delays:** snapshot 1 = 0 min (ETA 12:10), snapshot 2 = 35 min (ETA 12:45), snapshot 3 = 65 min (ETA 13:15, data 25 min old). Seed data lives in `Input_JourneyMonitorAgent.md`.
3. **Risk labels:** `ConnectionEngine.md` is the source of truth: SAFE, WATCH, AT_RISK, LIKELY_MISS, plus BROKEN, MISSED, UNKNOWN. Never use "safe / at risk / will miss".
4. **p_miss:** keep the rule. Use `sigma_early` when slack < 0 and `sigma_late` when slack >= 0. Expected outputs, which tests must match:

   | Snapshot | slack | sigma_late | sigma_early | p_miss | confidence | risk | urgency |
   |---|---|---|---|---|---|---|---|
   | 1 | +15 | 31.2 | 25.0 | ~0.32 | ~0.89 HIGH | WATCH | WATCH |
   | 2 | -25 | 32.0 | 12.3 | ~0.98 | ~1.0 HIGH | LIKELY_MISS | ACT_NOW |
   | 3 | -50 | 44.2 | 17.0 | ~0.998 | 0.66 MEDIUM | LIKELY_MISS | ACT_NOW |

   The old 0.87 is wrong. Compute with departing_sigma = 3.0 and round to 3 decimals in tests. Allow a small tolerance on snapshot 1 and 2 values, but exact enums must match. If you get different numbers, show me your calculation and stop.
5. **Slack formula:** `min_transfer_minutes` is the walking and platform time. `boarding_cutoff_minutes` is applied to the departure only. `extra_walk_if_platform_changed` = 5 (config).
6. **Recovery scope:** Stage 2 only (a new journey from HWH to NDLS). Stage 1 is cut.
7. **Recovery data:** create `alternatives.json` yourself. See "Recovery seed data" below.

## Core rules

- Pipeline: Monitor -> Uncertainty -> Risk -> Recovery. One growing envelope: `facts`, `uncertainty`, `risk`, then `recovery`. Each stage adds its own section and never edits earlier ones.
- `null` means unknown. Never use `0` or `""` for missing data.
- Code does arithmetic, thresholds, lookups, and validation. The LLM only does judgment and language. Never let an LLM compute a time.
- All times are ISO 8601 with `+05:30`.
- Match snapshots on BOTH `train_no` and `run_start_date`. Never fall back to "latest for this train number".
- All tuning constants (0.1, 0.5, 15, 10, 0.6, thresholds, caps) live in one config file. They are guesses. Do not describe them as scientific in code, comments, or the README.
- Ports and adapters: `TrainData`, `Schedule`, `Bus`, `Cab`, `Notifier`, `LLM` are interfaces. Build only the seed adapters plus the Bedrock LLM adapter. No real NTES, booking, payment, GPS, or maps.
- `sim_time` exists only inside the seed adapter. Staleness uses `now - fetched_at` through a clock interface that the seed adapter overrides.

## Tech rules

- Python 3.12+, FastAPI, Pydantic v2 (strict mode, no defaults on required fields). Type hints everywhere.
- Test with pytest. Lint with ruff.
- No new dependency without telling me why.
- Handle errors explicitly. No bare `except`. No deprecated APIs.
- Keep it simple. Follow the folder layout below unless you explain why a change is needed.

```
rerouta/
  config.py            # all constants
  models/              # Pydantic models: journey, snapshot, envelope
  ports/               # interfaces
  adapters/seed/       # SeedAdapter etc.
  adapters/llm/        # fake + bedrock
  stages/              # monitor.py, uncertainty.py, risk.py, recovery/
  pipeline.py
  api.py
  data/                # journey.json, train_status_timeline.json, alternatives.json
tests/
docs/
```

## Recovery seed data (`data/alternatives.json`)

- Trains HWH -> NDLS: at least 3, with different departure times and seat counts.
- One road option (cab or bus) from HWH to ASN (Asansol), with a train from ASN to NDLS that it connects to (`onward_train_id`, must exist in the table).
- Include on purpose:
  - one option that departs before the traveler can leave the station (rejected by the time check),
  - one option from a different pickup point (rejected as unreachable),
  - one option with 0 seats (rejected).
- Each option has: `id`, `type`, `from`, `to`, `departs_at`, `arrives_at`, `price_inr`, `seats_available`, `reliability` (a fixed table value, not computed).
- `leave_station_at = expected_arrival + exit_minutes` (config, default 10), computed by code.
- Numbers are made-up sample values. Label them as sample data in the file.

## How to work

- Build in the order below. Stop after each step and show me the real test output, including failures. Never claim success without running the tests.
- Inspect existing code before changing it. Do not narrate routine tool use.
- Use the LLM only from step 8. Steps 1 to 7 run with no LLM.
- If something is unclear and a wrong guess would cost real time, ask me. Otherwise choose the simplest option and tell me.

## Build steps

1. **Setup.** Repo layout, Pydantic models (journey, timeline, envelope), config file. The app fails at startup on bad seed data.
2. **Seed data.** Create `journey.json` and `train_status_timeline.json` from the docs, plus the trap snapshot (train 12000, `run_start_date` 2026-12-19, delay 120). Build `SeedAdapter` behind the `TrainData` port.
3. **Monitor (code only).** Packet, derived values, flags, events. Tests: the trap snapshot is ignored, `staleness_minutes` = 25 for snapshot 3, `platform_changed` is true for snapshot 2, a missing `run_start_date` fails at startup.
4. **Uncertainty Engine.** Pure function. Test against the table above (sigma_late 44.2, sigma_early 17.0, confidence 0.66 MEDIUM for snapshot 3).
5. **Connection Risk.** Pure function. Test slack, p_miss, the bands, the urgency table, `stable`, and the special cases (cancelled -> BROKEN, null ETA -> UNKNOWN, actual arrival after cutoff -> MISSED).
6. **End-to-end CLI.** Run all 3 snapshots and print the envelope. Checkpoint: the output must match the table. Do not continue until it does.
7. **Recovery, code parts.** Gate (PREPARE or ACT_NOW only), input validation, `leave_station_at`, reachability and seat checks, grounding check, loop and budget limits, caching by `request_id`, audit log. Use a fake LLM that returns a fixed ranking.
8. **Recovery with a real LLM.** Bedrock adapter (check the hackathon rules page for the allowed model and service first). Schema validation, one retry, foreign-field stripping, boldness rule from `confidence_level`.
9. **API and trace.** FastAPI: `POST /simulate-next`, `GET /state`, `GET /trace`. Every agent step is logged into the trace.
10. **UI.** Fog band on a timeline, risk meter, 3 ranked option cards, "Plan changed" banner, trace panel. Keep it simple and readable on a projector.
11. **SHOULD items, only if steps 1 to 10 pass:** Cheapest/Fastest toggle, one-line explanation per card, approval screen.

## Never build

Real NTES scraping, booking or payment, login or accounts, multiple routes, GPS, Google Maps, walking-speed or station-layout models, ML training on delay data, mobile app, SMS or notifications, any agent that does nothing visible on screen.

If a feature does not improve the fog band, the re-rank, or the feasibility rejection, it is a SHOULD at best.
