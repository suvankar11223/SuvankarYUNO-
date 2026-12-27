/* Reminders: delivered ones first because they wait for an answer, then what is coming, then the past. */

import { h, icon, keyed } from "../dom.js";
import { control } from "../net.js";
import { formatWhen, formatWhenInline, fromInput, toInput } from "../time.js";
import { button, confirmDialog, empty, field, pageHead, section, toast } from "../ui.js";

const STATUS = {
  delivering: "Being delivered now", failed: "Could not be delivered", completed: "Done", cancelled: "Cancelled",
};
const LISTED = 200; // the server sends no more than this
const PAST_SHOWN = 5; // a longer past starts folded
const explain = (error) =>
  (error.status === 0 ? `${error.message} Try again; it will not be applied twice.` : error.message);

export function remindersView({ state, dispatch, refresh, dismiss }) {
  const editing = new Map(); // id to a counter: a new number rebuilds the editor from the latest version
  const problems = new Map();
  let pastOpen = false;

  const nothing = empty("No reminders yet.", "Ask for one in a conversation, for example \"Remind me tomorrow at 5 pm to call Nisha\".");
  const fold = h("button", { type: "button", class: "button button-quiet fold", onclick: () => { pastOpen = !pastOpen; draw(); } },
    icon("down"), h("span", {}));
  const group = (title, statuses, action) => {
    const list = h("ul", { class: "rows" });
    return { statuses, list, ...section(title, { count: true, action }, list) };
  };
  const due = group("Delivered", ["delivered"]);
  const open = group("Open", ["scheduled", "delivering", "failed"]);
  const past = group("Past", ["completed", "cancelled"], fold);
  const limit = h("p", { class: "setting-text" }, `Only ${LISTED} reminders are listed: open ones first, then the most recently changed. "Export your data" in Settings has them all.`);
  const node = h("div", { class: "page" },
    pageHead("Reminders", "Reminders appear only inside YUNO, and only while it is running. It does not send email or push notifications."),
    nothing, due.node, open.node, past.node, limit);

  async function change(r, op, fields = {}, done = "", editorProblem = null) {
    problems.delete(r.id);
    try {
      const answer = await control(`/api/reminders/${r.id}`, { op, expected_revision: r.revision, ...fields });
      editing.delete(r.id);
      dispatch({ type: "workspace.updated", reminders: answer.reminders });
      if (op === "complete") dismiss(r);
      toast(done);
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

  async function cancel(r) {
    const sure = await confirmDialog({
      title: `Cancel "${r.title}"?`,
      text: "YUNO will not remind you. A cancelled reminder cannot be started again.",
      action: "Cancel reminder",
    });
    if (sure) change(r, "cancel", {}, "Reminder cancelled.");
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
      button("Save changes", null, { type: "submit", kind: "primary" }),
      button("Close editor", close, { kind: "quiet" })));
  }

  function actions(r) {
    // Each button says which reminder it is for; the visible words come first, for voice control.
    const quiet = (label) => ({ kind: "quiet", "aria-label": `${label}: ${r.title}` });
    const isOpen = r.status === "scheduled" || r.status === "failed";
    if (!isOpen && r.status !== "delivered") return null;
    return h("div", { class: "actions row-actions" },
      r.status === "failed" && button("Deliver again", () => change(r, "retry", {}, "Reminder will be delivered again."), { "aria-label": `Deliver again: ${r.title}` }),
      r.status === "scheduled" && button("Edit", (event) => { event.currentTarget.focus(); editing.set(r.id, 0); dispatch({ type: "redraw" }); }, { ...quiet("Edit"), "data-f": "edit" }),
      r.status !== "failed" && button("Mark done", () => change(r, "complete", {}, "Reminder marked done."), { ...quiet("Mark done"), ...(r.status === "delivered" ? { kind: "" } : {}) }),
      isOpen && button("Cancel reminder", (event) => { event.currentTarget.focus(); cancel(r); }, quiet("Cancel reminder")));
  }

  function row(r, timezone) {
    const isEditing = editing.has(r.id);
    const said = r.source_text && r.source_text !== r.title;
    const words = r.status === "delivered" && r.delivered_at
      ? `Delivered ${formatWhenInline(r.delivered_at, timezone)}` : STATUS[r.status];
    return h("li", { class: `row reminder reminder-${r.status}${isEditing ? " is-editing" : ""}`, "data-testid": "reminder" },
      !isEditing && h("p", { class: "reminder-time num" }, formatWhen(r.due_at, timezone)),
      h("div", { class: "reminder-body" },
        !isEditing && h("p", { class: "row-title" }, r.title),
        (words || r.is_private) && h("p", { class: "small record-meta num" },
          words && h("span", { class: r.status === "failed" ? "error" : null }, words),
          r.is_private && h("span", { class: "mark" }, icon("lock"), "Private")),
        said && !isEditing && h("p", { class: "small" }, `You said: "${r.source_text}"`),
        problems.has(r.id) && !isEditing && h("p", { class: "error", role: "alert" }, problems.get(r.id)),
        isEditing && editor(r, timezone)),
      !isEditing && actions(r));
  }

  function draw() {
    const { reminders, settings } = state();
    nothing.hidden = reminders.length > 0;
    limit.hidden = reminders.length < LISTED;
    for (const g of [open, due, past]) {
      const mine = reminders.filter((r) => g.statuses.includes(r.status));
      g.node.hidden = !mine.length;
      g.setCount(mine.length);
      keyed(g.list, mine.map((r) => ({
        key: r.id,
        // An open editor keeps the revision it started from, so saving over a newer one is refused.
        sig: JSON.stringify([r.status, settings.timezone, ...(editing.has(r.id)
          ? ["editing", editing.get(r.id)]
          : [r.version, r.revision, formatWhen(r.due_at, settings.timezone), problems.get(r.id)])]),
        build: () => row(r, settings.timezone),
      })));
    }
    const long = past.list.children.length > PAST_SHOWN;
    fold.hidden = !long;
    fold.setAttribute("aria-expanded", String(pastOpen));
    fold.lastChild.textContent = pastOpen ? "Hide" : "Show";
    fold.setAttribute("aria-label", `${pastOpen ? "Hide" : "Show"} past reminders`);
    past.list.hidden = long && !pastOpen;
  }

  return { node, draw };
}
