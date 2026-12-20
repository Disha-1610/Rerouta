from fastapi.testclient import TestClient
from rerouta import config
from rerouta.api import create_app
from rerouta.pipeline import build_demo_pipeline, run_tick


def test_api_health_and_initial_empty_state() -> None:
    client = TestClient(create_app())

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    state = client.get("/api/state")
    assert state.status_code == 200
    body = state.json()
    assert body["tick_index"] == 0
    assert body["total_ticks"] == 3
    assert body["can_advance"] is True
    assert body["envelope"] is None
    assert body["view"] is None

    trace = client.get("/api/trace")
    assert trace.status_code == 200
    assert trace.json() == {"tick": 0, "steps": []}


def test_api_simulate_three_ticks_409_on_fourth_and_reset() -> None:
    client = TestClient(create_app())

    # S1: change.kind NONE, gate CLOSED
    r1 = client.post("/api/simulate-next")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["tick_index"] == 1
    assert b1["can_advance"] is True
    assert b1["envelope"]["recovery"] == {"gate": "CLOSED"}
    assert b1["view"]["change"]["kind"] == "NONE"

    # S2: RECOVERY_OPENED, primary TR-1310
    r2 = client.post("/api/simulate-next")
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["tick_index"] == 2
    assert b2["can_advance"] is True
    assert b2["view"]["change"]["kind"] == "RECOVERY_OPENED"
    assert b2["envelope"]["recovery"]["primary_option"]["id"] == "TR-1310"

    # S3: PLAN_CHANGED (TR-1310 replaced by TR-1500), eta_band values
    r3 = client.post("/api/simulate-next")
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["tick_index"] == 3
    assert b3["can_advance"] is False
    assert b3["view"]["change"]["kind"] == "PLAN_CHANGED"
    assert b3["view"]["change"]["details"]["previous_primary_option_id"] == "TR-1310"
    assert b3["view"]["change"]["details"]["primary_option_id"] == "TR-1500"
    assert b3["view"]["eta_band"] == {
        "earliest": "2026-12-20T12:58:00+05:30",
        "expected": "2026-12-20T13:15:00+05:30",
        "latest": "2026-12-20T13:59:12+05:30",
    }

    # 4th call returns 409
    r4 = client.post("/api/simulate-next")
    assert r4.status_code == 409
    assert "No more snapshots" in r4.json()["detail"]

    # Trace on S3 has all 4 agents and shows TR-1310 rejected
    trace_resp = client.get("/api/trace")
    assert trace_resp.status_code == 200
    trace_body = trace_resp.json()
    assert trace_body["tick"] == 3
    agents = {step["agent"] for step in trace_body["steps"]}
    assert agents == {"Monitor", "Uncertainty", "Risk", "Recovery"}
    filter_steps = [s for s in trace_body["steps"] if s["action"] == "filter_candidates"]
    assert len(filter_steps) == 1
    rejected_ids = {item["id"] for item in filter_steps[0]["details"]["rejected"]}
    assert "TR-1310" in rejected_ids

    # Reset returns empty state and allows re-running from S1
    reset_resp = client.post("/api/reset")
    assert reset_resp.status_code == 200
    reset_body = reset_resp.json()
    assert reset_body["tick_index"] == 0
    assert reset_body["can_advance"] is True
    assert reset_body["envelope"] is None
    assert reset_body["view"] is None

    again = client.post("/api/simulate-next")
    assert again.status_code == 200
    assert again.json()["tick_index"] == 1
    assert again.json()["envelope"] == b1["envelope"]


def test_ui_static_files_served() -> None:
    client = TestClient(create_app())

    root = client.get("/")
    assert root.status_code == 200
    assert "Rerouta" in root.text

    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200


def test_api_envelope_equals_pipeline_envelope() -> None:
    client = TestClient(create_app())
    clock, adapter, monitor = build_demo_pipeline()

    for step in range(3):
        if step > 0:
            clock.advance()
        expected_env = run_tick(clock, adapter, monitor, config).model_dump(mode="json")
        api_env = client.post("/api/simulate-next").json()["envelope"]
        assert api_env == expected_env
