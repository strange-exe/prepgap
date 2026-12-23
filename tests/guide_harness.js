"use strict";
// Runs the paste guide's rules from prepgap/static/app.js under node: the block
// between "// guide:begin" and "// guide:end" (pure functions, no page).
// Started by tests/test_guide.py, which reads the one JSON line this prints:
// [{"name": ..., "ok": true|false, "error": "..."}].
// A network call from that block would fail the run: fetch and XMLHttpRequest
// are replaced by functions that throw.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const from = source.indexOf("// guide:begin"), to = source.indexOf("// guide:end");
assert.ok(from >= 0 && to > from, "app.js has no guide:begin / guide:end block");
const NAMES = ["LC_HOME", "lcProfile", "FEW_TOPICS", "pasteDoubts"];
const refuse = () => { throw new Error("the guide's rules must not use the network"); };
const g = new Function("fetch", "XMLHttpRequest", `"use strict";\n${source.slice(from, to)}\nreturn {${NAMES.join(", ")}};`)(refuse, refuse);

const sample = fs.readFileSync(path.join(__dirname, "..", "data", "skills_sample.txt"), "utf8");
const topics = text => text.split("\n").filter(l => /x\d+\s*$/.test(l)).length;
const FULL = "Advanced\nDynamic Programming x17\nTrie x2\nIntermediate\nMath x79\nHash Table x55\nFundamental\nArray x121\nString x94";

const cases = [
  ["a plain username becomes the profile address", () => {
    assert.deepEqual(g.lcProfile("some_user-1"), {name: "some_user-1", url: "https://leetcode.com/u/some_user-1/"});
    assert.deepEqual(g.lcProfile("  Asha42 "), {name: "Asha42", url: "https://leetcode.com/u/Asha42/"});
    assert.equal(g.lcProfile("a".repeat(40)).name.length, 40);
  }],
  ["nothing typed means LeetCode's front page, not an error", () => {
    for (const empty of ["", "   ", null, undefined]) assert.deepEqual(g.lcProfile(empty), {name: "", url: "https://leetcode.com/"});
    assert.equal(g.LC_HOME, "https://leetcode.com/");
  }],
  ["a pasted profile address gives up its username", () => {
    for (const typed of ["https://leetcode.com/u/asha_k/", "https://leetcode.com/u/asha_k", "http://www.leetcode.com/u/asha_k/",
        "leetcode.com/u/asha_k/", "HTTPS://LeetCode.com/u/asha_k/?tab=x", "https://leetcode.com/u/asha_k/#skills"])
      assert.deepEqual(g.lcProfile(typed), {name: "asha_k", url: "https://leetcode.com/u/asha_k/"}, typed);
  }],
  ["an address from another site is refused", () => {
    for (const typed of ["https://example.org/u/asha/", "https://leetcode.com.example.org/u/asha/", "https://leetcode.com@example.org/u/asha/",
        "https://example.org/?next=https://leetcode.com/u/asha/", "javascript:alert(1)", "//example.org/u/asha", "leetcode.cn/u/asha/", "asha@example.org"]) {
      const r = g.lcProfile(typed);
      assert.ok(r.error, typed);
      assert.equal(r.url, undefined, typed);
      assert.match(r.error, /not a LeetCode profile address/, typed);
    }
  }],
  ["a LeetCode address that is not a profile is refused", () => {
    for (const typed of ["https://leetcode.com/problems/two-sum/", "https://leetcode.com/", "leetcode.com", "https://leetcode.com/u/", "https://leetcode.com/u/asha/extra/"])
      assert.match(g.lcProfile(typed).error || "", /is not a profile/, typed);
  }],
  ["only letters, digits, underscore and hyphen, at most 40", () => {
    for (const typed of ["asha k", "asha!", "<script>", "a".repeat(41), "\u0430sha", "asha%2F", "@asha", "https://leetcode.com/u/as%20ha/"])
      assert.match(g.lcProfile(typed).error || "", /letters, digits, _ and - only/, typed);
  }],
  ["every accepted name gives an address on leetcode.com/u/ and nowhere else", () => {
    for (const typed of ["x", "A-b_9", "https://leetcode.com/u/A-b_9/"]) {
      const u = new URL(g.lcProfile(typed).url);
      assert.equal(u.origin, "https://leetcode.com");
      assert.match(u.pathname, /^\/u\/[A-Za-z0-9_-]+\/$/);
      assert.equal(u.search + u.hash + u.username + u.password, "");
    }
  }],
  ["a whole panel raises no doubt", () => {
    assert.equal(g.pasteDoubts(sample, topics(sample)), null);
    assert.equal(g.pasteDoubts(FULL, 6), null);
    assert.equal(g.pasteDoubts(FULL.replace(/\n/g, "\r\n").toLowerCase(), 6), null);
  }],
  ["the words Show more point at step 3", () => {
    const d = g.pasteDoubts(FULL + "\nShow more", 6);
    assert.equal(d.step, 3);
    assert.equal(d.text, "This paste may be cut short: it contains the words \u201CShow more\u201D, so a group was probably not expanded. "
      + "It is saved as it is. If you have solved more than it shows, press every \u201CShow more\u201D (step 3), then paste again.");
  }],
  ["a missing group points at step 4", () => {
    const d = g.pasteDoubts(FULL.replace("Fundamental\n", ""), 6);
    assert.equal(d.step, 4);
    assert.match(d.text, /it has no Fundamental group\./);
    assert.match(d.text, /select from the first group name to the last topic \(step 4\), then paste again\. If you typed the topics yourself, you can ignore this\.$/);
    assert.match(g.pasteDoubts("Intermediate\n" + "Math x7\n".repeat(6), 6).text, /it has no Advanced or Fundamental group/);
    assert.match(g.pasteDoubts("Math x7\n".repeat(6), 6).text, /none of the three group names \(Advanced, Intermediate, Fundamental\)/);
  }],
  ["a handful of topics is asked about, in the singular too", () => {
    assert.equal(g.FEW_TOPICS, 6);
    assert.equal(g.pasteDoubts(FULL, 5).step, 3);
    assert.match(g.pasteDoubts(FULL, 5).text, /only 5 topics were read\./);
    assert.match(g.pasteDoubts(FULL, 1).text, /only 1 topic was read\./);
  }],
  ["several reasons are all named, and it never says the save failed", () => {
    const d = g.pasteDoubts("Advanced\nTrie x2\nShow more", 1);
    assert.equal(d.step, 3);
    assert.match(d.text, /Show more\u201D, so a group was probably not expanded; it has no Intermediate or Fundamental group; only 1 topic was read\. It is saved as it is\./);
    assert.match(d.text, /press every \u201CShow more\u201D \(step 3\) and select from the first group name to the last topic \(step 4\), then paste again\.$/);
  }],
];

const out = [];
for (const [name, run] of cases) {
  try { run(); out.push({name, ok: true}); }
  catch (e) { out.push({name, ok: false, error: String(e && e.message || e)}); }
}
console.log(JSON.stringify(out));
