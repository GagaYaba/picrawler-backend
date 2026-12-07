# picrawler-backend

Control and supervision API for the SunFounder PiCrawler robot.

The hardware sits behind a single interface, `RobotPort`. The only implementation today is
`SimulatedRobot`, reserved for tests and local checks: the adapter for the real robot (`RealRobot`)
is not written yet. The rest of the backend depends only on this interface.

## Status

![CI](https://github.com/GagaYaba/picrawler-backend/actions/workflows/ci.yml/badge.svg)

- Step 1: project skeleton and `RobotPort` interface.
- Step 2: `SimulatedRobot`, an in-memory implementation (posture, emergency stop, estimated pose),
  reserved for tests: `ROBOT_MODE` has no default and the API refuses to start without it.
- Step 3: `SafeRobot`, a safety layer wrapping any `RobotPort`: speed 20 to 70, 0.25 s between
  actions, one command at a time, immediate emergency stop, sitting position on connection loss.

- Step 4: contract tests (`tests/contract/`), run against every `RobotPort` implementation.

- Step 5a: FastAPI application (`src/picrawler_backend/api/`) with operator token authentication.
- Step 5b: connection watchdog. The operator interface calls `POST /heartbeat` regularly;
  after `HEARTBEAT_TIMEOUT_S` seconds (default 2) without heartbeat, the robot sits down.
- Step 6: continuous integration (`.github/workflows/ci.yml`): lint, format, tests with
  coverage and dependency audit on Python 3.12 and 3.13, at every push and pull request.

The simulator does not reproduce mechanical effects such as drift: it is not evidence of the real
robot behaviour. Not implemented yet: real robot adapter, real telemetry (battery and temperature),
camera stream, audio, postures, `AIPort`, logs and degraded mode.

## API

| Route | Method | Role |
|---|---|---|
| `/health` | GET | Liveness check, no token |
| `/heartbeat` | POST | Operator interface heartbeat (watchdog) |
| `/telemetry` | GET | Robot measurements |
| `/commands/stand`, `/commands/sit` | POST | Posture |
| `/commands/walk`, `/commands/turn` | POST | Movement, through `SafeRobot` |
| `/emergency-stop`, `/emergency-stop/reset` | POST | Immediate stop and re-arm |

## Layout

| Path | Content |
|---|---|
| `src/picrawler_backend/domain/` | `RobotPort` interface, data types and safety layer, no framework dependency |
| `src/picrawler_backend/adapters/` | `RobotPort` implementations (`SimulatedRobot`, tests only) |
| `src/picrawler_backend/api/` | FastAPI application |
| `tests/unit/` | Unit tests |
| `tests/api/` | API tests |
| `tests/contract/` | Behaviour required from every `RobotPort` implementation |

## Local setup

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check .
ruff format --check .
python -m pytest
```

Requires Python 3.12 or later. Coverage below 80 % fails the test run.

## Run the API locally

```
export ROBOT_MODE=simulated                          # required, no default; tests and local checks only
export API_TOKEN=<token of at least 32 characters>   # Windows: set API_TOKEN=...
uvicorn --factory picrawler_backend.api:create_app --reload
```

Interactive documentation: http://127.0.0.1:8000/docs. Every route except `/health` requires
the header `Authorization: Bearer <API_TOKEN>`.

## Configuration

Copy `.env.template` to `.env`. Never commit `.env` or any secret.

`ROBOT_MODE` is required and has no default (`simulated` is the only value accepted today).
`API_TOKEN` is the operator token. `HEARTBEAT_TIMEOUT_S` is the heartbeat timeout in seconds.

`CORS_ORIGINS` lists the browser origins allowed to call the API (the console, for example
`http://localhost:5173` in development). Empty by default: no browser origin is allowed.

## Branches

The default branch shown by GitHub is `main`; development happens on `develop`.
`main` holds releases only (pull request from `develop`, then a semantic version tag).
Work branches start from `develop` (`feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `ci/`, `test/`).
