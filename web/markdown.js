/* A small Markdown subset, turned into DOM nodes. Text only ever becomes text nodes, never HTML, so a
   reply cannot inject markup. Links open http, https and mailto addresses only. */

const FENCE = /^ {0,3}(```+|~~~+)\s*([\w+#.-]*)[^`]*$/;
const HEADING = /^ {0,3}(#{1,6})\s+(.*?)\s*#*$/;
const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/;
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const QUOTE = /^ {0,3}>\s?(.*)$/;
const CALLOUT = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*$/i;
const ROW = /^\s*\|.*\|\s*$/;
const DIVIDER = /^\s*\|(?:\s*:?-+:?\s*\|)+\s*$/;

const starts = (line) => FENCE.test(line) || HEADING.test(line) || RULE.test(line) || ITEM.test(line) || QUOTE.test(line);

/** Top-level blocks. `source` identifies a block, so a streaming reply redraws only its last one. */
export function blocks(text) {
  const lines = text.replaceAll("\r\n", "\n").split("\n");
  const found = [];
  let i = 0;
  const take = (block, from) => found.push({ ...block, source: lines.slice(from, i).join("\n") });
  while (i < lines.length) {
    const from = i;
    const line = lines[i];
    let match;
    if (!line.trim()) { i += 1; continue; }
    if ((match = FENCE.exec(line))) {
      const [, fence, language] = match;
      const code = [];
      for (i += 1; i < lines.length && !lines[i].trim().startsWith(fence); i += 1) code.push(lines[i]);
      i += 1;
      take({ type: "code", language, text: code.join("\n") }, from);
    } else if ((match = HEADING.exec(line))) {
      i += 1;
      take({ type: "heading", level: match[1].length, text: match[2] }, from);
    } else if (RULE.test(line)) {
      i += 1;
      take({ type: "rule" }, from);
    } else if (QUOTE.test(line)) {
      const inner = [];
      for (; i < lines.length && (match = QUOTE.exec(lines[i])); i += 1) inner.push(match[1]);
      const kind = CALLOUT.exec(inner[0])?.[1].toLowerCase();
      if (kind) inner.shift();
      take({ type: kind ? "callout" : "quote", kind, text: inner.join("\n").replace(/^(?:\s*>){3,}/gm, "") }, from);
    } else if (ITEM.test(line)) {
      // Everything indented below an item belongs to it. A blank line ends the list unless it goes on after it.
      for (; i < lines.length; i += 1) {
        if (lines[i].trim()) {
          if (i > from && !ITEM.test(lines[i]) && !/^\s{2,}/.test(lines[i])) break;
        } else if (!(i + 1 < lines.length && (ITEM.test(lines[i + 1]) || /^\s{2,}\S/.test(lines[i + 1])))) break;
      }
      take({ type: "list", lines: lines.slice(from, i) }, from);
    } else if (ROW.test(line) && DIVIDER.test(lines[i + 1] || "")) {
      for (; i < lines.length && ROW.test(lines[i]); i += 1);
      take({ type: "table", rows: lines.slice(from, i).filter((_, n) => n !== 1).map(cells) }, from);
    } else {
      for (i += 1; i < lines.length && lines[i].trim() && !starts(lines[i]); i += 1);
      take({ type: "paragraph", text: lines.slice(from, i).join("\n") }, from);
    }
  }
  return found;
}

const cells = (row) => row.trim().slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim().replaceAll("\\|", "|"));

/** Items of a list: {text, ordered, start, children lines}. */
export function listItems(lines) {
  const indent = ITEM.exec(lines[0])[1].length;
  const items = [];
  for (const line of lines) {
    const match = ITEM.exec(line);
    if (match && match[1].length <= indent + 1) {
      items.push({ ordered: /\d/.test(match[2]), start: parseInt(match[2], 10) || 1, text: match[3], rest: [] });
    } else if (items.length) items.at(-1).rest.push(line);
  }
  return items;
}

// Each alternative stops at the first possible end, so long hostile input stays linear.
const INLINE = /(`+)([^`]+)\1(?!`)|\*\*([^*\n]+)\*\*|__([^_\n]+)__|~~([^~\n]+)~~|(?<![\w*])\*([^*\s][^*\n]*)\*(?![\w*])|(?<![\w_])_([^_\s][^_\n]*)_(?![\w_])|\[([^\][\n]+)\]\(([^()\s]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

/** Inline parts: strings and {type, text, href}. */
export function inline(text) {
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    let part = null;
    if (m[2] !== undefined) part = { type: "code", text: m[2] };
    else if (m[3] ?? m[4]) part = { type: "strong", text: m[3] ?? m[4] };
    else if (m[5]) part = { type: "del", text: m[5] };
    else if (m[6] ?? m[7]) part = { type: "em", text: m[6] ?? m[7] };
    else if (m[8] && /^(https?:\/\/|mailto:)/i.test(m[9])) part = { type: "a", text: m[8], href: m[9] };
    else if (m[10]) part = { type: "a", text: m[10], href: m[10] };
    if (!part) continue; // a link with another scheme stays as it was written
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(part);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}
