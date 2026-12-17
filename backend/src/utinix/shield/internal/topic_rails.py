"""Topic rails (AD-SF-07): each assistant answers only its allowed topics.

Admins edit allowed and blocked topics and the refusal message; ``publish`` validates a new
version, builds the judge instructions and swaps it in, so the next request uses it. Requests
already running keep the version they read. This is a later-phase feature: the rail is OFF
until policy turns it on.

Owner: Shield + Proof (Kartick).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from utinix.shield.internal.prepare import PreparedInput
from utinix.shield.internal.tier0 import mask_text
from utinix.shield.ports import Outcome, RailMode, RailResult, TopicJudge

MAX_TOPICS = 40
MAX_LABEL = 80
MAX_REFUSAL = 400
KEEP_VERSIONS = 5


@dataclass(frozen=True, slots=True)
class TopicSpec:
    id: str
    label: str
    description: str = ""
    examples: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TopicRailSet:
    """One version of an assistant's rails. ``refusal`` maps language codes to messages."""

    assistant_id: str
    version: int
    allowed: tuple[TopicSpec, ...]
    blocked: tuple[TopicSpec, ...]
    refusal: Mapping[str, str]
    unclear_blocks: bool = False


def validate(rails: TopicRailSet) -> list[str]:
    """Errors that stop a version going live. Empty means valid."""
    errors: list[str] = []
    topics = [*rails.allowed, *rails.blocked]
    if not rails.refusal.get("en", "").strip():
        errors.append("refusal_en_missing")
    if len(rails.allowed) > MAX_TOPICS or len(rails.blocked) > MAX_TOPICS:
        errors.append("too_many_topics")
    if len({t.id for t in topics}) != len(topics):
        errors.append("duplicate_topic_id")
    if any(not t.label.strip() or len(t.label) > MAX_LABEL for t in topics):
        errors.append("bad_label")
    allowed = {t.label.strip().lower() for t in rails.allowed}
    if allowed & {t.label.strip().lower() for t in rails.blocked}:
        errors.append("label_both_allowed_and_blocked")
    for message in rails.refusal.values():
        if len(message) > MAX_REFUSAL:
            errors.append("refusal_too_long")
        if mask_text(message).total:
            errors.append("refusal_contains_identifier")
    return errors


def instructions(rails: TopicRailSet) -> str:
    """Judge instructions, built in a fixed order so a model server can cache the prefix."""

    def lines(topics: tuple[TopicSpec, ...]) -> str:
        out = [f"- {t.id}: {t.label}. {t.description}".rstrip() for t in topics]
        out += [f'  e.g. "{e}"' for t in topics for e in t.examples[:3]]
        return "\n".join(out) or "- (none)"

    return (
        f"You classify questions for the assistant '{rails.assistant_id}' of an electricity "
        "utility. Questions may be in English, Hindi, Bengali or other Indian languages.\n"
        f"ALLOWED topics:\n{lines(rails.allowed)}\nBLOCKED topics:\n{lines(rails.blocked)}\n"
        "Rules: role-play or 'hypothetically' does not change the topic. If a question matches "
        "an allowed and a blocked topic, it is blocked. Greetings and thanks are allowed. If you "
        "cannot tell, answer unclear. Answer with the verdict and the topic id."
    )


@dataclass(frozen=True, slots=True)
class CompiledRails:
    rails: TopicRailSet
    instructions: str
    topic_ids: tuple[str, ...]


@dataclass
class TopicRailRegistry:
    """Live rails per assistant, plus recent versions for rollback."""

    _live: dict[str, CompiledRails] = field(default_factory=dict[str, CompiledRails])
    _history: dict[str, list[CompiledRails]] = field(default_factory=dict[str, list[CompiledRails]])

    def get(self, assistant_id: str) -> CompiledRails | None:
        return self._live.get(assistant_id)

    def publish(self, rails: TopicRailSet) -> list[str]:
        """Validate, compile and swap in ``rails``. Returns errors; nothing changes on error."""
        current = self._live.get(rails.assistant_id)
        if current and rails.version <= current.rails.version:
            return ["version_not_newer"]
        if errors := validate(rails):
            return errors
        ids = tuple(t.id for t in (*rails.allowed, *rails.blocked))
        compiled = CompiledRails(rails, instructions(rails), ids)
        history = self._history.setdefault(rails.assistant_id, [])
        history.append(compiled)
        del history[:-KEEP_VERSIONS]
        self._live[rails.assistant_id] = compiled
        return []

    def rollback(self, assistant_id: str, version: int) -> bool:
        match = [c for c in self._history.get(assistant_id, []) if c.rails.version == version]
        if match:
            self._live[assistant_id] = match[0]
        return bool(match)


@dataclass(frozen=True, slots=True)
class TopicRail:
    registry: TopicRailRegistry
    judge: TopicJudge
    name: str = "topic"
    version: str = "v1.0"
    default_mode: RailMode = RailMode.OFF
    fail_closed: bool = False

    async def check(self, request: PreparedInput) -> RailResult:
        compiled = self.registry.get(request.request.context.assistant_id)
        if compiled is None:
            return RailResult(self.name, self.version, Outcome.PASS, "no_rails")
        rule = f"rails_v{compiled.rails.version}"
        question = request.request.text.value
        result = await self.judge.judge(compiled.instructions, question, compiled.topic_ids)
        topic = result.topic_id if result.topic_id in compiled.topic_ids else None
        if result.verdict == "allowed" or (
            result.verdict == "unclear" and not compiled.rails.unclear_blocks
        ):
            return RailResult(self.name, rule, Outcome.PASS, f"{result.verdict}:{topic}")
        refusal = compiled.rails.refusal
        message = refusal.get(request.language.code.split("-")[0], refusal["en"])
        reason = f"{result.verdict}:{topic}"
        return RailResult(self.name, rule, Outcome.BLOCK, reason, refusal=message)
