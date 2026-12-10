"""Client of the local assistant service (``picrawler-ai``), implementing ``AIPort``.

Wire format: NDJSON, one event per line. An answer is ``chunk`` events followed by
exactly one closing event, ``end`` or ``error``. A stream that stops without one, or
whose ``end`` does not match what was received, is a cut answer: it raises, it is never
returned as a finished answer.

A service running in ``fake`` mode (scripted answers) is treated as unavailable: it must
never pass for a real assistant.
"""

import base64
import binascii
import json
from collections.abc import AsyncIterator

import httpx

from picrawler_backend.domain.ai_port import (
    AIBudgetBlockedError,
    AIDisabledError,
    AIError,
    AIInvalidReplyError,
    AIPort,
    AIQuietHoursError,
    AITimeoutError,
    AIUnavailableError,
    AssistantMode,
    AssistantRequest,
    AssistantStatus,
    AudioUtterance,
    BlockedReason,
    ReplyChunk,
    parse_emotion,
)

# Longest wait for a status or a cancel request, in seconds. Local loopback call: the value
# is a placeholder until the real latency is measured. [À MESURER]
STATUS_TIMEOUT_S = 2.0

_ERRORS: dict[str, type[AIError]] = {
    BlockedReason.DISABLED: AIDisabledError,
    BlockedReason.UNAVAILABLE: AIUnavailableError,
    BlockedReason.TIMEOUT: AITimeoutError,
    BlockedReason.QUIET_HOURS: AIQuietHoursError,
    BlockedReason.BUDGET_BLOCKED: AIBudgetBlockedError,
    BlockedReason.INVALID_REPLY: AIInvalidReplyError,
}
_MODES = {
    "local": AssistantMode.LOCAL,
    "fallback": AssistantMode.FALLBACK,
    "off": AssistantMode.OFF,
}


class RemoteAI(AIPort):
    """``client`` is injected (tests use a mock transport); ``base_url`` has no default."""

    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient()
        self._cancelled = False

    async def respond(self, request: AssistantRequest) -> AsyncIterator[ReplyChunk]:
        self._cancelled = False
        await self._require_real_service(request.deadline_s)
        received = 0
        closed = False
        last_final = False
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/v1/respond",
                json=_body(request),
                timeout=request.deadline_s,
            ) as response:
                if response.status_code != 200:
                    raise AIUnavailableError(f"service answered HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    event = _parse(line)
                    kind = event.get("type")
                    if kind == "chunk":
                        chunk = _chunk(event, received)
                        received += 1
                        last_final = chunk.final
                        yield chunk
                        if self._cancelled:
                            return
                    elif kind == "end":
                        if received == 0 or event.get("chunks") != received or not last_final:
                            raise AIInvalidReplyError("the end of the answer does not match")
                        closed = True
                        break
                    elif kind == "error":
                        if self._cancelled and event.get("reason") == "cancelled":
                            return
                        raise _ERRORS.get(event.get("reason"), AIUnavailableError)(
                            str(event.get("message", "service error"))
                        )
                    else:
                        raise AIInvalidReplyError("unknown event from the service")
        except httpx.TimeoutException as error:
            raise AITimeoutError("the service did not answer in time") from error
        except httpx.TransportError as error:
            raise AIUnavailableError("the service is unreachable") from error
        if not closed:
            raise AIUnavailableError("the answer was cut before its end")

    async def status(self) -> AssistantStatus:
        data = await self._get_status(timeout=STATUS_TIMEOUT_S)
        mode = data.get("mode")
        if mode not in _MODES:  # includes "fake": scripted answers are not an assistant
            return AssistantStatus(
                available=False,
                mode=AssistantMode.OFF,
                quiet_hours_active=bool(data.get("quiet_hours_active", False)),
                fallback_enabled=False,
                blocked_reason=BlockedReason.UNAVAILABLE,
            )
        reason = data.get("blocked_reason")
        return AssistantStatus(
            available=bool(data.get("available")) and reason is None,
            mode=_MODES[mode],
            quiet_hours_active=bool(data.get("quiet_hours_active", False)),
            fallback_enabled=bool(data.get("fallback_enabled", False)),
            fallback_spent_eur=data.get("fallback_spent_eur"),
            blocked_reason=_reason(reason),
        )

    async def cancel(self) -> None:
        self._cancelled = True
        try:
            await self._client.post(f"{self._base_url}/v1/cancel", timeout=STATUS_TIMEOUT_S)
        except httpx.TimeoutException as error:
            raise AITimeoutError("the service did not answer in time") from error
        except httpx.TransportError as error:
            raise AIUnavailableError("the service is unreachable") from error

    async def _require_real_service(self, timeout: float) -> None:
        data = await self._get_status(timeout=timeout)
        mode = data.get("mode")
        if mode == "off":
            raise AIDisabledError("the assistant is disabled")
        if mode not in _MODES:
            raise AIUnavailableError(f"the service is in mode {mode!r}, not a real assistant")

    async def _get_status(self, timeout: float) -> dict:
        try:
            response = await self._client.get(f"{self._base_url}/v1/status", timeout=timeout)
        except httpx.TimeoutException as error:
            raise AITimeoutError("the service did not answer in time") from error
        except httpx.TransportError as error:
            raise AIUnavailableError("the service is unreachable") from error
        if response.status_code != 200:
            raise AIUnavailableError(f"service answered HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as error:
            raise AIInvalidReplyError("the status is not valid JSON") from error
        if not isinstance(data, dict):
            raise AIInvalidReplyError("the status is not an object")
        return data


def _body(request: AssistantRequest) -> dict:
    utterance = request.utterance
    if isinstance(utterance, AudioUtterance):
        return {
            "audio_pcm_base64": base64.b64encode(utterance.pcm).decode("ascii"),
            "sample_rate_hz": utterance.sample_rate_hz,
            "deadline_s": request.deadline_s,
        }
    return {"text": utterance.text, "deadline_s": request.deadline_s}


def _parse(line: str) -> dict:
    try:
        event = json.loads(line)
    except ValueError as error:
        raise AIInvalidReplyError("a line of the answer is not valid JSON") from error
    if not isinstance(event, dict):
        raise AIInvalidReplyError("a line of the answer is not an object")
    return event


def _chunk(event: dict, expected_index: int) -> ReplyChunk:
    try:
        if event["index"] != expected_index:
            raise AIInvalidReplyError("chunk indexes are not contiguous")
        return ReplyChunk(
            index=event["index"],
            text=event["text"],
            emotion=parse_emotion(event["emotion"]),
            audio=base64.b64decode(event["audio_wav_base64"], validate=True),
            final=bool(event["final"]),
        )
    except (KeyError, TypeError, ValueError, binascii.Error) as error:
        raise AIInvalidReplyError("a chunk is malformed") from error


def _reason(value: object) -> BlockedReason | None:
    if value is None:
        return None
    try:
        return BlockedReason(value)
    except ValueError:
        return BlockedReason.UNAVAILABLE
