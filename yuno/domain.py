"""Types and rules with no I/O.

Five separate identities, from widest to narrowest:

- Message: one accepted user instruction, ordered by `user_seq` across the user's conversations.
- Generation: one effort to answer a conversation's open messages, ordered by `revision`.
- Attempt: one model run within a generation. A retry is a new attempt, not a new instruction.
- Action: a reminder's lasting identity.
- Action revision: what that reminder says. A correction adds a revision to the same action.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class MessageStatus(StrEnum):
    PENDING = "pending"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    ACTED = "acted"
    ANSWERED = "answered"
    REPLACED = "replaced"
    ABANDONED = "abandoned"


class ActionStatus(StrEnum):
    """Persisted states. STAGED is a proposal inside an Outcome and has no row until it commits."""

    SCHEDULED = "scheduled"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


ACTION_TRANSITIONS: dict[ActionStatus, frozenset[ActionStatus]] = {
    ActionStatus.SCHEDULED: frozenset(
        {ActionStatus.DELIVERING, ActionStatus.CANCELLED, ActionStatus.COMPLETED}
    ),
    ActionStatus.DELIVERING: frozenset({ActionStatus.SCHEDULED, ActionStatus.DELIVERED, ActionStatus.FAILED}),
    ActionStatus.DELIVERED: frozenset({ActionStatus.COMPLETED}),
    ActionStatus.COMPLETED: frozenset(),
    ActionStatus.CANCELLED: frozenset(),
    # Retrying is safe: a failed delivery never wrote its notification.
    ActionStatus.FAILED: frozenset({ActionStatus.SCHEDULED, ActionStatus.CANCELLED}),
}

# Words in the user's own message that authorise each kind of change. The model alone never can.
CREATE_CUES = (
    "remind me", "set a reminder", "set reminder", "make a reminder", "add a reminder",
    "create a reminder", "schedule a reminder", "another reminder", "second reminder",
    "separate reminder", "different reminder", "need a reminder", "want a reminder", "reminder to",
    "reminder for", "reminder about", "reminder at", "remember to", "don't let me forget",
    "do not let me forget", "alert me", "notify me", "ping me", "nudge me",
)  # fmt: skip
REVISE_CUES = (
    "move", "change", "update", "correct", "reschedule", "instead", "actually", "earlier", "later",
    "make it", "make that", "push", "postpone", "delay", "bring forward", "rename", "sorry", "i meant",
    "edit", "shift",
)  # fmt: skip
CANCEL_CUES = (
    "cancel", "delete", "remove", "drop", "don't remind", "do not remind", "stop reminding", "never mind",
    "nevermind", "forget the reminder", "forget about the", "clear", "get rid of", "no longer need",
    "don't need", "do not need", "scrap",
)  # fmt: skip
COMPLETE_CUES = (
    "done", "complete", "finished", "completed", "mark it", "mark that", "mark the", "mark my",
    "i did", "i've done", "already did", "took care",
)  # fmt: skip
MEMORY_CUES = (
    "remember", "don't forget", "do not forget", "i prefer", "my home city", "i live in", "i moved to",
    "i work at", "i work for", "my name is", "call me", "i speak", "i am vegetarian", "i'm vegetarian",
    "i am vegan", "i'm vegan", "i avoid", "i am based in", "i'm based in", "i don't eat", "i do not eat",
    "forget", "from now on",
)  # fmt: skip
SEPARATE_CUES = ("separate", "another reminder", "second reminder", "different reminder")
MEMORY_ATTRIBUTES = ("name", "home_city", "workplace", "diet", "language", "other")


def has_cue(text: str, cues: tuple[str, ...]) -> bool:
    folded = text.casefold().replace("\u2019", "'")
    return any(re.search(rf"(?<!\w){re.escape(cue)}(?!\w)", folded) for cue in cues)


_CURLY_QUOTED = re.compile(r"\u201c[^\u201d]*\u201d|\u2018.*?\u2019(?!\w)", re.S)
_QUOTED = re.compile(r"\"[^\"]*\"|(?<!\w)'.*?'(?!\w)|`[^`]*`", re.S)
# "Summarise this: ..." makes everything after it somebody else's words.
_ABOUT_TEXT = re.compile(
    r"(?:^|(?<=[.!?\n,]))\s*(?:(?:please|and|can you|could you|will you|would you) )*"
    r"(?:translate|summari[sz]e|rewrite|rephrase|paraphrase|proofread|explain|analy[sz]e|repeat after)\b"
    r"(?:.*?:.*|[^.!?\n]*)", re.S,
)  # fmt: skip
_CLAUSE_END = re.compile(
    r"(?<=[!?;\n])|\.(?=\s|$)|,?\s+(?=but\b|then\b|so\b)|,\s+(?=and\b|please\b|just\b|instead\b)"
    r"|\s+(?=and (?:please |then )?(?:remind|cancel|delete|move|remember|set|change)\b)"
)
_QUESTION = re.compile(
    r"\s*(?:(?:and|but|so|then|ok|okay|hey|hi|also|well),?\s+)*"
    r"(?:how (?!about\b)|what(?! about\b)|why (?!don't you\b|not\b)|who\b|which\b|whose\b|where\b"
    r"|when (?:did|do|does|is|are|was|were|will|should|can)\b"
    r"|(?:did|does|do|is|are|was|were|has|have|had|should|am)"
    r" (?:i|you|we|they|he|she|it|the|my|there|this|that)\b)"
)
# "don't cancel", "never delete", "no need to move". A comma or "but" ends its reach.
_NEGATED = re.compile(
    r"(?:\b(?:not|never|without|no need to|refuse to|i remember|(?:didn't|did not) ask)|n't)(?! you\b)"
    r"(?:\s+\w+){0,3}\s*$"
)
# "Move the gym reminder to 6 pm" talks about one that exists; "a reminder to stretch" asks for one.
_EXISTING = re.compile(r"\b(?:the|my|that|this|your|our)\s+(?:\S+\s+){0,4}$")
_NEEDLESS = re.compile(r"\s+to (?:cancel|delete|remove|drop|clear|scrap)\b")


def requests(text: str, cues: tuple[str, ...]) -> list[str]:
    """The clauses of the user's message that ask for this. Empty means nothing authorises it.

    A cue is not a request when it is quoted, negated or inside a question about something, such as
    "How do I delete a file?". When in doubt the answer is no: YUNO then asks or does nothing.
    """
    folded = _CURLY_QUOTED.sub(" ", text.casefold()).replace("\u2019", "'")
    folded = re.sub(r"\b([ap])\. ?m\b\.?", r"\1m", _ABOUT_TEXT.sub(" ", _QUOTED.sub(" ", folded)))
    # "don't forget to remind me" asks for it. "don't let me forget" is a cue of its own.
    folded = re.sub(r"\b(?:don't|do not|never) forget\b", "remember", folded)
    found = []
    for clause in _CLAUSE_END.split(folded):
        if _QUESTION.match(clause):
            continue
        for cue in cues:
            hits = re.finditer(rf"(?<!\w){re.escape(cue)}(?!\w)", clause)
            if any(
                not _NEGATED.search(clause[: hit.start()])
                and not (cue.startswith("reminder ") and _EXISTING.search(clause[: hit.start()]))
                and not (cue.endswith("need") and _NEEDLESS.match(clause[hit.end() :]))
                for hit in hits
            ):
                found.append(clause.strip())
                break
    return found


class YunoError(Exception):
    """Base for expected failures. The transaction that raised it wrote nothing."""


class NotFound(YunoError):
    """No such object for this user. Also used for other users' objects, to reveal nothing."""


class RequestConflict(YunoError):
    """A client request id was reused with a different payload."""


class ContextLimitExceeded(YunoError):
    """The unresolved message context exceeded its bounded budget."""


class TooManyReplies(YunoError):
    """This user already has the most replies that may run at once."""


class StaleGeneration(YunoError):
    """The generation or attempt is no longer the current one."""


class GenerationActive(YunoError):
    """The conversation already has an active generation."""


class TooManyReplies(YunoError):
    """This user already has the maximum number of active replies running."""


class InvalidOutcome(YunoError):
    """The proposed outcome is inconsistent. Never retry it unchanged."""


class RevisionConflict(YunoError):
    """The action changed since the model saw it. A new attempt may succeed."""


class OutdatedIntent(YunoError):
    """A newer user message already changed this action."""


class InvalidTransition(YunoError):
    """The action's state doesn't allow this change."""

    def __init__(self, current: ActionStatus, wanted: str) -> None:
        super().__init__(f"cannot go from {current} to {wanted}")
        self.current = current


class StaleClaim(YunoError):
    """This worker no longer holds the delivery claim."""


@dataclass(frozen=True)
class GenerationRef:
    """Everything a commit must prove it still holds."""

    user_id: str
    conversation_id: str
    generation_id: str
    revision: int
    attempt_id: str
    attempt_number: int


@dataclass(frozen=True)
class CreateReminder:
    source_message_id: str
    ordinal: int  # position among the reminders this message asks for; part of its identity
    title: str
    due_at: int
    timezone: str
    separate: bool = False


@dataclass(frozen=True)
class ReviseReminder:
    source_message_id: str
    action_id: str
    expected_revision: int
    title: str | None = None
    due_at: int | None = None


@dataclass(frozen=True)
class CancelReminder:
    source_message_id: str
    action_id: str
    expected_revision: int


@dataclass(frozen=True)
class CompleteReminder:
    source_message_id: str
    action_id: str
    expected_revision: int


@dataclass(frozen=True)
class RetryReminder:
    """Schedule a failed delivery again. Only the user's own control offers it, never the model."""

    source_message_id: str
    action_id: str
    expected_revision: int


ActionChange = CreateReminder | ReviseReminder | CancelReminder | CompleteReminder | RetryReminder


@dataclass(frozen=True)
class FactWrite:
    source_message_id: str
    attribute: str
    quote: str
    value: str | None  # None forgets the fact
    topic: str = ""


@dataclass(frozen=True)
class Resolution:
    message_id: str
    status: MessageStatus
    replaced_by: str | None = None


@dataclass(frozen=True)
class Outcome:
    """What one attempt proposes. Nothing in it is true until Store.commit() returns."""

    response: str
    resolutions: Sequence[Resolution]
    actions: Sequence[ActionChange] = ()
    facts: Sequence[FactWrite] = ()


def digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def outcome_digest(outcome: Outcome) -> str:
    named_actions = [[type(change).__name__, asdict(change)] for change in outcome.actions]
    return digest([asdict(outcome), named_actions])


def validate_outcome(outcome: Outcome, inputs: dict[str, tuple[int, str]], trigger_id: str) -> None:
    """Check a proposal against the messages its generation was given: {id: (user_seq, text)}."""

    resolved = {item.message_id: item for item in outcome.resolutions}
    if len(resolved) != len(outcome.resolutions):
        raise InvalidOutcome("a message is resolved twice")
    if set(resolved) != set(inputs):
        raise InvalidOutcome("every input message must be resolved exactly once")
    if len(outcome.actions) > 5 or len(outcome.facts) > 5:
        raise InvalidOutcome("outcome exceeds the per-turn side-effect limit")
    if len(outcome.response) > 12000:
        raise InvalidOutcome("response exceeds the output limit")
    if trigger_id not in resolved:
        raise InvalidOutcome("the triggering message has no resolution")
    if not outcome.response.strip():
        raise InvalidOutcome("the response is empty")

    sources = {item.source_message_id for item in (*outcome.actions, *outcome.facts)}
    if not (resolved.keys() | sources) <= inputs.keys():
        raise InvalidOutcome("a message outside this generation was used")

    acting = {change.source_message_id for change in outcome.actions}
    for item in outcome.resolutions:
        if item.status in (MessageStatus.PENDING, MessageStatus.ABANDONED):
            raise InvalidOutcome(f"a generation cannot mark a message {item.status}")
        if (item.status is MessageStatus.REPLACED) != (item.replaced_by is not None):
            raise InvalidOutcome("replaced_by goes with status replaced, and only with it")
        if item.replaced_by is not None and (
            item.replaced_by not in resolved or inputs[item.replaced_by][0] <= inputs[item.message_id][0]
        ):
            raise InvalidOutcome("a message can only be replaced by a newer one resolved here")
        if (item.status is MessageStatus.ACTED) != (item.message_id in acting):
            raise InvalidOutcome("status acted goes with an action from that message")
    if not acting <= resolved.keys():
        raise InvalidOutcome("an action's source message has no resolution")

    keys = [(fact.attribute, fact.topic) for fact in outcome.facts]
    if len(set(keys)) != len(keys):
        raise InvalidOutcome("a fact is written twice")
    for fact in outcome.facts:
        if fact.attribute not in MEMORY_ATTRIBUTES:
            raise InvalidOutcome("unsupported memory attribute")
        if fact.attribute == "other" and not fact.topic.strip():
            raise InvalidOutcome("other memory facts require a topic")
        if len(fact.topic) > 80:
            raise InvalidOutcome("a memory topic cannot exceed 80 characters")
        if not requests(inputs[fact.source_message_id][1], MEMORY_CUES):
            raise InvalidOutcome(
                "persistent memory requires an explicit memory request or stable profile statement"
            )
        quote = _normalise(fact.quote)
        if not quote or quote not in _normalise(inputs[fact.source_message_id][1]):
            raise InvalidOutcome("a fact's quote is not in its source message")
        if fact.value is not None and (not fact.value.strip() or len(fact.value) > 500):
            raise InvalidOutcome("a fact's value must be between 1 and 500 characters")
        if len(fact.quote) > 500:
            raise InvalidOutcome("a memory quote cannot exceed 500 characters")

    create_keys = [
        (change.source_message_id, change.ordinal)
        for change in outcome.actions
        if isinstance(change, CreateReminder)
    ]
    if len(create_keys) != len(set(create_keys)):
        raise InvalidOutcome("a reminder creation ordinal is duplicated")

    for change in outcome.actions:
        source_text = inputs[change.source_message_id][1]
        if isinstance(change, RetryReminder):
            raise InvalidOutcome("only the user's own control can retry a delivery")
        if isinstance(change, CancelReminder) and not requests(source_text, CANCEL_CUES):
            raise InvalidOutcome("cancelling a reminder requires a cancel instruction")
        if isinstance(change, CompleteReminder) and not requests(source_text, COMPLETE_CUES):
            raise InvalidOutcome("completing a reminder requires the user to say it is done")
        if isinstance(change, CreateReminder):
            if not requests(source_text, CREATE_CUES):
                raise InvalidOutcome("creating a reminder requires an explicit reminder instruction")
            if change.separate and not requests(source_text, SEPARATE_CUES):
                raise InvalidOutcome("separate reminders require an explicit user instruction")
            if not change.title.strip() or len(change.title) > 200:
                raise InvalidOutcome("a reminder needs a title of at most 200 characters")
            if change.ordinal < 0:
                raise InvalidOutcome("reminder ordinal must be non-negative")
            if change.due_at <= 0 or not change.timezone.strip():
                raise InvalidOutcome("a reminder needs a valid due time and timezone")
            try:
                ZoneInfo(change.timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise InvalidOutcome("reminder timezone must be a valid IANA timezone") from exc
        if isinstance(change, ReviseReminder):
            if not requests(source_text, REVISE_CUES):
                raise InvalidOutcome("revising a reminder requires a correction instruction")
            if change.expected_revision < 1:
                raise InvalidOutcome("reminder revision must be positive")
            if change.title is None and change.due_at is None:
                raise InvalidOutcome("a correction changes nothing")
            if change.title is not None and (not change.title.strip() or len(change.title) > 200):
                raise InvalidOutcome("a reminder needs a title of at most 200 characters")
            if change.due_at is not None and change.due_at <= 0:
                raise InvalidOutcome("a reminder due time must be positive")


def _normalise(text: str) -> str:
    return " ".join(text.casefold().split())
