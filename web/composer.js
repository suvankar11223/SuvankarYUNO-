/* The message box, used on the home page and in a conversation. */

import { h, icon } from "./dom.js";

/** onSend(text, privacy) may return a promise of false: then the text comes back into the box. */
export function createComposer({ onSend, onStop, onChange }) {
  const input = h("textarea", { rows: "1", "aria-label": "Message YUNO", placeholder: "Message YUNO", maxlength: "8000", enterkeyhint: "send" });
  const lock = h("button", {
    type: "button", class: "button button-quiet toggle", "aria-pressed": "false",
    "data-tip": "Keep the next messages on this device", onclick: () => { setPrivate(!isPrivate()); input.focus(); },
  }, icon("lock"), "Private");
  const hint = h("p", { class: "hint", id: `hint-${Math.random().toString(36).slice(2)}` });
  const stop = h("button", { type: "button", class: "button", onclick: onStop, hidden: true }, icon("stop"), "Stop");
  const submit = h("button", { type: "submit", class: "button button-primary", "aria-describedby": hint.id }, icon("send"), "Send");
  input.setAttribute("aria-describedby", hint.id);
  const node = h("form", { class: "composer" }, input, h("div", { class: "composer-row" }, lock, hint, stop, submit));

  const changed = () => onChange({ text: input.value, isPrivate: isPrivate() });
  const isPrivate = () => lock.getAttribute("aria-pressed") === "true";
  let drawn = null;
  let busy = false;

  function draw(nowBusy = busy) {
    busy = nowBusy;
    const look = `${busy}${isPrivate()}`;
    if (look === drawn) return;
    drawn = look;
    const [text, keys] = busy
      ? ["Sending now redirects this reply.", " Escape stops it."]
      : isPrivate() ? ["Stays on this device.", ""] : ["", "Enter to send, Shift+Enter for a new line"];
    hint.replaceChildren(text, h("span", { class: "keys" }, keys));
    hint.classList.toggle("is-quiet", !text);
    node.classList.toggle("is-busy", busy);
    stop.hidden = !busy;
    submit.querySelector(".icon").replaceWith(icon(busy ? "redirect" : "send"));
  }

  function resize() {
    if (!input.isConnected) return; // it has no height yet; the page resizes it when it opens
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`; // CSS caps it
  }

  function setPrivate(on) {
    lock.setAttribute("aria-pressed", String(on));
    draw();
    changed();
  }

  /** Put text in the box without losing what is already there. */
  function fill(text) {
    if (!input.value.trim()) input.value = text;
    else if (!input.value.trimEnd().endsWith(text)) input.value = `${input.value.trimEnd()}\n${text}`;
    resize();
    changed();
    input.focus();
  }

  /** Show another draft in place of this one. */
  function load(draft) {
    input.value = draft.text;
    lock.setAttribute("aria-pressed", String(draft.isPrivate));
    resize();
    draw();
  }

  node.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return input.focus();
    input.value = "";
    resize();
    changed();
    input.focus();
    if ((await onSend(text, isPrivate() ? "private" : "auto")) === false) fill(text);
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      node.requestSubmit();
    } else if (event.key === "Escape" && busy) onStop();
  });
  input.addEventListener("input", () => { resize(); changed(); });
  draw();
  return { node, input, draw, fill, load, resize, isPrivate, setPrivate };
}
