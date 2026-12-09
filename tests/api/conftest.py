from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from picrawler_backend.adapters import JsonLinesMovementLog, SimulatedRobot
from picrawler_backend.api import create_app

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CONTRACT = Path(__file__).parents[2] / "docs" / "web-services" / "openapi.yaml"


@pytest.fixture(autouse=True)
def default_movement_log(monkeypatch, tmp_path):
    """Tests that do not pass a log still write outside the repository."""
    monkeypatch.setenv("MOVEMENT_LOG_PATH", str(tmp_path / "default" / "movements.jsonl"))


@pytest.fixture
def simulator() -> SimulatedRobot:
    return SimulatedRobot()


@pytest.fixture
def movement_log_path(tmp_path) -> Path:
    return tmp_path / "movements.jsonl"


@pytest.fixture
def client(simulator, movement_log_path) -> TestClient:
    app = create_app(
        robot=simulator,
        api_token=TOKEN,
        movement_log=JsonLinesMovementLog(movement_log_path),
    )
    return TestClient(app)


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
