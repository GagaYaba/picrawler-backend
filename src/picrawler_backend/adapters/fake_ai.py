"""Scripted assistant for tests only.

It must never be wired in the running application: its answers are not real.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence

from picrawler_backend.domain.ai_port import (
    AIError,
    AIPort,
    AssistantMode,
    AssistantRequest,
    AssistantStatus,
    Emotion,
    ReplyChunk,
)

DEFAULT_SENTENCES = ("Bonjour.", "Je suis là.")


class FakeAI(AIPort):
    """Returns scripted sentences, can be slow, or fail with a given error."""

    def __init__(
        self,
        sentences: Sequence[str] = DEFAULT_SENTENCES,
        emotion: Emotion = Emotion.NEUTRAL,
        *,
        failure: AIError | None = None,
        delay_s: float = 0.0,
    ) -> None:
        self._sentences = tuple(sentences)
        self._emotion = emotion
        self._failure = failure
        self._delay_s = delay_s
        self._cancelled = False
        self.requests: list[AssistantRequest] = []

    async def respond(self, request: AssistantRequest) -> AsyncIterator[ReplyChunk]:
        self._cancelled = False
        self.requests.append(request)
        if self._failure is not None:
            raise self._failure
        last = len(self._sentences) - 1
        for index, text in enumerate(self._sentences):
            if self._delay_s:
                await asyncio.sleep(self._delay_s)
            if self._cancelled:
                return
            yield ReplyChunk(index, text, self._emotion, None, final=index == last)

    async def status(self) -> AssistantStatus:
        return AssistantStatus(
            available=self._failure is None,
            mode=AssistantMode.LOCAL,
            quiet_hours_active=False,
            fallback_enabled=False,
            blocked_reason=None if self._failure is None else self._failure.reason,
        )

    async def cancel(self) -> None:
        self._cancelled = True
