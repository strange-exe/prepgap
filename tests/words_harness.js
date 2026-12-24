"use strict";
// Runs the sentence builders of prepgap/static/app.js under node. app.js as a
// whole needs a page, so only the block between its "// words:begin" and
// "// words:end" lines is taken: pure functions that turn counts into text.
// Started by tests/test_wording.py, which reads the one JSON line this prints:
// [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const from = source.indexOf("// words:begin"), to = source.indexOf("// words:end");
assert.ok(from >= 0 && to > from, "app.js has no words:begin / words:end block");
const NAMES = ["plural", "findingTail", "covCaption", "moreToTarget", "restOutside", "notInThisPaste", "fixLine", "RAISE"];
const w = new Function(`"use strict";\n${source.slice(from, to)}\nreturn {${NAMES.join(", ")}};`)();

const cap = over => w.covCaption(Object.assign({covered: 209, total: 348, percent: 60, zero: 8, topics: 21, absent: 8, short: 4, met: 9}, over));
const cases = [
  ["the headline keeps the noun plural after N of M", () => {
    assert.equal("1 of 21" + w.findingTail(1, true), "1 of 21 goal topics has nothing counted yet.");
    assert.equal("2 of 21" + w.findingTail(2, true), "2 of 21 goal topics have nothing counted yet.");
    assert.equal("1 of 21" + w.findingTail(1, false), "1 of 21 goal topics is still under target.");
    assert.equal("2 of 21" + w.findingTail(2, false), "2 of 21 goal topics are still under target.");
  }],
  ["the chart caption: several of each", () => {
    assert.equal(cap({}), "209 of 348 target problems are covered, 60 percent. 139 are missing. "
      + "8 of 21 topics have nothing counted, 8 of them because they are not in your paste; 4 are under target; 9 have met their target.");
  }],
  ["the chart caption: one of each", () => {
    assert.equal(cap({covered: 347, percent: 99, zero: 1, absent: 1, short: 1, met: 1}), "347 of 348 target problems are covered, 99 percent. 1 is missing. "
      + "1 of 21 topics has nothing counted, because it is not in your paste; 1 is under target; 1 has met its target.");
  }],
  ["the chart caption: one absent topic among several, and none", () => {
    assert.match(cap({zero: 3, absent: 1}), /3 of 21 topics have nothing counted, 1 of them because it is not in your paste;/);
    assert.match(cap({zero: 2, absent: 0}), /2 of 21 topics have nothing counted; 4 are under target/);
    assert.match(cap({zero: 0, absent: 0, short: 0}), /0 of 21 topics have nothing counted; 0 are under target/);
    assert.match(cap({covered: 1, percent: 0}), /^1 of 348 target problems is covered, 0 percent\. 347 are missing\./);
  }],
  ["what is left to a target", () => {
    assert.equal(w.moreToTarget(14, 15, 1), "You have 14 of 15: 1 more reaches the target.");
    assert.equal(w.moreToTarget(17, 30, 13), "You have 17 of 30: 13 more reach the target.");
  }],
  ["the rest of the topics outside the goal", () => {
    assert.equal(w.restOutside(1, 4), "And 1 more topic with 4 solved. ");
    assert.equal(w.restOutside(2, 5), "And 2 more topics with 5 solved between them. ");
  }],
  ["a day whose counts missed goal topics, whether they were imported or pasted", () => {
    assert.equal(w.notInThisPaste(1), "1 goal topic was missing from what was saved that day and counts as 0.");
    assert.equal(w.notInThisPaste(2), "2 goal topics were missing from what was saved that day and count as 0.");
  }],
  ["after an import an absent topic is one LeetCode did not list, not one missing from a paste", () => {
    const base = {covered: 209, total: 348, percent: 60, topics: 21, short: 4, met: 9, imported: true};
    const many = w.covCaption(Object.assign({zero: 8, absent: 8}, base));
    assert.match(many, /8 of 21 topics have nothing counted, 8 of them because LeetCode did not list them;/);
    assert.match(w.covCaption(Object.assign({zero: 1, absent: 1}, base)), /1 of 21 topics has nothing counted, because LeetCode did not list it;/);
    assert.match(w.covCaption(Object.assign({zero: 3, absent: 1}, base)), /3 of 21 topics have nothing counted, 1 of them because LeetCode did not list it;/);
    assert.match(w.covCaption(Object.assign({zero: 3, absent: 0}, base)), /3 of 21 topics have nothing counted; 4 are under target/);
    for (const c of [{zero: 8, absent: 8}, {zero: 1, absent: 1}, {zero: 3, absent: 1}]) assert.doesNotMatch(w.covCaption(Object.assign(c, base)), /paste/);
  }],
  ["the short reason in Focus says when a zero is a topic that was not listed", () => {
    const one = {single: true, weight: 5, solved: 0, target: 15, left: 15, absent: 0, where: "not listed by LeetCode"};
    assert.equal(w.fixLine(one), "Weight 5 of 5, nothing counted.");
    assert.equal(w.fixLine(Object.assign({}, one, {absent: 1})), "Weight 5 of 5, nothing counted. Not listed by LeetCode, so it is counted as 0.");
    assert.equal(w.fixLine(Object.assign({}, one, {absent: 1, where: "not in your paste"})), "Weight 5 of 5, nothing counted. Not in your paste, so it is counted as 0.");
    assert.equal(w.fixLine(Object.assign({}, one, {solved: 11, left: 19})), "Weight 5 of 5, 19 missing.");
    const slot = {single: false, weight: 5, solved: 12, target: 80, left: 20, absent: 0, where: "not listed by LeetCode"};
    assert.equal(w.fixLine(slot), "12 of 80 counted.");
    assert.equal(w.fixLine(Object.assign({}, slot, {solved: 0})), "Nothing counted yet.");
    assert.equal(w.fixLine(Object.assign({}, slot, {absent: 1})), "12 of 80 counted. 1 topic is not listed by LeetCode, counted as 0.");
    assert.equal(w.fixLine(Object.assign({}, slot, {absent: 3, where: "not in your paste"})), "12 of 80 counted. 3 topics are not in your paste, counted as 0.");
  }],
  ["the way to see more names what works", () => {
    assert.match(w.RAISE, /raise a target or add company topics/);
    assert.doesNotMatch(w.RAISE, /weeks/);   // more weeks change no target above 8 weeks
  }],
];

const out = [];
for (const [name, run] of cases) {
  try { run(); out.push({name, ok: true}); }
  catch (e) { out.push({name, ok: false, error: String(e && e.message || e)}); }
}
console.log(JSON.stringify(out));
