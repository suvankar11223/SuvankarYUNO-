/* Every conversation by day, and a search through what was said in them. */

import { archive, searchMessages } from "../archive.js";
import { h, icon, keyed } from "../dom.js";
import { formatWhen } from "../time.js";
import { isPinned } from "../pins.js";
import { button, empty, iconButton, pageHead, searchField } from "../ui.js";

/** `text` with every occurrence of `query` marked. */
export function highlight(text, query) {
  const parts = [];
  const lower = text.toLocaleLowerCase();
  const needle = query.toLocaleLowerCase();
  let at = 0;
  // Some letters change length in lower case; marking would then be off, so leave it out.
  if (needle && lower.length === text.length)
    for (let next; (next = lower.indexOf(needle, at)) >= 0; at = next + needle.length)
      parts.push(text.slice(at, next), h("mark", {}, text.slice(next, next + needle.length)));
  parts.push(text.slice(at));
  return parts;
}

export function conversationsView({ state, newConversation, pin }) {
  let query = "";
  let found = null; // {query, hits} or {query, error}
  let timer = null;
  const list = h("ul", {});
  const status = h("p", { class: "small", role: "status" });
  const none = empty("No conversations yet", "Start one and it will be kept here.", button("New conversation", newConversation, { icon: "compose" }));
  const start = button("New conversation", newConversation, { icon: "compose", kind: "primary" });
  const node = h("div", { class: "page" },
    pageHead("Conversations", null, start),
    h("div", { class: "page-tools" }, searchField("Search everything said", (text) => {
      query = text;
      found = null;
      clearTimeout(timer);
      if (query.length > 1) timer = setTimeout(search, 180);
      draw();
    })),
    status, none, list);
  status.classList.add("matches");

  async function search() {
    const wanted = query;
    try {
      const hits = searchMessages(await archive(state().list), wanted, 50);
      if (wanted === query) found = { query, hits };
    } catch (error) {
      if (wanted === query) found = { query, error: error.message };
    }
    draw();
  }

  function row(c, end) {
    const pinned = isPinned(c.id);
    const label = pinned ? "Unpin conversation" : "Pin conversation";
    return {
      key: c.id, sig: JSON.stringify([c.title, end, pinned]),
      build: () => h("li", { class: "with-action" }, h("a", { class: "row-link", href: `#/c/${c.id}` }, icon("chat"),
        h("span", { class: "grow" }, c.title), h("span", { class: "end num" }, end)),
      iconButton("pin", label, () => pin(c.id), { class: `icon-button ${pinned ? "is-on" : ""}`, "aria-label": `${label}: ${c.title}`, "data-f": "pin" })),
    };
  }

  function days(chats, timezone) {
    const pinned = chats.filter((c) => isPinned(c.id));
    const items = pinned.map((c) => row(c, formatWhen(c.last_at, timezone)));
    if (items.length) items.unshift({ key: "pinned", sig: "", build: () => h("li", {}, h("h2", { class: "day" }, "Pinned in this browser")) });
    let day = null;
    for (const c of chats) {
      if (pinned.includes(c)) continue;
      const [name, time] = formatWhen(c.last_at, timezone).split(/, (?=[^,]*$)/);
      if (name !== day) items.push({ key: `day:${name}`, sig: "", build: () => h("li", {}, h("h2", { class: "day" }, name)) });
      day = name;
      items.push(row(c, time));
    }
    return items;
  }

  function draw() {
    const { list: all, settings: { timezone } } = state();
    const chats = all.filter((c) => c.title);
    none.hidden = chats.length > 0;
    start.hidden = !chats.length; // the empty page has its own
    const searching = query.length > 1;
    status.hidden = !searching;
    if (!searching) return keyed(list, days(chats, timezone));
    status.textContent = !found ? "Searching" : found.error ? `Search did not work. ${found.error}`
      : found.hits.length ? `${found.hits.length === 50 ? "The newest 50" : found.hits.length} ${found.hits.length === 1 ? "match" : "matches"}`
        : `Nothing said so far contains "${query}".`;
    keyed(list, (found?.hits || []).map((hit, n) => ({
      key: `hit:${n}`, sig: JSON.stringify([hit, query]),
      build: () => h("li", {}, h("a", { class: "row-link found", href: `#/c/${hit.conversation_id}/${hit.id}` },
        h("span", { class: "top small" }, h("span", { class: "grow" }, `${hit.by} in "${hit.title}"`), h("span", { class: "end num" }, formatWhen(hit.at, timezone))),
        h("span", {}, highlight(hit.text, query)))),
    })));
  }
  return { node, draw };
}
