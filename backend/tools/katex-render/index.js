#!/usr/bin/env node
// KaTeX batch renderer (06 §C.1 step 5, §C.3). One JSON object per stdin line:
//   {"id": "...", "tex": "\\frac{1}{2}", "display": false}
// and one per stdout line, in the same order:
//   {"id": "...", "html": "<span class=\"katex\">…</span>"}            on success
//   {"id": "...", "html": "<span class=\"katex-error\">…", "error": "…"} on a TeX error
// Options are fixed: trust false (no \href, \url, \includegraphics, \htmlClass…), strict
// "warn" (warnings go to stderr), and limits on macro expansion and sizes. A TeX error is
// found with throwOnError true, then drawn again with throwOnError false, so the editor
// still sees the source in the error colour. Bangla digits and text pass through unchanged.
"use strict";

const readline = require("node:readline");
const katex = require("katex");

const MAX_TEX = 5000;
const BASE = Object.freeze({
  trust: false,
  strict: "warn",
  output: "htmlAndMathml",
  maxExpand: 1000,
  maxSize: 20,
  throwOnError: true,
});

function render(item) {
  const id = item && typeof item.id === "string" ? item.id : null;
  if (id === null || typeof item.tex !== "string") {
    return { id, html: "", error: "each line needs a string id and tex" };
  }
  if (item.tex.length > MAX_TEX) {
    return { id, html: "", error: `tex longer than ${MAX_TEX} characters` };
  }
  const options = { ...BASE, displayMode: item.display === true };
  try {
    return { id, html: katex.renderToString(item.tex, options) };
  } catch (err) {
    const message = err instanceof katex.ParseError ? err.message : String(err);
    let html = "";
    try {
      html = katex.renderToString(item.tex, { ...options, throwOnError: false });
    } catch (_) {
      html = "";
    }
    return { id, html, error: message };
  }
}

function main() {
  const lines = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  lines.on("line", (line) => {
    if (line.trim() === "") return;
    let out;
    try {
      out = render(JSON.parse(line));
    } catch (err) {
      out = { id: null, html: "", error: `bad JSON line: ${err.message}` };
    }
    process.stdout.write(JSON.stringify(out) + "\n");
  });
}

if (require.main === module) {
  main();
}

module.exports = { render, BASE, MAX_TEX };
