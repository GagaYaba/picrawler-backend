"""One test per error code of the contract (application/problem+json, RFC 9457)."""

import pytest
from fastapi.testclient import TestClient

from picrawler_backend.api import create_app

from .conftest import AUTH, TOKEN

WALK = {"type": "walk", "direction": "forward", "speed": 50}


def test_400_malformed_json(client, assert_problem):
    response = client.post(
        "/v1/movements",
        content=b'{"type": ',
        headers={**AUTH, "Content-Type": "application/json"},
    )

    assert_problem(response, 400, "malformed-request")


def test_400_empty_body(client, assert_problem):
    response = client.put(
        "/v1/emergency-stop", content=b"", headers={**AUTH, "Content-Type": "application/json"}
    )

    assert_problem(response, 400, "malformed-request")


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer " + "x" * 32}])
def test_401_with_www_authenticate(client, assert_problem, headers):
    response = client.get("/v1/telemetry", headers=headers)

    assert_problem(response, 401, "unauthorized")
    assert response.headers["www-authenticate"] == "Bearer"


def test_401_never_echoes_the_token(client):
    response = client.get("/v1/telemetry", headers={"Authorization": "Bearer " + "x" * 32})

    assert "x" * 32 not in response.text


def test_405_with_allow(client, assert_problem):
    response = client.post("/v1/telemetry", headers=AUTH)

    assert_problem(response, 405, "method-not-allowed")
    assert response.headers["allow"] == "GET"


def test_404_is_a_problem(client, assert_problem):
    assert_problem(client.get("/v1/unknown", headers=AUTH), 404, "not-found")


def test_406_when_json_is_refused(client, assert_problem):
    response = client.get("/v1/telemetry", headers={**AUTH, "Accept": "text/html"})

    assert_problem(response, 406, "not-acceptable")


@pytest.mark.parametrize("accept", ["application/json", "*/*", "text/html, application/json;q=0.9"])
def test_json_accept_values_are_served(client, accept):
    assert client.get("/v1/telemetry", headers={**AUTH, "Accept": accept}).status_code == 200


def test_409_when_emergency_stop_is_active(client, assert_problem, simulator):
    client.put("/v1/emergency-stop", json={"active": True}, headers=AUTH)

    movement = client.post("/v1/movements", json=WALK, headers=AUTH)
    posture = client.put("/v1/posture", json={"posture": "standing", "speed": 40}, headers=AUTH)

    assert_problem(movement, 409, "emergency-stop-active")
    assert_problem(posture, 409, "emergency-stop-active")
    assert simulator.pose.x_cm == 0.0


def test_415_when_body_is_not_json(client, assert_problem):
    response = client.put(
        "/v1/posture", content="posture=standing", headers={**AUTH, "Content-Type": "text/plain"}
    )

    assert_problem(response, 415, "unsupported-media-type")


def test_422_speed_out_of_range(client, assert_problem, simulator):
    response = client.post("/v1/movements", json={**WALK, "speed": 90}, headers=AUTH)

    body = assert_problem(response, 422, "speed-out-of-range", "ValidationProblem")
    assert body["errors"][0]["pointer"] == "#/speed"
    assert simulator.pose.x_cm == 0.0


@pytest.mark.parametrize(
    ("path", "payload", "pointer"),
    [
        ("/v1/movements", {**WALK, "steps": 1}, "#/steps"),
        ("/v1/movements", {**WALK, "direction": "left"}, "#/direction"),
        ("/v1/movements", {**WALK, "speed": "40"}, "#/speed"),
        ("/v1/movements", {"type": "jump"}, "#/type"),
        ("/v1/movements", {**WALK, "color": "red"}, "#/color"),
        ("/v1/posture", {"posture": "moving", "speed": 40}, "#/posture"),
        ("/v1/posture", {"posture": "sitting"}, "#/speed"),
        ("/v1/emergency-stop", {"active": "yes"}, "#/active"),
    ],
)
def test_422_validation_failed_with_json_pointer(client, assert_problem, path, payload, pointer):
    method = client.post if path == "/v1/movements" else client.put

    response = method(path, json=payload, headers=AUTH)

    body = assert_problem(response, 422, "validation-failed", "ValidationProblem")
    assert pointer in [error["pointer"] for error in body["errors"]]


def test_422_does_not_echo_submitted_values(client):
    response = client.put(
        "/v1/posture", json={"posture": "secret-value", "speed": 40}, headers=AUTH
    )

    assert "secret-value" not in response.text


def test_500_is_sober(simulator, assert_problem):
    async def broken():
        raise RuntimeError("secret internal detail")

    simulator.get_telemetry = broken
    client = TestClient(create_app(robot=simulator, api_token=TOKEN), raise_server_exceptions=False)

    response = client.get("/v1/telemetry", headers=AUTH)

    assert_problem(response, 500, None)
    assert "secret internal detail" not in response.text
    assert "Traceback" not in response.text


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_generated_documentation_is_not_served(client, assert_problem, path):
    assert_problem(client.get(path), 404, "not-found")


@pytest.mark.parametrize(
    "kind", [{"type": "walk", "direction": "forward"}, {"type": "turn", "direction": "left"}]
)
def test_422_when_an_old_client_sends_steps(client, assert_problem, simulator, kind):
    response = client.post("/v1/movements", json={**kind, "steps": 3, "speed": 40}, headers=AUTH)

    body = assert_problem(response, 422, "validation-failed", "ValidationProblem")
    assert [e["pointer"] for e in body["errors"]] == ["#/steps"]
    assert simulator.pose.x_cm == 0.0
    assert simulator.pose.heading_deg == 0.0
