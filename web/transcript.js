/* Draws the conversation from transcriptItems(). */

import { h, icon } from "./dom.js";
import { drawProse, prose } from "./prose.js";
import { currentStep } from "./steps.js";
import { formatDuration, formatWhen } from "./time.js";
import { button, copyText, iconButton } from "./ui.js";

export const FACT_LABELS = {
  name: "Name", home_city: "Home city", workplace: "Workplace", diet: "Diet", language: "Language",
};
export const factLabel = (fact) =>
  FACT_LABELS[fact.attribute] || (fact.topic ? fact.topic[0].toUpperCase() + fact.topic.slice(1) : "Other");

function effectText(effect, timezone) {
  switch (effect.kind) {
    case "reminder_created": return ["bell", `Reminder set: ${effect.title}. ${formatWhen(effect.due_at, timezone)}`];
    case "reminder_changed": return ["bell", `Reminder changed: ${effect.title}. ${formatWhen(effect.due_at, timezone)}`];
    case "reminder_cancelled": return ["close", `Reminder cancelled: ${effect.title}`];
    case "reminder_completed": return ["check", `Reminder done: ${effect.title}`];
    case "memory_saved": return ["bookmark", `Saved to memory: ${factLabel(effect).toLowerCase()}, ${effect.value}`];
    case "memory_forgotten": return ["close", `No longer in memory: ${factLabel(effect).toLowerCase()}`];
    default: return null;
  }
}

function receipts(effects, timezone) {
  const rows = effects.map((e) => effectText(e, timezone)).filter(Boolean);
  if (!rows.length) return null;
  return h("ul", { class: "receipts", "aria-label": "What this reply changed" },
    rows.map(([name, text]) => h("li", {}, icon(name), h("span", {}, text))),
    h("li", {}, [["reminder", "reminders", "Open reminders"], ["memory", "memory", "Open memory"]]
      .filter(([kind]) => effects.some((e) => e.kind.startsWith(kind)))
      .map(([, page, label]) => h("a", { class: "link", href: `#/${page}` }, label))));
}

const placeName = (provider) => (provider === "cloud" ? "Answered in the cloud" : "Answered on this device");

function provenance(m, timezone) {
  if (!m.provider) return null;
  return h("details", { class: "provenance" },
    h("summary", {}, placeName(m.provider)),
    h("dl", { class: "facts" },
      h("dt", {}, "Model"), h("dd", {}, m.model || "Not recorded"),
      h("dt", {}, "Why"), h("dd", {}, m.route_reason || "Not recorded"),
      h("dt", {}, "Took"), h("dd", {}, formatDuration(m.latency_ms)),
      h("dt", {}, "Replied"), h("dd", {}, formatWhen(m.replied_at, timezone)),
      m.reply_private && [h("dt", {}, "Private"), h("dd", {}, "It used something private, so it stays on this device.")]));
}

const privateMark = (text = "Private") => h("span", { class: "mark" }, icon("lock"), text);

/** What became of a message that has no reply of its own. */
function messageNote(m) {
  if (m.reply !== null) return null;
  return {
    replaced: "Replaced by a later message",
    answered: "Interrupted. Answered together with a later message",
    acted: "Interrupted. Answered together with a later message",
    abandoned: "Not answered. YUNO will not act on this",
  }[m.status] || null;
}

/** Which message a repeated button is for, when the button is read without the page around it. */
const about = (label, text) => ({ "aria-label": `${label}: ${text.length > 60 ? `${text.slice(0, 60)}…` : text}` });

function userMessage({ text, isPrivate, note, action, at }) {
  const copy = iconButton("copy", "Copy message", () => copyText(text, copy), { class: "icon-button copy-message", ...about("Copy message", text) });
  return h("li", { class: "turn turn-user", "data-at": at },
    h("div", { class: "message", "data-testid": "message" },
      h("span", { class: "visually-hidden" }, "You said: "),
      text),
    (isPrivate || note) && h("div", { class: "note" }, isPrivate && privateMark(), note, action), copy);
}

/** @returns items for keyed() */
export function transcriptNodes(items, { timezone, onRetry, onDiscard, onResend, onDrop, onReuse, waiting }) {
  return items.map((item) => {
    const m = item.message;
    switch (item.type) {
      case "message": {
        const note = messageNote(m);
        return {
          key: item.key,
          sig: JSON.stringify([note, m.is_private]),
          build: () => userMessage({
            text: m.text, isPrivate: m.is_private, note, at: m.id,
            action: m.status === "abandoned" && h("button", { type: "button", class: "link", ...about("Ask again", m.text), onclick: () => onReuse(m.text) }, "Ask again"),
          }),
        };
      }
      case "outgoing": {
        const failed = m.status === "failed";
        const isPrivate = m.privacy === "private" || m.is_private;
        return {
          key: item.key,
          sig: JSON.stringify([m.status, m.error, isPrivate]),
          build: () => {
            const node = userMessage({ text: m.text, isPrivate, note: m.status === "sending" ? "Sending" : null });
            if (failed) node.append(h("div", { class: "problem", role: "alert" },
              h("p", {}, `Not sent. ${m.error}`),
              h("div", { class: "actions" },
                button("Retry", () => onResend(m), { icon: "retry", ...about("Retry", m.text) }),
                button("Discard", () => onDrop(m), { kind: "quiet", ...about("Discard", m.text) }))));
            return node;
          },
        };
      }
      case "reply":
        return {
          key: item.key,
          sig: JSON.stringify(["done", m.reply, m.effects, m.reply_private, timezone]),
          build: () => {
            const copy = iconButton("copy", "Copy reply", () => copyText(m.reply, copy), about("Copy reply", m.reply));
            return h("li", { class: "turn turn-reply", "data-testid": "reply", "data-at": m.generation_id },
              h("span", { class: "visually-hidden" }, "YUNO replied: "),
              prose(m.reply),
              receipts(m.effects, timezone),
              h("div", { class: "note reply-foot" }, copy, m.reply_private && privateMark(), provenance(m, timezone)));
          },
        };
      case "active":
      case "finished": {
        const { reply } = item;
        return {
          key: item.key,
          sig: "streaming",
          build: () => h("li", { class: "turn turn-reply turn-live", "data-testid": "reply" },
            h("div", { class: "prose" }),
            h("p", { class: "live-line" }, h("span", { class: "dot dot-live" }), h("span", {}), h("span", { class: "waited num" }))),
          update: (node) => {
            const [text, line] = node.children;
            drawProse(text, reply.text);
            line.hidden = item.type === "finished";
            const status = line.hidden ? "" : currentStep(reply);
            if (line.children[1].textContent !== status) line.children[1].textContent = status;
          },
        };
      }
      case "interrupted": {
        const { reply } = item;
        return {
          key: item.key,
          sig: reply.kind,
          build: () => h("li", { class: "turn turn-interrupted", "data-testid": "interrupted-reply" },
            prose(reply.text),
            h("p", { class: "note" }, icon(reply.kind === "stopped" ? "stop" : "redirect"),
              reply.kind === "stopped" ? "You stopped this reply" : "Interrupted by your next message")),
        };
      }
      case "unanswered":
        return {
          key: item.key,
          sig: JSON.stringify([item.count, item.error, waiting]),
          build: () => h("li", { class: "turn problem" },
            h("p", {}, item.error || (item.count > 1
              ? `${item.count} messages have no answer yet.` : "This message has no answer yet.")),
            h("div", { class: "actions" },
              button("Retry", onRetry, { icon: "retry", "data-f": "retry", disabled: waiting }),
              button("Discard", onDiscard, { kind: "quiet", disabled: waiting }))),
        };
    }
  });
}
