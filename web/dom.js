/* Small DOM helpers. Text always goes in as text nodes. */

const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  list: "M4 6h12M4 10h12M4 14h8",
  compose: "M10 4.5H5.5a1.5 1.5 0 0 0-1.5 1.5v8.5a1.5 1.5 0 0 0 1.5 1.5H14a1.5 1.5 0 0 0 1.5-1.5V10M9 11l7-7",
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

    Controls that are rebuilt while focused hand the focus to their successor with the same data-f. */
export function keyed(parent, items) {
  const old = parent.keyedNodes || new Map();
  const focused = parent.contains(document.activeElement) ? document.activeElement : null;
  const owner = focused && [...old].find(([, entry]) => entry.node.contains(focused))?.[0];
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
    const successor = node?.querySelector(`[data-f="${focused.dataset.f}"]`) || node?.querySelector("input, button");
    if (successor) successor.focus();
    else document.querySelector(parent.closest("#panel") ? "#panel-title" : "#prompt").focus();
  }
}

const live = () => document.getElementById("live");

/** Read out by screen readers when they are next idle. */
export function announce(text) {
  live().textContent = "";
  setTimeout(() => (live().textContent = text), 50);
}
