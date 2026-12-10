"""Behaviour required from every AIPort implementation that can answer.

Each test runs against every implementation listed in ``IMPLEMENTATIONS``.
The remote service client will be added to this list when it exists.
"""

import dataclasses
from collections.abc import Callable

import pytest

from picrawler_backend.adapters import FakeAI, RemoteAI
from picrawler_backend.domain import (
    AIPort,
    AssistantMode,
    AssistantRequest,
    AssistantStatus,
    DegradableAI,
    Emotion,
    ReplyChunk,
    TextUtterance,
)
from tests.support import fake_service

IMPLEMENTATIONS: dict[str, Callable[[], AIPort]] = {
    "fake": lambda: FakeAI(("Un.", "Deux.", "Trois."), Emotion.HAPPY),
    "remote": lambda: RemoteAI("http://svc", fake_service.client()),
    "degradable_remote": lambda: DegradableAI(RemoteAI("http://svc", fake_service.client())),
    "degradable_fake": lambda: DegradableAI(FakeAI(("Un.", "Deux.", "Trois."), Emotion.HAPPY)),
}

REQUEST = AssistantRequest(TextUtterance("Bonjour"), deadline_s=1.0)


@pytest.fixture(params=IMPLEMENTATIONS.values(), ids=IMPLEMENTATIONS.keys())
def ai(request) -> AIPort:
    return request.param()


async def _collect(ai: AIPort) -> list[ReplyChunk]:
    return [chunk async for chunk in ai.respond(REQUEST)]


async def test_chunks_have_contiguous_indexes_from_zero(ai):
    chunks = await _collect(ai)

    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert chunks


async def test_only_the_last_chunk_is_final(ai):
    chunks = await _collect(ai)

    assert [chunk.final for chunk in chunks] == [False] * (len(chunks) - 1) + [True]


async def test_every_chunk_has_text_and_an_emotion_from_the_closed_list(ai):
    for chunk in await _collect(ai):
        assert chunk.text.strip()
        assert isinstance(chunk.emotion, Emotion)


async def test_a_chunk_carries_no_movement_field(ai):
    chunks = await _collect(ai)

    fields = {field.name for field in dataclasses.fields(chunks[0])}
    assert fields == {"index", "text", "emotion", "audio", "final"}


async def test_status_describes_a_working_assistant(ai):
    status = await ai.status()

    assert isinstance(status, AssistantStatus)
    assert status.available is True
    assert status.mode is AssistantMode.LOCAL
    assert status.blocked_reason is None


async def test_cancel_without_an_answer_in_progress_does_nothing(ai):
    await ai.cancel()

    assert len(await _collect(ai)) == 3


async def test_cancel_ends_the_answer_in_progress(ai):
    received = []
    async for chunk in ai.respond(REQUEST):
        received.append(chunk)
        await ai.cancel()

    assert len(received) == 1
