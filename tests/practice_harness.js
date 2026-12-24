"use strict";
// Runs the sizes and counts of the Practice screen under node: the block of prepgap/static/app.js between
// "// practice:begin" and "// practice:end" (pure functions, no page), and dailyWords from the lists block, whose
// sentence the daily card's short list must agree with. Started by tests/test_practice.py, which reads the one JSON
// line this prints: [{"name": ..., "ok": true|false, "error": "..."}]. Every title here is made up.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const cut = name => {
  const from = source.indexOf(`// ${name}:begin`), to = source.indexOf(`// ${name}:end`);
  assert.ok(from >= 0 && to > from, `app.js has no ${name}:begin / ${name}:end block`);
  return source.slice(from, to);
};
const NAMES = ["LEAD_LONG", "LEAD_XLONG", "leadSize", "leadPlace", "queueCount", "SOLVED_SHOWN", "solvedShown", "solvedLine", "dailyGaps", "absentNote", "groupNote"];
const refuse = () => { throw new Error("the Practice rules must not use the network"); };
const m = new Function("fetch", "XMLHttpRequest", "document", "window", `"use strict";\n${cut("practice")}\nreturn {${NAMES.join(", ")}};`)(refuse, refuse, undefined, undefined);
const lists = new Function("fetch", "XMLHttpRequest", "document", "window", `"use strict";\n${cut("lists")}\nreturn {dailyWords};`)(refuse, refuse, undefined, undefined);

const row = (topic, solved, target) => ({topic, solved, target, left: Math.max(0, target - solved)});
const DOT = " \u00B7 ";

const cases = [
  ["a long title of today's problem steps down a size, a very long one two", () => {
    assert.equal(m.leadSize("Invert Binary Tree"), "");
    assert.equal(m.leadSize("x".repeat(m.LEAD_LONG)), "");
    assert.equal(m.leadSize("x".repeat(m.LEAD_LONG + 1)), "is-long");
    assert.equal(m.leadSize("x".repeat(m.LEAD_XLONG)), "is-long");
    assert.equal(m.leadSize("x".repeat(m.LEAD_XLONG + 1)), "is-xlong");
    assert.equal(m.leadSize("Longest Substring Without Repeating Characters"), "is-long");
    assert.equal(m.leadSize("  " + "x".repeat(m.LEAD_LONG) + "  "), "");                    // the spaces around a title are not counted
    assert.equal(m.leadSize("\u{1F600}".repeat(m.LEAD_LONG)), "");                           // a character outside the basic plane is one character
    for (const odd of [null, undefined, "", 7]) assert.equal(m.leadSize(odd), "");
  }],
  ["today's problem says where it stands among the picks", () => {
    assert.equal(m.leadPlace(18), "1 of 18 in your queue");
    assert.equal(m.leadPlace(2), "1 of 2 in your queue");
    assert.equal(m.leadPlace(1), "The only one in your queue");
    assert.equal(m.leadPlace(0), "");
  }],
  ["the queue's heading counts the problems under today's one and the topics that still have one", () => {
    const lead = {slug: "a"}, practice = [{problems: [lead, {slug: "b"}, {slug: "c"}]}, {problems: [{slug: "d"}]}, {problems: []}];
    assert.equal(m.queueCount(practice, lead), "3 problems, 2 topics");
    assert.equal(m.queueCount(practice, null), "4 problems, 2 topics");
    // The first topic had only today's problem: it has no row left and is not counted as a topic of the queue.
    assert.equal(m.queueCount([{problems: [lead]}, {problems: [{slug: "d"}]}], lead), "1 problem, 1 topic");
    assert.equal(m.queueCount([{problems: [lead]}], lead), "");
    assert.equal(m.queueCount([], null), "");
    assert.equal(m.queueCount(undefined, null), "");
    assert.equal(m.queueCount([{}], null), "");
    const many = Array.from({length: 6}, (_, i) => ({problems: [{slug: "p" + i + "a"}, {slug: "p" + i + "b"}, {slug: "p" + i + "c"}]}));
    assert.equal(m.queueCount(many, many[0].problems[0]), "17 problems, 6 topics");
  }],
  ["Solved here holds rows back only when the button would reveal more than two", () => {
    for (let n = 0; n <= m.SOLVED_SHOWN + 2; n++) assert.equal(m.solvedShown(n, false), n, "all of " + n);
    assert.equal(m.solvedShown(m.SOLVED_SHOWN + 3, false), m.SOLVED_SHOWN);
    assert.equal(m.solvedShown(40, false), m.SOLVED_SHOWN);
    assert.equal(m.solvedShown(40, true), 40);                                               // "Show all" was pressed
    assert.equal(m.solvedShown(3, true), 3);
  }],
  ["the line under a solved problem says no more than is true, and never starts with a separator of nothing", () => {
    assert.equal(m.solvedLine({max_hint: 0}, true), "");
    assert.equal(m.solvedLine({max_hint: 2}, true), DOT + "hints 2 / 3");
    assert.equal(m.solvedLine({max_hint: 2}, false), "hints 2 / 3");
    assert.equal(m.solvedLine({max_hint: 0, marked_by_import: true}, true), DOT + "marked by an import");
    assert.equal(m.solvedLine({max_hint: 0, marked_by_import: true}, false), "marked by an import");
    assert.equal(m.solvedLine({max_hint: 3, marked_by_import: true}, true), DOT + "hints 3 / 3" + DOT + "marked by an import");
    // A problem from one of LeetCode's lists: prepgap has no hints for it, whatever max_hint says.
    assert.equal(m.solvedLine({in_catalogue: false, max_hint: 0}, true), DOT + "no prepgap hints");
    assert.equal(m.solvedLine({in_catalogue: false, max_hint: 0, marked_by_import: true}, false), "no prepgap hints" + DOT + "marked by an import");
    assert.equal(m.solvedLine({max_hint: 0}, false), "");
  }],
  ["the daily card lists exactly the topics its sentence calls gaps", () => {
    const rows = [row("Graph", 0, 15), row("Trie", 0, 5), row("Array", 90, 40), row("String", 40, 40), row("Dynamic Programming", 11, 30)];
    assert.deepEqual(m.dailyGaps(["Graph", "Trie", "Array"], rows).map(r => r.topic), ["Graph", "Trie"]);
    assert.deepEqual(m.dailyGaps(["Trie", "Graph", "Trie"], rows).map(r => r.topic), ["Trie", "Graph"]);     // the order of the tags, each once
    assert.deepEqual(m.dailyGaps(["Array", "String"], rows), []);                                           // at or past target: not a gap
    assert.deepEqual(m.dailyGaps(["Made Up Topic"], rows), []);
    assert.deepEqual(m.dailyGaps([], rows), []);
    assert.deepEqual(m.dailyGaps(undefined, undefined), []);
    assert.equal(m.dailyGaps(["Dynamic Programming"], rows)[0].solved, 11);
    // The list is drawn in place of the sentence only when the sentence is about gaps: the two must agree on every input.
    for (const tags of [["Graph"], ["Graph", "Trie", "Array"], ["Array"], ["Array", "String"], ["Made Up Topic"], [], ["Dynamic Programming", "Array"]]) {
      const why = lists.dailyWords(tags, rows), gaps = m.dailyGaps(tags, rows);
      assert.equal(why.gap, gaps.length > 0, JSON.stringify(tags));
      for (const r of gaps) assert.ok(why.text.includes(r.topic), `${r.topic} is in the sentence`);
    }
  }],
  ["a 0 that was not measured says so beside the count, apart from a measured 0", () => {
    assert.equal(m.absentNote(true, true), "not listed by LeetCode");
    assert.equal(m.absentNote(true, false), "not in your paste");
    assert.equal(m.absentNote(false, true), ""); assert.equal(m.absentNote(false, false), "");   // a measured count gets no words
  }],
  ["the line under a topic's rows: what was solved here and what it also counts toward", () => {
    assert.equal(m.groupNote(0, ""), "");
    assert.equal(m.groupNote(2, ""), "2 solved here.");
    assert.equal(m.groupNote(1, "Tree and Depth-First Search"), "1 solved here. Usually also counts toward Tree and Depth-First Search.");
    assert.equal(m.groupNote(undefined, "Tree"), "Usually also counts toward Tree.");
  }],
];

const results = [];
for (const [name, run] of cases) {
  try { run(); results.push({name, ok: true}); }
  catch (e) { results.push({name, ok: false, error: String(e && e.message || e)}); }
}
process.stdout.write(JSON.stringify(results) + "\n");
