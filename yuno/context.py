"""Context selection and privacy-aware projection for model requests."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from yuno.db import Database

HISTORY_CHARS = 12_000
FACT_CHARS = 3_000
REMINDER_CHARS = 3_000
EARLIER_MESSAGES = 12
EARLIER_CHARS = 100

Item = dict[str, object]


@dataclass(frozen=True)
class Context:
    messages: list[Item]
    history: list[Item]
    facts: list[Item]
    reminders: list[Item]
    private: bool  # a current message is private: local only
    timezone: str = "UTC"
    earlier: list[Item] = field(default_factory=list)  # openings of messages older than `history`

    @property
    def shows_private(self) -> bool:
        """Whether anything here is private. If so, whatever the model writes may repeat it."""
        everything = (self.messages, self.history, self.facts, self.reminders, self.earlier)
        return self.private or any(item["private"] for part in everything for item in part)


def build_context(db: Database, user_id: str, conversation_id: str, generation_id: str) -> Context:
    with db.read() as conn:
        user_row = conn.execute("SELECT timezone FROM users WHERE id=?", (user_id,)).fetchone()
        rows = conn.execute(
            "SELECT m.id,m.user_seq,m.text,m.is_private,m.status FROM generation_inputs i"
            " JOIN messages m ON m.id=i.message_id"
            " JOIN generations g ON g.id=i.generation_id AND g.user_id=?"
            " WHERE i.generation_id=? ORDER BY m.user_seq",
            (user_id, generation_id),
        ).fetchall()
        # Everything a reply answered belongs with it, not only the message that triggered it.
        turns = conn.execute(
            "SELECT (SELECT group_concat(text, char(10)) FROM"
            "   (SELECT m.text FROM generation_inputs i JOIN messages m ON m.id=i.message_id"
            "    WHERE i.generation_id=g.id ORDER BY m.user_seq)),"
            " MAX(r.is_private, (SELECT MAX(m.is_private) FROM generation_inputs i"
            "   JOIN messages m ON m.id=i.message_id WHERE i.generation_id=g.id)), r.text"
            " FROM generations g JOIN responses r ON r.generation_id=g.id"
            " WHERE g.conversation_id=? AND g.user_id=? AND g.status='committed'"
            " ORDER BY g.revision DESC LIMIT 60",
            (conversation_id, user_id),
        ).fetchall()
        facts = conn.execute(
            "SELECT attribute,topic,value,is_private FROM memory_facts"
            " WHERE user_id=? AND status='current' ORDER BY created_at DESC, id DESC LIMIT 40",
            (user_id,),
        ).fetchall()
        reminders = conn.execute(
            "SELECT a.id,a.status,a.current_revision,a.version,r.title,r.due_at,r.timezone,a.is_private"
            " FROM actions a JOIN action_revisions r"
            " ON r.action_id=a.id AND r.revision=a.current_revision"
            " WHERE a.user_id=? AND a.status IN ('scheduled','delivering','delivered')"
            " ORDER BY a.status='delivered', r.due_at LIMIT 20",
            (user_id,),
        ).fetchall()

    history: list[Item] = []
    kept = used = 0
    for user_text, is_private, reply in turns[:20]:  # newest first, so the budget drops the oldest
        used += len(user_text) + len(reply)
        if used > HISTORY_CHARS:
            break
        kept += 1
        history[:0] = [
            {"role": "user", "content": user_text, "private": bool(is_private)},
            {"role": "assistant", "content": reply, "private": bool(is_private)},
        ]
    earlier: list[Item] = [
        {"content": text[:EARLIER_CHARS], "private": bool(is_private)}
        for text, is_private, _ in reversed(turns[kept : kept + EARLIER_MESSAGES])
    ]

    return Context(
        messages=[
            {"id": r[0], "seq": r[1], "text": r[2], "private": bool(r[3]), "status": r[4]}
            for r in rows
        ],
        history=history,
        facts=_within(
            _rank_facts(
                [{"attribute": r[0], "topic": r[1], "value": r[2], "private": bool(r[3])} for r in facts],
                [str(r[2]) for r in rows],
            ),
            FACT_CHARS,
            "attribute", "topic", "value",
        ),
        reminders=_within(
            [
                {"id": r[0], "status": r[1], "revision": r[2], "version": r[3], "title": r[4],
                 "due_at": r[5], "timezone": r[6], "private": bool(r[7])}
                for r in reminders
            ],
            REMINDER_CHARS,
            "title",
        ),
        private=any(bool(row[3]) for row in rows),
        timezone=user_row[0] if user_row else "UTC",
        earlier=earlier,
    )  # fmt: skip


def _rank_facts(facts: list[Item], message_texts: list[str]) -> list[Item]:
    """Prioritise facts whose attribute, topic, or value overlaps the current messages."""
    query = {w for text in message_texts for w in re.findall(r"\w+", text.casefold()) if len(w) > 2}
    if not query or len(facts) <= 1:
        return facts

    def score(item: Item) -> int:
        words = set(
            re.findall(
                r"\w+",
                f"{item['attribute']} {item['topic']} {item['value']}".replace("_", " ").casefold(),
            )
        )
        return len(query & words)

    return sorted(facts, key=score, reverse=True)


def _within(items: list[Item], budget: int, *keys: str) -> list[Item]:
    used = 0
    for index, item in enumerate(items):
        used += sum(len(str(item[key])) for key in keys)
        if used > budget:
            return items[:index]
    return items


def cloud_safe_context(context: Context) -> Context:
    """Strip private-derived data before any cloud request. The only way to build cloud context."""
    if context.private or any(item["private"] for item in context.messages):
        raise PermissionError("private current-turn context is not eligible for cloud inference")

    def public(items: list[Item]) -> list[Item]:
        return [item for item in items if not item["private"]]

    return replace(
        context,
        history=public(context.history),
        facts=public(context.facts),
        reminders=public(context.reminders),
        earlier=public(context.earlier),
    )
