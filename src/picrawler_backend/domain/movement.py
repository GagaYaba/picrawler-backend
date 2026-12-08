"""A movement order accepted by the robot (walk or turn)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class MovementType(StrEnum):
    """Kind of movement."""

    WALK = "walk"
    TURN = "turn"


@dataclass(frozen=True, slots=True)
class Movement:
    """A movement order, with a stable identifier."""

    id: str
    type: MovementType
    direction: str
    steps: int
    speed: int
    requested_at: datetime
