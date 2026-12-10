"""Stand-in for the ``picrawler-ai`` service, speaking its NDJSON wire format.

Tests only. The lines are written by hand, so they also pin the format.
"""

import base64
import json
from collections.abc import Callable

import httpx

WAV = base64.b64encode(b"RIFF....WAVE").decode()


def chunk(index: int, text: str, *, final: bool, emotion: str = "happy") -> dict:
    return {
        "type": "chunk",
        "index": index,
        "text": text,
        "emotion": emotion,
        "audio_wav_base64": WAV,
        "final": final,
    }


def end(chunks: int) -> dict:
    return {"type": "end", "chunks": chunks}


def error(reason: str, *, truncated: bool = False, sent: int = 0) -> dict:
    return {
        "type": "error",
        "reason": reason,
        "message": "m",
        "truncated": truncated,
        "chunks_sent": sent,
    }


THREE = [
    chunk(0, "Un.", final=False),
    chunk(1, "Deux.", final=False),
    chunk(2, "Trois.", final=True),
]


def status(mode: str = "local", **extra: object) -> dict:
    return {
        "available": mode != "off",
        "mode": mode,
        "quiet_hours_active": False,
        "fallback_enabled": False,
        "fallback_spent_eur": None,
        "blocked_reason": "disabled" if mode == "off" else None,
        **extra,
    }


def client(
    events: list[dict | str] | None = None,
    *,
    status_body: dict | None = None,
    respond_status: int = 200,
    seen: list[httpx.Request] | None = None,
    on_request: Callable[[httpx.Request], httpx.Response | None] | None = None,
) -> httpx.AsyncClient:
    lines = events if events is not None else [*THREE, end(3)]
    payload = "".join(
        (line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines
    ).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if on_request is not None and (custom := on_request(request)) is not None:
            return custom
        path = request.url.path
        if path == "/v1/status":
            return httpx.Response(200, json=status_body or status())
        if path == "/v1/cancel":
            return httpx.Response(204)
        return httpx.Response(respond_status, content=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))
