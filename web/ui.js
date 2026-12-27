/* The component library. Each function returns a DOM node or opens one; styles are in css/components.css. */

import { announce, h, icon } from "./dom.js";

export const button = (label, onclick, { kind = "", icon: name, ...props } = {}) =>
  h("button", { type: "button", class: `button ${kind && `button-${kind}`}`.trim(), onclick, ...props },
    name && icon(name), label);

/** A button without visible text. `label` is its name and its tooltip. */
export const iconButton = (name, label, onclick, { keys, ...props } = {}) =>
  h("button", { type: "button", class: "icon-button", "aria-label": label, "data-tip": label, "data-keys": keys, onclick, ...props },
    icon(name));

export const field = (label, input) => h("label", { class: "field" }, h("span", {}, label), input);

export function searchField(label, oninput, { placeholder = label } = {}) {
  const input = h("input", { type: "search", "aria-label": label, placeholder, autocomplete: "off", spellcheck: "false" });
  input.addEventListener("input", () => oninput(input.value.trim()));
  return h("div", { class: "search" }, icon("search"), input);
}

/** `actions` are the buttons at the right of the title. The title takes focus when the page opens. */
export const pageHead = (title, lead, ...actions) => h("header", { class: "page-head" },
  h("div", {}, h("h1", { tabindex: "-1" }, title), lead && h("p", { class: "lead" }, lead)),
  actions.length > 0 && h("div", { class: "actions" }, actions));

/** A titled part of a page. Returns {node, setCount}. */
export function section(title, { action = null, count = false, level = "h2" } = {}, ...children) {
  const number = h("span", { class: "count num" });
  const node = h("section", { class: "section" },
    h("div", { class: "section-head" }, h(level, {}, title, count && number), action), children);
  return { node, setCount: (n) => { number.textContent = n; } };
}

export const empty = (title, text, ...actions) => h("div", { class: "empty" },
  h("h2", {}, title), h("p", {}, text), actions.length > 0 && h("div", { class: "actions" }, actions));

/** Buttons that choose one of a few views. options: {id: label}. Returns {node, set}. */
export function segments(label, options, onchoose) {
  const buttons = Object.entries(options).map(([id, text]) =>
    h("button", { type: "button", "data-id": id, "aria-pressed": "false", onclick: () => onchoose(id) }, text));
  return {
    node: h("div", { class: "segments", role: "group", "aria-label": label }, buttons),
    set(id) { for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.id === id)); },
  };
}

export async function copyText(text, control) {
  let copied = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch { // plain http on another machine has no clipboard API
    const area = h("textarea", { class: "visually-hidden" }, text);
    document.body.append(area);
    area.select();
    copied = document.execCommand("copy");
    area.remove();
    control.focus();
  }
  announce(copied ? "Copied." : "Your browser did not allow copying.");
  if (!copied) return;
  control.querySelector(".icon").replaceWith(icon("check"));
  clearTimeout(control.copyTimer);
  control.copyTimer = setTimeout(() => control.querySelector(".icon").replaceWith(icon("copy")), 1500);
}

/** Say that something worked: shown for a few seconds and read out. Problems use a banner that stays. */
let toastNode = null;
export function toast(text) {
  announce(text);
  toastNode?.remove();
  const node = toastNode = h("div", { class: "toast", "aria-hidden": "true" }, icon("check"), h("span", {}, text));
  document.body.append(node);
  placeToast();
  setTimeout(() => node.classList.add("is-leaving"), 4000);
  setTimeout(() => node.remove(), 4200);
}

/** Over the middle of the page, below any banner. */
export function placeToast() {
  if (!toastNode?.isConnected) return;
  const { top, left, width } = document.getElementById("main").getBoundingClientRect();
  toastNode.style.top = `${top + 8}px`;
  toastNode.style.left = `${left + width / 2}px`;
}

/** Place a floating node beside its anchor, inside the window, and make it grow from that corner. */
function place(node, anchor, gap = 6) {
  const a = anchor.getBoundingClientRect();
  const { offsetWidth: w, offsetHeight: ht } = node;
  const above = a.bottom + gap + ht > innerHeight - 8 && a.top - gap - ht > 8;
  const fromRight = a.left + w > innerWidth - 8;
  const left = fromRight ? a.right - w : a.left;
  node.style.left = `${Math.max(8, Math.min(left, innerWidth - w - 8))}px`;
  node.style.top = `${Math.max(8, above ? a.top - gap - ht : a.bottom + gap)}px`;
  node.style.transformOrigin = `${above ? "bottom" : "top"} ${fromRight ? "right" : "left"}`;
}

let closeOpenMenu = null;
export const closeMenu = () => closeOpenMenu?.();

/** items: {label, icon, onclick, href, download, checked, end}, {heading} or {line: true}. */
export function openMenu(anchor, label, items) {
  if (closeOpenMenu?.anchor === anchor) return closeOpenMenu();
  closeOpenMenu?.();
  const close = (refocus = true) => {
    node.remove();
    anchor.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside, true);
    removeEventListener("resize", dismiss);
    closeOpenMenu = null;
    if (refocus) anchor.focus();
  };
  const dismiss = () => close(false);
  const outside = (event) => { if (!node.contains(event.target) && !anchor.contains(event.target)) close(false); };
  const node = h("div", { class: "popover", role: "menu", "aria-label": label }, items.map((item) => {
    if (item.line) return h("div", { class: "menu-line", role: "separator" });
    if (item.heading) return h("div", { class: "menu-label", role: "presentation" }, item.heading);
    return h(item.href ? "a" : "button", {
      class: "menu-item", tabindex: "-1", type: item.href ? null : "button", href: item.href, download: item.download,
      role: item.checked === undefined ? "menuitem" : "menuitemradio",
      "aria-checked": item.checked === undefined ? null : String(item.checked),
      onclick: () => { close(); item.onclick?.(); },
    }, item.icon && icon(item.icon), item.label,
    item.checked ? h("span", { class: "end" }, icon("check")) : item.end && h("span", { class: "end" }, item.end));
  }));
  node.addEventListener("keydown", (event) => {
    const all = [...node.querySelectorAll(".menu-item")];
    const at = all.indexOf(document.activeElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[event.key];
    if (to !== undefined) all.at(to % all.length).focus();
    else if (event.key === "Escape" || event.key === "Tab") close();
    else return;
    event.preventDefault();
    event.stopPropagation();
  });
  document.body.append(node);
  place(node, anchor);
  anchor.setAttribute("aria-expanded", "true");
  document.addEventListener("pointerdown", outside, true);
  addEventListener("resize", dismiss);
  close.anchor = anchor;
  closeOpenMenu = close;
  node.querySelector(".menu-item").focus();
}

/** A modal dialog. The browser traps focus, closes it on Escape and gives focus back. */
export function openDialog(node, onclose) {
  node.addEventListener("close", () => { node.remove(); onclose?.(); });
  node.addEventListener("click", (event) => { if (event.target === node) node.close(); }); // the backdrop
  document.body.append(node);
  node.showModal();
  return node;
}

/** Ask before something that cannot be undone. Resolves to true or false. */
export const confirmDialog = ({ title, text, action }) => new Promise((resolve) => {
  let answer = false;
  const node = h("dialog", { class: "dialog", "aria-labelledby": "dialog-title", "aria-describedby": "dialog-text" },
    h("h2", { id: "dialog-title" }, title), h("p", { id: "dialog-text" }, text),
    h("div", { class: "actions" },
      button("Keep it", () => node.close(), { autofocus: true }),
      button(action, () => { answer = true; node.close(); }, { kind: "danger" })));
  openDialog(node, () => resolve(answer));
});

/** One tooltip for every [data-tip]. It repeats the control's name, so screen readers don't need it. */
export function startTooltips() {
  let tip = null;
  let timer = null;
  const hide = () => { clearTimeout(timer); tip?.remove(); tip = null; };
  const show = (target) => {
    if (!target.isConnected || !target.checkVisibility()) return;
    tip = h("div", { class: "tip", "aria-hidden": "true" }, target.dataset.tip,
      target.dataset.keys && h("span", {}, target.dataset.keys));
    document.body.append(tip);
    place(tip, target, 8);
  };
  const later = (event, wait) => {
    hide();
    const target = event.target.closest?.("[data-tip]");
    if (target) timer = setTimeout(show, wait, target);
  };
  document.addEventListener("pointerover", (event) => { if (event.pointerType === "mouse") later(event, 450); });
  document.addEventListener("focusin", (event) => { if (event.target.matches(":focus-visible")) later(event, 0); });
  for (const kind of ["pointerdown", "focusout", "keydown", "scroll"]) document.addEventListener(kind, hide, true);
}
