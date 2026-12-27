/* Writing that has not been sent. It is kept in this tab's session storage, so a reload does not lose it.
   It never leaves the device, private or not, and goes when the tab closes or the account is deleted. */

const read = (key) => { try { return JSON.parse(sessionStorage.getItem(key)); } catch { return null; } };
const write = (key, value) => { try { sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* not kept */ } };

/** `place` is a conversation id, or "home". */
export const readDraft = (place) => read("yuno.drafts")?.[place] || { text: "", isPrivate: false };

export function saveDraft(place, { text, isPrivate }) {
  const { [place]: _, ...others } = read("yuno.drafts") || {};
  write("yuno.drafts", text || isPrivate ? { ...others, [place]: { text, isPrivate } } : others);
}

/** Messages on their way, or that failed to go: [{conversation_id, client_message_id, text, privacy}]. */
export const readUnsent = () => read("yuno.unsent") || [];

let written = "";
export function saveUnsent(conversations) {
  const all = Object.entries(conversations).flatMap(([conversation_id, c]) => c.outbox
    .filter((m) => m.status !== "sent")
    .map(({ client_message_id, text, privacy }) => ({ conversation_id, client_message_id, text, privacy })));
  if (JSON.stringify(all) === written) return;
  written = JSON.stringify(all);
  write("yuno.unsent", all);
}

export function dropDrafts() {
  written = "";
  for (const key of ["yuno.drafts", "yuno.unsent"]) try { sessionStorage.removeItem(key); } catch { /* none kept */ }
}
