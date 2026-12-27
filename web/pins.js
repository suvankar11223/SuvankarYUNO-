/* Pinned conversations. The server has no such field, so pins live in this browser only. */

const KEY = "yuno.pins";
const read = () => { try { return new Set(JSON.parse(localStorage.getItem(KEY)) || []); } catch { return new Set(); } };
let held = read();

export const isPinned = (id) => held.has(id);
export function setPinned(id, on) {
  held = read(); // another tab may have changed it
  if (on) held.add(id);
  else held.delete(id);
  try { localStorage.setItem(KEY, JSON.stringify([...held])); } catch { /* kept until this tab closes */ }
}
export const rereadPins = () => { held = read(); };
export function dropPins() {
  held = new Set();
  try { localStorage.removeItem(KEY); } catch { /* none kept */ }
}
