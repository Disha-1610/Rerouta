# Rerouta

Rerouta watches a connecting train journey (`BBS -> HWH` on `12000`, then `HWH -> NDLS` on `12001`), estimates connection-miss risk under uncertain data, and plans recovery when a connection is lost.

## Pipeline

`Monitor -> Uncertainty -> Risk -> Recovery`

Each stage adds its own section to one growing envelope without modifying earlier sections.

## Development

```powershell
.venv\Scripts\pytest.exe -v
.venv\Scripts\ruff.exe check .
```

## Server

Start the FastAPI app and static UI from one process:

```powershell
.venv\Scripts\uvicorn.exe rerouta.api:create_app --factory --host 127.0.0.1 --port 8000
```

## Later

- **Recovery re-run rule:** Re-run Recovery when `p_miss` changes by more than `0.1` (the open question from `docs/RecoveryAgent.md`, deferred for now).
