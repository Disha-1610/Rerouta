# Rerouta

**Rerouta** is an agentic, multimodal journey-recovery system that monitors a connecting train trip (for example : `BBS -> HWH` on `12000`, then `HWH -> NDLS` on `12001`), quantifies arrival uncertainty and connection-miss risk under stale or changing data, and plans feasible backup journeys (alternate trains, cab/bus + onward train) when a connection is at risk.

## Key Ideas

- **Uncertainty-aware risk ("Fog Band"):** Stale readings, unconfirmed platforms, and growing delays widen the arrival ETA window (`sigma_early`, `sigma_late`) and lower confidence before computing `p_miss` and `urgency`.
- **Code-first guardrails:** All time math, slack, thresholds, candidate filtering, grounding checks, and option-count limits run deterministically in Python (`rerouta/config.py` holds demo tuning constants). The LLM only ranks pre-filtered survivors and writes a short `traveler_message` (no invented IDs, times, or prices; one retry then `ESCALATE`).
- **One growing envelope:** `Monitor -> Uncertainty -> Risk -> Recovery` each append their own Pydantic-validated section (`facts`, `uncertainty`, `risk`, `recovery`) without mutating earlier stages.
- **Ports & adapters:** Core stages depend on `TrainData`, `Schedule`, `Bus`, `Cab`, and `LLM` interfaces—allowing `SeedAdapter`, `UserInputAdapter`, `FakeRecoveryLLM`, `OpenRouterRecoveryLLM`, or `BedrockRecoveryLLM` to swap cleanly.
- **Two interactive modes:**
  - **REPLAY:** Steps through a 3-snapshot delay progression (`0 -> 35 -> 65 min`, with a `2026-12-19` trap snapshot ignored by run-date matching).
  - **CUSTOM:** Lets a judge enter custom arrival/departure timings, delays, transfer times, and data age (with 5 presets, midnight rollover handling, and per-IP rate limiting).

## Architecture

```mermaid
flowchart LR
    UI["Static UI (HTML/CSS/JS)<br/>REPLAY & CUSTOM"] -->|"HTTP / JSON"| API["FastAPI (rerouta/api.py)<br/>View + Trace + Rate Limit"]
    API -->|"REPLAY"| SA["SeedAdapter + SeedClock"]
    API -->|"CUSTOM"| UA["UserInputAdapter"]
    SA & UA -->|"TrainData port"| M["1. Monitor<br/>facts"]
    M --> U["2. Uncertainty Engine<br/>sigma_early / sigma_late / confidence"]
    U --> R["3. Connection Risk<br/>slack / p_miss / urgency"]
    R -->|"Gate: PREPARE or ACT_NOW"| REC["4. Recovery Agent<br/>filter + guardrails"]
    ALT["alternatives.json<br/>Schedule / Bus / Cab"] --> REC
    REC -->|"LLM port"| LLM["Fake / OpenRouter / Bedrock"]
    REC -->|"Optional"| S3["JSONL / S3 Audit Log"]
```

- **Pipeline (`rerouta/pipeline.py`):** Runs `Monitor -> Uncertainty -> Risk -> Recovery` sequentially. Each stage validates and appends its own Pydantic section (`facts`, `uncertainty`, `risk`, `recovery`) to one immutable `Envelope`.
- **Hexagonal Ports (`rerouta/ports/`):** Business logic depends only on `TrainData`, `Clock`, `Schedule`, `Bus`, `Cab`, and `LLM` protocols, keeping seed data, user input, and LLM providers swappable.
- **Guardrails (`rerouta/stages/recovery/agent.py`):** Deterministic code filters unreachable/full options, enforces `margin_minutes`, strips foreign fields, verifies IDs/times/prices in `traveler_message`, and retries once before escalating.

## Quickstart

### 1. Local Python (3.12+)

```powershell
python -m venv .venv
.venv\Scripts\pip.exe install -e ".[dev]"
copy .env.example .env
.venv\Scripts\uvicorn.exe rerouta.api:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

### 2. Docker

```powershell
docker build -t rerouta:latest .
docker run --rm -p 8000:8000 --env-file .env rerouta:latest
```

### 3. CLI Replay

```powershell
.venv\Scripts\python.exe -m rerouta.cli --all
.venv\Scripts\python.exe -m rerouta.cli --step
```

## Environment Variables

Configure `.env` (see [.env.example](.env.example); never commit secrets):

- `LLM_PROVIDER`: `fake` (default), `openrouter`, or `bedrock`
- `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_FALLBACK_MODELS` (when `LLM_PROVIDER=openrouter`)
- `AWS_REGION`, `BEDROCK_MODEL_ID` (when `LLM_PROVIDER=bedrock`)
- `AUDIT_S3_BUCKET` (optional S3 bucket for per-run JSON audit logs via `put_object`)

## API Endpoints

- `GET /api/health` — Health check
- `GET /api/routes` — Seeded routes for the UI dropdown
- `GET /api/state` — Current replay state (`envelope`, `view`, `mode`, `tick_index`)
- `POST /api/simulate-next` — Advance replay to next snapshot (`409` after tick 3)
- `POST /api/reset` — Reset replay to tick 0
- `GET /api/trace` — Per-agent execution trace for the current tick
- `POST /api/scenarios/custom` — Run all stages on user-supplied timings (`422` validation, `429` rate limit)

## Tests & Lint

```powershell
.venv\Scripts\pytest.exe -v
.venv\Scripts\ruff.exe check .
```

## Later

- **Recovery re-run rule:** Re-run Recovery when `p_miss` changes by more than `0.1` (the open question from `docs/RecoveryAgent.md`, deferred for now).
- **Live NTES adapter:** Plug a licensed railway status feed behind the `TrainData` port (currently using `SeedAdapter` and `UserInputAdapter`).
