"""Every response of the API is checked against the OpenAPI contract."""

import pytest

from .conftest import AUTH

WALK = {"type": "walk", "direction": "forward", "speed": 40}


def test_routes_are_the_ones_of_the_contract(client, contract):
    served = {
        (method, path.removeprefix("/v1"))
        for path, item in client.app.openapi()["paths"].items()
        if path.startswith("/v1") or path == "/health"
        for method in item
    }
    documented = {
        (method, path)
        for path, item in contract["paths"].items()
        for method in item
        if method in {"get", "put", "post", "delete", "patch"}
    }
    assert served == documented


def test_health_matches_schema(client, assert_schema):
    response = client.get("/health")

    assert response.status_code == 200
    assert_schema(response.json(), "Health")


def test_telemetry_matches_schema(client, assert_schema):
    response = client.get("/v1/telemetry", headers=AUTH)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert_schema(response.json(), "Telemetry")
    # A value the robot cannot measure is null, never invented.
    assert response.json()["batteryVoltage"] is None


def test_movement_201_matches_schema(client, assert_schema):
    response = client.post("/v1/movements", json=WALK, headers=AUTH)

    assert response.status_code == 201
    body = response.json()
    assert_schema(body, "Movement")
    assert (body["type"], body["direction"], body["speed"]) == ("walk", "forward", 40)
    assert "steps" not in body
    assert body["requestedAt"].endswith(("Z", "+00:00"))


@pytest.mark.parametrize(
    "body",
    [
        WALK,
        {"type": "turn", "direction": "right", "speed": 20},
    ],
)
def test_request_examples_of_the_contract_are_accepted(client, assert_schema, contract, body):
    assert_schema(body, "MovementRequest")
    assert client.post("/v1/movements", json=body, headers=AUTH).status_code == 201


def test_204_responses_have_no_body(client):
    calls = [
        client.put("/v1/posture", json={"posture": "sitting", "speed": 40}, headers=AUTH),
        client.put("/v1/emergency-stop", json={"active": False}, headers=AUTH),
        client.put("/v1/heartbeat", headers=AUTH),
    ]

    assert [r.status_code for r in calls] == [204, 204, 204]
    assert all(r.content == b"" for r in calls)


def test_every_operation_documents_the_problems_of_the_framework(contract):
    for path, item in contract["paths"].items():
        # The probe has one path and no body: an unknown path cannot reach it.
        expected = {"405", "500"} if path == "/health" else {"404", "405", "500"}
        for operation in (item.get("get"), item.get("put"), item.get("post")):
            if operation:
                assert expected <= set(operation["responses"]), path
