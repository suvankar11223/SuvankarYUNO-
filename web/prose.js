/* Draws Markdown blocks as DOM nodes. The parser is in markdown.js. */

import { h, icon, keyed } from "./dom.js";
import { blocks, inline, listItems } from "./markdown.js";
import { copyText } from "./ui.js";

function words(text) {
  return inline(text).map((part) => {
    if (typeof part === "string") return part;
    if (part.type === "a") return h("a", { href: part.href, target: "_blank", rel: "noopener noreferrer" }, part.text);
    return h(part.type, {}, part.type === "code" ? part.text : words(part.text));
  });
}

function list(lines) {
  const items = listItems(lines);
  const { ordered, start } = items[0];
  return h(ordered ? "ol" : "ul", { start: ordered && start !== 1 ? start : null }, items.map(({ text, rest }) => {
    const pad = Math.min(...rest.filter((l) => l.trim()).map((l) => l.search(/\S/)));
    return h("li", {}, words(text), rest.some((l) => l.trim()) && blocks(rest.map((l) => l.slice(pad)).join("\n")).map(draw));
  }));
}

function code({ language, text }) {
  const copy = h("button", { type: "button", class: "icon-button", "aria-label": "Copy code", "data-tip": "Copy code", onclick: () => copyText(text, copy) }, icon("copy"));
  return h("figure", { class: "code" }, h("figcaption", {}, language || "Code", copy),
    h("pre", { tabindex: "0", role: "group", "aria-label": `${language || "Code"} sample` }, h("code", {}, text)));
}

function draw(block) {
  switch (block.type) {
    case "code": return code(block);
    case "heading": return h(`h${Math.min(block.level + 1, 4)}`, {}, words(block.text)); // the page has its own h1
    case "rule": return h("hr", {});
    case "quote": return h("blockquote", {}, blocks(block.text).map(draw));
    case "callout": return h("div", { class: `callout callout-${block.kind}`, role: "note" },
      h("p", { class: "callout-name" }, block.kind[0].toUpperCase() + block.kind.slice(1)), blocks(block.text).map(draw));
    case "list": return list(block.lines);
    case "table": return h("div", { class: "table", tabindex: "0", role: "group", "aria-label": "Table" }, h("table", {},
      h("thead", {}, h("tr", {}, block.rows[0].map((c) => h("th", { scope: "col" }, words(c))))),
      h("tbody", {}, block.rows.slice(1).map((row) => h("tr", {}, row.map((c) => h("td", {}, words(c))))))));
    default: return h("p", {}, block.text.split("\n").flatMap((line, n) => [n > 0 && h("br", {}), words(line)].flat()));
  }
}

/** Fill `node` with `text`. Called for every streamed piece: only blocks that changed are rebuilt. */
export function drawProse(node, text) {
  if (node.proseText === text) return;
  node.proseText = text;
  keyed(node, blocks(text).map((block, n) => ({ key: n, sig: block.source, build: () => draw(block) })));
}

export function prose(text) {
  const node = h("div", { class: "prose" });
  drawProse(node, text);
  return node;
}
