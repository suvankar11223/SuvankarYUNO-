/* Activity: the steps of the reply that is running now, then a receipt for every change, and every model run. */

import { FACT_WORDS, reminderWord, stillPossible } from "../changes.js";
import { h, icon, keyed } from "../dom.js";
import { api } from "../net.js";
import { conversationOf } from "../reducer.js";
import { stepList } from "../steps.js";
import { formatDuration, formatWhen, formatWhenInline, toInput } from "../time.js";
import { factLabel } from "../transcript.js";
import { button, empty, pageHead, section, segments } from "../ui.js";

const RUN_STATUS = {
  running: "Running", committed: "Answered", superseded: "Interrupted", stopped: "Stopped", failed: "Failed",
};
const DOTS = { running: "dot-live", delivering: "dot-live", committed: "dot-good", delivered: "dot-good", completed: "dot-good", failed: "dot-bad" };

const at = (x) => x.created_at ?? x.at;

/** formatWhen split into its day and its time. */
function dayAndTime(ms, timeZone) {
  const time = new Intl.DateTimeFormat(undefined, { timeZone, hour: "numeric", minute: "2-digit" }).format(ms);
  return [formatWhen(ms, timeZone).slice(0, -time.length - 2), time];
}

export function activityView({ state }) {
  let shown = "changes";
  let activity = null;
  let loading = false;
  let stale = false;
  const opened = new Set();

  const now = h("div", { class: "now" });
  const tabs = segments("Show", { changes: "Changes", runs: "Model runs" }, (id) => { shown = id; drawHistory(); });
  const problem = h("p", {});
  const failed = h("div", { class: "problem", role: "alert", hidden: true }, problem,
    h("div", { class: "actions" }, button("Try again", async () => {
      await load();
      if (failed.hidden) tabs.node.querySelector("[aria-pressed=true]").focus(); // the button is gone
    })));
  const ghosts = h("div", {}, h("p", { class: "visually-hidden" }, "Loading activity"),
    [1, 2, 3, 4].map((n) => h("div", { class: `ghost ${n === 4 ? "ghost-short" : ""}` })));
  const nothing = {
    runs: empty("No model runs yet", "Send a message, and the attempt to answer it is listed here."),
    changes: empty("No changes yet", "When a reminder or a saved fact changes, its receipt is kept here."),
  };
  const days = h("div", {});
  const node = h("div", { class: "page" },
    pageHead("Activity", "What YUNO is doing, what it changed for you, and which model answered. History goes back 60 entries."),
    section("Now", {}, now).node,
    section("History", { action: tabs.node }, failed, ghosts, nothing.runs, nothing.changes, days).node);
  node.querySelector(".section:last-child > .section-head").classList.add("has-tabs");

  const line = (mark, words, title, time, chevron) => [
    h("span", { class: `dot ${mark || ""}` }),
    h("span", { class: "event-title" }, title), " ",
    h("span", { class: `event-status${mark === "dot-bad" ? " error" : ""}` }, words), " ",
    h("span", { class: "event-time num" }, time), chevron && icon("down")];

  function run(r, time) {
    const isOpen = opened.has(r.id);
    const words = `${RUN_STATUS[r.status] || r.status}${r.number > 1 ? `, attempt ${r.number}` : ""}`;
    const toggle = (event) => {
      event.currentTarget.focus();
      if (!opened.delete(r.id)) opened.add(r.id);
      drawHistory();
    };
    return h("li", {},
      h("button", { type: "button", class: "event", "aria-expanded": String(isOpen), "data-f": "open", onclick: toggle },
        line(DOTS[r.status], words, r.is_private ? h("span", { class: "mark" }, icon("lock"), "Private message") : r.message, time, true)),
      isOpen && h("dl", { class: "facts event-more" },
        r.is_private && [h("dt", {}, "Message"), h("dd", {}, r.message)],
        r.error && [h("dt", {}, "Error"), h("dd", { class: "error" }, r.error)],
        r.model && [h("dt", {}, "Model"), h("dd", {}, r.model)],
        r.provider && [h("dt", {}, "Where"), h("dd", {}, r.provider === "cloud" ? "In the cloud" : "On this device")],
        r.route_reason && [h("dt", {}, "Why"), h("dd", {}, r.route_reason)],
        r.latency_ms !== null && [h("dt", {}, "First token"), h("dd", { class: "num" }, formatDuration(r.first_token_ms)),
          h("dt", {}, "Total"), h("dd", { class: "num" }, formatDuration(r.latency_ms))],
        r.input_tokens !== null && [h("dt", {}, "Tokens"), h("dd", { class: "num" }, `${r.input_tokens} read, ${r.output_tokens ?? 0} written`)],
        h("dt", {}, "Attempt"), h("dd", { class: "num" }, r.number)));
  }

  /** One row per change of a reminder or a saved fact. */
  function changes() {
    const { reminders } = state();
    const known = new Map(reminders.map((r) => [r.id, r]));
    return [
      // "Being delivered" lasts a moment. Once something followed it, it says nothing.
      ...activity.events.filter((e) => e.status !== "delivering" || known.get(e.action_id)?.version === e.version).map((e) => {
        const now = known.get(e.action_id);
        // An event does not say whether it is private. One whose reminder is not listed is treated as if it were.
        return { id: `${e.action_id}:${e.version}`, at: e.at, words: reminderWord(e.status, e.before), status: e.status,
          title: e.title, is_private: now?.is_private ?? true, event: e, now };
      }),
      ...activity.facts.map((f) => ({ id: `fact:${f.id}`, at: f.created_at, words: FACT_WORDS[f.kind],
        title: f.value === null ? factLabel(f) : `${factLabel(f)}: ${f.value}`, is_private: f.is_private, fact: f })),
    ].sort((a, b) => b.at - a.at).slice(0, 60);
  }

  function receipt({ event: e, fact: f, now, title, at: when }, timezone) {
    const row = (name, ...value) => [h("dt", {}, name), h("dd", {}, value)];
    const automatic = e && ["delivering", "delivered", "failed"].includes(e.status);
    const recovered = e?.status === "scheduled" && e.before === "delivering";
    const words = f ? f.quote : e.instruction; // forgetting erases the words of a fact too
    return h("dl", { class: "facts event-more" },
      row("Record", title),
      automatic ? row("Why", "The time you chose had come.")
        : recovered ? row("Why", "Its delivery was cut off before it was shown, so YUNO tries again.")
          : (e ? e.by_hand : f.edited_by_hand) ? row("Why", "You did this yourself, not in a conversation.")
            : row("You said", words ? `"${words}"` : "These words were erased when you forgot it."),
      e && row("Due", formatWhen(e.due_at, timezone)),
      row("When", formatWhen(when, timezone)),
      row("Outcome", e?.status === "failed" ? "It could not be shown." : e?.status === "delivered" ? "Shown inside YUNO." : f?.value === null ? "Its value was erased." : "Saved."),
      now && now.version > e.version && row("Since then", `${reminderWord(now.status, now.before)}, ${formatWhenInline(now.updated_at, timezone)}.`),
      row("Still possible", !f ? stillPossible(now) : f.is_current ? "You can correct it or forget it."
        : f.value === null ? "Nothing. An erased value cannot be brought back, but you can tell YUNO again." : "Nothing. This is not the newest value.", " ",
        h("a", { class: "link", href: f ? "#/memory" : "#/reminders" }, f ? "Open memory" : "Open reminders")));
  }

  function change(x, time, timezone) {
    const isOpen = opened.has(x.id);
    const toggle = (event) => {
      event.currentTarget.focus();
      if (!opened.delete(x.id)) opened.add(x.id);
      drawHistory();
    };
    return h("li", { "data-testid": "change" },
      h("button", { type: "button", class: "event", "aria-expanded": String(isOpen), "data-f": "open", onclick: toggle },
        line(DOTS[x.status], x.words, x.is_private ? h("span", { class: "mark" }, icon("lock"), "Private") : x.title, time, true)),
      isOpen && receipt(x, timezone));
  }

  function drawHistory() {
    const { timezone } = state().settings;
    const entries = !activity ? [] : shown === "runs" ? activity.runs : changes();
    const byDay = new Map();
    for (const x of entries) {
      const date = toInput(at(x), timezone).slice(0, 10);
      byDay.set(date, [...(byDay.get(date) || []), x]);
    }
    tabs.set(shown);
    ghosts.hidden = Boolean(activity) || !failed.hidden;
    for (const [id, box] of Object.entries(nothing)) box.hidden = !activity || id !== shown || entries.length > 0;
    keyed(days, [...byDay].map(([date, items]) => ({
      key: `${shown}:${date}`,
      sig: dayAndTime(at(items[0]), timezone)[0], // "Today" becomes "Yesterday"
      build: () => h("section", { class: "event-day" },
        h("h3", {}, dayAndTime(at(items[0]), timezone)[0]), h("ol", { class: "timeline" })),
      update: (day) => keyed(day.lastChild, items.map((x) => ({
        key: x.id,
        sig: JSON.stringify([x, timezone, opened.has(x.id)]),
        build: () => (shown === "runs" ? run : change)(x, dayAndTime(at(x), timezone)[1], timezone),
      }))),
    })));
  }

  /** Only what events reported. A reply can be running, or have ended, without this page having heard it. */
  let drawnRun;
  function drawNow() {
    const { run, active } = conversationOf(state());
    const unheard = active && active.generation_id !== run?.generation_id;
    const silent = !unheard && run && !run.done && !active;
    const title = state().list.find((c) => c.id === state().current)?.title;
    const key = unheard ? "unheard" : silent ? run.steps : run ?? `none:${title}`; // each step makes a new run object
    if (key === drawnRun) return;
    drawnRun = key;
    if (unheard) now.replaceChildren(h("p", { class: "muted" }, "A reply is running. Its steps appear here as they are reported."));
    else if (!run) now.replaceChildren(h("p", { class: "muted" }, h("span", { class: "dot" }), `Idle. Nothing has run in ${title ? `"${title}"` : "the open conversation"} since this page was opened.`));
    else now.replaceChildren(stepList(silent ? { ...run, done: true } : run),
      silent || run.done ? h("p", { class: "muted small" }, h("span", { class: "dot" }), "Idle. These are the steps of the last reply.") : "",
      silent ? h("p", { class: "small" }, "This reply has ended. How it ended was not reported to this page.") : "");
  }

  async function load() {
    if (loading) return (stale = true);
    loading = true;
    do {
      stale = false;
      try {
        activity = await api("/api/activity");
        failed.hidden = true;
      } catch (error) {
        problem.textContent = `Activity could not be loaded. ${error.message}`;
        failed.hidden = false;
      }
    } while (stale);
    loading = false;
    drawHistory();
  }

  let seen;
  function draw() {
    drawNow();
    // Reload whenever fresh server state arrives, not on each streamed word.
    const { list } = state();
    if (seen === list) return;
    seen = list;
    drawHistory(); // the timezone may have changed
    load();
  }

  return { node, draw };
}
