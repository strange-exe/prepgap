"use strict";
// Runs the numbers behind Overview's gap map, its 0-to-target scale and its "Since" split under node: the block of
// prepgap/static/app.js between "// map:begin" and "// map:end" (pure functions, no page). Started by
// tests/test_overview.py, which reads the one JSON line this prints: [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const from = source.indexOf("// map:begin"), to = source.indexOf("// map:end");
assert.ok(from >= 0 && to > from, "app.js has no map:begin / map:end block");
const NAMES = ["MAP_MAX", "MAP_UNITS", "SCALE_NOTCHES", "mapUnit", "mapCells", "mapGroups", "histFits", "scaleRuns", "scaleStep", "sinceSplit"];
const m = new Function(`"use strict";\n${source.slice(from, to)}\nreturn {${NAMES.join(", ")}};`)();
const near = (a, b, what) => assert.ok(Math.abs(a - b) < 1e-9, `${what}: ${a} is not ${b}`);

// A report row as topicRows() builds it.
const row = (topic, solved, target, inPaste = true) => ({topic, solved, target, inPaste, cov: Math.min(solved, target), left: Math.max(0, target - solved),
  kind: solved === 0 ? "gap" : solved < target ? "part" : "met"});
// A history reply with the given covered values, first to last.
const history = (covered, total, change) => ({target_total: total, points: covered.map((c, i) => ({day: `2026-12-${String(i + 1).padStart(2, "0")}`, covered: c})),
  change: change === undefined ? (covered.length > 1 ? {covered: covered[covered.length - 1] - covered[0]} : null) : change});

const cases = [
  ["one square is one problem until a row would be longer than the map allows", () => {
    for (const t of [0, 1, 8, 39, 40]) assert.equal(m.mapUnit(t), 1, "target " + t);
    assert.equal(m.mapUnit(41), 2); assert.equal(m.mapUnit(80), 2);
    assert.equal(m.mapUnit(81), 5); assert.equal(m.mapUnit(200), 5);
    assert.equal(m.mapUnit(201), 10); assert.equal(m.mapUnit(400), 10);
    assert.equal(m.mapUnit(401), 20); assert.equal(m.mapUnit(500), 20);    // 500 is the largest target the server accepts
  }],
  ["no target, however large or odd, draws more squares than the cap", () => {
    for (const t of [1, 40, 41, 99, 123, 500, 800, 801, 5000, 123456]) {
      const k = m.mapUnit(t);
      assert.ok(Number.isInteger(k) && k >= 1, `unit for ${t} is ${k}`);
      assert.ok(m.mapCells(t, 0, k, 0).n <= m.MAP_MAX, `${t} needs ${m.mapCells(t, 0, k, 0).n} squares`);
    }
    for (const odd of [-5, NaN, undefined, null, "x"]) assert.equal(m.mapUnit(odd), 1);
    assert.equal(m.mapUnit("120"), 5);
  }],
  ["with one square per problem the row is exact", () => {
    assert.deepEqual(m.mapCells(30, 11, 1, 6), {n: 30, filled: 11, fresh: 6, added: 6});
    assert.deepEqual(m.mapCells(25, 0, 1, 0), {n: 25, filled: 0, fresh: 0, added: 0});
    assert.deepEqual(m.mapCells(5, 5, 1, 0), {n: 5, filled: 5, fresh: 0, added: 0});
  }],
  ["solved past the target fills the row and draws nothing more", () => {
    assert.deepEqual(m.mapCells(40, 90, 1, 0), {n: 40, filled: 40, fresh: 0, added: 0});
    assert.deepEqual(m.mapCells(30, 40, 1, 10), {n: 30, filled: 30, fresh: 10, added: 10});
    // 500 solved of 500 at 20 a square, and 7 of 7 at 2 a square (the last square is a half one, and the target is met)
    assert.deepEqual(m.mapCells(500, 500, 20, 0), {n: 25, filled: 25, fresh: 0, added: 0});
    assert.deepEqual(m.mapCells(7, 7, 2, 0), {n: 4, filled: 4, fresh: 0, added: 0});
    assert.deepEqual(m.mapCells(7, 9, 2, 1), {n: 4, filled: 4, fresh: 1, added: 1});
  }],
  ["a square that stands for several problems is filled only when all of them are covered", () => {
    assert.deepEqual(m.mapCells(500, 0, 20, 0), {n: 25, filled: 0, fresh: 0, added: 0});
    assert.equal(m.mapCells(500, 19, 20, 0).filled, 0);                   // 19 covered: nothing is overstated, the count beside the row says 19
    assert.equal(m.mapCells(500, 20, 20, 0).filled, 1);
    assert.equal(m.mapCells(500, 499, 20, 0).filled, 24);
    assert.equal(m.mapCells(90, 44, 5, 0).filled, 8);
    // New squares are the difference between the row now and the row as it was.
    assert.deepEqual(m.mapCells(500, 60, 20, 25), {n: 25, filled: 3, fresh: 2, added: 25});   // 35 before: one square
    assert.deepEqual(m.mapCells(500, 60, 20, 5), {n: 25, filled: 3, fresh: 1, added: 5});      // 55 before: two squares, and the third was completed since
    assert.deepEqual(m.mapCells(500, 79, 20, 5), {n: 25, filled: 3, fresh: 0, added: 5});      // 74 before: the same three squares
    assert.deepEqual(m.mapCells(500, 19, 20, 19), {n: 25, filled: 0, fresh: 0, added: 19});
  }],
  ["what the history says about a topic is cut to what can be true", () => {
    assert.deepEqual(m.mapCells(30, 11, 1, -4), {n: 30, filled: 11, fresh: 0, added: 0});      // a count that went down marks nothing
    assert.deepEqual(m.mapCells(30, 11, 1, 99), {n: 30, filled: 11, fresh: 11, added: 11});    // never more new squares than filled ones
    assert.deepEqual(m.mapCells(30, 0, 1, 5), {n: 30, filled: 0, fresh: 0, added: 0});
    for (const odd of [NaN, undefined, null, "x", {}]) assert.deepEqual(m.mapCells(30, 11, 1, odd), {n: 30, filled: 11, fresh: 0, added: 0});
    for (const [t, s, k, c] of [[30, 11, 1, 6], [500, 333, 20, 400], [41, 41, 2, 3], [7, 3, 2, 3], [1, 1, 1, 1], [0, 0, 1, 0], [12, -3, 1, 2], [12.9, 4.9, 1, 1.9]]) {
      const cells = m.mapCells(t, s, k, c);
      assert.ok(cells.fresh >= 0 && cells.fresh <= cells.filled && cells.filled <= cells.n, JSON.stringify([t, s, k, c, cells]));
      assert.ok(Number.isInteger(cells.n) && Number.isInteger(cells.filled) && Number.isInteger(cells.fresh));
    }
  }],
  ["the map lists what was not in the counts first, then nothing counted, under target, at or past target", () => {
    const rows = [row("Array", 90, 40), row("Trie", 0, 5), row("Graph", 0, 15, false), row("Tree", 0, 25, false), row("Heap", 5, 10), row("DP", 11, 30), row("Exact", 8, 8)];
    const groups = m.mapGroups(rows, true);
    assert.deepEqual(groups.map(g => g.id), ["absent", "zero", "part", "met"]);
    assert.deepEqual(groups.map(g => g.title), ["Not listed by LeetCode, counted as 0", "Nothing counted", "Under target", "At or past target"]);
    assert.deepEqual(groups.map(g => g.rows.map(r => r.topic)), [["Tree", "Graph"], ["Trie"], ["DP", "Heap"], ["Array", "Exact"]]);
    assert.equal(groups[3].note, "extra solves not drawn");
    assert.equal(m.mapGroups(rows, false)[0].title, "Not in your paste, counted as 0");
    assert.equal(rows[0].topic, "Array");                                 // the report's own order is left as it was
  }],
  ["an empty group is left out, and the note on extra solves appears only when there are some", () => {
    assert.deepEqual(m.mapGroups([], true), []);
    const met = m.mapGroups([row("Exact", 8, 8), row("Also", 3, 3)], true);
    assert.deepEqual(met.map(g => g.id), ["met"]);
    assert.equal(met[0].note, "");
    assert.deepEqual(m.mapGroups([row("Zero", 0, 9)], false).map(g => g.id), ["zero"]);
  }],
  ["inside a group: the largest hole, then the largest target, then the name", () => {
    const rows = [row("B", 1, 10), row("A", 1, 10), row("Big", 2, 30), row("Same hole", 11, 20)];
    assert.deepEqual(m.mapGroups(rows, true)[0].rows.map(r => r.topic), ["Big", "Same hole", "A", "B"]);
  }],
  ["the scale: ink to the first saved day, the signal colour for what was added since, a notch per day between", () => {
    const runs = m.scaleRuns(146, 348, history([109, 132, 140, 146], 348));
    near(runs.ink, 109 / 348, "ink"); near(runs.signal, 37 / 348, "signal");
    assert.equal(runs.notches.length, 2);
    near(runs.notches[0], 132 / 348, "notch 1"); near(runs.notches[1], 140 / 348, "notch 2");
  }],
  ["without a comparison the scale is ink up to what is covered now", () => {
    const plain = {ink: 146 / 348, signal: 0, notches: []};
    for (const h of [null, undefined, {}, history([146], 348), history([146, 146], 348), history([150, 146], 348)]) assert.deepEqual(m.scaleRuns(146, 348, h), plain);
    assert.deepEqual(m.scaleRuns(0, 348, null), {ink: 0, signal: 0, notches: []});
    assert.deepEqual(m.scaleRuns(348, 348, null), {ink: 1, signal: 0, notches: []});
    assert.deepEqual(m.scaleRuns(0, 0, null), {ink: 0, signal: 0, notches: []});             // no target at all: nothing divides by 0
  }],
  ["a history reply about other numbers than the report's draws no marks", () => {
    const plain = {ink: 146 / 348, signal: 0, notches: []};
    assert.deepEqual(m.scaleRuns(146, 348, history([109, 140], 348)), plain);                 // asked before the last import
    assert.deepEqual(m.scaleRuns(146, 348, history([109, 146], 360)), plain);                 // asked before the goal changed
    assert.equal(m.histFits(history([109, 146], 348), 146, 348), true);
    assert.equal(m.histFits(history([146], 348), 146, 348), true);
    assert.equal(m.histFits(history([], 348), 146, 348), false);
    for (const h of [null, undefined, {}, {points: "x"}]) assert.equal(m.histFits(h, 146, 348), false);
  }],
  ["the scale never draws past its ends, and at most 88 notches", () => {
    const many = history(Array.from({length: 90}, (_, i) => 10 + i), 200);
    const runs = m.scaleRuns(99, 200, many);
    assert.equal(runs.notches.length, 88); assert.equal(m.SCALE_NOTCHES, 88);
    const longer = m.scaleRuns(209, 400, history(Array.from({length: 200}, (_, i) => 10 + i), 400));
    assert.equal(longer.notches.length, 88);
    const odd = m.scaleRuns(50, 100, {target_total: 100, change: {covered: 70}, points: [{covered: -20}, {covered: 500}, {covered: 50}]});
    assert.deepEqual(odd, {ink: 0, signal: 0.5, notches: [1]});
    for (const r of [runs, longer, odd]) assert.ok(r.ink >= 0 && r.signal >= 0 && r.ink + r.signal <= 1 + 1e-9);
  }],
  ["ticks under the scale: a round step and never more than eight", () => {
    assert.equal(m.scaleStep(348), 50);
    assert.equal(m.scaleStep(1), 1); assert.equal(m.scaleStep(8), 1); assert.equal(m.scaleStep(9), 2);
    for (const total of [1, 7, 21, 99, 100, 348, 499, 5000, 10500]) {
      const step = m.scaleStep(total);
      assert.ok(total / step <= 8, `${total} has ${total / step} ticks`);
      assert.match(String(step), /^[125]0*$/);
    }
  }],
  ["the split: gap, past target and outside the goal, as shares of everything added", () => {
    const s = m.sinceSplit({tag_counts: 118, closing: 37, past_target: 81, off_goal: 0, comparable: true});
    assert.deepEqual([s.gap, s.past, s.off, s.all, s.lead], [37, 81, 0, 118, "past"]);
    near(s.a + s.b + s.c, 1, "the three parts"); near(s.a, 37 / 118, "gap part"); assert.equal(s.c, 0);
    // Outside the goal is drawn too: the bar and the sentence above it speak of the same total.
    const off = m.sinceSplit({tag_counts: 20, closing: 5, past_target: 5, off_goal: 10, comparable: true});
    assert.deepEqual([off.gap, off.past, off.off, off.a, off.b, off.c, off.lead], [5, 5, 10, 0.25, 0.25, 0.5, "off"]);
    const far = m.sinceSplit({tag_counts: 31, closing: 3, past_target: 2, off_goal: 26, comparable: true});
    near(far.b, 2 / 31, "past target is a share of all 31, as the sentence says"); assert.equal(far.lead, "off");
    // Nothing in the goal moved: still a bar, all of it outside the goal.
    const out = m.sinceSplit({tag_counts: 10, closing: 0, past_target: 0, off_goal: 10});
    assert.deepEqual([out.a, out.b, out.c, out.lead], [0, 0, 1, "off"]);
    const only = m.sinceSplit({tag_counts: 4, closing: 4, past_target: 0, off_goal: 0});
    assert.deepEqual([only.b, only.c, only.lead], [0, 0, "gap"]);
    assert.equal(m.sinceSplit({tag_counts: 4, closing: 2, past_target: 2, off_goal: 0}).lead, "gap");   // a tie goes to the earlier part
  }],
  ["no split when nothing was added, a count went down, or the two days did not hold the same topics", () => {
    for (const c of [null, undefined, {}, {tag_counts: 0, closing: 0, past_target: 0, off_goal: 0},
      {tag_counts: 5, closing: -2, past_target: 7, off_goal: 0},
      {tag_counts: 5, closing: 7, past_target: -2, off_goal: 0}, {tag_counts: -3, closing: 1, past_target: 1, off_goal: -5},
      {tag_counts: 118, closing: 37, past_target: 81, off_goal: 0, comparable: false}])
      assert.equal(m.sinceSplit(c), null, JSON.stringify(c));
  }],
];

const results = [];
for (const [name, run] of cases) {
  try { run(); results.push({name, ok: true}); }
  catch (e) { results.push({name, ok: false, error: String(e && e.message || e)}); }
}
process.stdout.write(JSON.stringify(results) + "\n");
