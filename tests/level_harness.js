"use strict";
// Runs the difficulty mark from prepgap/static/app.js under node: the block
// between "// level:begin" and "// level:end", with a stand-in for the page's
// el() that records what would be built. Started by tests/test_levels.py, which
// reads the one JSON line this prints: [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const from = source.indexOf("// level:begin"), to = source.indexOf("// level:end");
assert.ok(from >= 0 && to > from, "app.js has no level:begin / level:end block");
const el = (tag, attrs, ...kids) => ({tag, attrs, kids});
const {levelMark, LEVEL_CLASS} = new Function("el", `"use strict";\n${source.slice(from, to)}\nreturn {levelMark, LEVEL_CLASS};`)(el);

const cases = [
  ["each of the three difficulties gets its own class and keeps its word", () => {
    for (const [word, cls] of [["Easy", "lvl-easy"], ["Medium", "lvl-medium"], ["Hard", "lvl-hard"]]) {
      assert.deepEqual(levelMark(word), {tag: "span", attrs: {class: "lvl " + cls}, kids: [word]});
      assert.deepEqual(levelMark(word, true), {tag: "span", attrs: {class: "tag lvl " + cls}, kids: [word]});
    }
    assert.deepEqual(Object.keys(LEVEL_CLASS), ["Easy", "Medium", "Hard"]);
  }],
  ["the word is always the text, never only a colour", () => {
    for (const word of ["Easy", "Medium", "Hard", "Unrated", "easy"]) assert.deepEqual(levelMark(word, true).kids, [word]);
  }],
  ["an unknown difficulty is shown as it is, in the neutral tag", () => {
    for (const word of ["Unrated", "easy", "HARD", "Mediumish", "constructor", "toString", "__proto__", "3"]) {
      assert.deepEqual(levelMark(word, true), {tag: "span", attrs: {class: "tag lvl"}, kids: [word]}, word);
      assert.deepEqual(levelMark(word), {tag: "span", attrs: {class: "lvl"}, kids: [word]}, word);
    }
  }],
  ["spaces around the word do not lose the colour", () => {
    assert.equal(levelMark(" Hard ").attrs.class, "lvl lvl-hard");
    assert.deepEqual(levelMark(" Hard ").kids, ["Hard"]);
  }],
  ["a missing difficulty draws nothing", () => {
    for (const none of [undefined, null, "", "   "]) assert.equal(levelMark(none, true), null);
  }],
  ["a value that is not text is written out as text, in the neutral tag", () => {
    assert.deepEqual(levelMark(2, true), {tag: "span", attrs: {class: "tag lvl"}, kids: ["2"]});
  }],
];

const results = [];
for (const [name, run] of cases) {
  try { run(); results.push({name, ok: true}); }
  catch (e) { results.push({name, ok: false, error: String(e && e.message || e)}); }
}
process.stdout.write(JSON.stringify(results) + "\n");
