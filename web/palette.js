/* Search and commands in one box (Ctrl K). The input keeps the focus; arrows move the selection. */

import { archive, searchMessages } from "./archive.js";
import { h, icon } from "./dom.js";
import { formatWhen } from "./time.js";
import { factLabel } from "./transcript.js";
import { openDialog } from "./ui.js";
import { highlight } from "./views/conversations.js";

/** commands() lists {label, icon, keys, run, typed}. `typed` ones appear only when searched for. */
export function openPalette({ state, go, commands }) {
  if (document.querySelector(".palette[open]")) return;
  let selected = 0;
  let hits = [];
  let timer = null;
  let messages = { query: "", found: [], status: "" };
  const input = h("input", {
    type: "text", role: "combobox", "aria-label": "Search YUNO", "aria-expanded": "true", "aria-controls": "palette-results",
    "aria-autocomplete": "list", placeholder: "Search or type a command", autocomplete: "off", spellcheck: "false",
  });
  const results = h("div", { class: "results scrolls", id: "palette-results", role: "listbox", "aria-label": "Results" });
  const note = h("p", { class: "results-note", role: "status" });
  const node = h("dialog", { class: "dialog palette", "aria-label": "Search" }, h("div", { class: "search" }, icon("search"), input), results, note);

  function groups(query) {
    const s = state();
    const { timezone } = s.settings;
    const matches = (...texts) => texts.some((t) => t?.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
    const chats = s.list.filter((c) => c.title && matches(c.title)).slice(0, 5).map((c) => ({
      icon: "chat", text: c.title, end: formatWhen(c.last_at, timezone), run: () => go(`c/${c.id}`) }));
    const actions = commands().filter((c) => (query ? matches(c.label, c.also) : !c.typed)).map((c) => ({ icon: c.icon, text: c.label, end: c.keys, run: c.run }));
    if (!query) return [["Recent", chats], ["Go to", actions]];
    return [
      ["Conversations", chats],
      ["Memory", s.facts.filter((f) => matches(f.value, factLabel(f))).slice(0, 5).map((f) => ({
        icon: f.is_private ? "lock" : "bookmark", text: `${factLabel(f)}: ${f.is_private ? "private" : f.value}`, run: () => go("memory") }))],
      ["Reminders", s.reminders.filter((r) => matches(r.title)).slice(0, 5).map((r) => ({
        icon: r.is_private ? "lock" : "bell", text: r.is_private ? "Private reminder" : r.title, end: formatWhen(r.due_at, timezone), run: () => go("reminders") }))],
      ["Said in conversations", messages.found.map((m) => ({
        // Others may see this box over the reader's shoulder. The words are in the conversation.
        ...(m.is_private ? { icon: "lock", text: "Private message" } : { icon: "chat", text: m.text }),
        sub: m.is_private ? m.by : `${m.by} in "${m.title}"`, end: formatWhen(m.at, timezone), run: () => go(`c/${m.conversation_id}/${m.id}`) }))],
      ["Go to", actions],
    ];
  }

  function draw() {
    const query = input.value.trim();
    hits = [];
    results.replaceChildren(...groups(query).filter(([, items]) => items.length).map(([title, items], g) =>
      h("div", { role: "group", "aria-labelledby": `palette-group-${g}` }, h("div", { class: "menu-label", id: `palette-group-${g}` }, title), items.map((item) => {
        const n = hits.push(item) - 1;
        return h("div", {
          class: "menu-item hit", role: "option", id: `hit-${n}`, onclick: () => choose(n),
          onpointermove: () => { if (n !== selected) { selected = n; mark(false); } },
        }, icon(item.icon), h("span", { class: "grow" }, h("span", {}, highlight(item.text, query)), item.sub && h("span", { class: "small" }, item.sub)),
        item.end && h("span", { class: "end small num" }, item.end));
      }))));
    selected = Math.min(selected, Math.max(0, hits.length - 1));
    note.textContent = query.length > 1 && messages.status ? messages.status : hits.length ? "" : `Nothing matches "${query}".`;
    note.hidden = !note.textContent;
    mark();
  }

  function mark(scroll = true) {
    for (const [n, option] of [...results.querySelectorAll(".hit")].entries()) option.setAttribute("aria-selected", String(n === selected));
    if (hits.length) input.setAttribute("aria-activedescendant", `hit-${selected}`);
    else input.removeAttribute("aria-activedescendant");
    if (scroll) results.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }

  function choose(n) {
    const hit = hits[n];
    if (!hit) return;
    node.close();
    hit.run();
  }

  async function searchSaid() {
    const query = input.value.trim();
    try {
      const found = searchMessages(await archive(state().list), query, 8);
      if (input.value.trim() !== query) return;
      messages = { query, found, status: "" };
    } catch (error) {
      messages = { query, found: [], status: `Messages could not be searched. ${error.message}` };
    }
    draw();
  }

  input.addEventListener("input", () => {
    selected = 0;
    clearTimeout(timer);
    const query = input.value.trim();
    messages = { query, found: [], status: query.length > 1 ? "Searching messages" : "" };
    if (query.length > 1) timer = setTimeout(searchSaid, 180);
    draw();
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && hits.length) { selected = (selected + step + hits.length) % hits.length; mark(); }
    else if (event.key === "Enter") choose(selected);
    else return;
    event.preventDefault();
  });
  openDialog(node, () => clearTimeout(timer));
  draw();
  input.focus();
}
