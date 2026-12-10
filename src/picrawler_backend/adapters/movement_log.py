"""Append-only movement log: one JSON line per accepted movement."""

import json
from datetime import datetime
from pathlib import Path

from picrawler_backend.domain import Movement, MovementLog, MovementType


class JsonLinesMovementLog(MovementLog):
    """Writes ``id, type, direction, speed, requestedAt`` and nothing else.

    No token, no header, no client data: the log never holds a secret.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, movement: Movement) -> None:
        line = json.dumps(
            {
                "id": movement.id,
                "type": movement.type.value,
                "direction": movement.direction,
                "speed": movement.speed,
                "requestedAt": movement.requested_at.isoformat(),
            }
        )
        with self._path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    def read_all(self) -> list[Movement]:
        if not self._path.exists():
            return []
        with self._path.open(encoding="utf-8") as log:
            return [_movement_from_line(line) for line in log if line.strip()]

    def read(self, movement_id: str) -> Movement | None:
        return next((m for m in self.read_all() if m.id == movement_id), None)


def _movement_from_line(line: str) -> Movement:
    entry = json.loads(line)
    return Movement(
        id=entry["id"],
        type=MovementType(entry["type"]),
        direction=entry["direction"],
        speed=entry["speed"],
        requested_at=datetime.fromisoformat(entry["requestedAt"]),
    )
