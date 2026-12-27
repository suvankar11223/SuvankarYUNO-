/* Memory: what YUNO remembers, one record per line. Open editors and records survive every redraw. */

import { archive, factHistory, replacedValues } from "../archive.js";
import { announce, h, icon, keyed } from "../dom.js";
import { control } from "../net.js";
import { formatWhen, formatWhenInline } from "../time.js";
import { factLabel } from "../transcript.js";
import { button, confirmDialog, empty, field, pageHead, searchField, section, segments, toast } from "../ui.js";

const GROUPS = { about: "About you", preferences: "Preferences", other: "Other topics" };
const WIDE = 900; // from this width of the page on, details have their own column
const groupOf = (f) => (f.attribute === "diet" ? "preferences" : f.attribute === "other" ? "other" : "about");
const keyOf = (f) => `${f.attribute}:${f.topic}`;
const explain = (error) =>
  (error.status === 0 ? `${error.message} Try again; it will not be applied twice.` : error.message);

export function memoryView({ state, dispatch, go }) {
  const editing = new Set();
  const opened = new Set();
  const problems = new Map();
  let query = "";
  let group = "all";
  let wide = false;
  let selected = null; // on a wide page, the record in the panel

  const search = searchField("Search memory", (text) => {
    query = text.toLocaleLowerCase();
    draw();
    if (group === "earlier") return; // counted when it has been read
    const n = shown().length;
    announce(n === 1 ? "1 record" : `${n} records`);
  });
  const filter = segments("Show", { all: "All", ...GROUPS, other: "Other", earlier: "Earlier" }, (id) => { group = id; draw(); });
  const tools = h("div", { class: "page-tools" }, search, filter.node);
  const nothing = empty("Nothing saved yet", "Tell YUNO something about yourself in a conversation, for example \"I live in Pune\".");
  const noMatch = empty("No match", "No saved record fits this search and category.", button("Show everything", () => {
    const input = search.querySelector("input");
    input.value = query = "";
    group = "all";
    draw();
    input.focus();
  }));
  const lists = Object.entries(GROUPS).map(([id, title]) => {
    const list = h("ul", { class: "rows" });
    return { id, list, ...section(title, { count: true }, list) };
  });
  const earlierBox = h("div", { tabindex: "-1" });
  const earlier = section("Earlier values", {}, earlierBox);
  const panel = h("aside", { class: "panel", id: "memory-panel", "aria-label": "Details" });
  const node = h("div", { class: "page memory" },
    pageHead("Memory", "Things you said or typed in, used in every conversation. YUNO saves nothing it only guessed. Forgetting removes the saved fact, but not the chat messages where you said it."),
    tools, h("div", { class: "memory-body" }, h("div", { class: "memory-list" }, nothing, noMatch, lists.map((l) => l.node), earlier.node), panel));
  new ResizeObserver(([entry]) => {
    if (entry.contentRect.width > 0 && wide !== entry.contentRect.width >= WIDE) turn();
  }).observe(node);

  /** Between the panel and details inside the list, the open record stays open and keeps the focus. */
  function turn() {
    const inside = panel.contains(document.activeElement);
    if (wide) { opened.clear(); if (selected) opened.add(selected); } else selected = [...opened].at(-1) ?? null;
    wide = !wide;
    draw();
    if (inside) node.querySelector('.record-open[aria-expanded="true"]')?.focus();
  }

  /** A record being edited always stays, so a filter cannot throw away typed text. */
  const shown = () => state().facts.filter((f) => editing.has(keyOf(f)) || (
    (group === "all" || groupOf(f) === group)
    && [factLabel(f), f.value, f.quote].some((text) => text?.toLocaleLowerCase().includes(query))));

  async function change(f, value, editorProblem = null) {
    const key = keyOf(f);
    problems.delete(key);
    try {
      const answer = await control("/api/memory", { attribute: f.attribute, topic: f.topic, value });
      editing.delete(key);
      if (value === null) opened.delete(key);
      dispatch({ type: "workspace.updated", facts: answer.facts });
      toast(value === null ? `${factLabel(f)} forgotten.` : `${factLabel(f)} corrected.`);
    } catch (error) {
      if (editorProblem) editorProblem.textContent = explain(error); // keep what was typed
      else problems.set(key, explain(error));
      dispatch({ type: "redraw" });
    }
  }

  async function forget(f) {
    const sure = await confirmDialog({
      title: `Forget "${factLabel(f)}"?`,
      text: "The saved value and its earlier values are erased and cannot be brought back. Chat messages where you said it remain.",
      action: "Forget it",
    });
    if (sure) change(f, null);
  }

  function editor(f) {
    const problem = h("p", { class: "error", role: "alert" });
    const input = h("input", { type: "text", maxlength: 500, required: true, value: f.value, "data-f": "correct" });
    const close = () => { editing.delete(keyOf(f)); problems.delete(keyOf(f)); dispatch({ type: "redraw" }); };
    return h("form", {
      class: "editor",
      onsubmit: (event) => {
        event.preventDefault();
        const value = input.value.trim();
        if (!value) return;
        if (value === f.value) close();
        else change(f, value, problem);
      },
      onkeydown: (event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        close();
      },
    },
    field(factLabel(f), input), problem,
    h("div", { class: "actions" },
      button("Save changes", null, { type: "submit", kind: "primary" }),
      button("Close editor", close, { kind: "quiet" })));
  }

  /** Read from the export only when a record is opened. */
  async function fillHistory(f, box, timezone) {
    box.replaceChildren(h("p", { class: "small" }, "Loading history"));
    let entries;
    try {
      entries = factHistory(await archive(state().list), f);
    } catch (error) {
      box.replaceChildren(h("p", { class: "error" }, `History could not be loaded. ${error.message}`),
        button("Try again", () => { box.focus(); fillHistory(f, box, timezone); }));
      return;
    }
    // Every version is a row on the server; the ones no chat reply saved are counted, not shown.
    const missing = f.versions - entries.length - (f.edited_by_hand ? 1 : 0);
    box.replaceChildren(
      h("ol", { class: "versions" }, entries.map((e) => h("li", {},
        h("div", {},
          h("p", {}, e.value, e.value !== f.value && h("span", { class: "tag" }, "Replaced")),
          h("p", { class: "small num" }, formatWhen(e.at, timezone))),
        button("Open conversation", () => go(`c/${e.conversation_id}`), {
          kind: "quiet", "aria-label": `Open conversation from ${formatWhenInline(e.at, timezone)}`,
        })))),
      !entries.length && !missing ? h("p", { class: "small" }, "No chat reply saved this value.") : "",
      missing > 0 ? h("p", { class: "small" },
        `${missing === 1 ? "One earlier change is" : `${missing} earlier changes are`} not listed. Values typed in by hand are not part of a conversation.`) : "");
  }

  function details(f, timezone) {
    const history = h("dd", { tabindex: "-1" });
    fillHistory(f, history, timezone);
    return h("dl", { class: "facts record-more" },
      h("dt", {}, "Source"), h("dd", {}, f.edited_by_hand ? "You entered this here." : `You said: "${f.quote}"`),
      h("dt", {}, "Saved"), h("dd", { class: "num" }, formatWhen(f.created_at, timezone)),
      f.is_private && [h("dt", {}, "Private"), h("dd", {}, "Never sent to a cloud model.")],
      f.corrections > 0 && [h("dt", {}, "Corrected"), h("dd", {}, "A newer statement replaced an older one. The newest is used.")],
      h("dt", {}, "History"), history);
  }

  let counted = ""; // the search whose number of earlier values was read out
  let earlierFor; // what the list below was read for
  async function fillEarlier() {
    const { facts, list, settings: { timezone } } = state();
    const mine = earlierFor = JSON.stringify([facts, list, timezone, query]);
    if (!earlierBox.children.length) earlierBox.replaceChildren(h("p", { class: "small earlier-note" }, "Loading earlier values"));
    try {
      const values = replacedValues(await archive(list), facts)
        .filter((e) => [factLabel(e.fact), e.value].some((text) => text.toLocaleLowerCase().includes(query)));
      if (mine !== earlierFor) return;
      earlierBox.replaceChildren(
        h("ul", { class: "rows" }, values.map((e) => h("li", { class: "row earlier" },
          h("div", {},
            h("p", {}, h("span", { class: "muted" }, factLabel(e.fact)), " ", h("s", {}, e.value), " ", h("span", { class: "row-title" }, e.fact.value)),
            h("p", { class: "small num" }, `Said ${formatWhenInline(e.at, timezone)}. A later statement replaced it.`)),
          button("Open conversation", () => go(`c/${e.conversation_id}`), { kind: "quiet", "aria-label": `Open conversation where ${factLabel(e.fact)} was ${e.value}` })))),
        h("p", { class: "small earlier-note" }, `${values.length ? "" : "No earlier value to show. "}Values typed in by hand or forgotten are not listed.`));
      if (counted !== query) announce(values.length === 1 ? "1 earlier value" : `${values.length} earlier values`);
      counted = query;
    } catch (error) {
      if (mine === earlierFor) earlierBox.replaceChildren(h("p", { class: "error" }, `Earlier values could not be loaded. ${error.message}`), button("Try again", () => { earlierBox.focus(); fillEarlier(); }));
    }
  }

  function row(f, timezone) {
    const key = keyOf(f);
    if (editing.has(key)) return h("li", { class: "row record", "data-testid": "fact" }, editor(f));
    const isOpen = !wide && opened.has(key);
    const isShown = wide && selected === key;
    const toggle = (event) => {
      event.currentTarget.focus(); // Safari doesn't focus a clicked button
      if (wide && selected === key) return panel.querySelector("h2").focus(); // a second press goes there
      if (wide) { selected = key; announce(`Details of ${factLabel(f)} are shown. Press again to go to them.`); }
      else if (!opened.delete(key)) opened.add(key);
      draw();
    };
    return h("li", { class: `row record${isShown ? " is-shown" : ""}`, "data-testid": "fact" },
      h("button", { type: "button", class: "record-open", "aria-expanded": wide ? null : String(isOpen), "aria-controls": wide ? "memory-panel" : null, "aria-current": isShown ? "true" : null, "data-f": "open", onclick: toggle },
        icon("down"), h("span", { class: "record-name" }, factLabel(f)), " ", h("span", { class: "row-title" }, f.value)),
      h("p", { class: "small record-meta" },
        `${f.edited_by_hand ? "Entered here" : "From a conversation"}, ${formatWhenInline(f.created_at, timezone)}`,
        f.is_private && h("span", { class: "mark" }, icon("lock"), "Private"),
        f.corrections > 0 && h("span", { class: "tag tag-accent" }, f.corrections === 1 ? "Corrected" : `Corrected ${f.corrections} times`)),
      h("div", { class: "actions row-actions" },
        button("Correct", (event) => { event.currentTarget.focus(); editing.add(key); if (wide) selected = key; dispatch({ type: "redraw" }); }, { kind: "quiet", "data-f": "correct", "aria-label": `Correct ${factLabel(f)}` }),
        button("Forget", (event) => { event.currentTarget.focus(); forget(f); }, { kind: "quiet", "data-f": "forget", "aria-label": `Forget ${factLabel(f)}` })),
      problems.has(key) && h("p", { class: "error record-wide", role: "alert" }, problems.get(key)),
      isOpen && details(f, timezone));
  }

  function draw() {
    const { facts, settings } = state();
    if (!facts.some((f) => f.corrections > 0) && group === "earlier") group = "all";
    const old = group === "earlier";
    const visible = old ? facts.filter((f) => editing.has(keyOf(f))) : shown();
    filter.set(group);
    filter.node.querySelector("[data-id=earlier]").hidden = !facts.some((f) => f.corrections > 0);
    earlier.node.hidden = !old;
    if (old && earlierFor !== JSON.stringify([facts, state().list, settings.timezone, query])) fillEarlier();
    nothing.hidden = facts.length > 0;
    tools.hidden = !facts.length;
    noMatch.hidden = !facts.length || old || visible.length > 0;
    const order = lists.flatMap((l) => visible.filter((f) => groupOf(f) === l.id));
    const chosen = order.find((f) => keyOf(f) === selected) || order[0];
    if (wide && chosen) selected = keyOf(chosen);
    node.classList.toggle("is-wide", wide);
    panel.hidden = !wide || !chosen;
    keyed(panel, panel.hidden ? [] : [{
      key: selected, sig: JSON.stringify([chosen, settings.timezone]),
      build: () => h("div", {}, h("p", { class: "small" }, factLabel(chosen)), h("h2", { tabindex: "-1" }, chosen.value), details(chosen, settings.timezone)),
    }]);
    for (const l of lists) {
      const mine = visible.filter((f) => groupOf(f) === l.id);
      l.node.hidden = !mine.length;
      l.setCount(mine.length);
      keyed(l.list, mine.map((f) => ({
        key: keyOf(f),
        sig: editing.has(keyOf(f)) ? "editing"
          : JSON.stringify([f, problems.get(keyOf(f)), wide ? selected === keyOf(f) : opened.has(keyOf(f)), wide, settings.timezone]),
        build: () => row(f, settings.timezone),
      })));
    }
  }

  return { node, draw };
}
