"""Degraded mode: the application keeps working when the assistant does not."""

import asyncio
import dataclasses
from collections.abc import AsyncIterator

from picrawler_backend.domain.ai_port import (
    AIDisabledError,
    AIError,
    AIPort,
    AITimeoutError,
    AssistantMode,
    AssistantRequest,
    AssistantStatus,
    BlockedReason,
    ReplyChunk,
)


class DisabledAI(AIPort):
    """Used when the assistant is switched off: it never answers and says why."""

    async def respond(self, request: AssistantRequest) -> AsyncIterator[ReplyChunk]:
        raise AIDisabledError("the assistant is disabled")
        yield  # pragma: no cover - makes this an async generator

    async def status(self) -> AssistantStatus:
        return AssistantStatus(
            available=False,
            mode=AssistantMode.OFF,
            quiet_hours_active=False,
            fallback_enabled=False,
            blocked_reason=BlockedReason.DISABLED,
        )

    async def cancel(self) -> None:
        return None


class DegradableAI(AIPort):
    """Wraps an ``AIPort``: enforces the deadline and turns any ``AIError`` into silence.

    On an error the answer simply ends and the status reports the assistant as
    unavailable, with the reason. Nothing is made up in place of the answer, and the
    robot is never touched. The next successful answer clears the degraded state.
    """

    def __init__(self, inner: AIPort) -> None:
        self._inner = inner
        self._last_error: AIError | None = None

    @property
    def last_error(self) -> AIError | None:
        return self._last_error

    async def respond(self, request: AssistantRequest) -> AsyncIterator[ReplyChunk]:
        iterator = self._inner.respond(request).__aiter__()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(anext(iterator), request.deadline_s)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    await self._cancel_quietly()
                    self._last_error = AITimeoutError("no chunk within the deadline")
                    return
                yield chunk
            self._last_error = None
        except AIError as error:
            self._last_error = error
        finally:
            aclose = getattr(iterator, "aclose", None)
            if aclose is not None:
                await aclose()

    async def status(self) -> AssistantStatus:
        try:
            status = await self._inner.status()
        except AIError as error:
            self._last_error = error
            return AssistantStatus(
                available=False,
                mode=AssistantMode.OFF,
                quiet_hours_active=False,
                fallback_enabled=False,
                blocked_reason=error.reason,
            )
        if self._last_error is None:
            return status
        return dataclasses.replace(status, available=False, blocked_reason=self._last_error.reason)

    async def cancel(self) -> None:
        await self._inner.cancel()

    async def _cancel_quietly(self) -> None:
        try:
            await self._inner.cancel()
        except AIError:
            return
