import assert from "node:assert/strict";
import test from "node:test";

import { blocks, inline, listItems } from "../markdown.js";

const types = (text) => blocks(text).map((b) => b.type);

test("blocks are recognised", () => {
  assert.deepEqual(types("# Title\n\nOne\ntwo\n\n- a\n- b\n\n> said\n\n---\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = 1\n```"),
    ["heading", "paragraph", "list", "quote", "rule", "table", "code"]);
});

test("code keeps its text exactly, also while its fence is still open", () => {
  const [done] = blocks("```js\nif (a < b) **x**\n\n  y\n```\n");
  assert.deepEqual([done.language, done.text], ["js", "if (a < b) **x**\n\n  y"]);
  const [open] = blocks("```js\nlet a");
  assert.deepEqual([open.type, open.text], ["code", "let a"]);
});

test("a list keeps nested and continued lines, and ends at normal text", () => {
  const [list, after] = blocks("1. one\n   more\n   - inner\n2. two\n\nAfter");
  assert.equal(after.text, "After");
  const items = listItems(list.lines);
  assert.deepEqual(items.map((i) => [i.ordered, i.text, i.rest.length]), [[true, "one", 2], [true, "two", 0]]);
});

test("a streaming reply changes only its last block", () => {
  const before = blocks("First.\n\nSecond pa");
  const after = blocks("First.\n\nSecond part");
  assert.equal(before[0].source, after[0].source);
  assert.notEqual(before[1].source, after[1].source);
});

test("inline marks", () => {
  assert.deepEqual(inline("a **b** `c*d*` _e_ ~~f~~"), [
    "a ", { type: "strong", text: "b" }, " ", { type: "code", text: "c*d*" }, " ", { type: "em", text: "e" }, " ", { type: "del", text: "f" }]);
  assert.deepEqual(inline("snake_case_name and 2*3*4"), ["snake_case_name and 2*3*4"]);
});

test("only web and mail links become links", () => {
  assert.equal(inline("[x](https://a.example/b)")[0].href, "https://a.example/b");
  assert.deepEqual(inline("see https://a.example/b."), ["see ", { type: "a", text: "https://a.example/b", href: "https://a.example/b" }, "."]);
  for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert", "data:text/html,x", "//evil.example", "file:///etc"])
    assert.ok(inline(`[x](${bad})`).every((p) => typeof p === "string"), bad);
});

test("nothing the reader wrote is lost", () => {
  for (const text of ["**", "`", "[a](", "* ", "|a|", "> ", "1.", "#", "<b>x</b>", "a ** b ** c"])
    assert.equal(blocks(text).map((b) => b.source).join("\n"), text);
});

test("hostile input stays fast", () => {
  const began = performance.now();
  for (const piece of ["*", "_", "[", "`", "> ", "[a](", "**a", "https://", "| ", "- ", "#", " ", "~~", "1. "])
    for (const block of blocks(piece.repeat(8000 / piece.length))) inline(block.text || "");
  assert.ok(performance.now() - began < 1500);
});

test("a callout is a quote that names its kind; other brackets stay a quote", () => {
  const [callout] = blocks("> [!Warning]\n> Save first.");
  assert.deepEqual([callout.type, callout.kind, callout.text], ["callout", "warning", "Save first."]);
  const [quote] = blocks("> [!PARTY]\n> Hello");
  assert.deepEqual([quote.type, quote.text], ["quote", "[!PARTY]\nHello"]);
});
