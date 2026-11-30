"use strict";
// Snapshot-style checks of the renderer's contract (06 §C.1 step 5); run with `npm test`.
const test = require("node:test");
const assert = require("node:assert/strict");
const { render } = require("./index.js");

test("renders a fraction to KaTeX HTML with MathML", () => {
  const out = render({ id: "a", tex: "\\frac{1}{2}" });
  assert.equal(out.error, undefined);
  assert.match(out.html, /class="katex"/);
  assert.match(out.html, /<math/);
  assert.match(out.html, /class="mfrac"/);
});

test("Bangla digits and text pass through", () => {
  const out = render({ id: "b", tex: "x = ১২" });
  assert.match(out.html, /১/);
});

test("invalid TeX reports an error and still draws the source", () => {
  const out = render({ id: "c", tex: "\\frac{1" });
  assert.ok(out.error.length > 0);
  assert.match(out.html, /katex-error/);
});

test("trust is off: \\href and \\htmlClass are not honoured", () => {
  for (const tex of ["\\href{javascript:alert(1)}{x}", "\\htmlClass{evil}{x}"]) {
    const out = render({ id: "d", tex });
    assert.doesNotMatch(out.html, /<a |href=/); // the source stays text in <annotation>
    assert.doesNotMatch(out.html, /class="evil"/);
  }
});

test("bad input is an error, not a crash", () => {
  assert.equal(render({ tex: "x" }).error, "each line needs a string id and tex");
  assert.match(render({ id: "e", tex: "x".repeat(5001) }).error, /longer than/);
  assert.match(render({ id: "f", tex: "\\def\\a{\\a\\a}\\a" }).error, /expan|Too many/i);
});
