import pytest

from picrawler_backend.adapters import FakeAI
from picrawler_backend.domain import (
    AIBudgetBlockedError,
    AIDisabledError,
    AIQuietHoursError,
    AIUnavailableError,
    AssistantMode,
    AssistantRequest,
    BlockedReason,
    DegradableAI,
    DisabledAI,
    TextUtterance,
)


def _request(deadline_s: float = 1.0) -> AssistantRequest:
    return AssistantRequest(TextUtterance("Bonjour"), deadline_s)


async def test_disabled_ai_never_answers_and_says_why():
    ai = DisabledAI()

    with pytest.raises(AIDisabledError):
        [chunk async for chunk in ai.respond(_request())]
    status = await ai.status()
    assert status.available is False
    assert status.mode is AssistantMode.OFF
    assert status.blocked_reason is BlockedReason.DISABLED
    await ai.cancel()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (AIUnavailableError("down"), BlockedReason.UNAVAILABLE),
        (AIQuietHoursError("night"), BlockedReason.QUIET_HOURS),
        (AIBudgetBlockedError("cap"), BlockedReason.BUDGET_BLOCKED),
    ],
)
async def test_an_error_ends_the_answer_without_raising(error, reason):
    ai = DegradableAI(FakeAI(failure=error))

    chunks = [chunk async for chunk in ai.respond(_request())]

    assert chunks == []
    assert ai.last_error is error
    status = await ai.status()
    assert status.available is False
    assert status.blocked_reason is reason


async def test_a_slow_assistant_times_out_and_is_reported_unavailable():
    inner = FakeAI(delay_s=0.5)
    ai = DegradableAI(inner)

    chunks = [chunk async for chunk in ai.respond(_request(deadline_s=0.01))]

    assert chunks == []
    status = await ai.status()
    assert status.available is False
    assert status.blocked_reason is BlockedReason.TIMEOUT


async def test_the_next_successful_answer_clears_the_degraded_state():
    inner = FakeAI(failure=AIUnavailableError("down"))
    ai = DegradableAI(inner)
    [chunk async for chunk in ai.respond(_request())]
    assert (await ai.status()).available is False

    healthy = FakeAI()
    ai = DegradableAI(healthy)
    [chunk async for chunk in ai.respond(_request())]

    assert ai.last_error is None
    assert (await ai.status()).available is True


async def test_a_failing_status_is_reported_as_unavailable():
    class Broken(FakeAI):
        async def status(self):
            raise AIUnavailableError("down")

    status = await DegradableAI(Broken()).status()

    assert status.available is False
    assert status.mode is AssistantMode.OFF
    assert status.blocked_reason is BlockedReason.UNAVAILABLE


async def test_fake_ai_records_requests_and_reports_its_failure():
    fake = FakeAI(failure=AIUnavailableError("down"))
    with pytest.raises(AIUnavailableError):
        [chunk async for chunk in fake.respond(_request())]

    assert len(fake.requests) == 1
    assert (await fake.status()).blocked_reason is BlockedReason.UNAVAILABLE
