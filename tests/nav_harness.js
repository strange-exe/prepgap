"use strict";
// Runs the figures of the side rail (prepgap/static/app.js, the block between "// nav:begin" and "// nav:end") under
// node, with the words and map blocks it reads (plural, histFits). Started by tests/test_ux.py, which reads the one
// JSON line this prints: [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const part = name => {
  const from = source.indexOf(`// ${name}:begin`), to = source.indexOf(`// ${name}:end`);
  assert.ok(from >= 0 && to > from, `app.js has no ${name}:begin / ${name}:end block`);
  return source.slice(from, to);
};
const n = new Function(`"use strict";\n${part("words")}\n${part("map")}\n${part("nav")}\nreturn {navCounts};`)();

// The example of the brief: 21 goal topics, 12 of them short of target (Fix first shows six), 18 picks (the first is today's problem), 146 of 348 covered.
const topics = k => Array.from({length: k}, (_, i) => ({topic: "T" + i}));
const picks = sizes => sizes.map((k, i) => ({topic: "P" + i, problems: Array.from({length: k}, (_, j) => ({slug: `p${i}-${j}`}))}));
const REP = {has_skills: true, gaps: topics(21), practice: picks([5, 5, 4, 4])};
const HIST = {target_total: 348, points: [{day: "2026-12-03", covered: 109}, {day: "2026-12-10", covered: 130}, {day: "2026-12-24", covered: 146}],
  change: {from: "2026-12-03", covered: 37}};
const at = over => n.navCounts(Object.assign({rep: REP, short: 12, hist: HIST, covered: 146, total: 348}, over));

const cases = [
  ["no report: nothing at all", () => {
    for (const m of [null, undefined, {}, {rep: null, short: 12, hist: HIST}]) assert.deepEqual(n.navCounts(m), {overview: null, focus: null, practice: null, plan: null});
  }],
  ["the example reads as the pages do", () => {
    assert.deepEqual(at({}), {overview: {n: 37, from: "2026-12-03"}, focus: "12 under target", practice: "1 of 18", plan: "21 topics"});
  }],
  ["a report without history yet (loading or failed): no Overview figure, the rest stand", () => {
    const r = at({hist: null});
    assert.equal(r.overview, null);
    assert.deepEqual([r.focus, r.practice, r.plan], ["12 under target", "1 of 18", "21 topics"]);
  }],
  ["one saved day: no change to speak of", () => {
    assert.equal(at({hist: {target_total: 348, points: [{day: "2026-12-24", covered: 146}], change: null}}).overview, null);
    // a change on one point (which the server does not send) is not trusted either
    assert.equal(at({hist: {target_total: 348, points: [{day: "2026-12-24", covered: 146}], change: {from: "2026-12-24", covered: 5}}}).overview, null);
  }],
  ["a fall or no change: no signal", () => {
    assert.equal(at({hist: Object.assign({}, HIST, {change: {from: "2026-12-03", covered: -4}})}).overview, null);
    assert.equal(at({hist: Object.assign({}, HIST, {change: {from: "2026-12-03", covered: 0}})}).overview, null);
  }],
  ["a history for other counts (asked before the last import or goal change) says nothing", () => {
    assert.equal(at({covered: 150}).overview, null);          // the last saved day is not what is on screen
    assert.equal(at({total: 360}).overview, null);            // another goal
  }],
  ["a rise of one", () => {
    const h = {target_total: 348, points: [{day: "2026-12-23", covered: 145}, {day: "2026-12-24", covered: 146}], change: {from: "2026-12-23", covered: 1}};
    assert.deepEqual(at({hist: h}).overview, {n: 1, from: "2026-12-23"});
  }],
  ["every target met: Focus says nothing", () => {
    assert.equal(at({short: 0}).focus, null);
    assert.equal(at({short: undefined}).focus, null);
  }],
  ["Focus counts every topic short of target, not the six Fix first shows", () => {
    assert.equal(at({short: 1}).focus, "1 under target");
    assert.equal(at({short: 20}).focus, "20 under target");
  }],
  ["the example data is not the person's: only the goal is shown", () => {
    assert.deepEqual(at({rep: Object.assign({}, REP, {example_data: true})}), {overview: null, focus: null, practice: null, plan: "21 topics"});
  }],
  ["no picks: Practice says nothing; one pick reads only one, as the Practice page does", () => {
    assert.equal(at({rep: Object.assign({}, REP, {practice: []})}).practice, null);
    assert.equal(at({rep: Object.assign({}, REP, {practice: picks([0, 0])})}).practice, null);
    assert.equal(at({rep: Object.assign({}, REP, {practice: picks([0, 1])})}).practice, "only one");
    assert.equal(at({rep: Object.assign({}, REP, {practice: picks([1, 1])})}).practice, "1 of 2");
  }],
  ["Your plan: 21 topics, 1 topic, none", () => {
    assert.equal(at({}).plan, "21 topics");
    assert.equal(at({rep: Object.assign({}, REP, {gaps: topics(1)})}).plan, "1 topic");
    assert.equal(at({rep: Object.assign({}, REP, {gaps: []})}).plan, null);
  }],
  ["before the first import only the goal is known", () => {
    const first = {has_skills: false, gaps: topics(21), practice: picks([5, 5])};
    assert.deepEqual(at({rep: first}), {overview: null, focus: null, practice: null, plan: "21 topics"});
  }],
];

const out = [];
for (const [name, run] of cases) {
  try { run(); out.push({name, ok: true}); }
  catch (e) { out.push({name, ok: false, error: String(e && e.message || e)}); }
}
console.log(JSON.stringify(out));
