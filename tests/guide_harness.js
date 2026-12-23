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
const NAMES = ["LC_HOME", "lcProfile", "FEW_TOPICS", "pasteDoubts", "LC_KEY", "lcRead", "lcWrite"];
const refuse = () => { throw new Error("the guide's rules must not use the network"); };
const g = new Function("fetch", "XMLHttpRequest", `"use strict";\n${source.slice(from, to)}\nreturn {${NAMES.join(", ")}};`)(refuse, refuse);

const sample = fs.readFileSync(path.join(__dirname, "..", "data", "skills_sample.txt"), "utf8");
const topics = text => text.split("\n").filter(l => /x\d+\s*$/.test(l)).length;
const FULL = "Advanced\nDynamic Programming x17\nTrie x2\nIntermediate\nMath x79\nHash Table x55\nFundamental\nArray x121\nString x94";
// A stand-in for localStorage: a Map with the three calls the guide uses, and a list of what was removed.
const storage = (start = {}) => {
  const kept = new Map(Object.entries(start)), removed = [];
  return {kept, removed, getItem: k => kept.has(k) ? kept.get(k) : null, setItem: (k, v) => { kept.set(k, String(v)); },
    removeItem: k => { removed.push(k); kept.delete(k); }};
};
const broken = () => ({getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); }});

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
  ["dot segments and dots never get into the address", () => {
    // A browser would resolve /u/../ to the front page while the button says "Open my LeetCode profile".
    for (const typed of ["https://leetcode.com/u/../", "https://leetcode.com/u/./", "https://leetcode.com/u/%2e%2e/", "https://leetcode.com/u/%2E%2E/",
        "https://leetcode.com/u/a.b/", "leetcode.com/u/..", "https://leetcode.com/u/a%2Fb/", "https://leetcode.com/u/a\\b/"]) {
      const r = g.lcProfile(typed);
      assert.match(r.error || "", /letters, digits, _ and - only/, typed);
      assert.equal(r.url, undefined, typed);
      assert.equal(r.name, undefined, typed);
    }
    for (const typed of ["a.b", "..", ".", "a/b", "../x", "a/../b"]) {
      const r = g.lcProfile(typed);
      assert.ok(r.error, typed);
      assert.equal(r.url, undefined, typed);
    }
  }],
  ["every accepted name gives an address on leetcode.com/u/ and nowhere else", () => {
    for (const typed of ["x", "A-b_9", "https://leetcode.com/u/A-b_9/", "a".repeat(40), "-", "_", "0"]) {
      const p = g.lcProfile(typed), u = new URL(p.url);
      assert.equal(u.origin, "https://leetcode.com");
      assert.match(u.pathname, /^\/u\/[A-Za-z0-9_-]+\/$/);
      // What the browser would open is exactly the name that was accepted: nothing was resolved away or re-encoded.
      assert.equal(u.pathname, "/u/" + p.name + "/", typed);
      assert.equal(u.href, p.url, typed);
      assert.equal(u.search + u.hash + u.username + u.password, "");
    }
  }],
  ["the kept username is read back by the account that typed it", () => {
    const s = storage();
    assert.equal(g.lcWrite(s, "asha", "asha_lc"), true);
    assert.deepEqual(JSON.parse(s.kept.get(g.LC_KEY)), {account: "asha", name: "asha_lc"});
    assert.equal(g.lcRead(s, "asha"), "asha_lc");
    assert.deepEqual(s.removed, []);
    assert.equal(g.LC_KEY, "prepgap-lc-user");
  }],
  ["another account gets nothing, and the entry is removed", () => {
    const s = storage();
    g.lcWrite(s, "asha", "asha_lc");
    assert.equal(g.lcRead(s, "ravi"), "");
    assert.equal(s.kept.has(g.LC_KEY), false);
    assert.deepEqual(s.removed, [g.LC_KEY]);
    // An account whose name only looks alike is another account.
    for (const other of ["Asha", "asha ", "ash", "ashaa"]) {
      const t = storage(); g.lcWrite(t, "asha", "asha_lc");
      assert.equal(g.lcRead(t, other), "", other);
      assert.equal(t.kept.has(g.LC_KEY), false, other);
    }
  }],
  ["with nobody signed in nothing is shown and nothing is removed", () => {
    for (const nobody of [null, undefined, ""]) {
      const s = storage(); g.lcWrite(s, "asha", "asha_lc");
      assert.equal(g.lcRead(s, nobody), "");
      assert.equal(s.kept.has(g.LC_KEY), true);
    }
    assert.equal(g.lcRead(storage(), "asha"), "");
  }],
  ["a stored name that was tampered with is not used", () => {
    for (const name of ["../x", "a.b", "https://example.org/", "<b>", "a".repeat(41), 7, null, {x: 1}, ["asha"]]) {
      const s = storage({[g.LC_KEY]: JSON.stringify({account: "asha", name})});
      assert.equal(g.lcRead(s, "asha"), "", JSON.stringify(name));
    }
    for (const raw of ["not json", "{", "[]", "7", "\"asha\"", "null", "{\"name\":\"asha_lc\"}"])
      assert.equal(g.lcRead(storage({[g.LC_KEY]: raw}), "asha"), "", raw);
  }],
  ["an empty name or nobody signed in removes the entry", () => {
    const s = storage(); g.lcWrite(s, "asha", "asha_lc");
    assert.equal(g.lcWrite(s, "asha", ""), true);
    assert.equal(s.kept.has(g.LC_KEY), false);
    g.lcWrite(s, "asha", "asha_lc");
    assert.equal(g.lcWrite(s, null, "ravi_lc"), true);
    assert.equal(s.kept.has(g.LC_KEY), false);
  }],
  ["a storage that refuses does not break the page", () => {
    assert.equal(g.lcWrite(broken(), "asha", "asha_lc"), false);
    assert.equal(g.lcWrite(broken(), "asha", ""), false);
    assert.equal(g.lcRead(broken(), "asha"), "");
  }],
  ["a whole panel raises no doubt", () => {
    assert.equal(g.pasteDoubts(sample, topics(sample)), null);
    assert.equal(g.pasteDoubts(FULL, 6), null);
    assert.equal(g.pasteDoubts(FULL.replace(/\n/g, "\r\n").toLowerCase(), 6), null);
    // A group name with other words around it on its own line is still a group name.
    assert.equal(g.pasteDoubts(FULL.replace("Advanced\n", "Skills: Advanced\n"), 6), null);
    // A fully opened panel as LeetCode shows it: "Show less" after each group, and the Languages block's
    // own "Show more" caught above the Skills heading. Neither says a Skills group is cut short.
    const opened = "Python\n192 problems solved\nShow more\nSkills\n" + FULL.replace(/\n(Intermediate|Fundamental)\n/g, "\nShow less\n$1\n") + "\nShow less";
    assert.equal(g.pasteDoubts(opened, 6), null);
    // The same paste with one Skills group still closed is caught.
    assert.equal(g.pasteDoubts(opened.replace("Show less\nFundamental", "Show more\nFundamental"), 6).strong, true);
  }],
  ["the words Show more are the one strong sign, and point at step 3", () => {
    const d = g.pasteDoubts(FULL + "\nShow more", 6);
    assert.equal(d.strong, true);
    assert.equal(d.step, 3);
    assert.equal(d.text, "This paste may be cut short: it contains the words \u201CShow more\u201D, so a group was probably not expanded. "
      + "It is saved as it is. If you have solved more than it shows, press every \u201CShow more\u201D (step 3), then paste again.");
  }],
  ["a missing group is a quiet question that says when it is fine", () => {
    const d = g.pasteDoubts(FULL.replace("Fundamental\n", ""), 6);
    assert.equal(d.strong, false);
    assert.equal(d.step, 4);
    assert.equal(d.text, "Worth a check: this paste has no Fundamental group. It is saved as it is. If you have not solved any Fundamental topics yet, this is fine. "
      + "If you have solved more, select from the first group name to the last topic (step 4), then paste again.");
    assert.doesNotMatch(d.text, /cut short/);
    assert.match(g.pasteDoubts("Intermediate\n" + "Math x7\n".repeat(6), 6).text, /this paste has no Advanced or Fundamental group\. It is saved as it is\. If you have not solved any Advanced or Fundamental topics yet, this is fine\./);
    const typed = g.pasteDoubts("Math x7\n".repeat(6), 6);
    assert.equal(typed.strong, false);
    assert.match(typed.text, /none of the three group names \(Advanced, Intermediate, Fundamental\)\. It is saved as it is\. If you typed the topics yourself, this is fine\./);
  }],
  ["a handful of topics is a quiet question, in the singular too", () => {
    assert.equal(g.FEW_TOPICS, 6);
    const d = g.pasteDoubts(FULL, 5);
    assert.equal(d.strong, false);
    assert.equal(d.step, 3);
    assert.equal(d.text, "Worth a check: only 5 topics were read. It is saved as it is. If that is all you have solved so far, this is fine. "
      + "If you have solved more, press every \u201CShow more\u201D (step 3), then paste again.");
    assert.match(g.pasteDoubts(FULL, 1).text, /only 1 topic was read\./);
  }],
  ["a small honest profile is not told its paste is cut short", () => {
    // A beginner: one group, three topics. A second profile with nothing solved in Advanced yet.
    const beginner = g.pasteDoubts("Fundamental\nArray x3\nString x2\nSorting x1", 3);
    assert.equal(beginner.strong, false);
    assert.equal(beginner.text, "Worth a check: this paste has no Advanced or Intermediate group; only 3 topics were read. It is saved as it is. "
      + "If that is all you have solved so far, this is fine. "
      + "If you have solved more, press every \u201CShow more\u201D (step 3) and select from the first group name to the last topic (step 4), then paste again.");
    const noAdvanced = g.pasteDoubts("Intermediate\nMath x9\nHash Table x5\nGreedy x2\nFundamental\nArray x12\nString x9\nSorting x4\nMatrix x1", 7);
    assert.equal(noAdvanced.strong, false);
    assert.equal(noAdvanced.step, 4);
    assert.match(noAdvanced.text, /^Worth a check: this paste has no Advanced group\. It is saved as it is\. If you have not solved any Advanced topics yet, this is fine\./);
    for (const d of [beginner, noAdvanced]) assert.doesNotMatch(d.text, /cut short|probably|failed|error/i);
    // Typed by hand, and few: both innocent readings are offered.
    assert.match(g.pasteDoubts("Array x3\nString x2", 2).text, /If that is all you have solved so far or you typed the topics yourself, this is fine\./);
  }],
  ["a paste on one line is not told it has no groups; it is told its line breaks may be lost", () => {
    const oneLine = FULL.replace(/\n/g, " ");
    const d = g.pasteDoubts(oneLine, 6);
    assert.equal(d.strong, false);
    assert.equal(d.step, 4);
    assert.doesNotMatch(d.text, /has no |none of the three|only \d/);
    assert.equal(d.text, "Worth a check: a group name is in the middle of a line, so the line breaks may have been lost and a topic may be saved with the group name in front of it. "
      + "It is saved as it is. If a topic in your report has a group name in front of it, select from the first group name to the last topic (step 4), then paste again.");
    // A group name that ends a line, or stands alone after other words, is not that case.
    assert.equal(g.pasteDoubts(FULL.replace("Trie x2\nIntermediate", "Trie x2 Intermediate"), 6), null);
    // With the multiplication sign as well.
    assert.match(g.pasteDoubts(FULL.replace(/\n/g, " ").replace(/x(\d)/g, "\u00D7$1"), 6).text, /middle of a line/);
  }],
  ["several reasons are all named, and it never says the save failed", () => {
    const d = g.pasteDoubts("Advanced\nTrie x2\nShow more", 1);
    assert.equal(d.strong, true);
    assert.equal(d.step, 3);
    assert.match(d.text, /Show more\u201D, so a group was probably not expanded; it has no Intermediate or Fundamental group; only 1 topic was read\. It is saved as it is\./);
    assert.match(d.text, /press every \u201CShow more\u201D \(step 3\) and select from the first group name to the last topic \(step 4\), then paste again\.$/);
    for (const [text, n] of [["Advanced\nTrie x2\nShow more", 1], ["Array x1", 1], [FULL.replace(/\n/g, " "), 6], [FULL, 2]])
      assert.doesNotMatch(g.pasteDoubts(text, n).text, /not saved|could not|failed/i);
  }],
];

const out = [];
for (const [name, run] of cases) {
  try { run(); out.push({name, ok: true}); }
  catch (e) { out.push({name, ok: false, error: String(e && e.message || e)}); }
}
console.log(JSON.stringify(out));
