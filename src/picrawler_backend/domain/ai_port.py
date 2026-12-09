"""Interface of the assistant (speech and language) and its data types.

The assistant only ever returns text and an emotion from a closed list. It never
returns a movement, a speed or an angle: the code alone chooses a posture from
the whitelist. Every implementation (local service, fallback API, fake) implements
``AIPort``; the rest of the application depends only on this interface.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import StrEnum


class Emotion(StrEnum):
    """Closed list of emotions, validated by the project owner on 9 December 2026."""

    NEUTRAL = "neutral"
    HAPPY = "happy"
    SAD = "sad"
    SURPRISED = "surprised"
    CURIOUS = "curious"
    SLEEPY = "sleepy"


def parse_emotion(value: object) -> Emotion:
    """Return the emotion named by ``value``, or ``NEUTRAL`` if it is not in the list."""
    if isinstance(value, str):
        try:
            return Emotion(value.strip().lower())
        except ValueError:
            return Emotion.NEUTRAL
    return Emotion.NEUTRAL


class AssistantMode(StrEnum):
    """Where the answers are computed."""

    LOCAL = "local"
    FALLBACK = "fallback"
    OFF = "off"


class BlockedReason(StrEnum):
    """Why the assistant cannot answer now."""

    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    QUIET_HOURS = "quiet_hours"
    BUDGET_BLOCKED = "budget_blocked"
    INVALID_REPLY = "invalid_reply"


@dataclass(frozen=True, slots=True)
class AudioUtterance:
    """Speech to transcribe: mono 16-bit PCM, kept in memory only."""

    pcm: bytes
    sample_rate_hz: int

    def __post_init__(self) -> None:
        if not self.pcm:
            raise ValueError("audio utterance is empty")
        if self.sample_rate_hz <= 0:
            raise ValueError("sample rate must be positive")


@dataclass(frozen=True, slots=True)
class TextUtterance:
    """Text typed in the application, or used by tests."""

    text: str

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("text utterance is empty")


@dataclass(frozen=True, slots=True)
class AssistantRequest:
    """One request to the assistant.

    ``deadline_s`` is the longest wait for each chunk of the answer, in seconds.
    Its value per stage is set after the measurements on the PC.
    """

    utterance: AudioUtterance | TextUtterance
    deadline_s: float

    def __post_init__(self) -> None:
        if self.deadline_s <= 0:
            raise ValueError("deadline must be positive")


@dataclass(frozen=True, slots=True)
class ReplyChunk:
    """One spoken sentence of the answer.

    There is deliberately no field for a movement, a speed or an angle.
    """

    index: int
    text: str
    emotion: Emotion
    audio: bytes | None
    final: bool

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("chunk index cannot be negative")
        if not self.text.strip():
            raise ValueError("chunk text is empty")


@dataclass(frozen=True, slots=True)
class AssistantStatus:
    """State of the assistant, as measured. A value is ``None`` when unknown."""

    available: bool
    mode: AssistantMode
    quiet_hours_active: bool
    fallback_enabled: bool
    fallback_spent_eur: float | None = None
    blocked_reason: BlockedReason | None = None


class AIError(Exception):
    """Base class for assistant errors."""

    reason: BlockedReason = BlockedReason.UNAVAILABLE


class AIUnavailableError(AIError):
    """The service is unreachable or no model is loaded."""

    reason = BlockedReason.UNAVAILABLE


class AIDisabledError(AIUnavailableError):
    """The assistant is switched off by configuration."""

    reason = BlockedReason.DISABLED


class AITimeoutError(AIError):
    """A chunk did not arrive within the deadline."""

    reason = BlockedReason.TIMEOUT


class AIQuietHoursError(AIError):
    """The request arrived during the quiet hours (22:00 to 07:00)."""

    reason = BlockedReason.QUIET_HOURS


class AIBudgetBlockedError(AIError):
    """The fallback API is blocked by the cost cap."""

    reason = BlockedReason.BUDGET_BLOCKED


class AIInvalidReplyError(AIError):
    """The answer cannot be used (invalid format, empty text)."""

    reason = BlockedReason.INVALID_REPLY


class AIPort(ABC):
    """Interface implemented by the local service client and the fakes."""

    @abstractmethod
    def respond(self, request: AssistantRequest) -> AsyncIterator[ReplyChunk]:
        """Answer sentence by sentence.

        Chunks have contiguous indexes from 0; the last one has ``final`` set.
        Raises an ``AIError`` subclass when no answer can be produced.
        """

    @abstractmethod
    async def status(self) -> AssistantStatus:
        """Return the current state of the assistant."""

    @abstractmethod
    async def cancel(self) -> None:
        """Interrupt the answer in progress. Does nothing when there is none."""
