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

// The bar's layout: the block between "// bar:begin" and "// bar:end" (numbers only, no page).
const barFrom = source.indexOf("// bar:begin"), barTo = source.indexOf("// bar:end");
assert.ok(barFrom >= 0 && barTo > barFrom, "app.js has no bar:begin / bar:end block");
const {barSegments, levelBars, BAR_W, BAR_GAP, BAR_MIN} = new Function(`"use strict";\n${source.slice(barFrom, barTo)}\nreturn {barSegments, levelBars, BAR_W, BAR_GAP, BAR_MIN};`)();
const near = (a, b, what) => assert.ok(Math.abs(a - b) < 1e-9, `${what}: ${a} is not ${b}`);
// Every rule a bar must keep, whatever the counts.
function checkBar(counts) {
  const what = counts.join("/"), segs = barSegments(counts), live = counts.map((n, i) => [n, i]).filter(([n]) => n > 0).map(([, i]) => i);
  assert.deepEqual(segs.map(s => s.i), live, what + ": one segment for each count above 0, in order");
  if (!segs.length) return segs;
  near(segs[0].x, 0, what + " starts at the left edge");
  near(segs[segs.length - 1].x + segs[segs.length - 1].width, BAR_W, what + " ends at the right edge, with no bare track after it");
  for (let k = 0; k < segs.length; k++) {
    assert.ok(segs[k].width >= BAR_MIN - 1e-9, `${what}: segment ${k} is ${segs[k].width} wide, under the minimum`);
    if (k) near(segs[k].x - (segs[k - 1].x + segs[k - 1].width), BAR_GAP, what + " gap before segment " + k);
  }
  return segs;
}

const cases = [
  ["a few Hard among hundreds solved are still drawn", () => {
    for (const counts of [[300, 20, 2], [300, 100, 3], [500, 498, 2], [150, 40, 1], [2000, 1500, 1]]) {
      const hard = checkBar(counts)[2];
      near(hard.width, BAR_MIN, counts.join("/") + " Hard");
    }
    // The same for a few Easy, or a few Medium between two large counts.
    near(checkBar([3, 300, 100])[0].width, BAR_MIN, "3/300/100 Easy");
    near(checkBar([400, 1, 400])[1].width, BAR_MIN, "400/1/400 Medium");
    // Two small counts beside one large one: both get the minimum and the large one gives up the room.
    const two = checkBar([1, 1000, 1]);
    near(two[0].width, BAR_MIN, "1/1000/1 Easy"); near(two[2].width, BAR_MIN, "1/1000/1 Hard");
    near(two[1].width, BAR_W - 2 * BAR_GAP - 2 * BAR_MIN, "1/1000/1 Medium");
  }],
  ["the minimum can be seen on the narrowest bar and the gap is a gap", () => {
    // About 248 px on a 320 px screen. 3 px is the least that still reads as a block of colour.
    assert.ok(BAR_MIN * 248 / BAR_W >= 3, "minimum segment under 3 px at 248 px");
    assert.ok(BAR_GAP * 248 / BAR_W >= 1.5, "gap under 1.5 px at 248 px");
    assert.ok(BAR_GAP * 700 / BAR_W <= 6, "gap over 6 px on a wide bar");
  }],
  ["segments that are not small keep their proportion of the room", () => {
    const segs = checkBar([222, 98, 8]), room = BAR_W - 2 * BAR_GAP;
    near(segs[0].width, 222 / 328 * room, "Easy"); near(segs[1].width, 98 / 328 * room, "Medium"); near(segs[2].width, 8 / 328 * room, "Hard");
    const even = checkBar([5, 5, 5]);
    near(even[0].width, even[1].width, "equal counts"); near(even[1].width, even[2].width, "equal counts");
  }],
  ["a count of 0 draws no segment and takes no gap", () => {
    assert.deepEqual(barSegments([0, 0, 0]), []);
    assert.deepEqual(barSegments([7, 0, 0]), [{i: 0, x: 0, width: BAR_W}]);
    assert.deepEqual(barSegments([0, 0, 4]), [{i: 2, x: 0, width: BAR_W}]);
    const two = checkBar([10, 0, 30]);
    near(two[0].width, (BAR_W - BAR_GAP) / 4, "10/0/30 Easy");
    checkBar([0, 1, 900]); checkBar([1, 1, 0]); checkBar([1, 0, 1]);
  }],
  ["odd values never give a negative or missing width", () => {
    for (const counts of [[-3, 5, 2], [NaN, 5, 2], [undefined, 1, 1], ["12", "3", "1"], [1e9, 1, 1], [0.5, 0.25, 0.25]])
      for (const s of checkBar(counts.map(n => Math.max(0, Number(n) || 0)))) assert.ok(Number.isFinite(s.x) && Number.isFinite(s.width) && s.width > 0);
    assert.deepEqual(barSegments([-3, NaN, undefined]), []);
    assert.equal(barSegments(["12", "3", "1"]).length, 3);
  }],
  ["in the app each difficulty has its own bar: the largest count fills the row", () => {
    assert.deepEqual(levelBars([70, 44, 6]).map(w => Math.round(w)), [BAR_W, Math.round(44 / 70 * BAR_W), Math.round(6 / 70 * BAR_W)]);
    assert.deepEqual(levelBars([5, 5, 5]), [BAR_W, BAR_W, BAR_W]);
    near(levelBars([0, 0, 9])[2], BAR_W, "0/0/9 Hard");
  }],
  ["a count of 0 has no bar and a small count is never thinner than the minimum", () => {
    assert.deepEqual(levelBars([0, 0, 0]), [0, 0, 0]);
    assert.deepEqual(levelBars([12, 0, 3]).map(w => w > 0), [true, false, true]);
    near(levelBars([2000, 1500, 1])[2], BAR_MIN, "2000/1500/1 Hard");
    near(levelBars([1, 900, 0])[0], BAR_MIN, "1/900/0 Easy");
    for (const counts of [[-3, 5, 2], [NaN, 5, 2], [undefined, 1, 1], ["12", "3", "1"], [1e9, 1, 1], [0.5, 0.25, 0.25]])
      for (const w of levelBars(counts)) assert.ok(Number.isFinite(w) && w >= 0 && w <= BAR_W, counts + " -> " + w);
    assert.deepEqual(levelBars([-3, NaN, undefined]), [0, 0, 0]);
  }],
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
