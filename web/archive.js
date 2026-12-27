/* Everything said so far, for search and for the history of a remembered fact. It comes from the same
   download as "Export your data", is fetched only when needed, and is dropped when anything changes. */

import { api } from "./net.js";

let held = null; // {version, answer}

/** `version` is any value that changes when the workspace does. */
export function archive(version) {
  if (held?.version !== version) {
    const mine = { version, answer: api("/api/export") };
    mine.answer.catch(() => { if (held === mine) held = null; }); // let the next call try again
    held = mine;
  }
  return held.answer;
}

export const dropArchive = () => { held = null; };

const sameFact = (f, e) => e.attribute === f.attribute && (e.topic || "") === (f.topic || "");

/** When chat replies saved this fact, newest first: {value, at, conversation_id, message}. Values typed
    in by hand are not part of any conversation, so they are not listed here. */
export function factHistory(data, fact) {
  const found = [];
  for (const c of data.conversations)
    for (const m of c.messages)
      for (const e of m.effects)
        if (e.kind === "memory_saved" && sameFact(fact, e))
          found.push({ value: e.value, at: m.replied_at, conversation_id: c.id, message: m.text });
  return found.sort((a, b) => b.at - a.at);
}

/** Every value a newer statement replaced, newest first: factHistory entries plus `fact`, the record of today. */
export const replacedValues = (data, facts) => facts.filter((f) => f.corrections > 0)
  .flatMap((fact) => {
    // The value of today was not replaced, and one said twice in a row is one value.
    return factHistory(data, fact).filter((e, n, all) => e.value !== fact.value && e.value !== all[n - 1]?.value)
      .map((e) => ({ ...e, fact }));
  }).sort((a, b) => b.at - a.at);

/** A reply as it reads, without its Markdown marks. */
const plain = (text) => text.replace(/^\s*(```.*|#{1,6} |> |[-*+] )/gm, "").replace(/\*\*|`/g, "").replace(/(?<![\w*])\*(\S(?:[^*\n]*\S)?)\*(?![\w*])/g, "$1");

/** Messages and replies that contain `query`, newest first:
    {conversation_id, id, title, text, at, by, is_private}. `id` marks the place in the transcript. */
export function searchMessages(data, query, limit = 20) {
  const needle = query.toLocaleLowerCase();
  const found = [];
  for (const c of data.conversations)
    for (const m of c.messages)
      for (const [by, said, at, id, is_private] of [
        ["You", m.text, m.created_at, m.id, m.is_private],
        ["YUNO", m.reply && plain(m.reply), m.replied_at, m.generation_id, m.reply_private],
      ]) {
        const text = said?.replace(/\s+/g, " ");
        const where = text ? text.toLocaleLowerCase().indexOf(needle) : -1;
        if (where < 0) continue;
        const from = Math.max(0, where - 40);
        const to = where + needle.length + 80;
        const excerpt = `${from ? "…" : ""}${text.slice(from, to)}${to < text.length ? "…" : ""}`;
        found.push({ conversation_id: c.id, id, title: c.title, text: excerpt, at, by, is_private });
      }
  return found.sort((a, b) => b.at - a.at).slice(0, limit);
}
