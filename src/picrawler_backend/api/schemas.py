"""JSON bodies of the API. Field names are camelCase, as in the OpenAPI contract."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from picrawler_backend.domain import Movement, Posture, Telemetry


class ApiModel(BaseModel):
    """Base model: camelCase on the wire, Python names in the code."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StrictRequest(ApiModel):
    """Request body: no unknown field, no type coercion (``"40"`` is not an integer)."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="forbid", strict=True
    )


class TelemetryResponse(ApiModel):
    posture: Posture
    connected: bool
    emergency_stopped: bool
    battery_voltage: float | None
    cpu_temperature_celsius: float | None

    @classmethod
    def from_domain(cls, state: Telemetry) -> "TelemetryResponse":
        return cls(
            posture=state.posture,
            connected=state.connected,
            emergency_stopped=state.emergency_stopped,
            battery_voltage=state.battery_voltage,
            cpu_temperature_celsius=state.cpu_temperature_celsius,
        )


class PostureRequest(StrictRequest):
    posture: Literal["sitting", "standing"]
    # The range 20 to 70 is checked by the safety layer (422 speed-out-of-range).
    speed: int


class WalkRequest(StrictRequest):
    type: Literal["walk"]
    direction: Literal["forward", "backward"]
    speed: int


class TurnRequest(StrictRequest):
    type: Literal["turn"]
    direction: Literal["left", "right"]
    speed: int


MovementRequest = Annotated[WalkRequest | TurnRequest, Field(discriminator="type")]


class EmergencyStopRequest(StrictRequest):
    active: bool


class MovementResponse(ApiModel):
    id: str
    type: Literal["walk", "turn"]
    direction: Literal["forward", "backward", "left", "right"]
    speed: int
    requested_at: datetime

    @classmethod
    def from_domain(cls, movement: Movement) -> "MovementResponse":
        return cls(
            id=movement.id,
            type=movement.type.value,
            direction=movement.direction,
            speed=movement.speed,
            requested_at=movement.requested_at,
        )


class Pagination(ApiModel):
    page: int
    limit: int
    total: int


class PageOfMovements(ApiModel):
    elements: list[MovementResponse]
    pagination: Pagination
