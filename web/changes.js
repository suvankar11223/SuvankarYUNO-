/* What was changed, in words Home and Activity share. Taken from stored records, never from a model's text. */

import { factLabel } from "./transcript.js";

/** `before` is the state it left. Without it, an edit, a retry and a recovery would all look like "scheduled". */
export function reminderWord(status, before) {
  if (status === "scheduled")
    return { scheduled: "Reminder changed", delivering: "Reminder put back to try again", failed: "Reminder to be delivered again" }[before] || "Reminder set";
  return {
    delivering: "Reminder being delivered", delivered: "Reminder delivered", completed: "Reminder done",
    cancelled: "Reminder cancelled", failed: "Reminder not delivered",
  }[status];
}

export const FACT_WORDS = {
  saved: "Saved to memory", corrected: "Memory corrected", repeated: "Memory confirmed", forgotten: "Memory forgotten", erased: "Memory changed",
};

/** The newest change of each record: {key, icon, words, title, at, page}. Private ones are named, not shown. */
export const latestChanges = ({ facts, reminders }) => [
  ...facts.map((f) => ({
    key: `${f.attribute}:${f.topic}`, icon: "bookmark", page: "memory", at: f.created_at,
    words: FACT_WORDS[f.kind],
    title: f.is_private ? "Private" : `${factLabel(f)}: ${f.value}`,
  })),
  ...reminders.map((r) => ({
    key: r.id, icon: "bell", page: "reminders", at: r.updated_at,
    words: reminderWord(r.status, r.before), title: r.is_private ? "Private" : r.title,
  })),
].sort((a, b) => b.at - a.at);

/** What the reader can still do about a reminder. There is no undo, so none is promised. */
export const stillPossible = (r) => (r && {
  scheduled: "You can edit it, mark it done or cancel it.",
  delivering: "Nothing while it is being delivered.",
  failed: "You can deliver it again or cancel it.",
  delivered: "You can mark it done.",
  completed: "Nothing. A reminder that is done stays done.",
  cancelled: "Nothing. A cancelled reminder cannot be started again.",
}[r.status]) || "Not known. This reminder is no longer in the list.";
