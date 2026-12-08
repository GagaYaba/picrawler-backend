from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from picrawler_backend.adapters import SimulatedRobot
from picrawler_backend.api import create_app

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CONTRACT = Path(__file__).parents[2] / "docs" / "web-services" / "openapi.yaml"


@pytest.fixture
def simulator() -> SimulatedRobot:
    return SimulatedRobot()


@pytest.fixture
def client(simulator) -> TestClient:
    return TestClient(create_app(robot=simulator, api_token=TOKEN))


@pytest.fixture(scope="session")
def contract() -> dict:
    return yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def assert_schema(contract):
    """Check a JSON body against a schema of ``components/schemas`` of the contract."""

    def check(body, name: str) -> None:
        schema = {"$ref": f"#/components/schemas/{name}", "components": contract["components"]}
        Draft202012Validator(schema).validate(body)

    return check


@pytest.fixture(scope="session")
def assert_problem(assert_schema):
    """Check a response is a problem detail of the given status and type slug."""

    def check(response, status: int, slug: str | None, schema: str = "Problem") -> dict:
        assert response.status_code == status
        assert response.headers["content-type"] == "application/problem+json"
        body = response.json()
        assert_schema(body, schema)
        assert body["status"] == status
        expected = f"urn:peewee:problem:{slug}" if slug else "about:blank"
        assert body["type"] == expected
        return body

    return check
