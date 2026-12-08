import time

import pytest
from fastapi.testclient import TestClient

from picrawler_backend.adapters import SimulatedRobot
from picrawler_backend.api import create_app

from .conftest import AUTH, TOKEN

WALK = {"type": "walk", "direction": "forward", "steps": 1, "speed": 50}


@pytest.mark.parametrize("token", ["", "short"])
def test_app_refuses_to_start_without_strong_token(token):
    with pytest.raises(RuntimeError, match="API_TOKEN"):
        create_app(robot=SimulatedRobot(), api_token=token)


def test_health_is_public_and_outside_v1(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/v1/health").status_code == 404


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer " + "x" * 32}])
def test_movement_without_valid_token_is_refused_and_not_sent(client, simulator, headers):
    response = client.post("/v1/movements", json=WALK, headers=headers)

    assert response.status_code == 401
    assert simulator.pose.x_cm == 0.0


def test_walk_moves_robot_and_updates_telemetry(client, simulator):
    response = client.post("/v1/movements", json=WALK, headers=AUTH)

    assert response.status_code == 201
    assert simulator.pose.x_cm > 0.0
    assert client.get("/v1/telemetry", headers=AUTH).json()["posture"] == "standing"


def test_turn_changes_heading(client, simulator):
    turn = {"type": "turn", "direction": "left", "steps": 2, "speed": 40}

    assert client.post("/v1/movements", json=turn, headers=AUTH).status_code == 201
    assert simulator.pose.heading_deg > 0.0


def test_posture_is_idempotent(client):
    body = {"posture": "standing", "speed": 40}

    first = client.put("/v1/posture", json=body, headers=AUTH)
    second = client.put("/v1/posture", json=body, headers=AUTH)

    assert (first.status_code, second.status_code) == (204, 204)
    assert client.get("/v1/telemetry", headers=AUTH).json()["posture"] == "standing"


def test_emergency_stop_blocks_movements_until_released(client):
    assert client.put("/v1/emergency-stop", json={"active": True}, headers=AUTH).status_code == 204
    assert client.post("/v1/movements", json=WALK, headers=AUTH).status_code == 409
    telemetry = client.get("/v1/telemetry", headers=AUTH).json()
    assert telemetry["emergencyStopped"] is True

    assert client.put("/v1/emergency-stop", json={"active": False}, headers=AUTH).status_code == 204
    assert client.post("/v1/movements", json=WALK, headers=AUTH).status_code == 201


def test_emergency_stop_is_idempotent(client):
    for active in (True, True, False, False):
        response = client.put("/v1/emergency-stop", json={"active": active}, headers=AUTH)
        assert response.status_code == 204


def test_lost_heartbeat_puts_robot_in_sitting_position(simulator):
    app = create_app(
        robot=simulator, api_token=TOKEN, heartbeat_timeout_s=0.1, watchdog_period_s=0.02
    )
    with TestClient(app) as client:
        client.put("/v1/posture", json={"posture": "standing", "speed": 50}, headers=AUTH)
        assert client.put("/v1/heartbeat", headers=AUTH).status_code == 204
        time.sleep(0.6)

        assert client.get("/v1/telemetry", headers=AUTH).json()["posture"] == "sitting"


def test_browser_preflight_is_allowed_only_for_configured_origin(simulator):
    app = create_app(robot=simulator, api_token=TOKEN, cors_origins=["http://localhost:5173"])
    client = TestClient(app)
    preflight = {
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization,content-type",
    }

    allowed = client.options(
        "/v1/posture", headers={"Origin": "http://localhost:5173", **preflight}
    )
    refused = client.options("/v1/posture", headers={"Origin": "http://evil.example", **preflight})

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "PUT" in allowed.headers["access-control-allow-methods"]
    assert "access-control-allow-origin" not in refused.headers


def test_api_refuses_to_start_without_robot_mode(monkeypatch):
    monkeypatch.delenv("ROBOT_MODE", raising=False)
    with pytest.raises(RuntimeError, match="ROBOT_MODE must be set"):
        create_app(api_token=TOKEN)


def test_api_starts_on_the_simulator_only_when_asked(monkeypatch):
    monkeypatch.setenv("ROBOT_MODE", "simulated")
    client = TestClient(create_app(api_token=TOKEN))
    assert client.get("/health").status_code == 200


def test_api_refuses_an_unknown_robot_mode(monkeypatch):
    monkeypatch.setenv("ROBOT_MODE", "unknown")
    with pytest.raises(RuntimeError, match="unsupported ROBOT_MODE"):
        create_app(api_token=TOKEN)


def test_api_refuses_to_start_without_movement_log_path(monkeypatch):
    monkeypatch.delenv("MOVEMENT_LOG_PATH", raising=False)
    with pytest.raises(RuntimeError, match="MOVEMENT_LOG_PATH must be set"):
        create_app(robot=SimulatedRobot(), api_token=TOKEN)
