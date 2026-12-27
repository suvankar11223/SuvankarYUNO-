"""Context selection and privacy-aware projection for model requests."""
from __future__ import annotations
from dataclasses import dataclass, replace
from yuno.db import Database

@dataclass(frozen=True)
class Context:
    messages: list[dict[str, object]]
    history: list[dict[str, object]]
    facts: list[dict[str, object]]
    reminders: list[dict[str, object]]
    private: bool
    timezone: str = "UTC"


def build_context(db: Database, user_id: str, conversation_id: str, generation_id: str) -> Context:
    with db.read() as conn:
        user_row = conn.execute("SELECT timezone FROM users WHERE id=?", (user_id,)).fetchone()
        rows = conn.execute(
            "SELECT m.id,m.user_seq,m.text,m.is_private,m.status FROM generation_inputs i "
            "JOIN messages m ON m.id=i.message_id WHERE i.generation_id=? ORDER BY m.user_seq", (generation_id,)
        ).fetchall()
        history_rows = conn.execute(
            "SELECT m.text,MAX(m.is_private,r.is_private),r.text FROM messages m "
            "JOIN generations g ON g.trigger_message_id=m.id "
            "JOIN responses r ON r.generation_id=g.id "
            "WHERE m.conversation_id=? AND g.status='committed' "
            "ORDER BY m.user_seq DESC LIMIT 20", (conversation_id,)
        ).fetchall()
        facts = conn.execute(
            "SELECT attribute,topic,value,is_private FROM memory_facts "
            "WHERE user_id=? AND status='current' ORDER BY created_at DESC LIMIT 20", (user_id,)
        ).fetchall()
        reminders = conn.execute(
            "SELECT a.id,a.status,a.current_revision,a.version,r.title,r.due_at,r.timezone,a.is_private "
            "FROM actions a JOIN action_revisions r ON r.action_id=a.id AND r.revision=a.current_revision "
            "WHERE a.user_id=? AND a.status IN ('scheduled','delivering') ORDER BY r.due_at LIMIT 20", (user_id,)
        ).fetchall()
    private = any(bool(row[3]) for row in rows)
    history = []
    history_chars = 0
    for user_text, is_private, assistant_text in reversed(history_rows):
        pair_chars = len(user_text) + len(assistant_text)
        if history_chars + pair_chars > 12_000:
            continue
        history.append({"role": "user", "content": user_text, "private": bool(is_private)})
        history.append({"role": "assistant", "content": assistant_text, "private": bool(is_private)})
        history_chars += pair_chars

    selected_facts = []
    facts_chars = 0
    for row in facts:
        item = {"attribute": row[0], "topic": row[1], "value": row[2][:500], "private": bool(row[3])}
        item_chars = len(item["attribute"]) + len(item["topic"]) + len(item["value"])
        if facts_chars + item_chars > 3_000:
            break
        selected_facts.append(item)
        facts_chars += item_chars

    selected_reminders = []
    reminders_chars = 0
    for row in reminders:
        item = {"id": row[0], "status": row[1], "revision": row[2], "version": row[3],
                "title": row[4], "due_at": row[5], "timezone": row[6], "private": bool(row[7])}
        reminders_chars += len(item["title"])
        if reminders_chars > 3_000:
            break
        selected_reminders.append(item)

    return Context(
        messages=[{"id":r[0],"seq":r[1],"text":r[2],"private":bool(r[3]),"status":r[4]} for r in rows],
        history=history,
        facts=selected_facts,
        reminders=selected_reminders,
        private=private,
        timezone=user_row[0] if user_row else "UTC",
    )


def cloud_safe_context(context: Context) -> Context:
    """Strip private-derived history, facts and reminders before any cloud request."""
    if context.private:
        raise PermissionError("private current-turn context is not eligible for cloud inference")
    return replace(
        context,
        history=[item for item in context.history if not item["private"]],
        facts=[item for item in context.facts if not item["private"]],
        reminders=[item for item in context.reminders if not item["private"]],
    )
