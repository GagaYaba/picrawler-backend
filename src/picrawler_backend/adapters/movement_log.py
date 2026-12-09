"""Append-only movement log: one JSON line per accepted movement."""

import json
from pathlib import Path

from picrawler_backend.domain import Movement, MovementLog


class JsonLinesMovementLog(MovementLog):
    """Writes ``id, type, direction, steps, speed, requestedAt`` and nothing else.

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
                "steps": movement.steps,
                "speed": movement.speed,
                "requestedAt": movement.requested_at.isoformat(),
            }
        )
        with self._path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
