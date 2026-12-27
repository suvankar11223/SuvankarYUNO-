/* Reminders, memory, activity and settings. Each panel builds its frame once and returns a draw function
   that is called after every state change. Open editors survive those redraws. */

import { announce, h, icon, keyed } from "./dom.js";
import { api, control } from "./net.js";
import { formatDuration, formatWhen, formatWhenInline, fromInput, toInput } from "./time.js";
import { factLabel } from "./transcript.js";

const button = (label, onclick, extra = {}) => h("button", { type: "button", class: "button", onclick, ...extra }, label);
const field = (label, input) => h("label", { class: "field" }, h("span", {}, label), input);
const REACHABLE = "Try again; it will not be applied twice.";
const explain = (error) => (error.status === 0 ? `${error.message} ${REACHABLE}` : error.message);

/** A titled list that hides itself when empty. */
function listSection(title) {
  const list = h("ul", { class: "rows" });
  const section = h("section", {}, h("h3", {}, title), list);
  return {
    section,
    draw(items) {
      section.hidden = !items.length;
      keyed(list, items);
    },
  };
}

// --- Reminders ---

const REMINDER_STATUS = {
  delivering: "Being delivered now", failed: "Could not be delivered", completed: "Done", cancelled: "Cancelled",
};

export function remindersPanel(body, { state, dispatch, refresh, dismiss }) {
  const editing = new Map(); // id to a counter: a new number rebuilds the editor from the latest version
  const problems = new Map();
  const empty = h("p", { class: "empty" }, "No reminders yet. Ask for one in the conversation, for example \"Remind me tomorrow at 5 pm to call Nisha\".");
  const open = listSection("Open");
  const due = listSection("Delivered");
  const past = listSection("Past");
  body.append(
    h("p", { class: "lead" }, "Reminders appear only inside YUNO, and only while it is running. It does not send email or push notifications."),
    empty, due.section, open.section, past.section);

  async function change(r, op, fields = {}, done = "", editorProblem = null) {
    problems.delete(r.id);
    try {
      const answer = await control(`/api/reminders/${r.id}`, { op, expected_revision: r.revision, ...fields });
      editing.delete(r.id);
      dispatch({ type: "workspace.updated", reminders: answer.reminders });
      if (op === "complete") dismiss(r);
      announce(done);
    } catch (error) {
      if (error.status === 409) {
        // Someone else was first. Show what is true now; the open editor is rebuilt from it.
        await refresh();
        const latest = state().reminders.find((x) => x.id === r.id);
        const moved = latest && latest.revision !== r.revision;
        problems.set(r.id, moved ? "This reminder was changed somewhere else. This is the latest version." : error.message);
        if (latest?.status !== "scheduled") editing.delete(r.id);
        else if (editing.has(r.id)) editing.set(r.id, editing.get(r.id) + 1);
      } else if (editorProblem) editorProblem.textContent = explain(error); // keep what was typed
      else problems.set(r.id, explain(error));
      dispatch({ type: "redraw" });
    }
  }

  function editor(r, timezone) {
    const title = h("input", { type: "text", maxlength: 200, required: true, value: r.title, "data-f": "edit" });
    const when = h("input", { type: "datetime-local", required: true, value: toInput(r.due_at, timezone) });
    const problem = h("p", { class: "error", role: "alert" }, problems.get(r.id) || "");
    const close = () => { editing.delete(r.id); problems.delete(r.id); dispatch({ type: "redraw" }); };
    return h("form", {
      class: "editor",
      onsubmit: (event) => {
        event.preventDefault();
        const fields = {};
        if (title.value.trim() !== r.title) fields.title = title.value.trim();
        if (when.value !== toInput(r.due_at, timezone)) {
          fields.due_at = fromInput(when.value, timezone);
          if (fields.due_at === null) {
            problem.textContent = "The clocks change then, so that time does not exist. Pick another.";
            return;
          }
        }
        if (!Object.keys(fields).length) close();
        else change(r, "edit", fields, "Reminder changed.", problem);
      },
      onkeydown: (event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        close();
      },
    },
    field("Title", title), field(`Time (${timezone})`, when), problem,
    h("div", { class: "actions" },
      h("button", { type: "submit", class: "button button-primary" }, "Save changes"),
      button("Close editor", close, { class: "button button-quiet" })));
  }

  function row(r, timezone) {
    const isOpen = r.status === "scheduled" || r.status === "failed";
    const said = r.source_text && r.source_text !== r.title;
    return h("li", { class: `row row-${r.status}`, "data-testid": "reminder" },
      !editing.has(r.id) && h("p", { class: "row-title" }, r.title),
      !editing.has(r.id) && h("p", { class: "row-time" }, r.status === "delivered" && r.delivered_at
        ? `Delivered ${formatWhenInline(r.delivered_at, timezone)}` : formatWhen(r.due_at, timezone)),
      REMINDER_STATUS[r.status] && h("p", { class: r.status === "failed" ? "error" : "note" }, REMINDER_STATUS[r.status]),
      said && h("p", { class: "quote" }, `You said: "${r.source_text}"`),
      r.is_private && h("p", { class: "note" }, h("span", { class: "mark" }, icon("lock"), "Private")),
      problems.has(r.id) && !editing.has(r.id) && h("p", { class: "error", role: "alert" }, problems.get(r.id)),
      editing.has(r.id) ? editor(r, timezone) : (isOpen || r.status === "delivered") && h("div", { class: "actions" },
        r.status === "failed" && button("Deliver again", () => change(r, "retry", {}, "Reminder will be delivered again.")),
        r.status === "scheduled" && button("Edit", (event) => { event.currentTarget.focus(); editing.set(r.id, 0); dispatch({ type: "redraw" }); }, { "data-f": "edit" }),
        r.status !== "failed" && button("Mark done", () => change(r, "complete", {}, "Reminder marked done.")),
        isOpen && button("Cancel reminder", () => change(r, "cancel", {}, "Reminder cancelled."), { class: "button button-quiet" })));
  }

  return () => {
    const { reminders, settings } = state();
    const items = (statuses) => reminders.filter((r) => statuses.includes(r.status)).map((r) => ({
      key: r.id,
      // An open editor keeps the revision it started from, so saving over a newer one is refused.
      sig: JSON.stringify([r.status, settings.timezone, ...(editing.has(r.id)
        ? ["editing", editing.get(r.id)] : [r.version, r.revision, r.due_at, problems.get(r.id)])]),
      build: () => row(r, settings.timezone),
    }));
    empty.hidden = reminders.length > 0;
    open.draw(items(["scheduled", "delivering", "failed"]));
    due.draw(items(["delivered"]));
    past.draw(items(["completed", "cancelled"]));
  };
}

// --- Memory ---

export function memoryPanel(body, { state, dispatch }) {
  const editing = new Set();
  const problems = new Map();
  const empty = h("p", { class: "empty" }, "Nothing saved yet. Tell YUNO something about yourself, for example \"I live in Pune\".");
  const list = h("ul", { class: "rows" });
  body.append(
    h("p", { class: "lead" }, "What YUNO uses in every conversation. Forgetting removes the saved fact, but not the chat messages where you said it."),
    empty, list);
  const keyOf = (f) => `${f.attribute}:${f.topic}`;

  async function change(f, value, editorProblem = null) {
    const key = keyOf(f);
    problems.delete(key);
    try {
      const answer = await control("/api/memory", { attribute: f.attribute, topic: f.topic, value });
      editing.delete(key);
      dispatch({ type: "workspace.updated", facts: answer.facts });
      announce(value === null ? `${factLabel(f)} forgotten.` : `${factLabel(f)} corrected.`);
    } catch (error) {
      if (editorProblem) editorProblem.textContent = explain(error); // keep what was typed
      else problems.set(key, explain(error));
      dispatch({ type: "redraw" });
    }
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
      h("button", { type: "submit", class: "button button-primary" }, "Save changes"),
      button("Close editor", close, { class: "button button-quiet" })));
  }

  function row(f) {
    const isEditing = editing.has(keyOf(f));
    const times = f.corrections === 1 ? "Corrected once" : `Corrected ${f.corrections} times`;
    return h("li", { class: "row", "data-testid": "fact" },
      h("p", { class: "row-label" }, factLabel(f)),
      !isEditing && h("p", { class: "row-title" }, f.value),
      h("p", { class: "quote" }, f.edited_by_hand ? "You entered this here." : `You said: "${f.quote}"`),
      (f.is_private || f.corrections > 0) && h("p", { class: "note" },
        f.is_private && h("span", { class: "mark" }, icon("lock"), "Private"), f.corrections > 0 && times),
      !isEditing && problems.has(keyOf(f)) && h("p", { class: "error", role: "alert" }, problems.get(keyOf(f))),
      isEditing ? editor(f) : h("div", { class: "actions" },
        button("Correct", (event) => { event.currentTarget.focus(); editing.add(keyOf(f)); dispatch({ type: "redraw" }); }, { "data-f": "correct" }),
        button("Forget", () => change(f, null), { class: "button button-quiet" })));
  }

  return () => {
    const { facts } = state();
    empty.hidden = facts.length > 0;
    keyed(list, facts.map((f) => ({
      key: keyOf(f),
      sig: editing.has(keyOf(f)) ? "editing" : JSON.stringify([f, problems.get(keyOf(f))]),
      build: () => row(f),
    })));
  };
}

// --- Activity ---

const RUN_STATUS = {
  running: "Running", committed: "Answered", superseded: "Interrupted", stopped: "Stopped", failed: "Failed",
};
const EVENT_STATUS = {
  scheduled: "Scheduled", delivering: "Being delivered", delivered: "Delivered", completed: "Marked done",
  cancelled: "Cancelled", failed: "Delivery failed",
};
const eventLabel = (e) => (e.status === "scheduled" && e.version > 1 ? "Changed or rescheduled" : EVENT_STATUS[e.status]);

export function activityPanel(body, { state }) {
  let shown = "runs";
  let activity = null;
  let problem = "";
  let loading = false;
  let stale = false;
  const tabs = { runs: "Model runs", events: "Reminder history" };
  const buttons = Object.entries(tabs).map(([id, label]) =>
    button(label, () => { shown = id; draw(); }, { "data-tab": id }));
  const status = h("p", { class: "empty" });
  const list = h("ul", { class: "rows" });
  body.append(
    h("p", { class: "lead" }, "Every attempt to answer you, which model ran and why, and every change to a reminder."),
    h("div", { class: "segments", role: "group", "aria-label": "Show" }, buttons), status, list);

  const run = (r, timezone) => h("li", { class: "row" },
    h("p", { class: "row-title" }, r.message),
    h("p", { class: "row-time" }, `${RUN_STATUS[r.status] || r.status}${r.number > 1 ? `, attempt ${r.number}` : ""}. ${formatWhen(r.created_at, timezone)}`),
    r.error && h("p", { class: "error" }, r.error),
    h("dl", {},
      r.model && [h("dt", {}, "Model"), h("dd", {}, `${r.model}, ${r.provider === "cloud" ? "cloud" : "on this device"}`)],
      r.route_reason && [h("dt", {}, "Why"), h("dd", {}, r.route_reason)],
      r.latency_ms !== null && [h("dt", {}, "First token"), h("dd", {}, formatDuration(r.first_token_ms)),
        h("dt", {}, "Total"), h("dd", {}, formatDuration(r.latency_ms))],
      r.input_tokens !== null && [h("dt", {}, "Tokens"), h("dd", {}, `${r.input_tokens} read, ${r.output_tokens ?? 0} written`)]));

  const event = (e, timezone) => h("li", { class: "row" },
    h("p", { class: "row-title" }, e.title),
    h("p", { class: "row-time" }, `${eventLabel(e)} ${e.by_hand ? "by hand" : ""}`.trim() + `. ${formatWhen(e.at, timezone)}`),
    e.status === "scheduled" && h("p", { class: "note" }, `Due ${formatWhenInline(e.due_at, timezone)}`));

  function draw() {
    const { timezone } = state().settings;
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.tab === shown));
    const entries = activity?.[shown] || [];
    status.hidden = entries.length > 0 && !problem;
    status.textContent = problem || (!activity ? "Loading activity" : shown === "runs"
      ? "No model has run yet. Send a message to see one here." : "No reminder has been created yet.");
    keyed(list, entries.map((x) => ({
      key: shown === "runs" ? x.id : `${x.action_id}:${x.version}`,
      sig: JSON.stringify([x, timezone]),
      build: () => (shown === "runs" ? run : event)(x, timezone),
    })));
  }

  async function load() {
    if (loading) return (stale = true);
    loading = true;
    do {
      stale = false;
      try {
        activity = await api("/api/activity");
        problem = "";
      } catch (error) {
        problem = `${error.message} Close and open this panel to try again.`;
      }
    } while (stale);
    loading = false;
    draw();
  }

  draw();
  let seen;
  return () => {
    // Reload whenever fresh server state arrives, not on each streamed word.
    const s = state();
    if (seen === s.list) return;
    seen = s.list;
    load();
  };
}

// --- Settings ---

export function settingsPanel(body, { state, dispatch, refresh, onDeleted }) {
  const saved = h("p", { class: "note" }); // shown under the control that was used
  async function save(change, message, control) {
    saved.textContent = "";
    control.after(saved);
    try {
      const settings = await api("/api/settings", { method: "POST", body: change });
      dispatch({ type: "workspace.updated", settings });
      saved.className = "note";
      saved.textContent = message;
      announce(message);
    } catch (error) {
      saved.className = "error";
      saved.textContent = `Not saved. ${error.message}`;
      announce(saved.textContent);
      dispatch({ type: "redraw" });
    }
  }

  const cloud = h("button", {
    type: "button", class: "switch", role: "switch", id: "cloud-switch", "aria-labelledby": "cloud-label", "aria-describedby": "cloud-note",
    onclick: () => {
      const on = !state().settings.cloud_enabled;
      save({ cloud_enabled: on }, on ? "Cloud models allowed." : "Cloud models switched off.", setting);
    },
  }, h("span", {}));
  const setting = h("div", { class: "setting" }, h("span", { id: "cloud-label" }, "Allow cloud models"), cloud);
  const cloudKey = h("p", { class: "note" });

  const zones = Intl.supportedValuesOf("timeZone");
  const timezone = h("select", { onchange: () => save({ timezone: timezone.value }, "Timezone saved.", timezone) },
    [...new Set(["UTC", ...zones])].map((z) => h("option", { value: z }, z.replaceAll("_", " "))));

  const models = h("ul", { class: "models" });
  const check = button("Check again", async () => {
    check.disabled = true;
    await refresh();
    check.disabled = false;
    announce("Model status checked.");
  });

  const phrase = "delete everything";
  const confirm = h("input", { type: "text", autocomplete: "off", autocapitalize: "none", spellcheck: "false",
    oninput: () => { remove.disabled = confirm.value.trim().toLowerCase() !== phrase; } });
  const problem = h("p", { class: "error", role: "alert" });
  const remove = h("button", { type: "submit", class: "button button-danger", disabled: true }, "Delete everything");
  const erase = h("form", {
    class: "editor",
    onsubmit: async (event) => {
      event.preventDefault();
      if (remove.disabled) return;
      remove.disabled = true;
      try {
        await api("/api/account/delete", { method: "POST", body: { confirm: phrase } });
        await onDeleted();
      } catch (error) {
        problem.textContent = error.message;
        remove.disabled = false;
      }
    },
  }, field(`Type "${phrase}" to confirm`, confirm), problem, h("div", { class: "actions" }, remove));

  body.append(
    h("section", {},
      h("h3", {}, "Cloud models"),
      setting,
      h("p", { id: "cloud-note" }, "Off by default. When on, YUNO may send a request to a cloud model when it is complex or very long, or when the local model is slow or unavailable."),
      h("p", {}, "Private messages, and anything derived from them, never go to the cloud. YUNO also treats messages with obvious identifiers such as phone numbers and passwords as private, but it cannot recognise everything. If something must stay here, turn on Private before you send it."),
      cloudKey),
    h("section", {},
      h("h3", {}, "Models"), models, h("div", { class: "actions" }, check)),
    h("section", {},
      h("h3", {}, "Timezone"),
      field("Used for reminders and all times shown", timezone)),
    h("section", {},
      h("h3", {}, "Delete your data"),
      h("p", {}, "Removes all your conversations, reminders and saved facts from this YUNO server. This cannot be undone."),
      erase));

  return () => {
    const { settings, models: found } = state();
    cloud.setAttribute("aria-checked", String(settings.cloud_enabled));
    cloudKey.textContent = found.cloud.ok ? "" : "The server has no working cloud key, so this setting has no effect until one is added there.";
    cloudKey.hidden = found.cloud.ok;
    if (timezone.value !== settings.timezone) {
      if (![...timezone.options].some((o) => o.value === settings.timezone))
        timezone.append(h("option", { value: settings.timezone }, settings.timezone.replaceAll("_", " ")));
      timezone.value = settings.timezone;
    }
    keyed(models, ["local", "cloud"].map((name) => ({
      key: name,
      sig: JSON.stringify([found[name], settings.cloud_enabled]),
      build: () => h("li", {},
        h("p", { class: "row-label" }, name === "local" ? "On this device" : "Cloud"),
        h("p", { class: found[name].ok ? "" : name === "cloud" && !settings.cloud_enabled ? "note" : "warn" }, found[name].ok ? icon("check") : null, found[name].detail)),
    })));
  };
}
