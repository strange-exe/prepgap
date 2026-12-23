"use strict";
// Runs, under node, what the page does with LeetCode's public lists and with the recent submissions of an import:
// the block of prepgap/static/app.js between "// lists:begin" and "// lists:end" (pure functions, no page).
// Started by tests/test_practice_lists.py, which reads the one JSON line this prints:
// [{"name": ..., "ok": true|false, "error": "..."}].
// A network call from that block would fail the run: fetch and XMLHttpRequest are replaced by functions that throw.
// Every title here is made up.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "app.js"), "utf8");
const from = source.indexOf("// lists:begin"), to = source.indexOf("// lists:end");
assert.ok(from >= 0 && to > from, "app.js has no lists:begin / lists:end block");
const NAMES = ["LC_SLUG", "problemUrl", "cleanProblem", "tagLine", "RECENT_SHOWN", "RECENT_EMPTY", "RECENT_DROPPED", "recentWords", "undoPlan", "undoWords",
  "dailyWords", "LIST_NOTE", "LIST_UNAVAILABLE", "listWords", "listFailure", "LC_EMPTY_KEY", "emptyRead", "emptyWrite", "asSaved", "lcTopicsWords", "LIST_FIRST", "firstRows"];
const refuse = () => { throw new Error("the list rules must not use the network"); };
const block = source.slice(from, to);
const g = new Function("fetch", "XMLHttpRequest", "document", "window", `"use strict";\n${block}\nreturn {${NAMES.join(", ")}};`)(refuse, refuse, undefined, undefined);

const storage = (start = {}) => {
  const kept = new Map(Object.entries(start)), removed = [];
  return {kept, removed, getItem: k => kept.has(k) ? kept.get(k) : null, setItem: (k, v) => { kept.set(k, String(v)); },
    removeItem: k => { removed.push(k); kept.delete(k); }};
};
const broken = () => ({getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); }});
const mark = (slug, title) => ({slug, title, url: "https://leetcode.com/problems/" + slug + "/"});
const HOSTILE = ["", " ", "Two-Sum", "two sum", "two_sum", "../two-sum", "two-sum/", "two-sum?x=1", "two-sum#a", "/two-sum", "two-sum\n", "a".repeat(121),
  "javascript:alert(1)", "https://evil.example/", "//evil.example", "two-sum/../../u/somebody", "%2e%2e", "two\u2010sum", "tw\u043E-sum", "<b>", "a b"];

const cases = [
  ["a link is built from a slug onto the one fixed address", () => {
    assert.equal(g.problemUrl("two-sum"), "https://leetcode.com/problems/two-sum/");
    assert.equal(g.problemUrl("3sum"), "https://leetcode.com/problems/3sum/");
    assert.equal(g.problemUrl("a".repeat(120)), "https://leetcode.com/problems/" + "a".repeat(120) + "/");
    assert.equal(String(g.LC_SLUG), "/^[a-z0-9-]{1,120}$/");
  }],
  ["anything that is not a slug builds no link at all", () => {
    for (const bad of HOSTILE) assert.equal(g.problemUrl(bad), "", JSON.stringify(bad));
    for (const bad of [null, undefined, 7, {}, ["two-sum"], true]) assert.equal(g.problemUrl(bad), "", String(bad));
  }],
  ["every link the block can build starts with the fixed address and ends in one slug", () => {
    for (const slug of ["two-sum", "a", "9", "-", "a-b-c-1"]) assert.match(g.problemUrl(slug), /^https:\/\/leetcode\.com\/problems\/[a-z0-9-]{1,120}\/$/);
  }],
  ["a problem keeps its metadata and loses the address the answer carried", () => {
    const p = g.cleanProblem({slug: "made-up-walk", title: "Made-Up Walk", url: "https://evil.example/x", difficulty: "Hard", status: "attempting",
      tags: ["Graph", "Array"], in_catalogue: false, max_hint: 2, hints: ["a hint that must not be kept"], content: "a statement", number: "9901", paid_only: false});
    assert.deepEqual(p, {slug: "made-up-walk", title: "Made-Up Walk", url: "https://leetcode.com/problems/made-up-walk/", difficulty: "Hard", status: "attempting",
      tags: ["Graph", "Array"], inCatalogue: false, max_hint: 0, hints: []});
    // Nothing but those nine fields: no statement, no snippet, no number rides along.
    assert.deepEqual(Object.keys(p).sort(), ["difficulty", "hints", "inCatalogue", "max_hint", "slug", "status", "tags", "title", "url"]);
  }],
  ["a problem with a bad slug or no title is left out", () => {
    for (const bad of HOSTILE) assert.equal(g.cleanProblem({slug: bad, title: "T"}), null, JSON.stringify(bad));
    for (const title of ["", "   ", null, undefined, 5, ["T"]]) assert.equal(g.cleanProblem({slug: "two-sum", title}), null);
    for (const bad of [null, undefined, "two-sum", 4, []]) assert.equal(g.cleanProblem(bad), null);
  }],
  ["a title or tag from LeetCode stays text: one line, cut to a length, never interpreted", () => {
    const p = g.cleanProblem({slug: "x", title: "  <img src=x onerror=alert(1)>\n\tSecond   line ", tags: ["<b>Graph</b>", "", 7, null, "  Two\nWords "], difficulty: "Impossible", status: "done"});
    assert.equal(p.title, "<img src=x onerror=alert(1)> Second line");
    assert.deepEqual(p.tags, ["<b>Graph</b>", "Two Words"]);
    assert.equal(p.difficulty, "");
    assert.equal(p.status, "todo");
    assert.equal(g.cleanProblem({slug: "x", title: "t".repeat(500)}).title.length, 200);
    assert.equal(g.cleanProblem({slug: "x", title: "T", tags: Array.from({length: 80}, (_, i) => "Tag " + i)}).tags.length, 30);
    assert.equal(g.cleanProblem({slug: "x", title: "T", tags: ["y".repeat(300)]}).tags[0].length, 60);
    assert.deepEqual(g.cleanProblem({slug: "x", title: "T", tags: "Graph"}).tags, []);
  }],
  ["only a catalogue problem keeps a hint level, and never more than three", () => {
    assert.equal(g.cleanProblem({slug: "x", title: "T", in_catalogue: true, max_hint: 2}).max_hint, 2);
    assert.equal(g.cleanProblem({slug: "x", title: "T", in_catalogue: true, max_hint: 9}).max_hint, 3);
    assert.equal(g.cleanProblem({slug: "x", title: "T", in_catalogue: true, max_hint: -1}).max_hint, 0);
    assert.equal(g.cleanProblem({slug: "x", title: "T", in_catalogue: "yes", max_hint: 2}).inCatalogue, false);
  }],
  ["tags are shown four at a time", () => {
    assert.equal(g.tagLine([]), "");
    assert.equal(g.tagLine(["Graph"]), "Graph");
    assert.equal(g.tagLine(["A", "B", "C", "D"]), "A \u00B7 B \u00B7 C \u00B7 D");
    assert.equal(g.tagLine(["A", "B", "C", "D", "E", "F"]), "A \u00B7 B \u00B7 C \u00B7 D \u00B7 and 2 more");
  }],
  ["an import that marked problems names them and hands exactly those to the Undo", () => {
    const r = g.recentWords({status: "marked", listed: 3, known: 3, marked: [mark("a-one", "A One"), mark("b-two", "B Two"), mark("c-three", "C Three")]}, false);
    assert.equal(r.text, "3 problems marked Solved from your recent LeetCode submissions: A One, B Two, C Three.");
    assert.deepEqual([r.slugs, r.quiet, [...r.was]], [["a-one", "b-two", "c-three"], false, []]);
    assert.equal(g.recentWords({status: "marked", marked: [mark("a-one", "A One")]}, true).text, "1 problem marked Solved from your recent LeetCode submissions: A One.");
  }],
  ["a long list names five and counts the rest, and the Undo still covers all of them", () => {
    const marked = Array.from({length: 9}, (_, i) => mark("p-" + i, "P" + i));
    const r = g.recentWords({status: "marked", marked}, false);
    assert.equal(g.RECENT_SHOWN, 5);
    assert.equal(r.text, "9 problems marked Solved from your recent LeetCode submissions: P0, P1, P2, P3, P4 and 4 more.");
    assert.deepEqual(r.slugs, marked.map(m => m.slug));
    assert.equal(g.recentWords({status: "marked", marked: marked.slice(0, 6)}, false).text, "6 problems marked Solved from your recent LeetCode submissions: P0, P1, P2, P3, P4 and 1 more.");
  }],
  ["a marked entry with a bad slug or no title is neither named nor undone, and a slug counts once", () => {
    const r = g.recentWords({status: "marked", marked: [mark("ok-one", "Ok One"), mark("../evil", "Evil"), {slug: "no-title"}, null, "x", mark("ok-one", "Again"), mark("ok-two", " Ok\nTwo ")]}, false);
    assert.deepEqual(r.slugs, ["ok-one", "ok-two"]);
    assert.equal(r.text, "2 problems marked Solved from your recent LeetCode submissions: Ok One, Ok Two.");
    assert.equal(g.recentWords({status: "marked", marked: [mark("BAD", "Bad")]}, false), null);
    assert.equal(g.recentWords({status: "marked", marked: "a-one"}, false), null);
  }],
  ["an empty list gets one quiet line the first time and none after", () => {
    const first = g.recentWords({status: "empty", marked: []}, false);
    assert.deepEqual(first, {text: g.RECENT_EMPTY, slugs: [], quiet: true});
    assert.equal(g.RECENT_EMPTY, "No recent submissions were visible on your LeetCode profile, so nothing was marked. LeetCode lets you hide them; you can still mark problems here.");
    assert.equal(g.recentWords({status: "empty", marked: []}, true), null);
  }],
  ["an empty list is never read as nothing solved", () => {
    for (const said of [g.RECENT_EMPTY, g.RECENT_DROPPED]) assert.doesNotMatch(said, /solved nothing|no problems solved|have not solved|haven.t solved|all (of )?your/i);
  }],
  ["a list that marked nothing new says nothing, and a dropped one says the counts are in", () => {
    assert.equal(g.recentWords({status: "nothing_new", listed: 4, known: 2, marked: []}, false), null);
    assert.deepEqual(g.recentWords({status: "dropped", marked: []}, true), {text: g.RECENT_DROPPED, slugs: [], quiet: true});
    assert.match(g.RECENT_DROPPED, /no problem was marked\. Your counts were imported as usual\.$/);
    for (const odd of [null, undefined, "marked", 3, {}, {status: "other"}]) assert.equal(g.recentWords(odd, false), null);
  }],
  ["the Undo sets back exactly what the import marked and is still marked by it", () => {
    const solved = [{slug: "a-one", marked_by_import: true, max_hint: 0}, {slug: "b-two", marked_by_import: true, max_hint: 0},
      {slug: "mine", marked_by_import: false, max_hint: 0}, {slug: "older-import", marked_by_import: true, max_hint: 0}];
    assert.deepEqual(g.undoPlan(["a-one", "b-two"], solved, new Map()), [{slug: "a-one", status: "todo"}, {slug: "b-two", status: "todo"}]);
  }],
  ["a problem the person changed after the import is left alone", () => {
    // Set back by hand (gone from the list), or marked again by hand (no longer the import's mark).
    const solved = [{slug: "b-two", marked_by_import: false, max_hint: 0}, {slug: "c-three", marked_by_import: true, max_hint: 0}];
    assert.deepEqual(g.undoPlan(["a-one", "b-two", "c-three"], solved, new Map()), [{slug: "c-three", status: "todo"}]);
    assert.deepEqual(g.undoPlan(["a-one"], [{slug: "a-one", max_hint: 0}], new Map()), []);            // the flag missing is not the flag set
    assert.deepEqual(g.undoPlan(["a-one"], [{slug: "a-one", marked_by_import: "true", max_hint: 0}], new Map()), []);
  }],
  ["nothing outside the import's own set can be undone", () => {
    const solved = [{slug: "mine", marked_by_import: false}, {slug: "older-import", marked_by_import: true}];
    assert.deepEqual(g.undoPlan([], solved, new Map()), []);
    assert.deepEqual(g.undoPlan(["not-there"], solved, new Map()), []);
    assert.deepEqual(g.undoPlan(["a-one"], null, new Map()), []);
    assert.deepEqual(g.undoPlan(["BAD/slug"], [{slug: "BAD/slug", marked_by_import: true}], new Map()), []);
  }],
  ["a problem goes back to where it was: Attempting if it was that or has an opened hint", () => {
    const solved = [{slug: "a-one", marked_by_import: true, max_hint: 0}, {slug: "b-two", marked_by_import: true, max_hint: 2}, {slug: "c-three", marked_by_import: true, max_hint: 0}];
    const before = new Map([["a-one", "attempting"], ["c-three", "todo"]]);
    assert.deepEqual(g.undoPlan(["a-one", "b-two", "c-three"], solved, before),
      [{slug: "a-one", status: "attempting"}, {slug: "b-two", status: "attempting"}, {slug: "c-three", status: "todo"}]);
    assert.deepEqual(g.undoPlan(["c-three"], solved, {"c-three": "attempting"}), [{slug: "c-three", status: "todo"}]);   // not a Map: not trusted
    for (const step of g.undoPlan(["a-one", "b-two", "c-three"], solved, before)) assert.notEqual(step.status, "solved");
    // To do chosen by hand after a hint was opened is To do again, not Attempting.
    assert.deepEqual(g.undoPlan(["b-two"], solved, new Map([["b-two", "todo"]])), [{slug: "b-two", status: "todo"}]);
  }],
  ["what a problem was comes from the import's answer, also for a problem the page does not show", () => {
    // "far-away" was set to Attempting in a topic list that is not open now, and has no opened hint.
    const r = g.recentWords({status: "marked", marked: [{...mark("far-away", "Far Away"), was: "attempting"}, {...mark("a-one", "A One"), was: "todo"},
      {...mark("b-two", "B Two"), was: null}, {...mark("c-three", "C Three"), was: "solved"}, {...mark("d-four", "D Four"), was: {}}]}, false);
    assert.deepEqual([...r.was], [["far-away", "attempting"], ["a-one", "todo"]]);       // only the two statuses an Undo may set
    const solved = ["far-away", "a-one", "b-two", "c-three", "d-four"].map(slug => ({slug, marked_by_import: true, max_hint: 0}));
    assert.deepEqual(g.undoPlan(r.slugs, solved, r.was).map(s => s.status), ["attempting", "todo", "todo", "todo", "todo"]);
  }],
  ["after a save the goal form shows the saved spelling of a topic and changes nothing else", () => {
    const saved = ["Monotonic Stack", "dp", "Made Up Topic", "Grph"];
    assert.deepEqual(g.asSaved(["monotonic   stack", "dp", "MADE UP TOPIC", "Grph"], saved), saved);
    assert.deepEqual(g.asSaved(["dp", "heap"], ["dp", "heap"]), ["dp", "heap"]);                       // a short form stays as typed
    assert.deepEqual(g.asSaved(["graph", "not saved"], ["Trie"]), ["graph", "not saved"]);             // no saved name: as typed
    for (const odd of [null, undefined, "Monotonic Stack", {}, [3, null]]) assert.deepEqual(g.asSaved(["monotonic stack"], odd), ["monotonic stack"]);
  }],
  ["the tag names the server holds are listed as text, and nothing is listed when it holds none", () => {
    assert.equal(g.lcTopicsWords(["Monotonic Stack", "Made Up Topic"]),
      "Also recognised, from LeetCode\u2019s list of topic tags as prepgap\u2019s server holds it now: Monotonic Stack, Made Up Topic.");
    for (const none of [[], null, undefined, "Array", [3, null, ""]]) assert.equal(g.lcTopicsWords(none), "");
    assert.equal(g.lcTopicsWords(["<b>x</b>", " a\nb "]), "Also recognised, from LeetCode\u2019s list of topic tags as prepgap\u2019s server holds it now: <b>x</b>, a b.");
    assert.equal(g.lcTopicsWords(Array.from({length: 300}, (_, i) => "T" + i)).split(": ")[1].split(", ").length, 200);
  }],
  ["on a narrow screen a long list starts with eight rows, and a short one is never cut", () => {
    assert.equal(g.LIST_FIRST, 8);
    assert.deepEqual([20, 11, 10, 9, 8, 3, 0].map(n => g.firstRows(n, true)), [8, 8, 10, 9, 8, 3, 0]);      // never a button for one or two rows
    assert.deepEqual([20, 11, 10, 0].map(n => g.firstRows(n, false)), [20, 11, 10, 0]);                    // a wide screen shows them all
  }],
  ["the Undo says what it did, and says so when it did only part", () => {
    assert.equal(g.undoWords(1, 1, ""), "1 problem is no longer marked Solved.");
    assert.equal(g.undoWords(7, 7, ""), "7 problems are no longer marked Solved.");
    assert.equal(g.undoWords(0, 0, ""), "Nothing to undo: none of those problems is still marked by the import.");
    assert.equal(g.undoWords(2, 5, "You are offline."), "2 of 5 problems were set back. The rest could not be changed: You are offline.");
    assert.equal(g.undoWords(0, 3, "Too many requests."), "0 of 3 problems were set back. The rest could not be changed: Too many requests.");
  }],
  ["the daily problem is related to the goal with the report's own numbers", () => {
    const rows = [{topic: "Graph", solved: 3, target: 15, left: 12}, {topic: "Trie", solved: 0, target: 5, left: 5}, {topic: "Array", solved: 40, target: 30, left: 0},
      {topic: "String", solved: 30, target: 30, left: 0}];
    assert.deepEqual(g.dailyWords(["Graph", "Array"], rows), {gap: true, text: "One of your gaps: Graph is in your goal and under target (3 of 15 solved)."});
    assert.deepEqual(g.dailyWords(["Graph", "Trie", "Array", "Graph"], rows), {gap: true, text: "In your gaps: Graph and Trie are in your goal and under target (Graph 3 of 15, Trie 0 of 5)."});
    assert.deepEqual(g.dailyWords(["Array"], rows), {gap: false, text: "Not one of your gaps, but good practice: Array is in your goal and already at target."});
    assert.deepEqual(g.dailyWords(["Array", "String"], rows), {gap: false, text: "Not one of your gaps, but good practice: Array and String are in your goal and already at target."});
  }],
  ["a daily problem outside the goal is said to be outside it", () => {
    const none = {gap: false, text: "Not one of your gaps, but good practice: none of its topics is in your goal."};
    assert.deepEqual(g.dailyWords(["Made Up Topic"], [{topic: "Graph", solved: 0, target: 5, left: 5}]), none);
    assert.deepEqual(g.dailyWords([], [{topic: "Graph", solved: 0, target: 5, left: 5}]), none);
    assert.deepEqual(g.dailyWords(null, null), none);
    assert.deepEqual(g.dailyWords(["Graph"], []), none);
  }],
  ["a loaded list says how many it shows, of how many", () => {
    const d = {name: "Graph", difficulty: "", shown: 20, matching: 27, held: 27, total: 61, stale: false, day: ""};
    assert.equal(g.listWords(d), "20 problems from LeetCode\u2019s list for Graph. These are the first 20 of the 27 prepgap holds. LeetCode lists 61 under this topic; the link above opens them all.");
    assert.equal(g.listWords({...d, difficulty: "Hard", shown: 9, matching: 9}), "9 Hard problems from LeetCode\u2019s list for Graph. LeetCode lists 61 under this topic; the link above opens them all.");
    assert.equal(g.listWords({...d, shown: 1, matching: 1, held: 1, total: 1}), "1 problem from LeetCode\u2019s list for Graph.");
    assert.match(g.listWords({...d, stale: true, day: "22 Dec 2026"}), / This copy is from 22 Dec 2026: LeetCode could not be asked again just now\.$/);
    assert.doesNotMatch(g.listWords({...d, stale: true, day: ""}), /This copy/);
  }],
  ["an empty list is told apart from an empty filter", () => {
    assert.equal(g.listWords({name: "Trie", difficulty: "", shown: 0, matching: 0, held: 0, total: 0}), "LeetCode\u2019s list for Trie holds no problem prepgap can show. The link above still opens the topic on LeetCode.");
    assert.equal(g.listWords({name: "Trie", difficulty: "Hard", shown: 0, matching: 0, held: 12, total: 40}),
      "None of the 12 problems prepgap holds for Trie is Hard. Choose another difficulty, or use the link above for the whole topic on LeetCode.");
    assert.equal(g.listWords({name: "Trie", difficulty: "Hard", shown: 0, matching: 0, held: 0, total: 0}), "LeetCode\u2019s list for Trie holds no problem prepgap can show. The link above still opens the topic on LeetCode.");
  }],
  ["a list that cannot be had says so and points at the plain link", () => {
    assert.equal(g.LIST_UNAVAILABLE, "LeetCode\u2019s list is not available right now. The link above still opens the topic on LeetCode.");
    assert.deepEqual(g.listFailure({code: "unavailable", kind: "http", message: "m"}), {off: false, again: true, text: g.LIST_UNAVAILABLE});
    assert.deepEqual(g.listFailure({kind: "http"}), {off: false, again: true, text: g.LIST_UNAVAILABLE});
    assert.deepEqual(g.listFailure(null), {off: false, again: true, text: g.LIST_UNAVAILABLE});
    assert.equal(g.LIST_NOTE, "Links only: prepgap has hints only where a row says so. Problems that need a paid LeetCode subscription are left out.");
  }],
  ["switched off stops the lists, an unknown topic offers no second try, and a lost connection does", () => {
    const off = g.listFailure({code: "not_available", kind: "http"});
    assert.deepEqual([off.off, off.again], [true, false]);
    assert.equal(off.text, "Problem lists from LeetCode are switched off on this server. The link above still opens the topic on LeetCode.");
    const unknown = g.listFailure({code: "unknown_topic", kind: "http"});
    assert.deepEqual([unknown.off, unknown.again], [false, false]);
    assert.equal(g.listFailure({kind: "offline"}).text, "You are offline, so the list could not be loaded.");
    for (const kind of ["network", "timeout", "waking"]) {
      const f = g.listFailure({kind});
      assert.deepEqual([f.off, f.again], [false, true]);
      assert.match(f.text, /server did not answer, so the list could not be loaded\. Try again in a moment\.$/);
    }
    // Only the server's own word switches the lists off.
    for (const e of [{kind: "offline"}, {kind: "network"}, {code: "unavailable"}, {code: "unknown_topic"}, {code: 404}, {}]) assert.equal(g.listFailure(e).off, false);
  }],
  ["no sentence of the block claims more than the list can know", () => {
    const said = [g.RECENT_EMPTY, g.RECENT_DROPPED, g.LIST_NOTE, g.LIST_UNAVAILABLE, g.undoWords(1, 1, ""), g.undoWords(0, 0, ""),
      g.recentWords({status: "marked", marked: [mark("a-one", "A One")]}, false).text, g.dailyWords(["Graph"], [{topic: "Graph", solved: 0, target: 5, left: 5}]).text].join(" ");
    assert.doesNotMatch(said, /every problem you|everything you|all your solved|all the problems you|official|guarantee|always/i);
  }],
  ["the quiet line is remembered per account, and forgotten on request", () => {
    const s = storage();
    assert.equal(g.LC_EMPTY_KEY, "prepgap-lc-empty-said");
    assert.equal(g.emptyRead(s, "asha"), false);
    assert.equal(g.emptyWrite(s, "asha"), true);
    assert.deepEqual([...s.kept], [["prepgap-lc-empty-said", "asha"]]);   // the account name and nothing else
    assert.equal(g.emptyRead(s, "asha"), true);
    assert.equal(g.emptyRead(s, "ravi"), false);                          // another account on the same browser has not read it
    assert.equal(g.emptyRead(s, ""), false);
    assert.equal(g.emptyWrite(s, ""), true);
    assert.deepEqual(s.removed, ["prepgap-lc-empty-said"]);
    assert.equal(g.emptyRead(s, "asha"), false);
  }],
  ["storage that refuses is not an error", () => {
    assert.equal(g.emptyRead(broken(), "asha"), false);
    assert.equal(g.emptyWrite(broken(), "asha"), false);
    assert.equal(g.emptyWrite(broken(), ""), false);
  }],
  ["the block touches no page and no network", () => {
    assert.doesNotMatch(block, /\bfetch\(|XMLHttpRequest|\bapi\(|document\.|window\.|localStorage|innerHTML|\$\(/);
    // The one address in it is the fixed start of a problem link.
    assert.deepEqual(block.match(/https?:\/\/[^\s"'`<>)]+/g), ["https://leetcode.com/problems/"]);
  }],
];

const out = [];
for (const [name, run] of cases) {
  try { run(); out.push({name, ok: true}); }
  catch (e) { out.push({name, ok: false, error: String(e && e.message || e)}); }
}
console.log(JSON.stringify(out));
