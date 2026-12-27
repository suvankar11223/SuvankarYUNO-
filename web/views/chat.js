/* One conversation: a reading column, and the composer under it. */

import { createComposer } from "../composer.js";
import { h, keyed } from "../dom.js";
import { readDraft, saveDraft } from "../drafts.js";
import { conversationOf, transcriptItems } from "../reducer.js";
import { waitedFor } from "../steps.js";
import { transcriptNodes } from "../transcript.js";
import { iconButton } from "../ui.js";
import { starters } from "./home.js";

export function chatView({ state, dispatch, send, stop, settle, isWaiting }) {
  let pinned = true; // the reader is at the end, so follow new text
  let drafting = null; // the conversation whose draft is in the box
  const composer = createComposer({
    onSend: (text, privacy) => { pinned = true; return send(text, privacy); },
    onStop: () => { stop(); composer.input.focus(); },
    onChange: (draft) => { if (drafting) saveDraft(drafting, draft); },
  });
  const transcript = h("ol", { class: "transcript", "aria-label": "Conversation" });
  const skeleton = h("div", {}, h("p", { class: "visually-hidden" }, "Loading the conversation"),
    h("div", { class: "ghost ghost-block" }), h("div", { class: "ghost" }), h("div", { class: "ghost" }), h("div", { class: "ghost ghost-short" }));
  const welcome = h("section", { class: "page-head" }, h("div", {},
    h("h2", {}, "Ask, plan, or set a reminder"),
    h("p", { class: "lead" }, "You can change your mind while YUNO is replying. Send another message and it drops the old reply and follows the new one.")));
  const examples = starters(composer.fill);
  const scroller = h("div", { class: "scroller scrolls", tabindex: "-1" }, h("div", { class: "column" }, skeleton, welcome, examples, transcript));
  const jump = iconButton("down", "Go to the latest message", () => { pinned = true; follow(); composer.input.focus(); }, { class: "icon-button jump", hidden: true });
  const title = h("h1", { class: "visually-hidden", tabindex: "-1" });
  const node = h("div", { class: "chat" }, title, scroller,
    h("div", { class: "dock" }, jump, composer.node));

  const atEnd = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 60;
  function follow() {
    if (pinned) scroller.scrollTop = scroller.scrollHeight;
    jump.hidden = pinned || atEnd();
  }
  scroller.addEventListener("scroll", () => { pinned = atEnd(); jump.hidden = pinned; }, { passive: true });
  new ResizeObserver(follow).observe(scroller);

  /** Counts the seconds of a running reply, and only then. */
  let clock = null;
  function tick() {
    const { active, run } = conversationOf(state());
    const line = transcript.querySelector(".live-line:not([hidden]) .waited");
    if (line) line.textContent = waitedFor(active, run);
    const running = Boolean(active) && node.isConnected;
    if (running) clock ??= setInterval(tick, 1000);
    else { clearInterval(clock); clock = null; }
  }

  function draw() {
    const s = state();
    const c = conversationOf(s);
    if (drafting !== s.current) {
      drafting = s.current;
      composer.load(readDraft(drafting));
    }
    title.textContent = s.list.find((x) => x.id === s.current)?.title || "New conversation";
    const items = transcriptItems(c);
    skeleton.hidden = c.loaded || items.length > 0;
    welcome.hidden = examples.hidden = !c.loaded || items.length > 0;
    transcript.hidden = !items.length;
    keyed(transcript, transcriptNodes(items, {
      timezone: s.settings.timezone,
      waiting: isWaiting(),
      onRetry: () => settle("No new attempt was started.", "/api/retry"),
      onDiscard: () => settle("Nothing was discarded.", "/api/discard"),
      onResend: (m) => send(m.text, m.privacy, m.client_message_id),
      onDrop: (m) => dispatch({ type: "send.dropped", conversation_id: s.current, client_message_id: m.client_message_id }),
      onReuse: composer.fill,
    }));
    composer.draw(Boolean(c.active));
    tick();
    follow();
  }

  /** Where the reader is, and how to put them back there, at the end, or at one message or reply. */
  const place = () => (pinned ? null : scroller.scrollTop);
  function arrive(top, at) {
    const found = at && transcript.querySelector(`[data-at="${at}"]`);
    for (const li of transcript.querySelectorAll(".is-found")) li.classList.remove("is-found");
    found?.classList.add("is-found");
    pinned = !found && top == null;
    if (found) found.scrollIntoView({ block: "start" });
    else if (!pinned) scroller.scrollTop = top;
    follow();
  }
  return { node, draw, composer, focus: () => composer.input.focus(), place, arrive };
}
