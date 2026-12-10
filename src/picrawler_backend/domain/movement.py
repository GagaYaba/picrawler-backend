"""A movement order accepted by the robot (walk or turn)."""

import uuid
from abc import ABC, abstractmethod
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
    speed: int
    requested_at: datetime


def new_movement_id() -> str:
    """Identifier of a movement: stable, unique across restarts."""
    return f"mv-{uuid.uuid4().hex[:12]}"


class MovementLog(ABC):
    """History of the accepted movement orders. It also serves as the audit log."""

    @abstractmethod
    def record(self, movement: Movement) -> None:
        """Record an accepted movement, once. Raises if the entry cannot be written."""

    @abstractmethod
    def read_all(self) -> list[Movement]:
        """All recorded movements, oldest first."""

    @abstractmethod
    def read(self, movement_id: str) -> Movement | None:
        """One recorded movement, or None if the identifier is unknown."""
