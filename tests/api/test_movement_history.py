"""Accepted movement orders are written once in the append-only log."""

import json
from datetime import datetime

from fastapi.testclient import TestClient

from picrawler_backend.adapters import JsonLinesMovementLog
from picrawler_backend.api import create_app
from picrawler_backend.domain import MovementLog

from .conftest import AUTH, TOKEN

WALK = {"type": "walk", "direction": "forward", "steps": 3, "speed": 40}


def logged(path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_accepted_order_is_logged_once_with_the_id_of_the_response(client, movement_log_path):
    response = client.post("/v1/movements", json=WALK, headers=AUTH)

    movement = response.json()
    [entry] = logged(movement_log_path)
    assert entry["id"] == movement["id"]
    assert {k: v for k, v in entry.items() if k != "requestedAt"} == {
        k: v for k, v in movement.items() if k != "requestedAt"
    }
    # Same instant, whatever the spelling of the UTC offset (Z or +00:00).
    assert datetime.fromisoformat(entry["requestedAt"]) == datetime.fromisoformat(
        movement["requestedAt"]
    )
    assert list(movement) == ["id", "type", "direction", "steps", "speed", "requestedAt"]


def test_refused_orders_are_not_logged(client, movement_log_path):
    client.put("/v1/emergency-stop", json={"active": True}, headers=AUTH)
    stopped = client.post("/v1/movements", json=WALK, headers=AUTH)
    client.put("/v1/emergency-stop", json={"active": False}, headers=AUTH)
    too_fast = client.post("/v1/movements", json={**WALK, "speed": 90}, headers=AUTH)
    invalid = client.post("/v1/movements", json={**WALK, "steps": 0}, headers=AUTH)
    unauthorized = client.post("/v1/movements", json=WALK)

    assert [r.status_code for r in (stopped, too_fast, invalid, unauthorized)] == [
        409,
        422,
        422,
        401,
    ]
    assert logged(movement_log_path) == []


def test_replaying_the_post_creates_a_second_movement(client, movement_log_path):
    first = client.post("/v1/movements", json=WALK, headers=AUTH).json()
    second = client.post("/v1/movements", json=WALK, headers=AUTH).json()

    assert first["id"] != second["id"]
    assert [entry["id"] for entry in logged(movement_log_path)] == [first["id"], second["id"]]


def test_log_is_appended_across_restarts(simulator, movement_log_path):
    for _ in range(2):
        app = create_app(
            robot=simulator, api_token=TOKEN, movement_log=JsonLinesMovementLog(movement_log_path)
        )
        TestClient(app).post("/v1/movements", json=WALK, headers=AUTH)

    assert len(logged(movement_log_path)) == 2


def test_log_holds_no_secret(client, movement_log_path):
    client.post("/v1/movements", json=WALK, headers=AUTH)

    assert "t" * 32 not in movement_log_path.read_text(encoding="utf-8")


def test_line_is_written_before_the_robot_moves(simulator, movement_log_path):
    class SpyLog(JsonLinesMovementLog):
        pose_at_write = None

        def record(self, movement):
            SpyLog.pose_at_write = simulator.pose.x_cm
            super().record(movement)

    app = create_app(robot=simulator, api_token=TOKEN, movement_log=SpyLog(movement_log_path))

    assert TestClient(app).post("/v1/movements", json=WALK, headers=AUTH).status_code == 201
    assert SpyLog.pose_at_write == 0.0
    assert simulator.pose.x_cm > 0.0


def test_robot_does_not_move_when_the_log_write_fails(simulator, assert_problem):
    class BrokenLog(MovementLog):
        def record(self, movement):
            raise OSError("disk full")

    app = create_app(robot=simulator, api_token=TOKEN, movement_log=BrokenLog())
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/v1/movements", json=WALK, headers=AUTH)

    assert_problem(response, 500, None)
    assert simulator.pose.x_cm == 0.0
