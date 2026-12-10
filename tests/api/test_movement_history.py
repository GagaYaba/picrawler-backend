"""Accepted movement orders are written once in the append-only log."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from picrawler_backend.adapters import JsonLinesMovementLog, SimulatedRobot
from picrawler_backend.api import create_app
from picrawler_backend.domain import Movement, MovementLog, MovementType

from .conftest import AUTH, TOKEN

WALK = {"type": "walk", "direction": "forward", "speed": 40}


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
    assert list(movement) == ["id", "type", "direction", "speed", "requestedAt"]


def test_refused_orders_are_not_logged(client, movement_log_path):
    client.put("/v1/emergency-stop", json={"active": True}, headers=AUTH)
    stopped = client.post("/v1/movements", json=WALK, headers=AUTH)
    client.put("/v1/emergency-stop", json={"active": False}, headers=AUTH)
    too_fast = client.post("/v1/movements", json={**WALK, "speed": 90}, headers=AUTH)
    invalid = client.post("/v1/movements", json={**WALK, "steps": 1}, headers=AUTH)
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

        def read_all(self):
            return []

        def read(self, movement_id):
            return None

    app = create_app(robot=simulator, api_token=TOKEN, movement_log=BrokenLog())
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/v1/movements", json=WALK, headers=AUTH)

    assert_problem(response, 500, None)
    assert simulator.pose.x_cm == 0.0


def test_history_is_empty_before_any_movement(client):
    response = client.get("/v1/movements", headers=AUTH)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "elements": [],
        "pagination": {"page": 1, "limit": 20, "total": 0},
    }


def test_history_lists_the_movements_newest_first(client, assert_schema):
    first = client.post("/v1/movements", json=WALK, headers=AUTH).json()
    second = client.post(
        "/v1/movements", json={"type": "turn", "direction": "left", "speed": 30}, headers=AUTH
    ).json()

    response = client.get("/v1/movements", headers=AUTH)

    body = response.json()
    assert_schema(body, "PageOfMovements")
    assert [m["id"] for m in body["elements"]] == [second["id"], first["id"]]


def test_history_survives_a_restart(simulator, movement_log_path):
    first_app = create_app(
        robot=simulator, api_token=TOKEN, movement_log=JsonLinesMovementLog(movement_log_path)
    )
    created = TestClient(first_app).post("/v1/movements", json=WALK, headers=AUTH).json()

    second_app = create_app(
        robot=simulator, api_token=TOKEN, movement_log=JsonLinesMovementLog(movement_log_path)
    )
    listed = TestClient(second_app).get("/v1/movements", headers=AUTH).json()

    assert listed["elements"] == [created]


def test_one_movement_is_read_by_its_id(client, assert_schema):
    created = client.post("/v1/movements", json=WALK, headers=AUTH).json()

    response = client.get(f"/v1/movements/{created['id']}", headers=AUTH)

    assert response.status_code == 200
    assert_schema(response.json(), "Movement")
    assert response.json() == created


def test_unknown_movement_is_a_404_problem(client, assert_problem):
    response = client.get("/v1/movements/mv-unknown", headers=AUTH)

    assert_problem(response, 404, "not-found")


def test_reading_the_history_needs_the_token_and_json(client, assert_problem):
    assert_problem(client.get("/v1/movements"), 401, "unauthorized")
    assert_problem(client.get("/v1/movements/mv-1"), 401, "unauthorized")
    refused = client.get("/v1/movements", headers={**AUTH, "Accept": "text/html"})
    assert_problem(refused, 406, "not-acceptable")


def test_reading_neither_logs_nor_moves(client, simulator, movement_log_path):
    created = client.post("/v1/movements", json=WALK, headers=AUTH).json()
    pose = (simulator.pose.x_cm, simulator.pose.heading_deg)

    client.get("/v1/movements", headers=AUTH)
    client.get(f"/v1/movements/{created['id']}", headers=AUTH)

    assert len(logged(movement_log_path)) == 1
    assert (simulator.pose.x_cm, simulator.pose.heading_deg) == pose


def seeded_client(movement_log_path, count: int) -> TestClient:
    """A client whose history already holds ``count`` movements (mv-0000 is the oldest)."""
    log = JsonLinesMovementLog(movement_log_path)
    for i in range(count):
        log.record(
            Movement(
                id=f"mv-{i:04d}",
                type=MovementType.WALK,
                direction="forward",
                speed=40,
                requested_at=datetime(2026, 12, 10, 9, 0, i, tzinfo=UTC),
            )
        )
    return TestClient(create_app(robot=SimulatedRobot(), api_token=TOKEN, movement_log=log))


def test_pagination_defaults_to_the_first_20_newest(movement_log_path, assert_schema):
    client = seeded_client(movement_log_path, 25)

    body = client.get("/v1/movements", headers=AUTH).json()

    assert_schema(body, "PageOfMovements")
    assert body["pagination"] == {"page": 1, "limit": 20, "total": 25}
    assert len(body["elements"]) == 20
    assert body["elements"][0]["id"] == "mv-0024"
    assert body["elements"][-1]["id"] == "mv-0005"


def test_pagination_next_page_holds_the_oldest(movement_log_path):
    client = seeded_client(movement_log_path, 25)

    body = client.get("/v1/movements?page=2", headers=AUTH).json()

    assert [m["id"] for m in body["elements"]] == [f"mv-{i:04d}" for i in range(4, -1, -1)]
    assert body["pagination"] == {"page": 2, "limit": 20, "total": 25}


def test_pagination_with_a_limit(movement_log_path):
    client = seeded_client(movement_log_path, 25)

    body = client.get("/v1/movements?page=3&limit=10", headers=AUTH).json()

    assert [m["id"] for m in body["elements"]] == [f"mv-{i:04d}" for i in range(4, -1, -1)]
    assert body["pagination"] == {"page": 3, "limit": 10, "total": 25}


def test_page_after_the_last_is_empty_not_an_error(movement_log_path):
    client = seeded_client(movement_log_path, 3)

    response = client.get("/v1/movements?page=9", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "elements": [],
        "pagination": {"page": 9, "limit": 20, "total": 3},
    }


@pytest.mark.parametrize(
    ("query", "pointer"),
    [
        ("page=0", "#/page"),
        ("limit=0", "#/limit"),
        ("limit=101", "#/limit"),
        ("limit=abc", "#/limit"),
    ],
)
def test_422_when_pagination_is_out_of_limits(client, assert_problem, query, pointer):
    response = client.get(f"/v1/movements?{query}", headers=AUTH)

    body = assert_problem(response, 422, "validation-failed", "ValidationProblem")
    assert [e["pointer"] for e in body["errors"]] == [pointer]
