/* Small DOM helpers. Text always goes in as text nodes. */

const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  list: "M4 6h12M4 10h12M4 14h8",
  compose: "M10 4.5H5.5a1.5 1.5 0 0 0-1.5 1.5v8.5a1.5 1.5 0 0 0 1.5 1.5H14a1.5 1.5 0 0 0 1.5-1.5V10M9 11l7-7",
  pin: "M7 3.5h6l-.8 5 2.3 2.8h-9l2.3-2.8zM10 11.3v5.2",
  bell: "M5.5 13.5V9a4.5 4.5 0 0 1 9 0v4.5M4 13.5h12M8.8 16.5h2.4",
  bookmark: "M6 4h8v12l-4-3-4 3z",
  pulse: "M3 10h3.5l2-5 3 10 2-5H17",
  sliders: "M4 7h6M14 7h2M4 13h2M10 13h6M12 5v4M8 11v4",
  lock: "M5.5 9.5h9v6h-9zM7.5 9.5V7a2.5 2.5 0 0 1 5 0v2.5",
  stop: "M6 6h8v8H6z",
  send: "M10 16V4.5M5.5 9L10 4.5 14.5 9",
  redirect: "M4 5v3.5a3 3 0 0 0 3 3h9M12.5 8l3.5 3.5-3.5 3.5",
  close: "M5.5 5.5l9 9M14.5 5.5l-9 9",
  check: "M4.5 10.5l3.5 3.5 7.5-8",
  home: "M3.5 9L10 3.5 16.5 9v7h-4.5v-4.5H8V16H3.5z",
  search: "M9 14.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11zM13 13l3.5 3.5",
  chat: "M4 4.5h12v8.5H9.5L6 16v-3H4z",
  sidebar: "M3.5 4.5h13v11h-13zM8 4.5v11",
  copy: "M7.5 7.5h8v8h-8zM12.5 7.5v-3h-8v8h3",
  download: "M10 3.5V12M6.5 8.5L10 12l3.5-3.5M4 16h12",
  down: "M5.5 8l4.5 4.5L14.5 8",
  back: "M12 4.5L6.5 10l5.5 5.5",
  retry: "M15.5 10a5.5 5.5 0 1 1-1.6-3.9L15.5 7.7M15.5 4v3.7h-3.7",
  keyboard: "M3 5.5h14v9H3zM6 8.5h.01M9 8.5h.01M12 8.5h.01M14.5 8.5h.01M7 11.5h6",
  theme: "M10 3.5a6.5 6.5 0 1 0 0 13zM10 3.5a6.5 6.5 0 0 1 0 13",
  edit: "M4 16l.8-3.4L13 4.4l2.6 2.6-8.2 8.2zM11.5 6l2.5 2.5",
  trash: "M4 6h12M8 6V4h4v2M5.5 6l.7 10h7.6l.7-10",
};

export function icon(name) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

/** h("p", {class: "note", onclick: fn}, "text", node). Null and false children are skipped. */
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

/** Draw `items` ({key, sig, build, update}) into `parent`, keeping every node whose sig is unchanged.

    Controls that are rebuilt while focused hand the focus to their successor with the same data-f. When a
    whole item goes, the focus moves to its neighbour, so the reader keeps their place in the list. */
export function keyed(parent, items) {
  const old = parent.keyedNodes || new Map();
  const focused = parent.contains(document.activeElement) ? document.activeElement : null;
  const place = focused ? [...old.values()].findIndex((entry) => entry.node.contains(focused)) : -1;
  const owner = [...old.keys()][place];
  const next = new Map();
  for (const item of items) {
    let entry = old.get(item.key);
    if (!entry || entry.sig !== item.sig) entry = { sig: item.sig, node: item.build() };
    item.update?.(entry.node);
    next.set(item.key, entry);
  }
  for (const [key, entry] of old) if (next.get(key) !== entry) entry.node.remove();
  let index = 0;
  for (const { node } of next.values()) {
    if (parent.children[index] !== node) parent.insertBefore(node, parent.children[index] || null);
    index += 1;
  }
  parent.keyedNodes = next;
  if (focused && !focused.isConnected) {
    const node = next.get(owner)?.node;
    const rest = [...next.values()];
    const neighbour = rest[Math.min(place, rest.length - 1)]?.node;
    const view = parent.closest("[data-view]");
    const target = node?.querySelector(`[data-f="${focused.dataset.f}"]`)
      || (node || neighbour)?.querySelector("a, input, button")
      || nextRow(view, parent)
      || (view ? view.querySelector("textarea, h1[tabindex]") : document.querySelector("[data-view] h1[tabindex]"));
    target?.focus({ preventScroll: !node });
  }
}

const live = () => document.getElementById("live");

/** The list is empty now: the first row after it on the page, or the last one before it. */
function nextRow(view, list) {
  const rows = [...(view?.querySelectorAll(".rows > li") || [])].filter((li) => li.checkVisibility());
  const row = rows.find((li) => list.compareDocumentPosition(li) & Node.DOCUMENT_POSITION_FOLLOWING) || rows.at(-1);
  return row?.querySelector("a, input, button");
}

/** Read out by screen readers when they are next idle. */
export function announce(text) {
  live().textContent = "";
  setTimeout(() => (live().textContent = text), 50);
}
