"""FastAPI application.

Every route except ``/health`` requires the operator token, sent as
``Authorization: Bearer <token>``. All commands go through ``SafeRobot``.
"""

import asyncio
import contextlib
import os
import secrets
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from picrawler_backend.adapters import SimulatedRobot
from picrawler_backend.domain import (
    MIN_INTERVAL_S,
    ConnectionWatchdog,
    Direction,
    EmergencyStopActiveError,
    Posture,
    RobotPort,
    SafeRobot,
    SafetyLimitError,
    TurnDirection,
)

MIN_TOKEN_LENGTH = 32
# Hypothesis to confirm: the operator interface sends a heartbeat every 0.5 s,
# so 2 s without heartbeat means the connection is lost.
DEFAULT_HEARTBEAT_TIMEOUT_S = 2.0


class SpeedCommand(BaseModel):
    speed: int


class WalkCommand(BaseModel):
    direction: Direction
    steps: int = Field(ge=1)
    speed: int


class TurnCommand(BaseModel):
    direction: TurnDirection
    steps: int = Field(ge=1)
    speed: int


class TelemetryResponse(BaseModel):
    posture: Posture
    connected: bool
    emergency_stopped: bool
    battery_voltage: float | None
    cpu_temperature_celsius: float | None


def robot_from_environment() -> RobotPort:
    """Build the robot implementation selected by ROBOT_MODE.

    There is no default: a missing value stops the start-up, so that the API never
    runs on the simulator by accident. "simulated" is meant for tests only.
    """
    mode = os.environ.get("ROBOT_MODE", "")
    if not mode:
        raise RuntimeError("ROBOT_MODE must be set (the real robot adapter is not available yet)")
    if mode == "simulated":
        return SimulatedRobot()
    raise RuntimeError(f"unsupported ROBOT_MODE: {mode!r}")


def cors_origins_from_environment() -> list[str]:
    """Origins allowed to call the API from a browser (CORS_ORIGINS, comma separated).

    Empty by default: no other origin is allowed. Never use ``*``: the API takes a token.
    """
    raw = os.environ.get("CORS_ORIGINS", "")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(
    robot: RobotPort | None = None,
    api_token: str | None = None,
    heartbeat_timeout_s: float | None = None,
    watchdog_period_s: float = MIN_INTERVAL_S,
    cors_origins: list[str] | None = None,
) -> FastAPI:
    """Create the API. Refuses to start without a strong enough operator token."""
    token = api_token if api_token is not None else os.environ.get("API_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(f"API_TOKEN must be set and at least {MIN_TOKEN_LENGTH} characters")

    safe_robot = SafeRobot(robot if robot is not None else robot_from_environment())
    timeout = (
        heartbeat_timeout_s
        if heartbeat_timeout_s is not None
        else float(os.environ.get("HEARTBEAT_TIMEOUT_S", DEFAULT_HEARTBEAT_TIMEOUT_S))
    )
    watchdog = ConnectionWatchdog(safe_robot.on_connection_lost, timeout_s=timeout)
    bearer = HTTPBearer(auto_error=False)

    def require_operator(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        if credentials is None or not secrets.compare_digest(
            credentials.credentials.encode(), token.encode()
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid or missing token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    async def watch_connection() -> None:
        while True:
            await asyncio.sleep(watchdog_period_s)
            await watchdog.check()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(watch_connection())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    app = FastAPI(title="PiCrawler control API", version="0.1.0", lifespan=lifespan)
    origins = cors_origins if cors_origins is not None else cors_origins_from_environment()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )
    operator = [Depends(require_operator)]

    @app.exception_handler(SafetyLimitError)
    async def safety_limit_handler(_: Request, error: SafetyLimitError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.exception_handler(EmergencyStopActiveError)
    async def emergency_stop_handler(_: Request, error: EmergencyStopActiveError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/heartbeat", status_code=204, dependencies=operator)
    async def heartbeat() -> None:
        watchdog.heartbeat()

    @app.get("/telemetry", dependencies=operator)
    async def telemetry() -> TelemetryResponse:
        state = await safe_robot.get_telemetry()
        return TelemetryResponse(
            posture=state.posture,
            connected=state.connected,
            emergency_stopped=state.emergency_stopped,
            battery_voltage=state.battery_voltage,
            cpu_temperature_celsius=state.cpu_temperature_celsius,
        )

    @app.post("/commands/stand", status_code=204, dependencies=operator)
    async def stand(command: SpeedCommand) -> None:
        await safe_robot.stand(command.speed)

    @app.post("/commands/sit", status_code=204, dependencies=operator)
    async def sit(command: SpeedCommand) -> None:
        await safe_robot.sit(command.speed)

    @app.post("/commands/walk", status_code=204, dependencies=operator)
    async def walk(command: WalkCommand) -> None:
        await safe_robot.walk(command.direction, command.steps, command.speed)

    @app.post("/commands/turn", status_code=204, dependencies=operator)
    async def turn(command: TurnCommand) -> None:
        await safe_robot.turn(command.direction, command.steps, command.speed)

    @app.post("/emergency-stop", status_code=204, dependencies=operator)
    async def emergency_stop() -> None:
        await safe_robot.emergency_stop()

    @app.post("/emergency-stop/reset", status_code=204, dependencies=operator)
    async def reset_emergency_stop() -> None:
        await safe_robot.reset_emergency_stop()

    return app
