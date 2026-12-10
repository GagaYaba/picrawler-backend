"""FastAPI application.

Every route except ``/health`` is under ``/v1`` and requires the operator token, sent as
``Authorization: Bearer <token>``. All commands go through ``SafeRobot``.
"""

import asyncio
import contextlib
import os
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from picrawler_backend.adapters import JsonLinesMovementLog, SimulatedRobot
from picrawler_backend.api.problems import ApiProblem, install_error_handlers
from picrawler_backend.api.schemas import (
    EmergencyStopRequest,
    MovementRequest,
    MovementResponse,
    PageOfMovements,
    Pagination,
    PostureRequest,
    TelemetryResponse,
    WalkRequest,
)
from picrawler_backend.domain import (
    MIN_INTERVAL_S,
    ConnectionWatchdog,
    Direction,
    Movement,
    MovementLog,
    MovementType,
    RobotPort,
    SafeRobot,
    TurnDirection,
    new_movement_id,
)

MIN_TOKEN_LENGTH = 32
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
# Hypothesis to confirm: the operator interface sends a heartbeat every 0.5 s,
# so 2 s without heartbeat means the connection is lost.
DEFAULT_HEARTBEAT_TIMEOUT_S = 2.0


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


def movement_log_from_environment() -> MovementLog:
    """Build the movement log at MOVEMENT_LOG_PATH. No default: the audit log is never skipped."""
    path = os.environ.get("MOVEMENT_LOG_PATH", "")
    if not path:
        raise RuntimeError("MOVEMENT_LOG_PATH must be set")
    return JsonLinesMovementLog(path)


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
    movement_log: MovementLog | None = None,
) -> FastAPI:
    """Create the API. Refuses to start without a strong enough operator token."""
    token = api_token if api_token is not None else os.environ.get("API_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(f"API_TOKEN must be set and at least {MIN_TOKEN_LENGTH} characters")

    history = movement_log if movement_log is not None else movement_log_from_environment()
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
            raise ApiProblem(
                401,
                detail="jeton absent ou invalide",
                headers={"WWW-Authenticate": "Bearer"},
            )

    def require_json_body(request: Request) -> None:
        media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type != "application/json":
            raise ApiProblem(415, detail="le corps doit être envoyé en application/json")

    def require_json_response(request: Request) -> None:
        """Only JSON is served: refuse an Accept header that excludes it."""
        accepted = [
            part.split(";")[0].strip().lower()
            for part in request.headers.get("accept", "*/*").split(",")
        ]
        if not {"*/*", "application/*", "application/json"} & set(accepted):
            raise ApiProblem(406, detail="seul application/json est disponible")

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

    # The contract in docs/web-services is the only reference: no generated documentation routes.
    app = FastAPI(
        title="PiCrawler control API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    install_error_handlers(app)
    origins = cors_origins if cors_origins is not None else cors_origins_from_environment()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["Authorization", "Content-Type"],
        )
    operator = [Depends(require_operator)]
    with_body = [Depends(require_operator), Depends(require_json_body)]
    json_out = [Depends(require_operator), Depends(require_json_response)]
    v1 = APIRouter(prefix="/v1")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @v1.get("/telemetry", dependencies=json_out)
    async def telemetry() -> TelemetryResponse:
        return TelemetryResponse.from_domain(await safe_robot.get_telemetry())

    @v1.put("/posture", status_code=204, dependencies=with_body)
    async def put_posture(request: PostureRequest) -> Response:
        if request.posture == "standing":
            await safe_robot.stand(request.speed)
        else:
            await safe_robot.sit(request.speed)
        return Response(status_code=204)

    @v1.post("/movements", status_code=201, dependencies=with_body + [json_out[1]])
    async def create_movement(request: MovementRequest) -> MovementResponse:
        movement = Movement(
            id=new_movement_id(),
            type=MovementType(request.type),
            direction=request.direction,
            speed=request.speed,
            requested_at=datetime.now(UTC),
        )
        # No movement without a log line: refused orders (409, 422) raise here, before the
        # write; if the write fails, the error stops the request and the robot does not move.
        await safe_robot.check_can_move(request.speed)
        history.record(movement)
        if isinstance(request, WalkRequest):
            await safe_robot.walk(Direction(request.direction), request.speed)
        else:
            await safe_robot.turn(TurnDirection(request.direction), request.speed)
        return MovementResponse.from_domain(movement)

    @v1.get("/movements", dependencies=json_out)
    async def list_movements(
        page: Annotated[int, Query(ge=1)] = 1,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    ) -> PageOfMovements:
        # Newest first, so that page 1 is the most useful one.
        newest_first = history.read_all()[::-1]
        start = (page - 1) * limit
        return PageOfMovements(
            elements=[MovementResponse.from_domain(m) for m in newest_first[start : start + limit]],
            pagination=Pagination(page=page, limit=limit, total=len(newest_first)),
        )

    @v1.get("/movements/{id}", dependencies=json_out)
    async def get_movement(movement_id: Annotated[str, Path(alias="id")]) -> MovementResponse:
        movement = history.read(movement_id)
        if movement is None:
            raise ApiProblem(404, detail="mouvement introuvable")
        return MovementResponse.from_domain(movement)

    @v1.put("/emergency-stop", status_code=204, dependencies=with_body)
    async def put_emergency_stop(request: EmergencyStopRequest) -> Response:
        if request.active:
            await safe_robot.emergency_stop()
        else:
            await safe_robot.reset_emergency_stop()
        return Response(status_code=204)

    @v1.put("/heartbeat", status_code=204, dependencies=operator)
    async def put_heartbeat() -> Response:
        watchdog.heartbeat()
        return Response(status_code=204)

    app.include_router(v1)
    return app
