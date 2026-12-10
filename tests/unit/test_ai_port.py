import pytest

from picrawler_backend.domain import (
    AIBudgetBlockedError,
    AIDisabledError,
    AIInvalidReplyError,
    AIQuietHoursError,
    AITimeoutError,
    AIUnavailableError,
    AssistantRequest,
    AudioUtterance,
    BlockedReason,
    Emotion,
    ReplyChunk,
    TextUtterance,
    parse_emotion,
)


def test_the_closed_list_has_the_six_validated_emotions():
    assert {emotion.value for emotion in Emotion} == {
        "neutral",
        "happy",
        "sad",
        "surprised",
        "curious",
        "sleepy",
    }


@pytest.mark.parametrize("value", ["happy", " Happy ", "HAPPY"])
def test_parse_emotion_accepts_a_name_of_the_list(value):
    assert parse_emotion(value) is Emotion.HAPPY


@pytest.mark.parametrize("value", ["dance", "", None, 3, "walk forward"])
def test_parse_emotion_falls_back_to_neutral(value):
    assert parse_emotion(value) is Emotion.NEUTRAL


def test_reply_chunk_rejects_empty_text_and_negative_index():
    with pytest.raises(ValueError):
        ReplyChunk(0, "  ", Emotion.NEUTRAL, None, final=True)
    with pytest.raises(ValueError):
        ReplyChunk(-1, "Bonjour", Emotion.NEUTRAL, None, final=True)


def test_request_rejects_a_non_positive_deadline():
    with pytest.raises(ValueError):
        AssistantRequest(TextUtterance("Bonjour"), deadline_s=0)


def test_utterances_reject_empty_content():
    with pytest.raises(ValueError):
        TextUtterance(" ")
    with pytest.raises(ValueError):
        AudioUtterance(b"", 16000)
    with pytest.raises(ValueError):
        AudioUtterance(b"\x00\x00", 0)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (AIUnavailableError, BlockedReason.UNAVAILABLE),
        (AIDisabledError, BlockedReason.DISABLED),
        (AITimeoutError, BlockedReason.TIMEOUT),
        (AIQuietHoursError, BlockedReason.QUIET_HOURS),
        (AIBudgetBlockedError, BlockedReason.BUDGET_BLOCKED),
        (AIInvalidReplyError, BlockedReason.INVALID_REPLY),
    ],
)
def test_each_error_reports_its_reason(error, reason):
    assert error.reason is reason
