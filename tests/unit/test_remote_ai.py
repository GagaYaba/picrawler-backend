import json

import httpx
import pytest

from picrawler_backend.adapters import RemoteAI
from picrawler_backend.domain import (
    AIBudgetBlockedError,
    AIDisabledError,
    AIInvalidReplyError,
    AIQuietHoursError,
    AITimeoutError,
    AIUnavailableError,
    AssistantMode,
    AssistantRequest,
    AudioUtterance,
    BlockedReason,
    DegradableAI,
    Emotion,
    TextUtterance,
)
from tests.support import fake_service as svc

REQUEST = AssistantRequest(TextUtterance("Bonjour"), deadline_s=2.0)


def _remote(events=None, **kwargs) -> RemoteAI:
    return RemoteAI("http://svc/", svc.client(events, **kwargs))


async def _collect(ai):
    return [chunk async for chunk in ai.respond(REQUEST)]


async def test_chunks_carry_text_emotion_and_audio():
    chunks = await _collect(_remote())

    assert [(c.index, c.text, c.emotion, c.final) for c in chunks] == [
        (0, "Un.", Emotion.HAPPY, False),
        (1, "Deux.", Emotion.HAPPY, False),
        (2, "Trois.", Emotion.HAPPY, True),
    ]
    assert chunks[0].audio == b"RIFF....WAVE"


async def test_an_emotion_outside_the_list_becomes_neutral():
    events = [svc.chunk(0, "Ok.", final=True, emotion="walk forward"), svc.end(1)]

    assert (await _collect(_remote(events)))[0].emotion is Emotion.NEUTRAL


async def test_text_and_audio_requests_use_the_wire_format():
    seen: list[httpx.Request] = []
    ai = _remote(seen=seen)

    await _collect(ai)
    audio = AssistantRequest(AudioUtterance(b"\x00\x01", 16000), deadline_s=3.0)
    [c async for c in ai.respond(audio)]

    posts = [json.loads(r.content) for r in seen if r.url.path == "/v1/respond"]
    assert posts[0] == {"text": "Bonjour", "deadline_s": 2.0}
    assert posts[1] == {"audio_pcm_base64": "AAE=", "sample_rate_hz": 16000, "deadline_s": 3.0}
    assert str(seen[0].url) == "http://svc/v1/status"


@pytest.mark.parametrize(
    ("reason", "error"),
    [
        ("quiet_hours", AIQuietHoursError),
        ("budget_blocked", AIBudgetBlockedError),
        ("timeout", AITimeoutError),
        ("invalid_reply", AIInvalidReplyError),
        ("disabled", AIDisabledError),
        ("unavailable", AIUnavailableError),
        ("cancelled", AIUnavailableError),
        ("something_new", AIUnavailableError),
    ],
)
async def test_an_error_event_raises_the_matching_error(reason, error):
    with pytest.raises(error):
        await _collect(_remote([svc.error(reason)]))


async def test_a_cut_answer_after_chunks_raises_and_is_never_finished():
    events = [svc.chunk(0, "Un.", final=False), svc.error("timeout", truncated=True, sent=1)]
    received = []

    with pytest.raises(AITimeoutError):
        async for chunk in _remote(events).respond(REQUEST):
            received.append(chunk)

    assert [c.text for c in received] == ["Un."]


@pytest.mark.parametrize(
    "events",
    [
        [svc.chunk(0, "Un.", final=False)],  # connection ends without a closing event
        [],
        [svc.chunk(0, "Un.", final=False), svc.end(1)],  # end but last chunk not final
        [svc.chunk(0, "Un.", final=True), svc.end(2)],  # end count differs
        [svc.end(0)],  # empty answer
    ],
)
async def test_a_stream_that_does_not_close_properly_is_an_error(events):
    with pytest.raises((AIUnavailableError, AIInvalidReplyError)):
        await _collect(_remote(events))


@pytest.mark.parametrize(
    "events",
    [
        ["not json"],
        ["[1]"],
        [{"type": "other"}],
        [svc.chunk(1, "Saute.", final=True), svc.end(1)],
        [{"type": "chunk", "index": 0}],
        [{**svc.chunk(0, "Un.", final=True), "audio_wav_base64": "***"}],
    ],
)
async def test_malformed_events_are_invalid_replies(events):
    with pytest.raises(AIInvalidReplyError):
        await _collect(_remote(events))


async def test_a_degradable_remote_turns_a_cut_answer_into_a_degraded_state():
    ai = DegradableAI(_remote([svc.chunk(0, "Un.", final=False)]))

    chunks = [c async for c in ai.respond(REQUEST)]

    assert [c.text for c in chunks] == ["Un."]
    assert (await ai.status()).available is False
    assert ai.last_error is not None


async def test_a_blank_line_is_ignored():
    assert len(await _collect(_remote([*svc.THREE, "", svc.end(3)]))) == 3


async def test_http_errors_are_unavailable():
    with pytest.raises(AIUnavailableError, match="503"):
        await _collect(_remote(respond_status=503))
    with pytest.raises(AIUnavailableError, match="409"):
        await _collect(_remote(respond_status=409))


async def test_an_unreachable_service_is_unavailable_everywhere():
    def refuse(request):
        raise httpx.ConnectError("down")

    ai = RemoteAI("http://svc", httpx.AsyncClient(transport=httpx.MockTransport(refuse)))

    with pytest.raises(AIUnavailableError):
        await _collect(ai)
    with pytest.raises(AIUnavailableError):
        await ai.status()
    with pytest.raises(AIUnavailableError):
        await ai.cancel()


async def test_a_read_timeout_is_a_timeout():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    ai = RemoteAI("http://svc", httpx.AsyncClient(transport=httpx.MockTransport(slow)))

    with pytest.raises(AITimeoutError):
        await _collect(ai)
    with pytest.raises(AITimeoutError):
        await ai.status()


async def test_a_mid_stream_transport_failure_is_unavailable():
    def handler(request):
        if request.url.path == "/v1/status":
            return httpx.Response(200, json=svc.status())

        class Broken(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield (json.dumps(svc.chunk(0, "Un.", final=False)) + "\n").encode()
                raise httpx.ReadError("cut")

        return httpx.Response(200, stream=Broken())

    ai = RemoteAI("http://svc", httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    with pytest.raises(AIUnavailableError):
        await _collect(ai)


async def test_a_service_in_fake_mode_is_never_used_as_an_assistant():
    seen: list[httpx.Request] = []
    ai = _remote(status_body=svc.status("fake"), seen=seen)

    with pytest.raises(AIUnavailableError, match="fake"):
        await _collect(ai)
    status = await ai.status()

    assert status.available is False
    assert status.mode is AssistantMode.OFF
    assert status.blocked_reason is BlockedReason.UNAVAILABLE
    assert not any(r.url.path == "/v1/respond" for r in seen)


async def test_an_off_service_is_disabled():
    ai = _remote(status_body=svc.status("off"))

    with pytest.raises(AIDisabledError):
        await _collect(ai)
    status = await ai.status()
    assert (status.available, status.mode) == (False, AssistantMode.OFF)
    assert status.blocked_reason is BlockedReason.DISABLED


async def test_status_is_read_from_the_service_as_measured():
    body = svc.status(
        "fallback", quiet_hours_active=True, fallback_enabled=True, fallback_spent_eur=1.25
    )

    status = await _remote(status_body=body).status()

    assert status.mode is AssistantMode.FALLBACK
    assert status.quiet_hours_active is True
    assert status.fallback_enabled is True
    assert status.fallback_spent_eur == 1.25
    assert status.available is True


async def test_unknown_blocked_reason_is_unavailable():
    body = svc.status("local", available=False, blocked_reason="brand_new")

    status = await _remote(status_body=body).status()

    assert status.available is False
    assert status.blocked_reason is BlockedReason.UNAVAILABLE


@pytest.mark.parametrize(
    "response", [httpx.Response(500), httpx.Response(200, text="x"), httpx.Response(200, json=[1])]
)
async def test_a_bad_status_response_is_an_error(response):
    ai = RemoteAI(
        "http://svc",
        httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response)),
    )

    with pytest.raises((AIUnavailableError, AIInvalidReplyError)):
        await ai.status()


async def test_cancel_posts_to_the_service_and_ends_the_stream_quietly():
    seen: list[httpx.Request] = []
    ai = _remote(
        [svc.chunk(0, "Un.", final=False), svc.error("cancelled", truncated=True, sent=1)],
        seen=seen,
    )
    received = []

    async for chunk in ai.respond(REQUEST):
        received.append(chunk)
        await ai.cancel()

    assert len(received) == 1
    assert any(r.url.path == "/v1/cancel" for r in seen)


async def test_a_cancelled_error_without_our_cancel_is_not_silent():
    with pytest.raises(AIUnavailableError):
        await _collect(_remote([svc.error("cancelled", truncated=True)]))


async def _silent_server():
    """A real local server that accepts connections and never answers."""
    import asyncio

    async def handle(reader, writer):
        await asyncio.sleep(30)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"


@pytest.mark.parametrize("call", ["status", "cancel", "respond"])
async def test_a_service_that_never_answers_ends_in_a_timeout(call, monkeypatch):
    from picrawler_backend.adapters import remote_ai

    monkeypatch.setattr(remote_ai, "STATUS_TIMEOUT_S", 0.1)
    server, url = await _silent_server()
    short = AssistantRequest(TextUtterance("Bonjour"), deadline_s=0.1)
    try:
        async with httpx.AsyncClient() as client:
            ai = RemoteAI(url, client)
            with pytest.raises(AITimeoutError):
                if call == "status":
                    await ai.status()
                elif call == "cancel":
                    await ai.cancel()
                else:
                    [c async for c in ai.respond(short)]
    finally:
        server.close()


async def test_status_and_cancel_use_the_named_timeout():
    seen: list[httpx.Request] = []
    ai = _remote(seen=seen)

    await ai.status()
    await ai.cancel()

    from picrawler_backend.adapters.remote_ai import STATUS_TIMEOUT_S

    for request in seen:
        assert request.extensions["timeout"]["read"] == STATUS_TIMEOUT_S
        assert request.extensions["timeout"]["connect"] == STATUS_TIMEOUT_S
