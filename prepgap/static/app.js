"use strict";
// This file (with theme.js, landing.js and the stylesheets) is served from
// /static/ instead of sitting inline in the page: the server's
// Content-Security-Policy allows scripts and styles only from our own origin,
// with no 'unsafe-inline'. Nothing here may use eval, a string passed to
// setTimeout, or style="" attributes. Sizes that come from data are set through
// the CSSOM (element.style.setProperty), which the policy allows.
//
// What is on screen is one of three things: the loader (asking the server who
// we are), the landing page (signed out; static markup, driven by landing.js),
// or the app (signed in; everything in it is drawn here from /api/me/report).

// ---- helpers ----------------------------------------------------------------
const $ = id => document.getElementById(id);
const root = document.documentElement;
// el("a", {href: u, class: "x"}, "text", childNode...) -> element. Strings become
// text nodes, so server and user data are never parsed as HTML.
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}
const SVG = "http://www.w3.org/2000/svg";
// s("rect", {x: 1, class: "x"}, child...) -> SVG element. Geometry goes in SVG
// attributes and colour in classes: no style attribute is ever written.
function s(tag, attrs, ...kids) {
  const n = document.createElementNS(SVG, tag);
  for (const k in attrs || {}) if (attrs[k] != null) n.setAttribute(k, attrs[k]);
  for (const c of kids) if (c != null) n.append(c);
  return n;
}
// Line icons, 24 px grid, drawn with the same stroke as the ones in the page.
const ICONS = {
  ext: [["path", {d: "M9 7h8v8M17 7L7 17"}]],
  chev: [["path", {d: "M9 6l6 6-6 6"}]],
  check: [["path", {d: "M5 12.5l4.5 4.5L19 7.5"}]],
  x: [["path", {d: "M6 6l12 12M18 6L6 18"}]],
  lock: [["rect", {x: 5.5, y: 11, width: 13, height: 9, rx: 2.5}], ["path", {d: "M8.5 11V8a3.5 3.5 0 0 1 7 0v3"}]],
};
function ico(name, cls) {
  return s("svg", {class: "ico" + (cls ? " " + cls : ""), viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false"},
    ...ICONS[name].map(([tag, attrs]) => s(tag, attrs)));
}
// External links: new tab, noopener so the opened site gets no handle on this
// page, and the new-tab behaviour is announced to screen readers. Only https
// URLs become links; anything else (a javascript: URL, say) is shown as text.
function ext(url, attrs, ...kids) {
  let ok = false;
  try { ok = new URL(url).protocol === "https:"; } catch (e) {}
  if (!ok) return el("span", null, ...kids);
  return el("a", Object.assign({href: url, target: "_blank", rel: "noopener noreferrer"}, attrs), ...kids, el("span", {class: "vh"}, ", opens in a new tab"));
}
// A title that links out. The arrow is tied to the last word, so it can never
// wrap onto a line of its own.
function titleLink(url, title) {
  const words = title.split(" "), last = words.pop();
  return ext(url, null, words.length ? words.join(" ") + " " : null, el("span", {class: "nb"}, last, ico("ext")), el("span", {class: "vh"}, " on LeetCode"));
}
// words:begin -- sentences with a count in them. Pure text, no page: tests/words_harness.js runs this block under node.
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
// After "N of M" the noun stays plural ("1 of 21 goal topics"); only the verb follows the count.
const findingTail = (n, nothing) => nothing ? ` goal topics ${n === 1 ? "has" : "have"} nothing counted yet.` : ` goal topics ${n === 1 ? "is" : "are"} still under target.`;
// The text alternative of the coverage chart. c: {covered, total, percent, zero, topics, absent, short, met, imported}.
// `imported` is true when the counts came from an import by username: a topic that is absent was then left out
// of LeetCode's answer, not out of a paste.
function covCaption(c) {
  const missing = c.total - c.covered;
  const why = !c.absent ? "" : c.imported ? (c.zero === 1 ? ", because LeetCode did not list it" : `, ${c.absent} of them because LeetCode did not list ${c.absent === 1 ? "it" : "them"}`)
    : c.zero === 1 ? ", because it is not in your paste"
    : `, ${c.absent} of them because ${c.absent === 1 ? "it is" : "they are"} not in your paste`;
  return `${c.covered} of ${c.total} target problems ${c.covered === 1 ? "is" : "are"} covered, ${c.percent} percent. ${missing} ${missing === 1 ? "is" : "are"} missing. `
    + `${c.zero} of ${c.topics} topics ${c.zero === 1 ? "has" : "have"} nothing counted${why}; ${c.short} ${c.short === 1 ? "is" : "are"} under target; `
    + `${c.met} ${c.met === 1 ? "has met its target" : "have met their target"}.`;
}
const moreToTarget = (solved, target, left) => `You have ${solved} of ${target}: ${left} more ${left === 1 ? "reaches" : "reach"} the target.`;
const restOutside = (topics, solved) => topics === 1 ? `And 1 more topic with ${solved} solved. ` : `And ${topics} more topics with ${solved} solved between them. `;
// A day in the history can rest on an import or on a paste, and the history does not say which: the sentence fits both.
const notInThisPaste = n => n === 1 ? "1 goal topic was missing from what was saved that day and counts as 0." : `${n} goal topics were missing from what was saved that day and count as 0.`;
// Where to go when every target is met. More weeks would not help: targets only shrink at 8 weeks or fewer.
const RAISE = "To see more, raise a target or add company topics in Your plan.";
// The short reason a topic is in Fix first. `single`: its slot holds one topic. `absent`: how many of the slot's topics
// the saved counts do not list, and `where` says which: "not listed by LeetCode" or "not in your paste". Such a
// topic is counted as 0, and the line says so instead of leaving it to look like a measured zero.
function fixLine({single, weight, solved, target, left, absent, where}) {
  const base = single ? `Weight ${weight} of 5, ${solved ? `${left} missing` : "nothing counted"}.` : solved ? `${solved} of ${target} counted.` : "Nothing counted yet.";
  if (!absent) return base;
  return base + (single ? ` ${where.charAt(0).toUpperCase()}${where.slice(1)}, so it is counted as 0.` : ` ${absent === 1 ? "1 topic is" : `${absent} topics are`} ${where}, counted as 0.`);
}
// words:end
// guide:begin -- the rules of the skills card. Pure functions, no page: tests/guide_harness.js runs this block under node.
// A LeetCode username is used for two things. The import: our own server asks LeetCode for that name's public
// solved counts and recent accepted submissions when the person presses the button (the page never contacts LeetCode itself). And the link
// to the profile, which the person opens. A name is letters, digits, "_" and "-", at most 40 characters: both
// the set and the length are our own cautious guess (PROVISIONAL), and the server holds the same rule
// (leetcode.USERNAME_PATTERN; a test compares the two). A name outside it is refused, never repaired.
const LC_HOME = "https://leetcode.com/";
const LC_NAME = /^[A-Za-z0-9_-]{1,40}$/;
// A pasted profile address: leetcode.com/u/<name>/, with or without https:// and www. The host is matched
// from the first character, so "leetcode.com.example.org" or "leetcode.com@example.org" is another site.
const LC_PROFILE = /^(?:https?:\/\/)?(?:www\.)?leetcode\.com\/u\/([^\/?#\s]+)\/?(?:[?#]\S*)?$/i;
const LC_SITE = /^(?:https?:\/\/)?(?:www\.)?leetcode\.com(?:[\/?#]|$)/i;
// lcProfile(what was typed) -> {name, url}, or {error} with a sentence for the field. Empty input is not
// an error: it means "no username", and the link goes to LeetCode's front page.
function lcProfile(raw) {
  const text = String(raw == null ? "" : raw).trim();
  if (!text) return {name: "", url: LC_HOME};
  const own = LC_PROFILE.exec(text);
  let name = own ? own[1] : text;
  if (!own && LC_SITE.test(text))
    return {error: "That LeetCode address is not a profile. A profile address looks like leetcode.com/u/your-username/. You can also type the username alone."};
  if (!own && /[\/:.]/.test(text))
    return {error: "That is not a LeetCode profile address, so it was not used. Type your username alone, or paste the address of your own profile: leetcode.com/u/your-username/."};
  if (!LC_NAME.test(name))
    return {error: "A username here can have letters, digits, _ and - only, and at most 40 characters. If yours is different, prepgap cannot look it up: paste your Skills panel by hand instead."};
  return {name, url: LC_HOME + "u/" + encodeURIComponent(name) + "/"};
}
// Where the username is kept: this browser's storage, next to the name of the prepgap account that typed it.
const LC_KEY = "prepgap-lc-user";
// lcRead(storage, signed-in account name) -> the username kept for that account, or "". An entry that belongs
// to a different account is removed there and then: on a shared computer the person before you may have closed
// the tab without signing out. With nobody signed in it is left alone, for the same person coming back.
function lcRead(store, account) {
  try {
    const v = JSON.parse(store.getItem(LC_KEY) || "null");
    if (!v || !account) return "";
    if (v.account !== account) { store.removeItem(LC_KEY); return ""; }
    return typeof v.name === "string" ? lcProfile(v.name).name || "" : "";   // checked again: storage is not trusted
  } catch (e) { return ""; }
}
// lcWrite(storage, account, name) -> true when the storage took it. An empty name, or nobody signed in, removes the entry.
function lcWrite(store, account, name) {
  try { if (name && account) store.setItem(LC_KEY, JSON.stringify({account, name})); else store.removeItem(LC_KEY); return true; }
  catch (e) { return false; }
}
// Fewer topics than this in a paste is worth a question. An estimate (PROVISIONAL): someone who has solved
// little really does have this few, which is why the note asks and never blocks.
const FEW_TOPICS = 6;
const LC_GROUPS = ["Advanced", "Intermediate", "Fundamental"];
// pasteDoubts(the pasted text, how many topics the server read) -> null, or {strong, step, text}: what looks
// incomplete and which step of the guide fixes it. It reads the text only; what is stored is not touched.
// Only the words "Show more" in the paste are strong evidence (strong: true): they are the unexpanded link
// itself. Few topics or a missing group is just as often an honest small profile, so that note is a quiet
// one (strong: false) that says the innocent reading first; the page does not reopen the guide for it.
// A group name is looked for anywhere in the text, so a paste whose line breaks were lost is not told it
// has no groups. That paste has its own trouble: the importer reads line by line and strips a group name
// from the start of a line only, so "Intermediate Math x79" in the middle of a line is kept under that name.
function pasteDoubts(text, parsed) {
  text = String(text);
  // "Show more" counts only from the first group name on: the Languages block above Skills on a LeetCode
  // profile has a "Show more" of its own, and catching that one in the selection says nothing about Skills.
  // ("Show less", which an opened group shows, never matches.)
  const first = text.search(/\b(?:advanced|intermediate|fundamental)\b/i);
  const more = /show\s+more/i.test(first < 0 ? text : text.slice(first)), few = parsed < FEW_TOPICS;
  const missing = LC_GROUPS.filter(g => !new RegExp("\\b" + g + "\\b", "i").test(text));
  const glued = text.split(/\r?\n/).some(l => /\w.*\b(?:advanced|intermediate|fundamental)\b.*[x\u00D7]\s*\d/i.test(l));
  if (!more && !few && !missing.length && !glued) return null;
  const groups = missing.length === 3 ? "none of the three group names (Advanced, Intermediate, Fundamental)"
    : missing.length ? `no ${missing.join(" or ")} group` : "";
  const count = parsed === 1 ? "only 1 topic was read" : `only ${parsed} topics were read`;
  const joined = "a group name is in the middle of a line, so the line breaks may have been lost and a topic may be saved with the group name in front of it";
  const fix = [];
  if (more || few) fix.push("press every \u201CShow more\u201D (step 3)");
  if (missing.length || glued) fix.push("select from the first group name to the last topic (step 4)");
  if (more) {
    const why = ["it contains the words \u201CShow more\u201D, so a group was probably not expanded", groups && "it has " + groups, few && count, glued && joined];
    return {strong: true, step: 3,
      text: `This paste may be cut short: ${why.filter(Boolean).join("; ")}. It is saved as it is. If you have solved more than it shows, ${fix.join(" and ")}, then paste again.`};
  }
  const what = [groups && "this paste has " + groups, few && count, glued && joined].filter(Boolean);
  const fine = [few ? "that is all you have solved so far" : missing.length && missing.length < 3 ? `you have not solved any ${missing.join(" or ")} topics yet` : "",
    missing.length === 3 ? "you typed the topics yourself" : ""].filter(Boolean);
  const when = [(few || missing.length) && "you have solved more", glued && "a topic in your report has a group name in front of it"].filter(Boolean);
  return {strong: false, step: few ? 3 : 4,
    text: `Worth a check: ${what.join("; ")}. It is saved as it is. ` + (fine.length ? `If ${fine.join(" or ")}, this is fine. ` : "")
      + `If ${when.join(", or ")}, ${fix.join(" and ")}, then paste again.`};
}
// How long a limit still lasts, in words. The server sends whole seconds (retry_after); anything else reads as "a moment".
function waitWords(seconds) {
  const s = Math.ceil(Number(seconds));
  if (!Number.isFinite(s) || s <= 0) return "a moment";
  if (s <= 90) return s === 1 ? "1 second" : `${s} seconds`;
  if (s < 5400) return `about ${Math.ceil(s / 60)} minutes`;
  const h = Math.ceil(s / 3600);
  return h === 1 ? "about 1 hour" : `about ${h} hours`;
}
// What follows the server's own sentence when an import fails, by the code the server sends with it (web.py
// LC_ERRORS). The server's sentence already says to paste instead; this says where the way to do that is.
const LC_STEPS = "The steps for pasting are open below.";
const LC_ASKED = "LeetCode was asked for this account a moment ago.";
const LC_NEXT = {
  bad_username: "Your username is the last part of your profile address, leetcode.com/u/your-username/.",
  unknown_user: "Your username is the last part of your profile address, leetcode.com/u/your-username/.",
  refused: "You did nothing wrong. " + LC_STEPS,
  no_topics: "If that is your username and you have solved problems there, paste your Skills panel instead. " + LC_STEPS,
};
// lcFailure(the error net.js made of the server's answer) -> null when the server named no reason (it did not
// answer at all, or the session ended: the paste would fail the same way), else what the card does:
//   reason  the server's fixed sentence          next   what to do now
//   field   the username is what is wrong: mark the box and keep the keyboard in it
//   link    offer "Open LeetCode" next to the words
//   off     the import is switched off on this server: the card stops offering it
//   calm    a limit that is only a wait, not a failed fetch: said in a line where the person is, and nothing opens
// A fetch that failed opens the paste by hand and its guide (paste, guide): that is the only time they open by
// themselves. A code this page does not know yet is treated like any other failure.
// A limit is a failed fetch only when it leaves the person with nothing. The wait of a minute per account
// (limit "cooldown") never does: LeetCode was asked for this account a moment ago. And with counts of their
// own already saved (`own`), no limit does: nothing is missing, the refresh only has to wait.
function lcFailure(e, own) {
  if (!e || typeof e.code !== "string" || !e.code) return null;
  const field = e.code === "unknown_user" || e.code === "bad_username", limited = e.code === "limited";
  const calm = limited && (e.limit === "cooldown" || !!own);
  const wait = limited ? `You can import again in ${waitWords(e.wait)}.` : "";
  const next = calm ? wait : limited ? `${wait} ${LC_STEPS}` : LC_NEXT[e.code] || LC_STEPS;
  // The server's sentence for the minute's wait offers the paste; a minute is not worth a paste, so the page says only what happened.
  const reason = limited && e.limit === "cooldown" ? LC_ASKED : String(e.message || "");
  return {code: e.code, reason, next, field, link: field, off: e.code === "not_available", calm, paste: !calm, guide: !calm};
}
// guide:end
// lists:begin -- what LeetCode's public lists and an import's recent submissions become on the page. Pure functions,
// no page: tests/lists_harness.js runs this block under node.
// The page never contacts LeetCode. Its own server keeps one shared copy of three public lists (the daily problem,
// the problems of a topic, the topic tags) and hands out titles, slugs, difficulty and tag names: metadata, never a
// problem statement, a hint of LeetCode's or a solution. A title or a tag name is DATA: it goes on the page as text.
// A link to a problem is never taken from an answer: it is built here, from a slug that has the slug form, onto one
// fixed address (the server holds the same form, leetcode.SLUG_PATTERN; a test compares the two).
const LC_SLUG = /^[a-z0-9-]{1,120}$/;
const LC_PROBLEMS = "https://leetcode.com/problems/";
function problemUrl(slug) { return typeof slug === "string" && LC_SLUG.test(slug) ? LC_PROBLEMS + slug + "/" : ""; }
const LEVELS = ["Easy", "Medium", "Hard"], STATUSES = ["todo", "attempting", "solved"];
const oneLine = (v, max) => typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, max) : "";
const andJoin = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
const count = v => Number.isInteger(v) && v >= 0 ? v : 0;
// cleanProblem(a problem as the server sends it) -> what the page draws, or null. The server has checked every field
// already; this is the second lock. A problem without a slug of the right form or without a title is left out, a
// difficulty that is not one of the three is no difficulty, and the address the answer carries is not used.
function cleanProblem(raw) {
  if (!raw || typeof raw !== "object") return null;
  const url = problemUrl(raw.slug), title = oneLine(raw.title, 200);
  if (!url || !title) return null;
  return {slug: raw.slug, title, url, difficulty: LEVELS.includes(raw.difficulty) ? raw.difficulty : "",
    status: STATUSES.includes(raw.status) ? raw.status : "todo",
    tags: (Array.isArray(raw.tags) ? raw.tags : []).map(t => oneLine(t, 60)).filter(Boolean).slice(0, 30),
    inCatalogue: raw.in_catalogue === true, max_hint: raw.in_catalogue === true ? Math.min(3, count(raw.max_hint)) : 0, hints: []};
}
// The topics of a problem in one short line: the first four, then how many more.
function tagLine(tags) {
  const shown = tags.slice(0, 4), more = tags.length - shown.length;
  return shown.join(" \u00B7 ") + (more > 0 ? ` \u00B7 and ${more} more` : "");
}
// What an import says about the recent accepted submissions that came with the counts (`recent` in the server's
// answer). -> null when there is nothing to say, else {text, slugs, quiet}: `slugs` are the problems that import
// marked Solved, which is exactly what its one Undo takes back.
// LeetCode lists about the last 20 accepted submissions and lists none for a profile that hides them, so the page
// never reads the list as "everything you solved": an empty one gets one quiet line, once (`saidEmpty`), and a list
// that marked nothing new gets no line at all.
const RECENT_SHOWN = 5;
const RECENT_EMPTY = "No recent submissions were visible on your LeetCode profile, so nothing was marked. LeetCode lets you hide them; you can still mark problems here.";
const RECENT_DROPPED = "LeetCode\u2019s list of your recent submissions could not be read this time, so no problem was marked. Your counts were imported as usual.";
function recentWords(recent, saidEmpty) {
  if (!recent || typeof recent !== "object") return null;
  if (recent.status === "empty") return saidEmpty ? null : {text: RECENT_EMPTY, slugs: [], quiet: true};
  if (recent.status === "dropped") return {text: RECENT_DROPPED, slugs: [], quiet: true};
  if (recent.status !== "marked" || !Array.isArray(recent.marked)) return null;
  // `was`: the status each problem had before the mark, as the server read it in the step that made the mark.
  const seen = new Set(), marked = [], was = new Map();
  for (const m of recent.marked) {
    const title = m && typeof m === "object" ? oneLine(m.title, 200) : "";
    if (!title || !problemUrl(m.slug) || seen.has(m.slug)) continue;
    seen.add(m.slug); marked.push({slug: m.slug, title});
    if (m.was === "todo" || m.was === "attempting") was.set(m.slug, m.was);
  }
  if (!marked.length) return null;
  const names = marked.slice(0, RECENT_SHOWN).map(m => m.title), more = marked.length - names.length;
  return {text: `${marked.length} ${marked.length === 1 ? "problem" : "problems"} marked Solved from your recent LeetCode submissions: ${names.join(", ")}${more ? ` and ${more} more` : ""}.`,
    slugs: marked.map(m => m.slug), was, quiet: false};
}
// The one Undo after an import. -> [{slug, status}], one step per problem to set back: exactly the problems that
// import marked (`slugs`), and of those only the ones that are still Solved by the import's doing (the report's
// marked_by_import). A problem the person has changed since is theirs and is left alone, and nothing else is touched.
// Each goes back to the status the server says it had before the import (`before`: slug -> "todo" or
// "attempting", from the import's own answer, so it does not depend on what the page happens to show). A problem
// that had no status goes to Attempting when it has an opened hint, which is what the Undo under "Solved here"
// does; otherwise to To do.
function undoPlan(slugs, solvedHere, before) {
  const mine = new Set(slugs), was = before instanceof Map ? before : new Map();
  const back = p => was.get(p.slug) === "attempting" ? "attempting" : was.get(p.slug) === "todo" ? "todo" : p.max_hint > 0 ? "attempting" : "todo";
  return (Array.isArray(solvedHere) ? solvedHere : []).filter(p => p && mine.has(p.slug) && p.marked_by_import === true && problemUrl(p.slug))
    .map(p => ({slug: p.slug, status: back(p)}));
}
const undoWords = (done, planned, why) => !planned ? "Nothing to undo: none of those problems is still marked by the import."
  : done === planned ? (done === 1 ? "1 problem is no longer marked Solved." : `${done} problems are no longer marked Solved.`)
  : `${done} of ${planned} problems were set back. The rest could not be changed: ${why}`;
// The one sentence that relates LeetCode's daily problem to the person: which of its topics are in their goal and
// still under target, or that none is. `rows` are the goal topics of the report on screen ({topic, solved, target, left}).
function dailyWords(tags, rows) {
  const by = new Map((rows || []).map(r => [r.topic, r]));
  const mine = [...new Set(tags || [])].filter(t => by.has(t)).map(t => by.get(t)), under = mine.filter(r => r.left > 0);
  if (under.length === 1) return {gap: true, text: `One of your gaps: ${under[0].topic} is in your goal and under target (${under[0].solved} of ${under[0].target} solved).`};
  if (under.length) return {gap: true, text: `In your gaps: ${andJoin(under.map(r => r.topic))} are in your goal and under target (${under.map(r => `${r.topic} ${r.solved} of ${r.target}`).join(", ")}).`};
  if (mine.length) return {gap: false, text: `Not one of your gaps, but good practice: ${andJoin(mine.map(r => r.topic))} ${mine.length === 1 ? "is" : "are"} in your goal and already at target.`};
  return {gap: false, text: "Not one of your gaps, but good practice: none of its topics is in your goal."};
}
// "More" under a topic (more problems on this topic): what is said above a loaded list, and what is said when there is none.
// d: {name, difficulty, shown, matching, held, total, stale, day} (day: when the server's copy was read, in words).
const LIST_NOTE = "Links only: prepgap has hints only where a row says so. Problems that need a paid LeetCode subscription are left out.";
const LIST_LINK = "The link above still opens the topic on LeetCode.";
const LIST_UNAVAILABLE = "LeetCode\u2019s list is not available right now. " + LIST_LINK;
function listWords(d) {
  if (!d.shown) return d.difficulty && d.held ? `None of the ${d.held} ${d.held === 1 ? "problem" : "problems"} prepgap holds for ${d.name} is ${d.difficulty}. Choose another difficulty, or use the link above for the whole topic on LeetCode.`
    : `LeetCode\u2019s list for ${d.name} holds no problem prepgap can show. ${LIST_LINK}`;
  return `${d.shown} ${d.difficulty ? d.difficulty + " " : ""}${d.shown === 1 ? "problem" : "problems"} from LeetCode\u2019s list for ${d.name}.`
    + (d.matching > d.shown ? ` These are the first ${d.shown} of the ${d.matching} prepgap holds.` : "")
    + (d.total > d.shown ? ` LeetCode lists ${d.total} under this topic; the link above opens them all.` : "")
    + (d.stale && d.day ? ` This copy is from ${d.day}: LeetCode could not be asked again just now.` : "");
}
// How many rows of a loaded list are drawn before "Show the other N" is pressed. On a narrow screen a row is
// about 140 px tall (the status control wraps under the title), so twenty rows were three and a half screens
// between one topic and the next: there the first LIST_FIRST are drawn, unless that would hide only one or two.
const LIST_FIRST = 8;
const firstRows = (total, narrow) => narrow && total > LIST_FIRST + 2 ? LIST_FIRST : total;
// listFailure(the error net.js made of the answer) -> {text, off, again}. `off`: the server has LeetCode switched
// off, so the page stops offering the lists. `again`: asking again later may help. A refusal by LeetCode is never
// worked around: the server answers "not available" and the page says so and points at the plain link.
function listFailure(e) {
  const code = e && typeof e.code === "string" ? e.code : "", kind = e && e.kind;
  if (code === "not_available") return {off: true, again: false, text: "Problem lists from LeetCode are switched off on this server. " + LIST_LINK};
  if (code === "unknown_topic") return {off: false, again: false, text: "LeetCode has no topic under this name that prepgap knows, so there is no list for it. " + LIST_LINK};
  if (kind === "offline") return {off: false, again: true, text: "You are offline, so the list could not be loaded."};
  if (kind === "network" || kind === "timeout" || kind === "waking") return {off: false, again: true, text: "prepgap\u2019s server did not answer, so the list could not be loaded. Try again in a moment."};
  return {off: false, again: true, text: LIST_UNAVAILABLE};
}
// The quiet line about an empty list is said once per prepgap account in this browser, not at every import.
// Kept next to nothing else: the key holds the name of the account that has read it.
const LC_EMPTY_KEY = "prepgap-lc-empty-said";
function emptyRead(store, account) { try { return !!account && store.getItem(LC_EMPTY_KEY) === account; } catch (e) { return false; } }
function emptyWrite(store, account) {
  try { if (account) store.setItem(LC_EMPTY_KEY, account); else store.removeItem(LC_EMPTY_KEY); return true; }
  catch (e) { return false; }
}
// The goal form after a save. The server saves a topic that LeetCode has as a tag in LeetCode's spelling
// ("monotonic  stack" -> "Monotonic Stack"); nothing else about a topic changes. -> the typed topics, each in the
// saved spelling when the saved list has the same name apart from case and spacing, otherwise as typed.
function asSaved(typed, saved) {
  const key = t => String(t).trim().split(/\s+/).join(" ").toLowerCase();
  const by = new Map((Array.isArray(saved) ? saved : []).filter(t => typeof t === "string").map(t => [key(t), t]));
  return typed.map(t => by.has(key(t)) ? by.get(key(t)) : t);
}
// The line that lists the topic-tag names the server holds beyond prepgap's own ("" when it holds none: nothing is shown).
function lcTopicsWords(names) {
  const list = (Array.isArray(names) ? names : []).map(n => oneLine(n, 60)).filter(Boolean).slice(0, 200);
  return list.length ? `Also recognised, from LeetCode\u2019s list of topic tags as prepgap\u2019s server holds it now: ${list.join(", ")}.` : "";
}
// lists:end
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const pct = (n, of) => of ? Math.round(100 * n / of) : 0;
// Coverage as a whole percent. It never rounds UP to 100: "100%" is only shown when the target is met.
const share = (n, of) => n >= of ? 100 : Math.min(99, Math.round(100 * n / Math.max(of, 1)));
const sum = (list, fn) => list.reduce((n, x) => n + fn(x), 0);
const list = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
const width = (node, fraction) => { node.style.setProperty("width", (100 * Math.max(0, Math.min(1, fraction))).toFixed(2) + "%"); return node; };

// The toast: a short confirmation for something that has no slot of its own on screen.
// It never takes a tap meant for what is under it (only its own buttons do), it can be
// dismissed, and it waits while the pointer or the keyboard is on it. `opt.action` adds one
// button, {label, name, run}: "Undo" next to "solved" on a phone, where the list that holds
// the real Undo button is far down the page.
let toastTimer;
function closeToast(keep) {
  const box = $("toast"), had = keep !== true && box.contains(document.activeElement);
  clearTimeout(toastTimer); box.replaceChildren();
  if (had && me) $("main").focus({preventScroll: true});   // the button that had focus is gone: do not leave the keyboard nowhere
}
function toast(text, opt = {}) {
  const box = $("toast"), close = closeToast;
  const wait = () => { clearTimeout(toastTimer); toastTimer = setTimeout(() => { if (box.matches(":hover, :focus-within")) wait(); else close(); }, opt.action ? 10000 : 6000); };
  // The parts go through el(), which leaves out a null: replaceChildren(a, null, b) would print the word "null".
  box.replaceChildren(...el("div", null, el("span", {class: "toast-t"}, text),
    opt.action ? el("button", {class: "toast-b", type: "button", "aria-label": opt.action.name || null, onclick: () => { close(true); opt.action.run(); }}, opt.action.label) : null,
    el("button", {class: "toast-x", type: "button", "aria-label": "Dismiss this message", onclick: () => close()}, ico("x"))).childNodes);
  wait();
}
$("toast").addEventListener("keydown", ev => { if (ev.key === "Escape") { ev.stopPropagation(); closeToast(); } });
// Inline messages. `msg` is a polite status slot, `err` an alert tied to a field.
function setMsg(id, text, ok) { const m = $(id); m.textContent = text || ""; m.className = "msg" + (ok ? " ok" : ""); }
function setErr(errId, text, fieldId) {
  $(errId).textContent = text || "";
  if (fieldId) { if (text) $(fieldId).setAttribute("aria-invalid", "true"); else $(fieldId).removeAttribute("aria-invalid"); }
}
// A busy button is marked aria-disabled, not disabled: a disabled button loses
// keyboard focus, and the user would lose their place in the form.
const isBusy = btn => btn.getAttribute("aria-busy") === "true";
function busy(btn, on, label) {
  if (on) { btn.dataset.label = btn.textContent; btn.textContent = label; btn.setAttribute("aria-disabled", "true"); btn.setAttribute("aria-busy", "true"); }
  else { btn.textContent = btn.dataset.label; btn.removeAttribute("aria-disabled"); btn.removeAttribute("aria-busy"); }
}
// An error that belongs to one control: `slot` is the alert element, `field` the input.
function fieldError(message, slot, field) { const e = new Error(message); e.slot = slot; e.field = field; return e; }

// GET without a body, POST (always JSON) with one. The session cookie is
// HttpOnly: this script cannot read it. The browser attaches it by itself to
// same-origin requests, which is all we ever make.
//
// The request itself is made by net.js: a time limit on every attempt, GETs
// retried while the server wakes up, POSTs sent once, and every failure turned
// into a sentence (e.kind says which: "offline", "network", "timeout",
// "waking", "http" or "auth"). `opts` is passed on: {slow, settled, retry, budget}.
const net = window.prepgapNet.create();
async function api(path, body, opts) {
  try { return await net.request(path, Object.assign({body}, opts)); }
  catch (e) {
    // 401 means "no valid session" on every route except the login form itself
    // (there it means wrong credentials). If we believed we were signed in, the
    // session expired or was ended elsewhere: go back to the sign-in form.
    if (e.status === 401 && path !== "/api/auth/login" && me) {
      e.shown = true;
      showSignedOut("Your session has ended. Sign in again to continue.", true, true);
    }
    throw e;
  }
}
// What a wait is called once it has lasted a few seconds (net.js decides when).
// It says what is known: the server is slow, and why that is usually so here.
// No promise that it is nearly done and no percentage: nobody knows how long a wake takes.
const WAKING = "The server is slow to answer. It sleeps when nobody has used it for a while, and waking it can take up to a minute.";
const WAKING_FORM = "The server is slow to answer; waking it can take up to a minute. Your entries are kept.";
// A save whose reply never came may or may not have happened. Say that, not "failed".
const unsure = e => window.prepgapNet.UNSURE.includes(e.kind);
function unconfirmed(e) {
  if (unsure(e)) e.message = "We could not confirm that this was saved: the server did not answer. Your entries are still here; try again in a moment.";
  return e;
}

// `me` is the signed-in account ({username}) or null. Only the theme and a
// "was signed in" hint are kept in the browser's storage; who you are lives in
// the session cookie. `epoch` goes up on every sign-in and sign-out. A reply
// that was requested under an older epoch belongs to a previous session and is
// thrown away.
let me = null;
let epoch = 0;
// Show an error at the control it belongs to and move focus there; errors
// without a control go to the form's general slot.
function showError(e, errId) {
  if (e.shown) return;   // already reported where it happened (the report error box)
  if (e.slot) { setErr(e.slot, e.message, e.field); if (e.field) $(e.field).focus(); }
  else if (errId) setErr(errId, e.message);
}

// ---- goal form --------------------------------------------------------------
const ROLE_NAMES = {"sde-general": "Software engineer", "backend": "Backend", "data-analyst": "Data analyst", "competitive": "Competitive"};
const roleName = r => ROLE_NAMES[r] || r;
let coSeq = 0;
// Each row is a named group ("Company 2") and its Remove button names what it
// removes, so rows can be told apart without seeing them.
function nameRows() {
  [...$("companies").children].forEach((row, i) => {
    const name = row.querySelector("input").value.trim();
    row.setAttribute("aria-label", `Company ${i + 1}`);
    row.querySelector("button").setAttribute("aria-label", name ? `Remove ${name}` : `Remove company ${i + 1}`);
  });
}
function companyRow(name = "", topics = []) {
  const n = ++coSeq;
  const clear = ev => { ev.target.removeAttribute("aria-invalid"); $("companiesErr").textContent = ""; $("topicCheck").replaceChildren(); nameRows(); };
  const row = el("div", {class: "company", role: "group"},
    el("div", null, el("label", {for: `co-name-${n}`, class: "vh"}, "Company name"),
      el("input", {class: "input", id: `co-name-${n}`, placeholder: "Company name\u2026", maxlength: 60, value: name, autocomplete: "off", "aria-describedby": "companiesErr", oninput: clear})),
    el("button", {class: "icon-btn", type: "button", title: "Remove",
      onclick: () => { row.remove(); $("companiesErr").textContent = ""; $("topicCheck").replaceChildren(); nameRows(); $("addco").focus(); }}, ico("x")),
    el("div", {class: "topics"}, el("label", {for: `co-topics-${n}`, class: "vh"}, "Topics you believe it asks about, separated by commas"),
      el("input", {class: "input", id: `co-topics-${n}`, placeholder: "Graph, Dynamic Programming\u2026", value: topics.join(", "), autocomplete: "off", "aria-describedby": "companiesErr", oninput: clear})));
  row.append(row.children[1]);   // order: name, topics, remove
  $("companies").append(row); nameRows();
  return row;
}
// Reads the rows into {name: [topics]}. Nothing is dropped silently: a half-filled
// row or an over-long name is an error on that input; a repeated company has its
// topics merged and is reported back. Fully empty rows are ignored.
function readCompanies() {
  const out = Object.create(null), merged = [];   // no prototype: "__proto__" is an ordinary name here
  for (const input of $("companies").querySelectorAll("input")) input.removeAttribute("aria-invalid");
  for (const row of $("companies").children) {
    const [nameIn, topicsIn] = row.querySelectorAll("input");
    const name = nameIn.value.trim();
    const topics = topicsIn.value.split(",").map(t => t.trim()).filter(Boolean);
    if (!name && !topics.length) continue;
    if (!name) throw fieldError("Name the company these topics are for, or remove the row.", "companiesErr", nameIn.id);
    if (!topics.length) throw fieldError(`Add at least one topic for ${name}, or remove the row.`, "companiesErr", topicsIn.id);
    const long = topics.find(t => t.length > 60);
    if (long) throw fieldError(`A topic for ${name} is longer than 60 characters: \u201C${long.slice(0, 24)}\u2026\u201D.`, "companiesErr", topicsIn.id);
    if (topics.length > 30) throw fieldError(`${name} has ${topics.length} topics. The limit is 30.`, "companiesErr", topicsIn.id);
    if (name in out) { merged.push(name); out[name] = [...new Set([...out[name], ...topics])]; }
    else out[name] = topics;
  }
  return {companies: out, merged: [...new Set(merged)]};
}
// A topic prepgap does not know becomes a goal topic of its own, which no paste can match unless
// LeetCode uses exactly that name. A typo ("Grph") would sit in the ranking and inflate what is
// missing. So before the goal is saved the server names such spellings (with the nearest label it
// knows) and nothing is stored until each one is either replaced or kept on purpose.
// `keptTopics` holds the spellings confirmed in this session and those already saved (lower case).
const keptTopics = new Set();
const topicKey = t => t.trim().split(/\s+/).join(" ").toLowerCase();
function askTopics(items) {
  const box = $("topicCheck");
  const done = (row, text) => {
    const next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    if (!box.querySelector("li")) {
      // Every spelling is settled: save, without asking for a second press.
      box.replaceChildren();
      setMsg("profileMsg", text);
      $("saveProfile").focus();
      $("goalForm").requestSubmit();
    } else { $("topicSay").textContent = text; next.querySelector("button").focus(); }
  };
  const rows = items.map((it, i) => {
    const row = el("li", null,
      el("p", {id: `tc-${i}`}, el("b", null, `\u201C${it.topic}\u201D`), " is not a topic name prepgap recognises, nor one of LeetCode\u2019s topic tags it holds. ",
        it.suggestion ? `Did you mean ${it.suggestion}?` : "It only counts if LeetCode\u2019s Skills panel uses exactly this name."),
      el("div", {class: "tc-act"},
        it.suggestion ? el("button", {class: "btn btn-quiet btn-sm", type: "button", "aria-describedby": `tc-${i}`, onclick: () => {
          // Replace the spelling in every company row it was typed in; a topic listed twice in one row collapses.
          for (const input of $("companies").querySelectorAll(".topics input")) {
            const parts = input.value.split(",").map(t => t.trim()).filter(Boolean).map(t => topicKey(t) === topicKey(it.topic) ? it.suggestion : t);
            input.value = [...new Set(parts)].join(", ");
          }
          done(row, `${it.topic} changed to ${it.suggestion}.`);
        }}, `Use ${it.suggestion}`) : null,
        el("button", {class: "btn btn-quiet btn-sm", type: "button", "aria-describedby": `tc-${i}`, onclick: () => { keptTopics.add(topicKey(it.topic)); done(row, `${it.topic} kept as typed.`); }},
          it.suggestion ? "Keep as typed" : "Keep it")));
    return row;
  });
  box.replaceChildren(
    el("p", {class: "tc-h", id: "topicCheckH", tabindex: "-1"}, items.length === 1 ? "Check this topic name" : "Check these topic names"),
    el("ul", {"aria-labelledby": "topicCheckH"}, ...rows),
    el("p", {class: "help"}, "You can also correct the spelling above and press Save goal again."),
    el("p", {class: "vh", role: "status", id: "topicSay"}));
  // The question is announced once, as an alert tied to the fieldset, and the keyboard is put on its first answer.
  setErr("companiesErr", `Not saved yet. ${plural(items.length, "topic name needs", "topic names need")} checking: ${items.map(it => it.topic).join(", ")}.`);
  box.querySelector("button").focus();
}
function fillProfile(p) {
  $("topicCheck").replaceChildren();
  $("role").value = p.role; $("weeks").value = p.weeks;
  $("companies").replaceChildren();
  for (const [c, ts] of Object.entries(p.companies || {})) companyRow(c, ts);
  if (!$("companies").children.length) companyRow();
  for (const id of ["weeksErr", "companiesErr", "profileErr"]) $(id).textContent = "";
  $("weeks").removeAttribute("aria-invalid");
}

// ---- report model -----------------------------------------------------------
// One row per goal topic, in the server's order (largest priority first).
// kind: "gap" nothing counted, "part" under target, "met" at or past target.
function topicRows(rep) {
  return rep.gaps.map((g, i) => ({topic: g.topic, weight: g.weight, target: g.target, solved: g.solved, inPaste: g.in_paste,
    cov: Math.min(g.solved, g.target), left: Math.max(0, g.target - g.solved), past: Math.max(0, g.solved - g.target),
    // estimate: what the target would be had the user not set their own; edited: they did.
    estimate: g.estimate == null ? g.target : g.estimate, edited: !!g.edited,
    custom: !!g.custom,   // a label the user typed that neither a preset nor LeetCode's tag list knows
    priority: g.priority, rank: i + 1, kind: g.solved === 0 ? "gap" : g.solved < g.target ? "part" : "met"}));
}
// The order of the coverage rows and of the segments of the meter: nothing counted, then under target (largest hole first), then met.
function byKind(rows) {
  return {gaps: rows.filter(r => r.kind === "gap"), part: rows.filter(r => r.kind === "part").sort((a, b) => b.left - a.left), met: rows.filter(r => r.kind === "met")};
}
// "Fix first": the server's practice topics (largest priority first; topics that
// overlap share one slot). Each item counts what is missing in its whole slot.
function fixItems(rep, rows) {
  const by = new Map(rows.map(r => [r.topic, r])), missing = sum(rows, r => r.left);
  return rep.practice.map(t => {
    const main = by.get(t.topic), group = [main, ...t.also_counts_toward.map(n => by.get(n)).filter(Boolean)];
    const miss = sum(group, r => r.left);
    return {topic: t.topic, entry: t, main, group, miss, solved: sum(group, r => r.cov), target: sum(group, r => r.target), share: missing ? miss / missing : 0};
  });
}
function fixName(f) { return f.group.length > 1 ? `${f.topic} and ${plural(f.group.length - 1, "linked topic", "linked topics")}` : f.topic; }
// The one visible line under a topic in Focus; fixLong, the full reason, is behind "Why it ranks here".
function fixWhy(f) {
  return fixLine({single: f.group.length === 1, weight: f.main.weight, solved: f.solved, target: f.target, left: f.main.left,
    absent: f.group.filter(r => !r.inPaste && !r.solved).length, where: notIn()});
}
function fixLong(f, missing) {
  const m = f.main;
  if (f.group.length > 1) {
    const others = f.group.slice(1).map(r => r.topic);
    return `${m.topic} is usually practised together with ${list(others)}: one problem often counts for all of them, so they are ranked as one. `
      + `${f.miss} of the ${missing} missing problems are here.`;
  }
  if (m.custom && !m.inPaste) return `A topic you typed under a company, with weight ${m.weight} of 5 and a target of ${m.target}. It is ${notIn()} and prepgap has no problems for it: it only counts if LeetCode\u2019s Skills panel uses exactly this name.`;
  if (m.solved === 0) return `Weight ${m.weight} of 5 in your goal and nothing counted against a target of ${m.target}.` + (m.inPaste ? "" : ` It is ${notIn()}, so it is counted as 0.`);
  return `Weight ${m.weight} of 5. ${moreToTarget(m.solved, m.target, m.left)}`;
}

// `view` is the report on screen: the server's reply and what is derived from it.
// `state` says which block the app shows: "loading", "error" or "ready".
let view = null, state = "loading", current = "overview", focusTab = "fix", setupStep = 1;
const hasReport = () => !!(view && view.rep.has_skills);
// Counts of the person's own are saved (the example data is not theirs).
const ownCounts = () => hasReport() && !view.rep.example_data;
// The import by LeetCode username, as the report describes it: {enabled, last: null | {username, imported, current}}.
const lcInfo = () => (view && view.rep.leetcode_import) || {enabled: false, last: null};
// True while the counts on screen are the ones an import stored. A topic that is absent was then left out of
// LeetCode's answer, so the page must not say "not in your paste" or tell the person to press "Show more".
const fromImport = () => { const last = lcInfo().last; return !!(last && last.current) && !(view && view.rep.example_data); };
const notIn = () => fromImport() ? "not listed by LeetCode" : "not in your paste";

// ---- pieces shared by the views ---------------------------------------------
// The meter: one bar for the whole goal. The covered run in ink, then one accent
// segment per topic that is still short, in the same order as the rows below it.
function drawMeter(svg, rows) {
  const total = sum(rows, r => r.target), covered = sum(rows, r => r.cov), k = byKind(rows), gapU = total / 640;
  svg.replaceChildren(s("rect", {class: "m-bg", width: total, height: 14}), s("rect", {class: "m-cov", width: covered, height: 14}));
  let x = covered;
  for (const r of k.gaps.concat(k.part)) {
    svg.append(s("rect", {class: "m-miss m-" + r.kind, x: (x + gapU).toFixed(2), width: Math.max(0.1, r.left - gapU).toFixed(2), height: 14}));
    x += r.left;
  }
  svg.setAttribute("viewBox", `0 0 ${Math.max(total, 1)} 14`);
}
// One topic bar. Every bar in a list shares one axis (0 to `axis` problems), so a
// target of 25 is visibly a bigger hole than a target of 4. Outline = target still
// open (dashed when the topic is not in the paste), fill = solved, tick = a met target.
function topicBar(r, axis) {
  const bar = el("span", {class: "tb", "aria-hidden": "true"});
  if (r.kind !== "met") bar.append(width(el("i", {class: "tb-t" + (r.inPaste ? "" : " is-absent")}), r.target / axis));
  bar.append(width(el("i", {class: "tb-f" + (r.solved > axis ? " tb-over" : "")}), r.solved / axis));
  if (r.kind === "met") { const k = el("i", {class: "tb-k"}); k.style.setProperty("left", (100 * Math.min(1, r.target / axis)).toFixed(2) + "%"); bar.append(k); }
  return bar;
}
const axisFor = rows => Math.max(10, 10 * Math.ceil(Math.max(0, ...rows.map(r => r.target)) / 10));

const STATUS = [["todo", "To do"], ["attempting", "Attempting"], ["solved", "Solved"]];
const HINT_NAMES = ["Nudge", "Approach", "Key step"];
// Which revealed hints the user has folded away, and which queue rows are open.
// Kept outside the DOM so a redraw (after a hint, a status change) changes nothing the user did.
const closedRungs = new Set(), openRows = new Set(), openWhy = new Set();

// level:begin
// The one place a difficulty is drawn. The word is always written out; Easy, Medium and Hard also get their colour
// and a dot from the lvl-* classes in ui.css (the landing page's fixed examples use the same classes). Any other
// word is shown as it is in the neutral colour, and no word at all draws nothing.
const LEVEL_CLASS = {Easy: "lvl-easy", Medium: "lvl-medium", Hard: "lvl-hard"};
function levelMark(difficulty, asTag) {
  const word = difficulty == null ? "" : String(difficulty).trim();
  if (!word) return null;
  const known = Object.hasOwn(LEVEL_CLASS, word) ? LEVEL_CLASS[word] : "";
  return el("span", {class: ((asTag ? "tag " : "") + "lvl " + known).trim()}, word);
}
// level:end
// bar:begin -- how the Easy, Medium, Hard bar is divided. Pure numbers, no page: tests/level_harness.js runs this block under node.
// The bar is BAR_W units wide whatever its size on screen (the svg stretches to fit). A gap sits between two segments
// only, never after the last one, and a count that is not 0 always gets at least BAR_MIN units, taken from the widest
// segment, so a few Hard among hundreds solved are still drawn. On the narrowest bar (about 250 px on a 320 px
// screen) the gap is near 2 px and the smallest segment near 4 px. The numbers are a choice made by eye.
const BAR_W = 400, BAR_GAP = 3, BAR_MIN = 6;
// barSegments([easy, medium, hard]) -> [{i, x, width}] for the counts above 0, left to right; i is the place in the list.
// The app no longer draws this one bar in three segments (Overview has a bar per difficulty, see levelBars); the
// landing page's fixed example is still laid out by this rule, and the test of that example runs it.
function barSegments(counts) {
  const live = counts.map((n, i) => ({i, n: Math.max(0, Number(n) || 0)})).filter(p => p.n > 0);
  const all = live.reduce((t, p) => t + p.n, 0), room = BAR_W - BAR_GAP * (live.length - 1);
  for (const p of live) p.w = p.n / all * room;
  const widest = live.reduce((a, p) => p.w > a.w ? p : a, live[0]);
  for (const p of live) if (p !== widest && p.w < BAR_MIN) { widest.w -= BAR_MIN - p.w; p.w = BAR_MIN; }
  let x = 0;
  return live.map((p, k) => { const seg = {i: p.i, x, width: k === live.length - 1 ? BAR_W - x : p.w}; x += p.w + BAR_GAP; return seg; });
}
// levelBars([easy, medium, hard]) -> the width of each level's own bar on Overview, in the same BAR_W units. The three
// bars compare the counts with each other (the largest fills the row); they are not parts of one whole. A count above
// 0 never gets less than BAR_MIN, and 0 draws nothing.
function levelBars(counts) {
  const ns = counts.map(n => Math.max(0, Number(n) || 0)), max = Math.max(1, ...ns);
  return ns.map(n => n ? Math.max(BAR_MIN, n / max * BAR_W) : 0);
}
// bar:end
// map:begin -- the gap map, the 0-to-target scale and the "Since" split on Overview. Pure numbers and words, no page:
// tests/map_harness.js runs this block under node.
// One square stands for `k` target problems. k is 1 until the largest target would need more than MAP_MAX squares in a
// row; then it is the smallest of 2, 5, 10 and 20 that fits (20 covers the largest target the server accepts, 500).
// The key says what a square stands for, and the exact count is written beside every row.
const MAP_MAX = 40, MAP_UNITS = [1, 2, 5, 10, 20];
function mapUnit(maxTarget) {
  const m = Math.max(0, Number(maxTarget) || 0);
  for (const k of MAP_UNITS) if (Math.ceil(m / k) <= MAP_MAX) return k;
  return Math.ceil(m / MAP_MAX);
}
// mapCells(target, solved, k, closed) -> {n, filled, fresh, added}: the squares of one row, how many are filled, how
// many of the filled ones (drawn last) were added since the earlier saved day, and the count behind them. A square is
// filled only when all of it is covered, so nothing is overstated; a met target fills its row. `closed` is the
// history's figure for the topic: whatever it cannot mean (negative, more than is covered, not a number) is cut to
// what can be true.
function mapCells(target, solved, k, closed) {
  const t = Math.max(0, Math.floor(Number(target) || 0)), cov = Math.max(0, Math.min(t, Math.floor(Number(solved) || 0)));
  const n = Math.ceil(t / k), at = c => c >= t ? n : Math.floor(c / k);
  const added = Math.max(0, Math.min(cov, Math.floor(Number(closed) || 0))), filled = at(cov);
  return {n, filled, fresh: added ? filled - at(cov - added) : 0, added};
}
// The rows of the map in reading order: topics that were not in the counts at all (they are counted as 0, which is not
// the same as measured at 0), topics with nothing counted, topics under target, topics at or past target. Inside a
// group the largest hole comes first, then the largest target, then the name.
function mapGroups(rows, imported) {
  const order = (a, b) => b.left - a.left || b.target - a.target || (a.topic < b.topic ? -1 : a.topic > b.topic ? 1 : 0);
  const pick = test => rows.filter(test).sort(order);
  const met = pick(r => r.kind === "met");
  return [
    {id: "absent", title: imported ? "Not listed by LeetCode, counted as 0" : "Not in your paste, counted as 0", note: "", rows: pick(r => r.kind === "gap" && !r.inPaste)},
    {id: "zero", title: "Nothing counted", note: "", rows: pick(r => r.kind === "gap" && r.inPaste)},
    {id: "part", title: "Under target", note: "", rows: pick(r => r.kind === "part")},
    {id: "met", title: "At or past target", note: met.some(r => r.solved > r.target) ? "extra solves not drawn" : "", rows: met},
  ].filter(g => g.rows.length);
}
// Whether a history reply describes the report on screen. A reply that was asked for before the last import or goal
// change does not: its marks are then left out until the new one arrives, instead of being drawn on the wrong numbers.
function histFits(h, covered, total) {
  const pts = h && Array.isArray(h.points) ? h.points : [];
  return pts.length > 0 && h.target_total === total && pts[pts.length - 1].covered === covered;
}
// scaleRuns(covered, total, h) -> {ink, signal, notches}: fractions of the scale from 0 to the target. With a
// comparison that went up, ink runs to the first saved day and the signal colour covers what was added since; the
// notches are the saved days in between. Otherwise ink runs to what is covered now and nothing else is drawn.
const SCALE_NOTCHES = 88;
function scaleRuns(covered, total, h) {
  const T = Math.max(1, total), cut = x => Math.max(0, Math.min(1, x)), c = h && h.change;
  if (!c || !(c.covered > 0) || !histFits(h, covered, total) || h.points.length < 2) return {ink: cut(covered / T), signal: 0, notches: []};
  const first = Math.max(0, Math.min(covered, h.points[0].covered));
  return {ink: cut(first / T), signal: cut((covered - first) / T), notches: h.points.slice(1, -1).slice(-SCALE_NOTCHES).map(p => cut(p.covered / T))};
}
// The distance between two ticks under the scale, in problems: 1, 2 or 5 times a power of ten, at most eight ticks.
function scaleStep(total) {
  for (let mag = 1; ; mag *= 10) for (const k of [1, 2, 5]) if (total / (k * mag) <= 8) return k * mag;
}
// sinceSplit(change) -> null, or what was added between the two days as three parts of one bar: topic counts that
// filled a gap, topic counts that went to topics already past target, and topic counts outside the goal. The parts
// are shares of everything added, the same total the sentence above the bar speaks of; `lead` names the largest
// (a tie goes to the earlier part). No bar when nothing was added, when a count went down, or when the two days did
// not hold the same topics.
function sinceSplit(c) {
  if (!c || c.comparable === false || !(c.tag_counts > 0) || !(c.closing >= 0) || !(c.past_target >= 0) || !(c.off_goal >= 0)) return null;
  const all = c.closing + c.past_target + c.off_goal;
  if (!all) return null;
  const lead = c.closing >= c.past_target && c.closing >= c.off_goal ? "gap" : c.past_target >= c.off_goal ? "past" : "off";
  return {all, gap: c.closing, past: c.past_target, off: c.off_goal, a: c.closing / all, b: c.past_target / all, c: c.off_goal / all, lead};
}
// map:end
// nav:begin -- the figure beside each page in the side rail. Pure numbers and words, no page: tests/nav_harness.js runs
// this block under node (with the words and map blocks, for plural and histFits).
// navCounts({rep, short, hist, covered, total}) -> {overview, focus, practice, plan}: null means "say nothing". Each figure
// is one the page itself shows, taken from the report and the history already loaded; nothing is asked for again.
// - overview {n, from}: target problems added since the first saved day, only where Overview draws its signal run
//   (the same test as scaleRuns: a history that fits the report, two saved days or more, and a rise).
// - focus "12 under target": the goal's topics still under target (Fix first shows at most six of them, so its length is
//   not the count). practice "1 of 18": today's problem among the picks, "only one" as the page says for one pick.
// - plan "21 topics": the goal's topics. A goal exists before the first import, so this one needs no counts.
// With the example data saved, only the goal is the person's: the other figures are not shown at all.
// `hist` is the history reply, or null while it is loading or after it failed.
function navCounts(m) {
  const none = {overview: null, focus: null, practice: null, plan: null};
  const rep = m && m.rep;
  if (!rep) return none;
  const gaps = Array.isArray(rep.gaps) ? rep.gaps.length : 0;
  const out = Object.assign({}, none, {plan: gaps ? plural(gaps, "topic", "topics") : null});
  if (!rep.has_skills || rep.example_data) return out;
  const short = Number.isInteger(m.short) ? m.short : 0;
  if (short > 0) out.focus = `${short} under target`;
  const picks = (Array.isArray(rep.practice) ? rep.practice : []).reduce((a, t) => a + (t && Array.isArray(t.problems) ? t.problems.length : 0), 0);
  if (picks > 1) out.practice = `1 of ${picks}`;
  else if (picks === 1) out.practice = "only one";
  const h = m.hist, c = h && h.change;
  if (c && c.covered > 0 && histFits(h, m.covered, m.total) && h.points.length >= 2) out.overview = {n: c.covered, from: c.from};
  return out;
}
// nav:end
function problemHead(p, topic, tagH) {
  return [el("div", {class: "hint-meta"}, levelMark(p.difficulty, true), topic ? el("span", {class: "tag"}, topic) : null),
    el(tagH, {class: "hint-t"}, titleLink(p.url, p.title))];
}
// The hint ladder. Three rungs: hints already revealed open and close freely;
// the next one is fetched (and logged) by the server when it is asked for; the
// ones after it are locked and say which step opens them.
function ladder(p, ctx) {
  const err = el("p", {class: "err ladder-err", role: "alert", id: `lerr-${ctx}-${p.slug}`});
  const box = el("div", {class: "ladder"});
  HINT_NAMES.forEach((name, i) => {
    const revealed = i < p.max_hint, next = i === p.max_hint, key = p.slug + ":" + i;
    const label = el("span", null, name);
    if (!revealed && !next) label.append(el("small", {class: "rung-lock"}, ico("lock"), `opens after hint\u00A0${i}`));   // no-break space: the number never wraps onto a line of its own
    // The hint that can be asked for says so in words, as the locked one says what opens it: neither rests on a picture.
    const sm = el("summary", {id: `rung-${ctx}-${p.slug}-${i}`}, el("span", {class: "rung-n"}, String(i + 1)), label, ico("chev"), next ? el("span", {class: "rung-go"}, "Show hint") : null);
    const rung = el("details", {class: "rung" + (revealed ? "" : next ? " is-next" : " is-locked")}, sm, el("div", {class: "rung-c"}, el("p", null, revealed ? p.hints[i] : "")));
    rung.open = revealed && !closedRungs.has(key);
    if (revealed) {
      sm.setAttribute("aria-label", `Hint ${i + 1} of 3 for ${p.title}: ${name}`);
      rung.addEventListener("toggle", () => { if (rung.open) closedRungs.delete(key); else closedRungs.add(key); });
    } else if (next) {
      sm.setAttribute("aria-label", `Show hint ${i + 1} of 3 for ${p.title}: ${name}`);
      sm.addEventListener("click", async ev => {
        ev.preventDefault();
        if (isBusy(sm)) return;
        sm.setAttribute("aria-busy", "true"); err.textContent = "";
        try {
          const r = await api("/api/me/hint", {slug: p.slug, level: i + 1});
          // Keep the model in step without reloading the report. The server moves a to-do problem to attempting on its first hint.
          p.hints[r.level - 1] = r.hint; p.max_hint = r.level; closedRungs.delete(key);
          if (p.status === "todo") p.status = "attempting";
          redraw(sm.id);
          $("reportMsg").textContent = `Hint ${r.level} of 3, ${name}: ${r.hint}`;   // the polite live region reads the new hint out
        } catch (e) { sm.removeAttribute("aria-busy"); if (!e.shown) err.textContent = e.message; }
      });
    } else {
      // Locked, and it says why. aria-disabled, not removed from the tab order: the reason must be reachable.
      sm.setAttribute("aria-disabled", "true");
      sm.setAttribute("aria-label", `Hint ${i + 1} of 3, ${name}: locked, opens after hint ${i}`);
      sm.addEventListener("click", ev => ev.preventDefault());
    }
    box.append(rung);
  });
  return [box, err];
}
// To do / Attempting / Solved for one problem. A change is saved at once; the
// report is then read again, because a solved problem leaves the list.
function statusSeg(p, ctx) {
  const seg = el("fieldset", {class: "seg-r"}, el("legend", {class: "vh"}, "Status of " + p.title));
  for (const [v, text] of STATUS) {
    const input = el("input", {type: "radio", name: `st-${ctx}-${p.slug}`, id: `st-${ctx}-${p.slug}-${v}`, value: v});
    input.checked = p.status === v;
    input.addEventListener("change", () => {
      // One save at a time for a problem: a second choice made before the first is stored is put back.
      if (isBusy(seg)) { for (const other of seg.querySelectorAll("input")) other.checked = other.value === p.status; return; }
      seg.setAttribute("aria-busy", "true");   // dimmed until the save returns; the redraw that follows builds a fresh control
      setStatus(p, v, text);
    });
    seg.append(el("label", null, input, el("span", null, text)));
  }
  return seg;
}
let saidCoverage = false;   // the "coverage does not move" note is given once per session, with the first Solved
async function setStatus(p, v, text) {
  const was = p.status;
  try {
    await api("/api/me/progress", {slug: p.slug, status: v});
    noteStatus(p.slug, v);   // the same problem may also be in a list from LeetCode, or be its daily problem
    await loadReport({fillForm: false});
    if (v === "solved") {
      // Marking it here does not change the LeetCode counts the coverage is built from: say so once, where it happens.
      const first = !saidCoverage; saidCoverage = true;
      const back = was === "solved" ? "todo" : was;
      toast(`Marked ${p.title} as Solved.` + (first ? " Coverage changes when you import or paste your LeetCode skills again." : ""),
        {action: {label: "Undo", name: `Undo: mark ${p.title} as not solved`, run: () => setStatus(p, back, STATUS.find(s => s[0] === back)[1])}});
    } else toast(`Marked ${p.title} as ${text}.`);
    // The control that was used may be gone (a solved problem moves to "Solved here"): follow it there.
    if (current === "practice" && (!document.activeElement || document.activeElement === document.body)) followProblem(p.slug, v);
  } catch (e) {
    if (e.shown) return;
    toast(`Could not update ${p.title}. ${e.message}`); redraw();   // the redraw puts the radio back on what the server holds
    // The redraw replaced the radio that had focus: go back to the problem, on the status the server still has.
    if (current === "practice" && (!document.activeElement || document.activeElement === document.body)) followProblem(p.slug, was);
  }
}

// After a status change the control that was used is usually gone. Solved: the problem is now under
// "Solved here", so go to its Undo. Undone: it is back in the list (if it still makes the cut), so go
// to its status control, or to its closed row. Otherwise the heading it was under. Never nowhere.
function followProblem(slug, status) {
  // "Solved here" may be showing only its first rows: the one that was just solved is shown whatever its place.
  if (status === "solved" && !$("undo-" + slug) && view && view.rep.solved_here.some(p => p.slug === slug)) { solvedAll = true; redraw(); }
  const row = $("row-" + slug), radio = $(`st-pr-${slug}-${status}`);
  // An undone problem that does not come back into the queue leaves no control of its own: stay where the person
  // was, on the heading of "Solved here". The heading of the page's first block is the last resort, brought into view.
  const to = $("undo-" + slug) || (radio && radio.offsetParent !== null ? radio : row) || (status !== "solved" && $("h-solved").offsetParent !== null ? $("h-solved") : null);
  if (to) { to.focus(); return; }
  $("h-today").scrollIntoView({block: "start", behavior: "auto"}); $("h-today").focus({preventScroll: true});
}

// ---- Overview ---------------------------------------------------------------
// Not "High / Medium": Medium is also a difficulty, and the two stood side by side in this list.
const SEVERITY = {high: "Important", medium: "Worth a look", info: "Note"};
// How old a paste may get before the Overview says so. An estimate, not a rule: two weeks of practice is enough to move the counts.
const STALE_DAYS = 14;
const daysSince = iso => { const n = dayNumber(iso); return n === null ? null : Math.max(0, Math.floor(Date.now() / 864e5) - n); };
// What the button on Overview is called. "Refresh" only when a press really reads the same counts again: a
// username is known and the counts on screen are the person's own. Otherwise it is an import, as on the card.
function paintRefresh() {
  const btn = $("ovRefresh");
  if (!isBusy(btn)) btn.textContent = view && lcKnown() && ownCounts() ? "Refresh from LeetCode" : "Import from LeetCode";
}
function renderOverview() {
  const {rep, rows, fix} = view, N = rows.length, k = byKind(rows);
  const total = sum(rows, r => r.target), covered = sum(rows, r => r.cov), missing = total - covered;
  const read = rows.filter(r => r.inPaste).length + (rep.off_goal || []).length;
  const pasted = String(rep.skills_saved || "").slice(0, 10), age = pasted ? daysSince(pasted) : null;
  const lc = lcInfo(), imported = fromImport(), when = pasted ? `, ${dayLabel(pasted, true)}` : "";
  // Where the counts came from and when: the last import (and for which username) or the last paste.
  $("pasteMeta").textContent = rep.example_data ? `Example data: ${plural(read, "topic", "topics")} read`
    : imported ? `Imported for ${lc.last.username}${when}: ${plural(read, "topic", "topics")} read`
    : `From your last paste${when}: ${plural(read, "topic", "topics")} read`;
  // Where the import is on, one press reads the counts again (never by itself). Where it is off, the way is the card.
  $("ovRefresh").hidden = !lc.enabled; $("ovUpdate").hidden = !!lc.enabled;
  paintRefresh();
  // Two things the whole report rests on and nothing else on the page says: the numbers are the example's, or they are old.
  const again = text => el("a", {href: "#plan", "data-go": "plan", "data-anchor": lc.enabled ? "lcUser" : "skills"}, text);
  const old = "so problems solved since then are not counted.";
  if (rep.example_data) $("ovNote").replaceChildren(el("span", null, el("b", null, "This is the example data, not your own counts. "), again(lc.enabled ? "Bring in your own LeetCode skills" : "Paste your own Skills panel"), " to see your own report."));
  else if (age === null || age < STALE_DAYS) $("ovNote").replaceChildren();
  else if (imported && lc.enabled) $("ovNote").replaceChildren(el("span", null, `Your LeetCode counts were imported ${age} days ago, ${old} Press Refresh from LeetCode, above, to bring the report up to date.`));
  else if (imported) $("ovNote").replaceChildren(el("span", null, `Your LeetCode counts were imported ${age} days ago, ${old} `, again("Paste your Skills panel"), " to bring the report up to date."));
  else $("ovNote").replaceChildren(el("span", null, `Your Skills panel was pasted ${age} days ago, ${old} `, again(lc.enabled ? "Import or paste your skills again" : "Paste your Skills panel again"), " to bring the report up to date."));
  $("ovNote").hidden = !$("ovNote").firstChild;

  // The finding, in words: it is the heading of the gap map.
  const zero = k.gaps.length, short = k.part.length;
  const h = $("finding"); h.replaceChildren();
  if (zero) h.append(el("em", null, el("span", {class: "num"}, String(zero)), ` of ${N}`), findingTail(zero, true));
  else if (short) h.append(el("em", null, el("span", {class: "num"}, String(short)), ` of ${N}`), findingTail(short, false));
  else h.append("Every target in this goal is met.");

  // The figure: the share of the target that is covered. The scale under it and the gap map are drawn by
  // paintHistory(), because both carry marks that come from the history, which arrives after the report.
  const percent = share(covered, total);
  $("covPct").replaceChildren(String(percent), el("small", null, "%"));
  $("covPct").classList.toggle("is-3", percent > 99);
  $("covN").textContent = covered; $("missN").textContent = missing; $("totN").textContent = total;
  // The end of the scale is the target: an estimate, unless some or all of its topics carry the person's own number.
  const own = rep.edited_targets || 0;
  $("covScaleEnd").textContent = own >= N ? String(total) : own > 0 ? `${total}, part estimate` : `${total}, an estimate`;

  // Today's problem: the first pick. Its hints and its status are on Practice, where the same problem leads.
  const lead = leadProblem(rep);
  if (lead) {
    const open = ext(lead.p.url, {class: "btn btn-primary"}, "Open on LeetCode", ico("ext"));
    $("todayOv").replaceChildren(el("h4", {class: "today-t"}, lead.p.title), problemHead(lead.p, lead.t.topic, "h4")[0],
      el("div", {class: "today-act"}, open.tagName === "A" ? open : null,
        el("a", {class: "btn btn-quiet", href: "#practice", "data-go": "practice", "data-anchor": "h-today"}, "Hints and status")));
  } else $("todayOv").replaceChildren(...[el("p", {class: "today-none"}, fix.length ? "prepgap has no problem listed for your first topic yet. Open Practice for a link to the topic on LeetCode." : "Every target in this goal is met, so no problem is picked."),
    fix.length ? el("div", {class: "today-act"}, el("a", {class: "btn btn-quiet", href: "#practice", "data-go": "practice"}, "Open Practice")) : null].filter(Boolean));

  // Fix first: three rows. Each bar is that row's share of everything still missing in the goal, so the three need not add to 100%.
  $("fixNone").hidden = fix.length > 0;
  $("fixList").replaceChildren(...fix.slice(0, 3).map((f, i) => el("li", {class: "ff-row"},
    el("span", {class: "ff-r"}, String(i + 1)),
    el("span", {class: "ff-n"}, f.topic, f.group.length > 1 ? el("small", null, fixName(f).slice(f.topic.length).trim()) : null),
    el("span", {class: "ff-v"}, el("b", {class: "num"}, String(f.miss)), " missing"),
    el("span", {class: "ff-bar", "aria-hidden": "true"}, width(el("i"), f.share)),
    el("span", {class: "ff-p"}, el("span", {class: "num"}, pct(f.miss, missing) + "%"), el("span", {class: "vh"}, " of what is missing")))));
  $("fixNote").textContent = fix.length ? `Bars: share of all ${missing} missing.` : ""; $("fixNote").hidden = !fix.length;

  // What stands out: the server's rules, each with the numbers behind it. The word in front carries the weight, not a colour.
  // An item marked Important or "Read first" stays on the page under the map; the others are in "How this is scored".
  // The note on the difficulty split is shown with the split (below), so it is not repeated in the list.
  const d = rep.difficulty, all = d ? d.Easy + d.Medium + d.Hard : 0;
  const mix = all ? rep.insights.find(i => i.kind === "difficulty-mix") : null;
  const item = i => el("li", {class: i.severity === "high" ? "is-gap" : null}, el("span", null, el("span", {class: "sev"}, i.kind === "thin-data" ? "Read first" : (SEVERITY[i.severity] || i.severity)), i.text));
  const first = rep.insights.filter(i => i.severity === "high" || i.kind === "thin-data"), others = rep.insights.filter(i => !first.includes(i) && i !== mix);
  $("insightsTop").replaceChildren(...first.map(item)); $("insightsTop").hidden = !first.length;
  $("insights").replaceChildren(...(others.length ? others.map(item) : [item({severity: "info", kind: "", text: "Nothing stands out in your numbers right now."})]));
  $("insights").hidden = $("h-so").hidden = !others.length && (first.length > 0 || !!mix);
  // The items that stay on the page carry the name other screens point at; the fold is named after what it holds.
  $("h-soTop").hidden = !first.length;
  $("scoreSum").textContent = $("h-so").hidden ? "Saved days and how this is scored" : "What stands out, saved days and how this is scored";

  // Easy, Medium, Hard: one bar for each in its difficulty colour, on one scale, and the counts in words.
  $("emhTotal").textContent = all ? `${all} solved` : "";
  if (all) {
    const parts = [["e", d.Easy, "Easy"], ["m", d.Medium, "Medium"], ["h", d.Hard, "Hard"]];
    const bars = levelBars(parts.map(p => p[1])), why = !!($("mixWhy") && $("mixWhy").open);
    const bar = (cls, w) => s("svg", {class: "emh-bar", viewBox: `0 0 ${BAR_W} 10`, preserveAspectRatio: "none", "aria-hidden": "true", focusable: "false"}, w ? s("rect", {class: cls, width: w.toFixed(2), height: 10}) : null);
    $("emhBody").replaceChildren(...[el("figure", {class: "mix"},
      el("figcaption", {class: "vh"}, `Easy ${d.Easy}, Medium ${d.Medium}, Hard ${d.Hard}. Medium and Hard together are ${pct(d.Medium + d.Hard, all)} percent.`),
      ...parts.map(([cls, n, name], i) => el("div", {class: "mix-row"}, el("div", {class: "emh-k " + cls}, el("b", null, String(n)), el("span", null, el("i"), name)), bar(cls, bars[i])))),
      el("p", {class: "mix-say"}, "Medium and Hard: ", el("b", {class: "num"}, pct(d.Medium + d.Hard, all) + "%"), ` (${d.Medium + d.Hard} of ${all})`),
      mix ? el("details", {class: "fold", id: "mixWhy", open: why}, el("summary", null, "Why this is flagged"), el("div", null, el("p", null, mix.text))) : null].filter(Boolean));
  } else $("emhBody").replaceChildren(el("p", {class: "note"}, "No difficulty counts saved. ",
    // Where the import is switched off there is no import to speak of.
    lcInfo().enabled ? "An import from LeetCode brings them. For a paste, type" : "Type", " your Easy, Medium and Hard counts under \u201CSolved by difficulty\u201D in ",
    el("a", {href: "#plan", "data-go": "plan", "data-anchor": "easy"}, "Your plan"), " to see this."));

  // Solved outside your goal: what the saved counts hold that this goal does not ask for.
  const off = rep.off_goal || [];
  if (off.length) {
    const top = off.slice(0, 5), rest = off.slice(5), max = Math.max(1, ...off.map(o => o.solved));
    const line = (name, n) => el("li", {class: "out-row"}, el("span", {class: "nm", title: name}, name),
      s("svg", {class: "bar", viewBox: "0 0 100 6", preserveAspectRatio: "none", "aria-hidden": "true", focusable: "false"}, s("rect", {class: "b-t", width: 100, height: 6}), s("rect", {class: "b-f", width: (100 * n / max).toFixed(1), height: 6})),
      el("span", {class: "ct num"}, String(n)));
    $("outBody").replaceChildren(el("ul", null, ...top.map(o => line(o.topic, o.solved))),
      el("p", null, rest.length ? restOutside(rest.length, sum(rest, o => o.solved)) : "",
        "Counted by LeetCode, not part of this goal. One problem can count for several topics."));
  } else $("outBody").replaceChildren(el("p", null, "Nothing in your LeetCode counts is outside this goal."));

  // What the footer says about an import is only true where there is one.
  $("ovSrcLc").hidden = !lc.enabled;
  paintHistory();
}
// ---- progress over time -----------------------------------------------------
// /api/me/history gives one reading per UTC day that has saved counts, every one scored against the goal as it is
// TODAY, and the change between the first and the last of them. Overview draws only that: no smoothing and no
// forecast (the plan has no start date to measure a pace against).
// `hist` is the last reply, `histState` what the page shows of it: "loading", "error" or "ready". histSeq numbers the
// requests and histDone is the last one that came back, so the page can tell a reply in hand from one still awaited.
let hist = null, histState = "loading", histSeq = 0, histDone = 0;
const histBusy = () => histSeq !== histDone;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// "2026-12-01" -> "1 Dec". The day is printed as the server grouped it: no time-zone conversion.
function dayLabel(iso, year) {
  const [y, m, d] = String(iso).split("-"), name = MONTHS[m - 1];
  return name && +d ? `${+d} ${name}${year ? " " + y : ""}` : String(iso);
}
const dayNumber = iso => { const t = Date.parse(iso + "T00:00:00Z"); return Number.isNaN(t) ? null : Math.round(t / 864e5); };
const signed = n => (n > 0 ? "+" : n < 0 ? "\u2212" : "") + Math.abs(n);
// The answer in words, built from the change between the first and the last day shown.
function trendWords(c, first, last, year) {
  const T = hist.target_total, n = Math.abs(c.covered), since = `Since ${dayLabel(c.from, year)}: `;
  // `say` is the sentence without its date, for the block whose heading already is "Since <date>".
  const say = c.covered > 0 ? `${n} more target ${n === 1 ? "problem" : "problems"} covered (${first.covered} to ${last.covered} of ${T}).`
    : c.covered < 0 ? `${n} fewer target ${n === 1 ? "problem" : "problems"} counted (${first.covered} to ${last.covered} of ${T}).`
    : `No change in target problems covered (${last.covered} of ${T}).`;
  const head = since + (c.covered ? say : say.charAt(0).toLowerCase() + say.slice(1));
  let rest = "";
  if (c.tag_counts > 0 && c.closing >= 0 && c.past_target >= 0 && c.off_goal >= 0)
    rest = `Of ${plural(c.tag_counts, "topic count", "topic counts")} added, ${c.closing} closed the gap, ${c.past_target} went to topics already past target and ${c.off_goal} to topics outside your goal.`;
  else if (c.tag_counts || c.closing || c.past_target || c.off_goal)
    rest = `Your saved topic counts changed by ${signed(c.tag_counts)}: ${signed(c.closing)} in topics under target, ${signed(c.past_target)} in topics already past target and ${signed(c.off_goal)} in topics outside your goal.`;
  else rest = "The counts saved on the first and the last day are the same.";
  const notes = [];
  if (!c.comparable) notes.push(c.covered >= 0 ? "Part of this change may be a fuller set of counts, not newly solved problems: the first and the last save did not include the same goal topics. A paste with a group left closed holds fewer topics than an import."
    : "The first and the last save did not include the same goal topics, so part of this drop may be a shorter paste, not lost work.");
  if (hist.truncated) notes.push(`Only the newest ${hist.max_points} days with saved counts are shown.`);
  else if (hist.snapshots >= hist.max_snapshots) notes.push(`Only your newest ${hist.max_snapshots} saves are kept, so this starts at the oldest one still stored.`);
  return {head, say, rest, notes};
}
// What the history adds to Overview, drawn again whenever a report or a history reply arrives: the scale under the
// figure, the gap map with its key, the "Since" block and the table of saved days. Nothing here takes focus or scrolls.
function paintHistory() {
  paintNav();
  if (!hasReport()) return;
  const keep = document.activeElement && $("overview").contains(document.activeElement) && document.activeElement.id;
  const {rows} = view, total = sum(rows, r => r.target), covered = sum(rows, r => r.cov);
  const ready = histState === "ready" && !!hist, fits = ready && histFits(hist, covered, total);
  const pts = ready ? hist.points : [], n = pts.length, first = pts[0], last = pts[n - 1], c = fits ? hist.change : null;
  const year = n > 1 && first.day.slice(0, 4) !== last.day.slice(0, 4), words = c ? trendWords(c, first, last, year) : null;
  const since = c ? dayLabel(c.from, year) : "";

  // The scale: 0 to the target. Ink to the first saved day, the signal colour for what was added since, a notch per day between.
  const runs = scaleRuns(covered, total, fits ? hist : null), scale = $("covScale"), at = (node, x) => { node.style.setProperty("left", (100 * x).toFixed(2) + "%"); return node; };
  const ticks = el("i", {class: "sc-t"});
  ticks.style.setProperty("background-size", (100 * scaleStep(Math.max(1, total)) / Math.max(1, total)).toFixed(3) + "% 100%");
  scale.replaceChildren(...[ticks, runs.ink ? width(el("i", {class: "sc-a"}), runs.ink) : null, runs.signal ? at(width(el("i", {class: "sc-b"}), runs.signal), runs.ink) : null,
    ...runs.notches.map(x => at(el("i", {class: "sc-n"}), x))].filter(Boolean));
  const cap = $("covScaleCap");
  if (!fits) cap.replaceChildren();
  else if (!c) cap.replaceChildren(`First reading, ${dayLabel(last.day)}. A change shows once you ${lcInfo().enabled ? "import" : "paste"} on a later day.`);
  else if (runs.signal) cap.replaceChildren(el("i", {class: "k k-n", "aria-hidden": "true"}), el("span", null, el("b", {class: "num"}, signed(c.covered)), ` since ${since}, from ${first.covered}`));
  else cap.replaceChildren(words.head);
  if (histState === "loading") $("covFig").setAttribute("aria-busy", "true"); else $("covFig").removeAttribute("aria-busy");

  // The gap map. A topic's new squares are marked only when the history speaks of the same counts as the report.
  const unit = mapUnit(Math.max(0, ...rows.map(r => r.target))), imported = fromImport(), k = byKind(rows);
  const moved = new Map(c ? hist.topics.map(m => [m.topic, m]) : []);
  let marked = 0;
  const line = r => {
    const m = moved.get(r.topic), cells = mapCells(r.target, r.solved, unit, m && m.last === r.solved && m.target === r.target ? m.closed : 0);
    marked += cells.fresh;
    // Squares stand in fives, and a row only breaks between fives: a narrow screen never leaves one square of a five alone.
    const squares = [];
    for (let i = 0; i < cells.n; i++) {
      if (i % 5 === 0) squares.push(el("span", {class: "c5"}));
      squares[squares.length - 1].append(el("i", {class: i >= cells.filled ? null : i >= cells.filled - cells.fresh ? "n" : "c"}));
    }
    return el("tr", null, el("th", {scope: "row"}, el("span", {title: r.topic}, r.topic)),
      el("td", {class: "mx-c"}, el("span", {class: "cells" + (r.inPaste ? "" : " is-absent"), "aria-hidden": "true"}, ...squares)),
      el("td", {class: "mx-n"}, r.solved ? el("b", null, String(r.solved)) : "0", ` / ${r.target}`, cells.added ? el("span", {class: "vh"}, `, ${cells.added} of the covered ones since ${since}`) : null));
  };
  const groups = mapGroups(rows, imported).map(g => el("tbody", null,
    el("tr", {class: "grp"}, el("th", {colspan: "3", scope: "rowgroup"}, el("span", {class: "grp-l"}, g.title), el("span", {class: "grp-n num"}, String(g.rows.length)), g.note ? el("span", {class: "grp-x"}, g.note) : null)),
    ...g.rows.map(line)));
  const absent = k.gaps.filter(r => !r.inPaste).length;
  $("covGrid").replaceChildren(
    el("caption", {class: "vh", id: "covCap"}, covCaption({covered, total, percent: share(covered, total), zero: k.gaps.length, topics: rows.length, absent, short: k.part.length, met: k.met.length, imported})),
    el("colgroup", null, el("col", {class: "c-t"}), el("col"), el("col", {class: "c-n"})),
    el("thead", {class: "vh"}, el("tr", null, el("th", {scope: "col"}, "Topic"), el("th", {scope: "col"}, "Target problems, as squares"), el("th", {scope: "col"}, "Solved / target"))),
    ...groups);
  const key = (cls, text) => el("li", null, el("i", {class: "k" + cls, "aria-hidden": "true"}), text);
  $("covKey").replaceChildren(...[key("", unit === 1 ? "target problem" : `${unit} target problems`), key(" k-c", "covered"), marked ? key(" k-n", `added since ${since}`) : null].filter(Boolean));
  const more = c ? hist.topics_more : 0;
  const notes = [unit > 1 ? `One square = ${unit} target problems, filled when all ${unit} are covered. The exact counts are in the right-hand column.` : "",
    more > 0 ? `${plural(more, "more topic", "more topics")} changed; their new squares are not marked.` : ""].filter(Boolean);
  $("covKeyNote").textContent = notes.join(" "); $("covKeyNote").hidden = !notes.length;
  $("mapUnitNote").textContent = (unit === 1 ? "Each square is one target problem, filled when it is covered." : `Each square is ${unit} target problems, filled when all ${unit} are covered.`)
    + " A topic solved past its target is drawn full; the count beside it shows the rest."
    + (absent ? ` A topic ${notIn()} has a dashed outline: it was not measured, it is counted as 0.` : "");

  // Without a run in the signal colour the line under the scale is the whole sentence: the block does not say it twice.
  renderTrend(fits, c, words, !!c && !runs.signal);

  // The saved days as a table: every reading the scale and the "Since" block are drawn from.
  const days = $("daysBody");
  if (!ready) days.replaceChildren(el("p", null, histState === "error" ? "Your history did not load." : "Loading your history\u2026"));
  else if (!n) days.replaceChildren(el("p", null, "No day with saved counts yet."));
  else {
    const T = hist.target_total, cell = text => el("td", {class: "num"}, text), p = last;
    days.replaceChildren(...[
      el("div", {class: "days-scroll", id: "daysScroll", tabindex: "0", role: "region", "aria-label": "Saved days, as a table"},
        el("table", {class: "days"}, el("caption", {class: "vh"}, `Target problems covered on each day with saved counts, scored against today's goal of ${T}.`),
          el("thead", null, el("tr", null, el("th", {scope: "col"}, "Day"), el("th", {scope: "col", class: "num"}, "Covered"), el("th", {scope: "col", class: "num"}, `Of ${T}`),
            el("th", {scope: "col", class: "num"}, el("span", {class: "vh"}, "Topics "), "At target"), el("th", {scope: "col", class: "num"}, el("span", {class: "vh"}, "Goal topics "), "Not in the counts"))),
          el("tbody", null, ...pts.map(q => el("tr", null, el("th", {scope: "row"}, dayLabel(q.day, true)), cell(String(q.covered)), cell(share(q.covered, T) + "%"),
            cell(`${q.topics_met} of ${hist.goal_topics}`), cell(String(q.missing_goal_topics))))))),
      el("p", null, `${plural(hist.snapshots, "save", "saves")} on ${plural(n, "day", "days")}; a day with several saves shows its last one.`
        + (p.missing_goal_topics ? ` ${dayLabel(p.day)}: ${notInThisPaste(p.missing_goal_topics)}` : "")
        + (runs.notches.length ? " The notches on the scale are the saved days in between." : "")),
      !words && hist.truncated ? el("p", null, `Only the newest ${hist.max_points} days with saved counts are shown.`) : null].filter(Boolean));
  }
  // The goal topics whose count changed between the two days, as figures: the squares stop at the target, this does not.
  const movedRows = c ? hist.topics : [], cellN = text => el("td", {class: "num"}, text);
  $("h-moved").hidden = !movedRows.length;
  $("movedBody").replaceChildren(...(movedRows.length ? [
    el("div", {class: "days-scroll", id: "movedScroll", tabindex: "0", role: "region", "aria-label": "Goal topics that changed, as a table"},
      el("table", {class: "days"}, el("caption", {class: "vh"}, `Solved count of each goal topic that changed, on ${dayLabel(c.from, year)} and on ${dayLabel(c.to, year)}, beside its target.`),
        el("thead", null, el("tr", null, el("th", {scope: "col"}, "Topic"), el("th", {scope: "col", class: "num"}, dayLabel(c.from, year)), el("th", {scope: "col", class: "num"}, dayLabel(c.to, year)), el("th", {scope: "col", class: "num"}, "Target"))),
        el("tbody", null, ...movedRows.map(m => el("tr", null, el("th", {scope: "row"}, m.topic), cellN(String(m.first)), cellN(String(m.last)), cellN(String(m.target))))))),
    more > 0 ? el("p", null, `${plural(more, "more topic", "more topics")} changed and ${more === 1 ? "is" : "are"} not listed.`) : null].filter(Boolean) : []));
  $("ovKeep").textContent = ready ? `History: one reading per day with saved counts. At most ${hist.max_points} days are shown and your newest ${hist.max_snapshots} saves are kept.` : "";
  $("ovKeep").hidden = !ready;
  const back = keep && document.activeElement.id !== keep && $(keep);
  if (back) back.focus({preventScroll: true});
}
// The "Since" block: what was added between the first and the last saved day, and where it went.
function renderTrend(fits, c, words, said) {
  const body = $("trendBody"), meta = $("trendMeta"), card = $("trendCard");
  $("h-trend").textContent = c ? `Since ${dayLabel(c.from, c.from.slice(0, 4) !== c.to.slice(0, 4))}` : "Since your first saved day";
  meta.textContent = c ? plural(c.days, "day", "days") : "";
  // One saved day is not a change: the line under the scale says so, and this block steps aside.
  // (While a newer reply is on its way and the one in hand is about other counts, it waits instead.)
  const one = histState === "ready" && !!hist && !c && (fits || !hist.points.length || !histBusy());
  card.hidden = one; $("ovBand").classList.toggle("is-one", one);
  if (histState === "error") {
    body.replaceChildren(el("p", {class: "note"}, "Your history did not load. The rest of this page is not affected. ",
      el("button", {class: "btn btn-quiet btn-sm", type: "button", id: "trendRetry", onclick: () => loadHistory().then(() => ($("trendCard").hidden ? $("main") : $("h-trend")).focus({preventScroll: true}))}, "Try again")));
    return;
  }
  if (!c) { body.replaceChildren(...(one ? [] : [el("p", {class: "note"}, "Loading your history\u2026")])); return; }
  const split = sinceSplit(c), kids = [];
  if (split) {
    // The sentence names the unit and leads with the largest part; the bar under it is drawn over the same total.
    const tail = {gap: " filled a gap in your goal.", past: " went to topics already past target.", off: " went to topics outside this goal."}[split.lead];
    kids.push(el("p", {class: "since-say"}, `Of ${plural(split.all, "topic count", "topic counts")} added, `, el("b", {class: "num"}, pct(split[split.lead], split.all) + "%"), tail),
      el("div", {class: "sp", role: "img", "aria-label": `${plural(split.gap, "topic count", "topic counts")} filled a gap, ${split.past} went to topics already past target and ${split.off} to topics outside this goal.`},
        split.gap ? width(el("i", {class: "sp-a"}), split.a) : null, split.past ? width(el("i", {class: "sp-b"}), split.b) : null, split.off ? width(el("i", {class: "sp-c"}), split.c) : null),
      el("ul", {class: "map-key sp-key"}, el("li", null, el("i", {class: "k k-n", "aria-hidden": "true"}), el("b", {class: "num"}, String(split.gap)), " filled a gap"),
        el("li", null, el("i", {class: "k k-m", "aria-hidden": "true"}), el("b", {class: "num"}, String(split.past)), " past target"),
        split.off ? el("li", null, el("i", {class: "k", "aria-hidden": "true"}), el("b", {class: "num"}, String(split.off)), " outside this goal") : null));
    const first = hist.points[0].problems, last = hist.points[hist.points.length - 1].problems;
    kids.push(el("p", {class: "note"}, first != null && last != null && last - first > 0
      ? `One problem can count for several topics: ${plural(last - first, "problem", "problems")} made ${plural(c.tag_counts, "count", "counts")}.`
      : "One problem can count for several topics."));
  } else kids.push(el("p", {class: "since-say"}, ...(said ? [words.rest] : [el("b", null, words.say), " " + words.rest])));
  body.replaceChildren(...kids, ...words.notes.map(t => el("p", {class: "note"}, t)));
}
// Asked for after every report (a paste, a goal change and an edited target all move the readings).
// A failure stays inside its block: the report itself is already on screen. The last reply is kept while the next
// one is on its way, so marks that are still true do not blink.
async function loadHistory() {
  const asked = epoch, seq = ++histSeq;
  if (!hist || histState === "error") histState = "loading";
  paintHistory();
  let data = null, failed = null;
  try { data = await api("/api/me/history"); } catch (e) { failed = e; }
  if (asked !== epoch || seq !== histSeq) return;   // a reply for a previous session, or an older one that arrived late
  histDone = seq;
  if (failed) { if (!failed.shown) { hist = null; histState = "error"; } }
  else { hist = data; histState = "ready"; }
  paintHistory();
}
// The figures in the side rail (navCounts). Drawn with every redraw and every history reply, and emptied for the next
// account; while the report is loading or failed, or a figure is unknown, its place is empty and hidden.
const NAV_PAGES = ["overview", "focus", "practice", "plan"];
function paintNav() {
  const ready = state === "ready" && view;
  const rows = ready ? view.rows : [];
  const n = ready ? navCounts({rep: view.rep, short: rows.filter(r => r.left > 0).length, hist: histState === "ready" ? hist : null, covered: sum(rows, r => r.cov), total: sum(rows, r => r.target)}) : navCounts(null);
  for (const id of NAV_PAGES) {
    const box = $("navCt-" + id), v = n[id];
    if (!v) { box.hidden = true; box.replaceChildren(); continue; }
    // The name of the link reads "Overview Where do I stand?, 37 more target problems covered since 3 Dec".
    if (id === "overview") box.replaceChildren(el("span", {class: "vh"}, `, ${v.n} more target ${v.n === 1 ? "problem" : "problems"} covered since ${dayLabel(v.from)}`),
      el("i", {class: "nv-sig", "aria-hidden": "true"}), el("span", {"aria-hidden": "true"}, `+${v.n} since`));
    else box.replaceChildren(el("span", {class: "vh"}, ", "), v);
    box.hidden = false;
  }
}
function leadProblem(rep) {
  for (const t of rep.practice) if (t.problems.length) return {t, p: t.problems[0]};
  return null;
}

// ---- Focus ------------------------------------------------------------------
function renderFocus() {
  const {rep, rows, fix} = view, missing = sum(rows, r => r.left);
  $("fixLead").textContent = fix.length
    ? `${plural(fix.length, "topic", "topics")}, ranked by weight in your goal and by how far each is from its target.`
    : "Every target in this goal is met, so there is nothing to fix first. " + RAISE;
  // One row per slot: the short reason stays in view, the long one (and the linked topics' counts) is behind a fold.
  // The first row's link is the one filled button of the page.
  $("focusList").replaceChildren(...fix.map((f, i) => {
    const why = el("details", {class: "fold focus-more"}, el("summary", null, "Why it ranks here", el("span", {class: "vh"}, ": " + f.topic)),
      el("div", null, el("p", null, fixLong(f, missing)),
        f.group.length > 1 ? el("ul", {class: "focus-grp"}, ...f.group.map(r => el("li", null, el("span", null, r.topic), el("span", {class: "num"}, `${r.solved} / ${r.target}`)))) : null));
    why.open = openWhy.has(f.topic);
    why.addEventListener("toggle", () => { if (why.open) openWhy.add(f.topic); else openWhy.delete(f.topic); });
    return el("li", {class: "focus-item"},
      el("span", {class: "focus-rank num"}, String(i + 1)),
      el("div", {class: "focus-body"}, el("h3", {class: "focus-t"}, fixName(f), f.main.custom ? " " : null, f.main.custom ? customTag() : null), el("p", {class: "focus-why"}, fixWhy(f)), why),
      el("div", {class: "focus-side"},
        el("p", {class: "focus-ct"}, el("b", {class: "num"}, String(f.miss)), " missing", el("span", {class: "focus-sh"}, el("span", {"aria-hidden": "true"}, " \u00B7 "), el("span", {class: "num"}, pct(f.miss, missing) + "%"), el("span", {class: "vh"}, " of what is missing"))),
        el("span", {class: "tb gs", "aria-hidden": "true"}, width(el("i", {class: "tb-f"}), f.share)),
        el("a", {href: "#practice", class: "btn btn-sm " + (i ? "btn-quiet" : "btn-primary"), "data-go": "practice", "data-anchor": "pq-" + i}, "Practise", el("span", {class: "vh"}, " " + f.topic))));
  }));
  renderGaps();
}
// All topics: the sortable detail behind every picture. A real table with the numerals; the bar repeats solved / target as a shape.
let sortKey = "priority", sortDir = "descending";
function renderGaps() {
  const {rep, rows} = view, miss = rep.missing_goal_topics || [], axis = axisFor(rows);
  const note = $("gapsNote"); note.replaceChildren(); note.hidden = !miss.length;
  // After a paste the likely reason is a group left closed. After an import LeetCode's answer simply did not hold them.
  if (miss.length) note.append(el("span", null, `${plural(miss.length, "goal topic is", "goal topics are")} ${notIn()} and counted as 0. ` + (fromImport()
    ? "The import reads every topic LeetCode lists for the username, so nothing is counted for these there."
    : "The Skills panel hides topics behind \u201CShow more\u201D: expand it and paste again if you have solved any.")));
  $("topicsNote").textContent = `Solved against target for ${rows.length === 1 ? "the one goal topic" : `all ${rows.length} goal topics`}. Sort by any column.`;
  const sorted = [...rows].sort((a, b) => {
    const d = sortKey === "topic" ? a.topic.localeCompare(b.topic) : sortKey === "cov" ? a.solved / a.target - b.solved / b.target : a[sortKey] - b[sortKey];
    return (sortDir === "ascending" ? d : -d) || a.rank - b.rank;
  });
  const status = r => !r.inPaste ? el("span", {class: "st st-absent"}, fromImport() ? "Not listed by LeetCode" : "Not in your paste")
    : r.kind === "gap" ? el("span", {class: "st st-gap"}, "Nothing counted")
    : r.kind === "part" ? el("span", {class: "st st-part"}, `${r.left} missing`) : el("span", {class: "st"}, r.past ? `Target met, +${r.past}` : "Target met");
  // Explicit roles: the phone layout sets display:grid on rows, which would otherwise strip the table semantics in some browsers.
  $("gaps").replaceChildren(...sorted.map(r => el("tr", {role: "row", class: "is-" + r.kind},
    el("th", {scope: "row", role: "rowheader"}, r.custom ? el("span", null, r.topic, " ", customTag()) : ext(topicUrl(rep, r.topic), null, r.topic)),
    el("td", {class: "num", role: "cell", "data-label": "Solved"}, String(r.solved)),
    el("td", {class: "num" + (r.edited ? " is-yours" : ""), role: "cell", "data-label": "Target"}, String(r.target),
      r.edited ? el("small", null, " yours", el("span", {class: "vh"}, ` (your number; the estimate is ${r.estimate})`)) : null),
    el("td", {class: "t-bar", role: "cell"}, topicBar(r, axis), el("span", {class: "vh"}, `${share(r.solved, r.target)}% of target`)),
    el("td", {class: "num", role: "cell", "data-label": "Weight"}, String(r.weight), el("span", {class: "vh"}, " of 5")),
    el("td", {class: "num", role: "cell", "data-label": "Priority"}, r.priority.toFixed(2)),
    el("td", {class: "t-st", role: "cell"}, status(r)))));
}
// Sorting has two faces on one state: the column headings (wide screens) and one "Sort by" control (phones).
// First choice of a key: largest first for numbers, A to Z for names; choosing it again flips the direction.
const firstDir = key => key === "topic" ? "ascending" : "descending";
function setSort(key, dir, say) {
  sortKey = key; sortDir = dir;
  for (const b of document.querySelectorAll("#topicTable thead button")) b.closest("th").setAttribute("aria-sort", b.dataset.key === key ? dir : "none");
  $("sortBy").value = key;
  $("sortDir").textContent = key === "topic" ? (dir === "ascending" ? "A to Z" : "Z to A") : (dir === "descending" ? "Largest first" : "Smallest first");
  if (hasReport()) renderGaps();
  // The same words as the button, not the ARIA value ("ascending").
  const order = key === "topic" ? $("sortDir").textContent : $("sortDir").textContent.toLowerCase();
  if (say) $("sortMsg").textContent = `Sorted by ${$("sortBy").selectedOptions[0].textContent.toLowerCase()}, ${order}.`;
}
const flip = dir => dir === "ascending" ? "descending" : "ascending";
for (const b of document.querySelectorAll("#topicTable thead button")) b.addEventListener("click", () =>
  setSort(b.dataset.key, sortKey === b.dataset.key ? flip(sortDir) : firstDir(b.dataset.key), true));
$("sortBy").addEventListener("change", () => setSort($("sortBy").value, firstDir($("sortBy").value), true));
$("sortDir").addEventListener("click", () => setSort(sortKey, flip(sortDir), true));
// A topic the user typed that prepgap does not know is marked wherever it is listed with numbers.
const customTag = () => el("span", {class: "tag tag-custom"}, "custom", el("span", {class: "vh"}, " topic, typed by you"));
// The server sends each goal topic's page on LeetCode, built with the slug its tag list has for the name (the
// same address as "All on LeetCode" in Practice). Only an answer from an older server lacks it: the address is
// then derived from the name, as the server itself does when it knows no slug (report.leetcode_topic_url).
function topicUrl(rep, topic) {
  const p = rep.practice.find(x => x.topic === topic), g = rep.gaps.find(x => x.topic === topic);
  if (p && p.topic_url) return p.topic_url;
  if (g && typeof g.topic_url === "string") return g.topic_url;
  return "https://leetcode.com/tag/" + encodeURIComponent(topic.toLowerCase().replace(/[()]/g, "").replace(/ /g, "-")) + "/";
}
// Focus tabs, as in the ARIA authoring practices: one tab stop, arrow keys move and select.
const FOCUS_TABS = ["fix", "all"];
function selectFocusTab(name, focus) {
  focusTab = name;
  for (const t of FOCUS_TABS) {
    const on = t === name;
    $("tab-" + t).setAttribute("aria-selected", String(on)); $("tab-" + t).tabIndex = on ? 0 : -1; $("panel-" + t).hidden = !on;
  }
  if (focus) $("tab-" + name).focus();
}
for (const t of FOCUS_TABS) {
  $("tab-" + t).addEventListener("click", () => selectFocusTab(t));
  $("tab-" + t).addEventListener("keydown", ev => {
    const i = FOCUS_TABS.indexOf(t), to = {ArrowRight: FOCUS_TABS[(i + 1) % 2], ArrowLeft: FOCUS_TABS[(i + 1) % 2], Home: "fix", End: "all"}[ev.key];
    if (to) { ev.preventDefault(); selectFocusTab(to, true); }
  });
}

// ---- Practice ---------------------------------------------------------------
// One lead problem, then the rest of the picks grouped by topic in Fix first
// order. Problems marked solved here leave the list (the server sends the next
// pick) and are kept under "Solved here", where the mark can be undone.
// practice:begin -- sizes and counts of the Practice screen. Pure words and numbers, no page: tests/practice_harness.js runs this block under node.
// The title of today's problem is the largest text on the screen. A long one steps down a size, and a very long one
// two, so that it stays within a few lines; the class is the step ("" for a title of ordinary length).
const LEAD_LONG = 28, LEAD_XLONG = 56;
function leadSize(title) {
  const n = [...String(title == null ? "" : title).trim()].length;
  return n > LEAD_XLONG ? "is-xlong" : n > LEAD_LONG ? "is-long" : "";
}
// Where today's problem stands among the picks: it is always the first of them.
const leadPlace = count => count > 1 ? `1 of ${count} in your queue` : count === 1 ? "The only one in your queue" : "";
// What the heading of the queue counts: the problems under today's one, and the topics that still have one there.
// `lead` is today's problem (it is drawn on the plate, not in the queue) or null. Nothing left: no words.
function queueCount(practice, lead) {
  const left = (Array.isArray(practice) ? practice : []).map(t => (Array.isArray(t.problems) ? t.problems : []).filter(p => p !== lead).length).filter(n => n > 0);
  const problems = left.reduce((a, n) => a + n, 0);
  return problems ? `${problems} ${problems === 1 ? "problem" : "problems"}, ${left.length} ${left.length === 1 ? "topic" : "topics"}` : "";
}
// "Solved here" draws its first SOLVED_SHOWN rows and a button for the rest. A button that would reveal one or two
// rows is not worth a press: a list that short past the cut is drawn whole.
const SOLVED_SHOWN = 6;
const solvedShown = (n, all) => all || n <= SOLVED_SHOWN + 2 ? n : SOLVED_SHOWN;
// The line under a solved problem, after its difficulty mark. `mark` says whether that mark is drawn in front.
// A problem from one of LeetCode's lists has no hints here and says so; a mark an import made says so, because the
// person did not make it. Hints are counted only when one was opened.
function solvedLine(p, mark) {
  const text = (p.in_catalogue === false ? " \u00B7 no prepgap hints" : p.max_hint > 0 ? ` \u00B7 hints ${p.max_hint} / 3` : "") + (p.marked_by_import ? " \u00B7 marked by an import" : "");
  return mark ? text : text.slice(3);   // every part starts with the three characters of the separator
}
// The goal topics of LeetCode's daily problem that are still under target, in the order of its tags: the rows the
// daily card lists under the sentence of dailyWords, which names the same topics.
function dailyGaps(tags, rows) {
  const by = new Map((rows || []).map(r => [r.topic, r]));
  return [...new Set(tags || [])].filter(t => by.has(t)).map(t => by.get(t)).filter(r => r.left > 0);
}
// Beside a topic's count in the queue, when the topic was not in the counts at all: its 0 is "not counted", not
// "measured at 0", and the words stand next to the number they are about.
const absentNote = (absent, imported) => absent ? (imported ? "not listed by LeetCode" : "not in your paste") : "";
// The line under a topic's rows in the queue: what was solved here (which the count from LeetCode does not include)
// and the topics one of its problems usually also counts for.
function groupNote(solvedHere, also) {
  return [solvedHere > 0 ? `${solvedHere} solved here.` : "", also ? `Usually also counts toward ${also}.` : ""].filter(Boolean).join(" ");
}
// practice:end
let solvedAll = false;   // "Show all" under Solved here was pressed; kept outside the DOM, as the open rows are
function renderPractice() {
  const {rep, rows} = view, by = new Map(rows.map(r => [r.topic, r])), lead = leadProblem(rep);
  const count = sum(rep.practice, t => t.problems.length);
  $("todayMeta").textContent = lead ? leadPlace(count) : "";
  $("todayWhy").hidden = !lead;   // the line that says whose pick this is: prepgap's, not LeetCode's daily problem
  $("todayFolds").hidden = !lead;
  // Today's problem, on the one plate of this screen: its title, its hints stepping down, then what to do with it.
  const open = lead && ext(lead.p.url, {class: "btn btn-primary"}, "Open on LeetCode", ico("ext"));
  $("todayLead").replaceChildren(...(lead
    ? [el("h4", {class: ("pl-t " + leadSize(lead.p.title)).trim()}, lead.p.title), problemHead(lead.p, lead.t.topic, "h4")[0], ...ladder(lead.p, "pr"),
      el("div", {class: "pl-act"}, open.tagName === "A" ? open : null, statusSeg(lead.p, "pr"))]
    : [el("p", {class: "lead-none"}, rep.practice.length ? "prepgap has no problems listed for your first topics yet. Use the \u201CAll on LeetCode\u201D links below."
        : "Every target in this goal is met, so no problem is picked. " + RAISE)]));
  const queue = $("thenList"); queue.replaceChildren();
  $("thenCard").hidden = !rep.practice.length;
  $("thenMeta").textContent = queueCount(rep.practice, lead && lead.p);
  rep.practice.forEach((t, i) => {
    const g = by.get(t.topic), box = el("div", {class: "pq-grp"}), absent = absentNote(!g.inPaste, fromImport());
    box.append(el("div", {class: "pq-g", id: "pq-" + i, tabindex: "-1"},
      el("span", {class: "pq-t"}, el("b", null, t.topic), g.custom ? customTag() : null,
        el("span", {class: "pq-c num"}, el("b", null, String(g.solved)), ` / ${g.target}`, el("span", {class: "vh"}, " solved")),
        absent ? el("span", {class: "pq-x"}, absent) : null),
      // No link for a typed topic: its tag page on LeetCode is a guess.
      g.custom ? null : ext(t.topic_url, null, el("span", {class: "vh"}, `${t.topic}: `), "All on LeetCode", ico("ext"))));
    const items = t.problems.filter(p => !lead || p !== lead.p);
    if (!t.problems.length) box.append(el("p", {class: "pq-none"}, g.custom ? "A topic you typed: prepgap has no problems for it. If it was a misspelling, correct it under Goal in Your plan."
      : "prepgap has no problems listed for this topic yet. Use \u201CAll on LeetCode\u201D above."));
    else if (items.length) box.append(el("ol", {class: "pq-list", "aria-describedby": "thenHint"}, ...items.map(p => queueRow(p))));
    else box.append(el("p", {class: "pq-none"}, "Its first problem is the one above."));
    const note = groupNote(t.solved_here_count, list(t.also_counts_toward));
    if (note) box.append(el("p", {class: "pq-also"}, note));
    // More of the topic from LeetCode's public list: asked for on a press, never when the page is drawn.
    // Not for a typed topic (LeetCode has no list under a made-up name) and not where the server has LeetCode switched off.
    if (listsOn() && !g.custom) box.append(moreBlock(t, i));
    queue.append(box);
  });
  const done = rep.solved_here, shown = solvedShown(done.length, solvedAll);
  $("solvedCount").textContent = done.length ? String(done.length) : "";
  $("solvedNone").hidden = done.length > 0;
  $("solvedHowImport").hidden = !listsOn(); $("listsAbout").hidden = !listsOn();
  // The link of a problem from one of LeetCode's lists is built from its slug. What the line under the title says: solvedLine.
  $("solvedList").replaceChildren(...done.slice(0, shown).map(p => el("li", null, ico("check"),
    el("span", {class: "sv-t"}, el("b", null, ext(p.in_catalogue === false ? problemUrl(p.slug) : p.url, null, p.title)),
      el("small", null, levelMark(p.difficulty), solvedLine(p, !!String(p.difficulty || "").trim()))),
    el("button", {class: "btn btn-quiet btn-sm", type: "button", id: "undo-" + p.slug, "aria-label": `Undo: mark ${p.title} as not solved`,
      onclick: () => setStatus(p, p.max_hint ? "attempting" : "todo", p.max_hint ? "Attempting" : "To do")}, "Undo"))));
  $("solvedAll").hidden = shown >= done.length;
  $("solvedAll").replaceChildren(`Show all ${done.length}`, el("span", {class: "vh"}, " problems solved here"));
  paintDaily(); wantDaily();
}
// "Show all N" under Solved here: the rows held back are drawn and the keyboard goes to the first of them.
$("solvedAll").addEventListener("click", () => {
  const from = $("solvedList").children.length;
  solvedAll = true; redraw();
  const row = $("solvedList").children[from], to = row && row.querySelector("a, button");
  if (to) to.focus();
});
// One row of the queue. Closed, it is the title, whether it is being attempted, how many hints were opened (drawn
// only when one was) and the difficulty; open, it is the hints, the status and the link.
function queueRow(p) {
  const d = el("details", {class: "pq-d"},
    el("summary", {class: "pq-s", id: "row-" + p.slug},
      el("span", {class: "prow-t"}, el("b", null, p.title), p.status === "attempting" ? el("small", null, "Attempting") : null),
      p.max_hint > 0 ? el("span", {class: "pips"}, ...HINT_NAMES.map((name, i) => el("i", {class: i < p.max_hint ? "on" : null, "aria-hidden": "true"})),
        el("span", {class: "vh"}, `${p.max_hint} of 3 hints opened`)) : null,
      levelMark(p.difficulty)),
    el("div", {class: "pq-b"}, ...ladder(p, "pr"), el("div", {class: "pq-e"}, statusSeg(p, "pr"),
      ext(p.url, {class: "pq-l"}, el("span", {class: "vh"}, p.title + ": "), "Open on LeetCode", ico("ext")))));
  d.open = openRows.has(p.slug);
  d.addEventListener("toggle", () => { if (d.open) openRows.add(p.slug); else openRows.delete(p.slug); });
  return el("li", {class: "pq"}, d);
}

// ---- Practice: LeetCode's public lists -----------------------------------------
// Two things in Practice come from LeetCode's public lists and not from prepgap's own: "More problems on this
// topic" under each topic, and the card "LeetCode's daily problem". The page asks OUR server for them
// (/api/me/leetcode/problems and /daily), which serves one shared copy; the browser never contacts LeetCode.
// A topic's list is asked for when its button is pressed and at no other time. The daily problem is asked for when
// Practice is drawn, once per UTC day in a session (and again after an hour while the copy still names another day).
// What the lists hold is kept here, outside the DOM, so a redraw (a status change, a new report) loses nothing:
// `moreLists` maps a topic to {open, state: "idle" | "ready" | "failed", busy, level, problems, info, text, again, seq}.
const moreLists = new Map();
let daily = null, dailyAsked = "", dailyAt = 0, dailySeq = 0;   // daily: {p, date, stale} or null (the card is then hidden)
const utcDay = () => new Date().toISOString().slice(0, 10);
// The one switch for everything prepgap asks of LeetCode, as the report gives it.
const listsOn = () => !!lcInfo().enabled;
// Is this problem already on the page with prepgap's own hints (today's problem, or a row of the queue)?
const onPage = slug => !!view && view.rep.practice.some(t => t.problems.some(p => p.slug === slug));
// The same problem can be in several places (a topic's list, the daily card, the queue): a status that changed
// in one of them is carried to the copies the lists hold. The report brings the rest.
function noteStatus(slug, status) {
  if (daily && daily.p.slug === slug) daily.p.status = status;
  for (const m of moreLists.values()) for (const p of m.problems || []) if (p.slug === slug) p.status = status;
}
// A problem of a list that prepgap has hints for is not drawn twice: its row points at the one above.
function goToHints(slug) {
  const lead = view && leadProblem(view.rep);
  if (lead && lead.p.slug === slug) { $("h-today").scrollIntoView({block: "start", behavior: "auto"}); $("h-today").focus({preventScroll: true}); return; }
  openRows.add(slug); redraw();
  const row = $("row-" + slug);
  if (row) { row.scrollIntoView({block: "center", behavior: "auto"}); row.focus({preventScroll: true}); }
}
const hintsButton = p => el("button", {class: "btn btn-quiet btn-sm", type: "button", id: `go-${p.slug}`, onclick: () => goToHints(p.slug)}, "Go to its hints", el("span", {class: "vh"}, ` for ${p.title}`));
// One problem of a topic's list: difficulty, title (a link out), topics, and the same status control as a problem
// of the queue. No hints: prepgap has none for it.
function listRow(p, ctx) {
  const here = onPage(p.slug), tags = tagLine(p.tags);
  return el("li", {class: "mr"},
    el("span", {class: "prow-t"}, el("b", null, titleLink(problemUrl(p.slug), p.title)),
      el("small", null, levelMark(p.difficulty), (p.difficulty && tags ? " \u00B7 " : "") + tags),
      here ? el("small", {class: "mr-n"}, "Already in your queue above, with prepgap\u2019s hints.")
        : p.inCatalogue ? el("small", {class: "mr-n"}, "prepgap has hints for this one; they are shown when it is in your queue.") : null),
    here ? hintsButton(p) : statusSeg(p, ctx));
}
function moreBlock(t, i) {
  const m = moreLists.get(t.topic), open = !!(m && m.open), id = "more-" + i;
  const box = el("div", {class: "more-l", id, role: "region", "aria-labelledby": id + "-h", hidden: !open, "aria-busy": open && m.busy ? "true" : null});
  if (open) {
    const parts = [el("h4", {class: "more-h", id: id + "-h", tabindex: "-1"}, `More problems on ${t.topic}, from LeetCode`)];
    if (m.state === "ready") {
      const pick = el("select", {class: "select select-sm", id: id + "-f", onchange: ev => { m.level = LEVELS.includes(ev.target.value) ? ev.target.value : ""; loadMore(t.topic); }},
        el("option", {value: ""}, "All"), ...LEVELS.map(v => el("option", {value: v}, v)));
      pick.value = m.level;
      // The note is about rows, and the choice of difficulty is needed while there are rows or a choice to take
      // back: a list that is empty without any filter gets neither, only the sentence that says so.
      const rows = m.problems.length, shown = m.all ? rows : firstRows(rows, narrowScreen());
      if (rows) parts.push(el("p", {class: "note"}, LIST_NOTE));
      if (rows || m.level || m.busy) parts.push(el("div", {class: "more-f"}, el("label", {for: id + "-f"}, "Difficulty"), pick));
      parts.push(el("p", {class: "more-s"}, m.busy ? `Loading LeetCode\u2019s list for ${t.topic}\u2026` : listWords(m.info)));
      if (rows) parts.push(el("ol", {class: "more-list", "aria-labelledby": id + "-h"}, ...m.problems.slice(0, shown).map(p => listRow(p, "m" + i))),
        // After the last row: the rest of the list if some is held back, and a way to close it without scrolling back up.
        el("div", {class: "more-end"},
          shown < rows ? el("button", {class: "btn btn-quiet btn-sm", type: "button", id: id + "-a", onclick: () => showAllMore(t.topic, shown)},
            `Show the other ${rows - shown}`, el("span", {class: "vh"}, ` problems on ${t.topic}`)) : null,
          el("button", {class: "btn btn-quiet btn-sm", type: "button", id: id + "-c", onclick: () => closeMore(t.topic)},
            "Close this list", el("span", {class: "vh"}, `: more problems on ${t.topic}`))));
    } else if (m.busy) parts.push(el("p", {class: "more-s"}, `Loading LeetCode\u2019s list for ${t.topic}\u2026`));
    else {
      parts.push(el("p", {class: "more-s"}, m.text || LIST_UNAVAILABLE));
      if (m.again) parts.push(el("button", {class: "btn btn-quiet btn-sm", type: "button", id: id + "-r", onclick: () => loadMore(t.topic)}, "Try again", el("span", {class: "vh"}, ` to load more problems on ${t.topic}`)));
    }
    box.append(...parts);
  }
  // A disclosure: the button says whether its list is open (aria-expanded) and keeps its name.
  return el("div", {class: "more-w"},
    el("button", {class: "btn btn-quiet btn-sm more-b", type: "button", id: id + "-b", "aria-expanded": String(open), "aria-controls": id, onclick: () => toggleMore(t.topic)},
      "More", el("span", {class: "vh"}, ` problems on this topic: ${t.topic}`)),
    box);
}
const topicAt = topic => view ? view.rep.practice.findIndex(t => t.topic === topic) : -1;
const narrowScreen = () => matchMedia("(max-width: 560px)").matches;
// "Show the other N": the rows held back are drawn and the keyboard goes to the first of them.
function showAllMore(topic, from) {
  const m = moreLists.get(topic);
  if (!m) return;
  m.all = true; redraw();
  const row = $(`more-${topicAt(topic)}`).querySelectorAll(".mr")[from], to = row && row.querySelector("a, button, input");
  if (to) to.focus();
}
// "Close this list", after the last row: the same as pressing the button above the list again. The keyboard goes
// back to that button, and it is brought into view (the rows that were between it and here are gone).
function closeMore(topic) {
  const m = moreLists.get(topic), id = `more-${topicAt(topic)}-b`;
  if (!m) return;
  m.open = false; redraw(id);
  if ($(id)) { $(id).focus({preventScroll: true}); $(id).scrollIntoView({block: "center", behavior: "auto"}); }
}
function toggleMore(topic) {
  let m = moreLists.get(topic);
  if (!m) moreLists.set(topic, m = {open: false, state: "idle", busy: false, level: "", problems: [], seq: 0});
  m.open = !m.open;
  // Opening a list that is not loaded (or that failed last time) asks for it. Closing and reopening a loaded one asks nothing.
  if (m.open && m.state !== "ready" && !m.busy) { loadMore(topic); return; }
  redraw(`more-${topicAt(topic)}-b`);
}
// Ask our server for a topic's list. Called from a press (the button, "Try again", the difficulty choice) and from
// nowhere else. When the answer is here the list is announced and, if the keyboard is still where the press was
// made, moved into the list: to its heading, or to "Try again" when there is no list.
async function loadMore(topic) {
  const m = moreLists.get(topic), asked = epoch, seq = ++m.seq;
  const idOf = () => { const a = document.activeElement; return a && a !== document.body ? a.id : ""; };
  m.busy = true;
  if (current === "practice") redraw(idOf());
  $("reportMsg").textContent = `Loading LeetCode\u2019s list for ${topic}\u2026`;
  let data = null, fail = null;
  try { data = await api("/api/me/leetcode/problems?topic=" + encodeURIComponent(topic) + (m.level ? "&difficulty=" + encodeURIComponent(m.level) : "")); }
  catch (e) { if (e.shown) { m.busy = false; return; } fail = listFailure(e); }
  if (asked !== epoch || seq !== m.seq) return;   // a reply for a previous session, or an older one that arrived late
  m.busy = false;
  if (fail && fail.off) { listsOff(fail.text, topic); return; }
  if (fail || !data || data.available !== true) { m.state = "failed"; m.text = fail ? fail.text : LIST_UNAVAILABLE; m.again = fail ? fail.again : true; m.problems = []; }
  else {
    m.state = "ready"; m.all = false;
    m.problems = (Array.isArray(data.problems) ? data.problems : []).map(cleanProblem).filter(Boolean).slice(0, 20);
    m.info = {name: topic, difficulty: m.level, shown: m.problems.length, matching: count(data.matching), held: count(data.held), total: count(data.total),
      stale: data.stale === true, day: typeof data.fetched === "string" ? dayLabel(data.fetched.slice(0, 10), true) : ""};
  }
  const text = m.state === "ready" ? listWords(m.info) : m.text;
  if (current !== "practice" || state !== "ready") { $("reportMsg").textContent = ""; return; }
  const i = topicAt(topic), had = idOf(), mine = !had || had === `more-${i}-b` || had === `more-${i}-r`;
  redraw(mine ? "" : had);
  $("reportMsg").textContent = text;
  const to = mine && $(m.state === "ready" ? `more-${i}-h` : m.again ? `more-${i}-r` : `more-${i}-b`);
  if (to) to.focus();
}
// The server answered that everything it asks of LeetCode is switched off (the report on screen is older than the
// switch). The page stops offering the lists and the import, as it does when the report itself says so.
function listsOff(text, topic) {
  const i = topic ? topicAt(topic) : -1;
  if (view) { view.rep.leetcode_import = {enabled: false, last: lcInfo().last}; paintCard(view.rep); }
  moreLists.clear(); daily = null;
  if (state === "ready") redraw();
  if (!text) return;
  $("reportMsg").textContent = ""; toast(text);
  const group = $("pq-" + i);
  if (group && current === "practice") group.focus({preventScroll: true});   // the button that was pressed is gone
}
// The daily card. Drawn from `daily` and from the report on screen, so its sentence about the goal follows a new
// import or a changed goal without asking again. No copy, or LeetCode switched off: the card is hidden, never empty.
function paintDaily() {
  const on = !!daily && listsOn() && hasReport();
  $("dailyCard").hidden = !on;
  $("prGrid").classList.toggle("no-daily", !on);   // without the card, Solved here has the whole column beside today's problem
  if (!on) { $("dailyBody").replaceChildren(); $("dailyMeta").textContent = ""; return; }
  const p = daily.p, why = dailyWords(p.tags, view.rows), gaps = dailyGaps(p.tags, view.rows), here = onPage(p.slug), day = dayLabel(daily.date, true);
  $("dailyMeta").textContent = `${day} (UTC)`;
  const shown = p.tags.slice(0, 6), more = p.tags.length - shown.length;
  const parts = [
    el("div", {class: "hint-meta"}, levelMark(p.difficulty, true), ...shown.map(t => el("span", {class: "tag"}, t)), more > 0 ? el("span", {class: "tag"}, `and ${more} more`) : null),
    el("h4", {class: "hint-t"}, titleLink(problemUrl(p.slug), p.title)),
    // The one sentence that relates the problem to the goal. Where it names gaps, the same topics and counts are also
    // drawn as a short list: the sentence is then kept for a screen reader (the stylesheet takes it out of sight) and
    // the list is hidden from one, so nothing is said twice.
    el("p", {class: "daily-why" + (why.gap ? " is-gap" : "")}, why.text)];
  if (why.gap && gaps.length) parts.push(el("div", {class: "daily-gaps", "aria-hidden": "true"},
    el("b", null, gaps.length === 1 ? "One of your gaps" : `In ${gaps.length} of your gaps`),
    ...gaps.map(r => el("span", null, el("span", null, r.topic), el("span", {class: "num"}, `${r.solved} / ${r.target}`)))));
  if (daily.stale) parts.push(el("p", {class: "note"}, `This is LeetCode\u2019s problem for ${day}. Today\u2019s could not be read yet.`));
  if (here) parts.push(el("p", {class: "note"}, "It is also in your queue, with prepgap\u2019s hints."));
  else if (p.inCatalogue) parts.push(el("p", {class: "note"}, "prepgap has hints for this one; they are shown when it is in your queue."));
  parts.push(el("div", {class: "daily-act"}, here ? hintsButton(p) : statusSeg(p, "dy")));
  $("dailyBody").replaceChildren(...parts);
}
function wantDaily() {
  if (!listsOn() || !hasReport()) return;
  const today = utcDay();
  if (dailyAsked !== today || (daily && daily.stale && Date.now() - dailyAt > 3600e3)) loadDaily(today);
}
// One GET to our own server. A failure of any kind hides the card and says nothing: the card is an extra.
async function loadDaily(today) {
  const asked = epoch, seq = ++dailySeq;
  dailyAsked = today; dailyAt = Date.now();
  let data = null;
  try { data = await api("/api/me/leetcode/daily", undefined, {budget: 30000}); }
  catch (e) {
    if (asked !== epoch || seq !== dailySeq || e.shown) return;
    if (e.code === "not_available") { listsOff(""); return; }
  }
  if (asked !== epoch || seq !== dailySeq) return;
  const p = data && data.available === true ? cleanProblem(data.problem) : null;
  // A second answer (the copy named another day an hour ago) redraws a card the keyboard may be in: keep its place.
  const keep = $("dailyCard").contains(document.activeElement) ? document.activeElement.id : "";
  daily = p && typeof data.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(data.date) ? {p, date: data.date, stale: data.stale === true} : null;
  if (state !== "ready" || current !== "practice") return;
  paintDaily();
  if (keep) ($(keep) || (daily ? $("h-daily") : $("h-today"))).focus({preventScroll: true});
}

// ---- Your plan --------------------------------------------------------------
function renderPlan() {
  const has = hasReport();
  const grid = $("planGrid");
  grid.classList.toggle("is-setup", !has);
  if (has) delete grid.dataset.step; else grid.dataset.step = setupStep;
  $("h-plan").textContent = has ? "Your plan" : "Set up your plan";
  $("planMeta").textContent = has ? "Changes here update Overview, Focus and Practice" : `Step ${setupStep} of 2`;
  $("setupSteps").hidden = has;
  $("setupStep1").className = setupStep > 1 ? "is-done" : ""; $("setupStep2").className = "";
  if (setupStep === 1) { $("setupStep1").setAttribute("aria-current", "step"); $("setupStep2").removeAttribute("aria-current"); }
  else { $("setupStep2").setAttribute("aria-current", "step"); $("setupStep1").removeAttribute("aria-current"); }
  if (!isBusy($("saveProfile"))) $("saveProfile").textContent = has ? "Save goal" : "Save goal and continue";
  // One filled button on this page. In setup it is this one (the step's only action); afterwards it is the import,
  // the action that changes the numbers, and saving the goal is outlined.
  $("saveProfile").classList.toggle("btn-primary", !has); $("saveProfile").classList.toggle("btn-quiet", has);
  // With counts of your own already saved, the same button reads them again.
  if (!isBusy($("lcImport"))) $("lcImport").textContent = has && view && !view.rep.example_data ? "Refresh from LeetCode" : "Import from LeetCode";
  $("setupBack").hidden = has;
  $("acctName").textContent = me ? me.username : "";
  if (!view) return;
  const {rep, rows} = view, k = byKind(rows);
  const total = sum(rows, r => r.target), covered = sum(rows, r => r.cov);
  $("planCov").textContent = covered; $("planMiss").textContent = total - covered; $("planTot").textContent = total;
  drawMeter($("planMeter"), rows);
  const fact = (name, n, cls) => el("div", null, el("dt", null, name), el("dd", {class: "num" + (cls ? " " + cls : "")}, String(n)));
  $("planFacts").replaceChildren(fact("Goal topics", rows.length), fact("Nothing counted", k.gaps.length, k.gaps.length ? "is-gap" : ""), fact("Under target", k.part.length), fact("At or past target", k.met.length));
  renderTargets();
  const cfDay = rep.cf_sync ? String(rep.cf_sync.synced).slice(0, 10) : "";
  $("cfSaved").replaceChildren(...(rep.cf_handle ? ["Last synced handle: ", el("b", null, rep.cf_handle), cfDay ? `, on ${dayLabel(cfDay, true)}.` : "."] : ["No handle synced yet."]));
}
// ---- Targets: one number per goal topic, editable ---------------------------
// The list is ordered by the ESTIMATE, not by the target, so a row stays where
// it is while its number is edited. Rows are built once per set of topics and
// then updated in place: a box the user is typing in is never replaced or
// overwritten by a refresh that another row's save set off.
const targetLimits = () => (view && view.rep.target_limits) || {min: 1, max: 500};
let tgtShown = "";
function renderTargets() {
  const {rows} = view, lim = targetLimits(), ul = $("targets");
  const order = [...rows].sort((a, b) => b.estimate - a.estimate || a.topic.localeCompare(b.topic));
  const key = order.map(r => r.topic).join("\n");
  if (key !== tgtShown || ul.children.length !== order.length) {
    tgtShown = key;
    ul.replaceChildren(...order.map((r, i) => el("li", null,
      el("label", {class: "tg-n", for: `tgt-${i}`}, r.topic, el("span", {class: "vh"}, ", target")),
      el("span", {class: "tw", id: `tgt-d-${i}`}),
      el("span", {class: "tg-fb", id: `tgt-f-${i}`}),
      el("input", {class: "input num", id: `tgt-${i}`, type: "number", min: lim.min, max: lim.max, step: 1, inputmode: "numeric", autocomplete: "off",
        "aria-describedby": `tgt-d-${i} tgt-f-${i} targetsHow`, "data-topic": r.topic}),
      el("button", {class: "btn btn-quiet btn-sm", id: `tgt-r-${i}`, type: "button", "data-topic": r.topic}, "Reset", el("span", {class: "vh"})))));
  }
  order.forEach((r, i) => {
    const li = ul.children[i], box = $(`tgt-${i}`), reset = $(`tgt-r-${i}`);
    li.classList.toggle("is-yours", r.edited);
    $(`tgt-d-${i}`).textContent = (r.edited ? `your number (estimate ${r.estimate})` : "estimate") + ` \u00B7 weight ${r.weight} of 5` + (r.custom ? " \u00B7 custom topic" : "");
    // Left alone: a box being typed in, and one whose rejected or unsaved value its row's error still points at
    // (aria-invalid stays on that box until it is saved, reset or escaped, whatever happens in other rows).
    const typing = (document.activeElement === box && box.value !== box.dataset.saved) || box.hasAttribute("aria-invalid");
    box.dataset.saved = String(r.target); box.dataset.estimate = String(r.estimate);
    if (!typing) box.value = r.target;
    reset.hidden = !r.edited;
    reset.lastChild.textContent = ` ${r.topic} to the estimate, ${r.estimate}`;
  });
  const n = view.rep.edited_targets || 0;
  $("targetsRange").textContent = `${lim.min} to ${lim.max}`;
  if (!isBusy($("targetsReset"))) $("targetsReset").hidden = !n;
}
// Every place that says "Targets are estimates" stops saying it flatly once some are the user's own.
function estimateNotes() {
  const n = view ? view.rep.edited_targets || 0 : 0;
  const text = !n ? "Targets are estimates." : `Targets are estimates, except the ${n === 1 ? "one" : n} you set yourself.`;
  for (const node of document.querySelectorAll("[data-est-note]")) node.textContent = text;
}
// Saves run one after another: each is followed by a fresh report, and two
// overlapping refreshes could draw the older one last.
let tgtQueue = Promise.resolve();
// What happened to one row is written IN that row: the list is some twenty rows long, and a line
// under it is off screen while the first rows are edited. The row's line is tied to its box by
// aria-describedby. The card's two live slots (a status and an alert) speak the same words; for
// a row's message they are visually hidden, so nothing is shown twice.
// `kind`: "err" (the box is marked invalid and keeps what was typed), "ok", or "" for a wait.
function rowNote(box, text, kind) {
  const fb = box.closest("li").querySelector(".tg-fb");
  fb.textContent = text || ""; fb.className = "tg-fb" + (kind ? " is-" + kind : "");
  if (kind === "err") box.setAttribute("aria-invalid", "true"); else box.removeAttribute("aria-invalid");
  setMsg("targetsMsg", kind === "err" ? "" : text, kind === "ok"); $("targetsMsg").classList.add("vh");
  $("targetsErr").textContent = kind === "err" ? text : ""; $("targetsErr").classList.add("vh");
  if (text) fb.scrollIntoView({block: "nearest"});   // the line appears under the box: keep it clear of the phone's tab bar
}
// A new action in the card. The last confirmation goes; an error stays with its row and its typed
// number until THAT row is saved, reset or escaped. `all` (Reset all) clears every row.
function clearNotes(all) {
  for (const fb of $("targets").querySelectorAll(all ? ".tg-fb" : ".tg-fb:not(.is-err)")) { fb.textContent = ""; fb.className = "tg-fb"; }
  if (all) for (const b of $("targets").querySelectorAll("[aria-invalid]")) b.removeAttribute("aria-invalid");
  setMsg("targetsMsg", ""); $("targetsErr").textContent = ""; $("targetsErr").classList.remove("vh");
}
function sendTarget(box, target) {
  const topic = box.dataset.topic, li = box.closest("li"), asked = epoch;
  clearNotes(); rowNote(box, "");
  li.setAttribute("aria-busy", "true");
  tgtQueue = tgtQueue.then(async () => {
    try {
      const r = await api("/api/me/targets", {topic, target}, {slow: () => { if (asked === epoch) rowNote(box, WAKING_FORM); }});
      await loadReport({fillForm: false});
      if (asked !== epoch) return;
      box.value = r.target;   // also when the box still has focus: what is saved is now what it shows
      rowNote(box, r.edited ? `${r.topic}: target set to ${r.target}. The estimate is ${r.estimate}.` : `${r.topic}: back to the estimate, ${r.estimate}.`, "ok");
      // The Reset button that was pressed is gone with the edit: keep the keyboard on the row.
      if (!document.activeElement || document.activeElement === document.body) box.focus({preventScroll: true});
    } catch (e) {
      if (e.shown || asked !== epoch) return;
      // Our own refusals are sentences; a schema error is not, so it gets the rule instead.
      const lim = targetLimits();
      const text = e.status === 422 && !e.schema ? e.message
        : e.status === 422 ? `Enter the target for ${topic} as a whole number from ${lim.min} to ${lim.max}.`
        : unsure(e) || !e.status ? unconfirmed(e).message : `The target for ${topic} was not saved (error ${e.status}). Try again in a moment.`;
      rowNote(box, text, "err");
    } finally { li.removeAttribute("aria-busy"); delete box.dataset.sending; }
  });
  return tgtQueue;
}
function commitTarget(box) {
  const raw = box.value.trim(), n = Number(raw), lim = targetLimits();
  if (box.validity.badInput || (raw && (!Number.isInteger(n) || n < lim.min || n > lim.max))) {
    clearNotes();
    rowNote(box, `Enter the target for ${box.dataset.topic} as a whole number from ${lim.min} to ${lim.max}, or leave the box empty for the estimate.`, "err");
    return;
  }
  if (!raw && box.dataset.saved === box.dataset.estimate) {   // emptied a box that held the estimate: nothing to save
    box.value = box.dataset.saved; rowNote(box, "");
    return;
  }
  if (raw && String(n) === box.dataset.saved) { box.value = box.dataset.saved; rowNote(box, ""); return; }
  if (box.dataset.sending === raw) return;   // Enter and the `change` that follows it ask for the same save: send it once
  box.dataset.sending = raw;
  sendTarget(box, raw ? n : null);
}
// `change` fires on Enter and when the box is left, which is when a typed number is meant.
$("targets").addEventListener("change", ev => { if (ev.target.matches("input")) commitTarget(ev.target); });
$("targets").addEventListener("keydown", ev => {
  // Enter in a box whose save failed: the number has not changed, so no `change` fires. Try the save again.
  if (ev.key === "Enter" && ev.target.matches("input[aria-invalid]")) { commitTarget(ev.target); return; }
  if (ev.key !== "Escape" || !ev.target.matches("input") || ev.target.value === ev.target.dataset.saved) return;
  ev.target.value = ev.target.dataset.saved; rowNote(ev.target, "");   // Escape: back to what is saved
});
$("targets").addEventListener("click", ev => {
  const btn = ev.target.closest("button[data-topic]");
  if (btn) sendTarget(btn.parentElement.querySelector("input"), null);
});
$("targetsReset").addEventListener("click", async () => {
  const btn = $("targetsReset"), asked = epoch;
  if (isBusy(btn)) return;
  clearNotes(true);
  busy(btn, true, "Resetting");
  await tgtQueue;
  try {
    const r = await api("/api/me/targets/reset", {});
    await loadReport({fillForm: false});
    if (asked !== epoch) return;
    for (const b of $("targets").querySelectorAll("input")) b.value = b.dataset.saved;
    setMsg("targetsMsg", r.reset.length ? `${plural(r.reset.length, "target is", "targets are")} back to the estimate: ${r.reset.join(", ")}.` : "Every target is already the estimate.", true);
    busy(btn, false); btn.hidden = true;
    $("h-targets").focus({preventScroll: true});   // the button is gone: leave the keyboard at the top of the card
  } catch (e) {
    busy(btn, false);
    if (!e.shown && asked === epoch) setErr("targetsErr", unsure(e) || !e.status ? unconfirmed(e).message : `The targets were not reset (error ${e.status}). Try again in a moment.`);
  }
});

function setStep(n, focus) {
  setupStep = n; renderPlan();
  if (focus) { const h = $(n === 1 ? "h-goal" : "h-progress"); h.focus({preventScroll: true}); scrollTo(0, 0); }
}
$("setupBack").addEventListener("click", () => setStep(1, true));

// ---- which view is on screen ------------------------------------------------
const VIEWS = ["overview", "focus", "practice", "plan"];
const TITLES = {overview: "Overview", focus: "Focus", practice: "Practice", plan: "Your plan"};
const RENDER = {overview: renderOverview, focus: renderFocus, practice: renderPractice, plan: renderPlan};
// Draw the current view from the model. `keep` is the id of the control that should hold focus afterwards.
function redraw(keep) {
  const has = hasReport();
  $("loadBox").hidden = state !== "loading"; $("reportErrBox").hidden = state !== "error";
  for (const id of VIEWS) $(id).hidden = state !== "ready" || id !== current;
  for (const a of document.querySelectorAll(".side-nav a")) { if (a.dataset.go === current) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }
  paintNav();
  if (me) document.title = TITLES[current] + " \u00B7 prepgap";
  if (state !== "ready") return;
  for (const n of $("appView").querySelectorAll("[data-full]")) n.hidden = !has;
  for (const n of $("appView").querySelectorAll("[data-empty]")) n.hidden = has;
  estimateNotes();
  if (has || current === "plan") RENDER[current]();
  if (current === "focus") selectFocusTab(focusTab);
  const back = keep && $(keep);
  if (back && document.activeElement !== back) back.focus({preventScroll: true});
}
// Move to a view. opt.anchor: an element inside it to bring into view and focus; opt.tab: the Focus tab to open.
// opt.push: the person chose this view (a link, a tab of the bar), so it becomes a step the browser's
// Back button returns from. Without it (first load, a redirect after saving, Back itself) the
// current history entry is rewritten instead.
function go(id, opt = {}) {
  if (!VIEWS.includes(id)) id = "overview";
  const changed = id !== current;
  current = id;
  if (opt.tab) focusTab = opt.tab;
  if (location.hash !== "#" + id) { if (opt.push && changed) history.pushState(null, "", "#" + id); else history.replaceState(null, "", "#" + id); }
  redraw();
  const target = opt.anchor && $(opt.anchor);
  if (target && $("pasteBox").contains(target)) showPaste(true);   // a link to a box of the paste by hand opens it first
  if (target && $("cfFold").contains(target)) $("cfFold").open = true;   // and a link to the Codeforces form opens its fold
  if (target && target.offsetParent !== null) {
    target.scrollIntoView({block: "start", behavior: "auto"});
    const h = target.matches("[tabindex], input, textarea, select") ? target : target.parentElement.querySelector("[tabindex='-1']");
    if (h) h.focus({preventScroll: true});
  } else if (changed || opt.focus) { scrollTo(0, 0); if (opt.focus !== false) $("main").focus({preventScroll: true}); }
}
const fromHash = () => { const h = location.hash.slice(1); return VIEWS.includes(h) ? h : "overview"; };
document.addEventListener("click", ev => {
  const a = ev.target.closest("a[data-go], a[data-anchor]");
  if (!a || !me) return;
  ev.preventDefault();
  go(a.dataset.go || current, {anchor: a.dataset.anchor, tab: a.dataset.tab, focus: true, push: true});
});
// "Skip to content" in the app: the address names the view (#practice), so the link must not put "#main" in its
// place, which the line below would read as "no view" and answer with Overview. It moves focus and nothing else.
// On the landing page (nobody signed in) the link is left to the browser.
$("skip").addEventListener("click", ev => {
  if (!me) return;
  ev.preventDefault(); scrollTo(0, 0); $("main").focus({preventScroll: true});
});
addEventListener("hashchange", () => { if (me && location.hash.slice(1) !== current) go(fromHash(), {focus: true}); });

// ---- loading the report -----------------------------------------------------
// The saved counts are not sent back into the paste box, so one line at the top of the card says what is saved,
// where it came from (an import, and for which username, or a paste) and when.
// It is hidden while a draft is in the box: "saved" next to text that is not saved yet reads as if the draft were.
let skillsDraft = false;   // true while the box holds text that has not been saved
function savedNote(text) { $("skillsSaved").textContent = text || ""; $("skillsSaved").hidden = !text || skillsDraft; }
function skillsNote(rep) {
  if (!rep.has_skills) return "";
  const day = String(rep.skills_saved || "").slice(0, 10), when = day ? ` on ${dayLabel(day, true)}` : "";
  const lc = rep.leetcode_import || {}, on = !!lc.enabled;
  if (rep.example_data) return `The example data is saved${when}, not your own counts. ` + (on ? "Import your own, or paste them by hand, to replace it." : "Paste your Skills panel to replace it.");
  if (lc.last && lc.last.current) return `Imported from LeetCode for ${lc.last.username}${when}. ` + (on ? "Refresh from LeetCode reads the counts and your recent accepted submissions again." : "Paste your Skills panel to replace these counts.");
  return `Your Skills panel was pasted${when}. ` + (on ? "Import or paste again to replace it." : "Paste again to replace it.");
}
// While the report could not be loaded the forms are paused, so their defaults cannot be saved over what is stored.
function pauseSetup(on) {
  $("railNote").hidden = !on;
  for (const id of ["goalForm", "skillsCard", "cfForm"]) $(id).inert = on;
}
// fillForm: overwrite the goal form (and the difficulty boxes) with what is
// saved. True only for the first load after sign-in and for "Try again".
// Saving the goal or skills, or changing a problem's status, must NOT do it:
// that would wipe goal edits the user had typed but not saved yet.
let loaded = false;   // a report (or the true empty state) has been drawn for this session
let resume = null;    // {user, view}: where to return after signing in again; set only when the session ended by itself
async function loadReport({fillForm = true} = {}) {
  const asked = epoch;
  const keep = document.activeElement && document.activeElement.id;   // re-rendering must not drop keyboard focus
  $("main").setAttribute("aria-busy", "true");
  $("reportErr").textContent = "";
  // Announced only while nothing is on screen yet. A refresh behind a report that is already
  // shown (after a status change, a save) is silent: the action's own message is the news.
  if (!loaded) { state = "loading"; redraw(); $("reportMsg").textContent = $("loadText").textContent = "Loading your report\u2026"; }
  let rep;
  // A long wait is explained once, in words, under the placeholder and to screen readers. Behind a report
  // that is already on screen it is not: the control that asked for the refresh shows its own state.
  try { rep = await api("/api/me/report", undefined, {slow: () => { if (asked === epoch && !loaded) $("reportMsg").textContent = $("loadText").textContent = WAKING; }}); }
  catch (e) {
    $("reportMsg").textContent = "";
    // Nothing loaded yet in this session: show the error state, NOT the empty state (the saved data
    // still exists), and pause the forms so their defaults cannot be saved over it.
    // With a report already on screen the error is left to the control that asked for the refresh.
    if (!e.shown && asked === epoch && !loaded) {
      state = "error"; redraw();
      // net.js has already tried again for over a minute. Its message is a sentence: our server's own
      // reason when it gave one (the database is not reachable), otherwise what kind of failure it was.
      $("reportErr").textContent = e.message;
      pauseSetup(true);
      e.shown = true;
    }
    throw e;
  } finally { $("main").removeAttribute("aria-busy"); }
  if (asked !== epoch) { const e = new Error("Signed out."); e.shown = true; throw e; }   // a reply for a previous session: never draw it
  $("reportMsg").textContent = "";
  const first = !loaded;
  loaded = true; state = "ready"; pauseSetup(false);
  const rows = topicRows(rep);
  for (const r of rows) if (r.custom) keptTopics.add(topicKey(r.topic));   // saved as typed before: not asked about again
  view = {rep, rows, fix: fixItems(rep, rows)};
  $("accountRole").textContent = roleName(rep.profile.role);
  // Which of LeetCode's tag names the goal form recognises right now, shown where it says that it recognises them.
  const lcNames = lcTopicsWords(rep.lc_topic_names);
  $("lcTopics").textContent = lcNames; $("lcTopics").hidden = !lcNames;
  if (fillForm) {
    fillProfile(rep.profile);
    // Show the saved difficulty split so the user can see (and correct) what the Overview uses.
    const d = rep.difficulty;
    for (const [id, key] of DIFF) $(id).value = d ? d[key] : "";
    setErr("diffErr", ""); for (const [id] of DIFF) $(id).removeAttribute("aria-invalid");
    setMsg("skillsMsg", ""); setMsg("profileMsg", ""); setMsg("targetsMsg", ""); setErr("targetsErr", "");
    savedNote(skillsNote(rep));
    paintCard(rep); showPasteCheck(null);
    $("handle").value = rep.cf_handle || "";
    setErr("cfErr", "", "handle"); setMsg("cfMsg", "");
    // The last sync is stored with the account: show it again instead of asking for another 8-second sync.
    if (rep.cf_sync) renderCf(rep.cf_sync.result, rep.cf_sync.synced);
    else { $("cf").replaceChildren(); $("cfEmpty").hidden = false; }
  }
  // First run: no paste yet means the plan comes first, one step at a time.
  if (first) {
    setupStep = 1;
    // A session that ended by itself (not a sign-out) returns the same person to the view they were on.
    const back = resume && me && resume.user === me.username ? resume.view : "";
    resume = null;
    current = !rep.has_skills ? "plan" : back || fromHash();
    history.replaceState(null, "", "#" + current);
  }
  redraw(keep);
  // Not awaited: the report is on screen first and does not depend on the history.
  if (rep.has_skills) loadHistory(); else { histDone = ++histSeq; hist = null; histState = "loading"; $("trendBody").replaceChildren(); }
  return rep;
}

// ---- Codeforces -------------------------------------------------------------
// Weak tags as bars on one shared scale: a bar's length is the problems
// attempted under that tag, its filled part the ones solved. So both the
// evidence (how many tries) and the rate (how much is filled) can be read.
// `synced` is when the result was stored (UTC). The card always says whose result it shows and from when:
// it is a saved copy, not a live reading.
function renderCf(d, synced) {
  const out = el("div", {class: "cf-res"});
  const day = String(synced || "").slice(0, 10);
  out.append(el("p", {class: "note cf-when"}, "Synced for ", el("b", null, d.handle), day ? ` on ${dayLabel(day, true)} (UTC).` : ".", " Sync again to refresh."));
  out.append(el("section", null, el("h4", null, "Median rating of solved problems"), el("p", {class: "cf-level num"}, String(d.level)),
    el("p", {class: "note"}, "Not your Codeforces rating: the median rating of rated problems you solved (800 if none).")));
  const weak = el("section", null, el("h4", null, "Weakest tags: attempted and solved"));
  if (d.weak_tags.length) {
    const max = Math.max(...d.weak_tags.map(w => w.attempted));
    weak.append(el("ul", {class: "cf-bars"}, ...d.weak_tags.map(w => el("li", null, el("span", {class: "tagname"}, w.tag),
        el("span", {class: "nums num"}, `${w.solved} of ${w.attempted} solved \u00B7 ${Math.round(w.solve_rate * 100)}% (likely no higher than ${Math.round(w.rate_upper * 100)}%)`),
        el("span", {class: "bar2", "aria-hidden": "true"}, width(el("span", {class: "att"}, width(el("span", {class: "sol"}), w.solve_rate)), w.attempted / max))))),
      el("p", {class: "cf-key"}, el("span", null, el("i", {class: "att", "aria-hidden": "true"}), `Attempted (longest bar: ${max})`), el("span", null, el("i", {"aria-hidden": "true"}), "Solved")),
      el("details", {class: "more"}, el("summary", null, "How tags are ranked"), el("div", null, el("p", null, d.note))));
  } else weak.append(el("p", {class: "note"}, `No weak tag found. A tag is listed only after ${d.min_attempted} or more attempted problems with at least one unsolved (our own rule, an estimate). The suggestions below follow the LeetCode topics where you are missing the most.`));
  out.append(weak);
  const sug = el("section", null, el("h4", null, "Suggested problems"),
    el("p", {class: "note"}, "Rating range (an estimate): for a weak tag, from the median rating of what you have solved to 200 above it; for a LeetCode topic, 800 to 1200."));
  for (const g of d.suggestions) {
    // Name the Codeforces tag that was really queried: "Backtracking" problems are in fact "brute force" results.
    sug.append(el("p", {class: "cf-sh num"}, el("b", null, g.basis === "gap-topic" ? `${g.for}: closest tag ${g.cf_tag}` : g.cf_tag),
      ` \u00B7 ${g.basis === "gap-topic" ? "an estimate \u00B7 " : ""}rating ${g.lo} to ${g.hi}`));
    sug.append(el("ul", {class: "cf-list"}, ...(g.problems.length
      ? g.problems.map(p => el("li", null, el("span", {class: "cf-t"}, ext(p.url, null, p.name)), el("span", {class: "cf-r num"}, String(p.rating))))
      : [el("li", null, el("span", {class: "note"}, "No unsolved problem found in this range."))])));
  }
  if (!d.suggestions.length) sug.append(el("p", {class: "note"}, "No suggestions this time."));
  out.append(sug);
  $("cfEmpty").hidden = true;
  $("cf").replaceChildren(out);
  $("cfFold").open = true;   // a saved result is shown, not folded: the fold is for the form nobody has used yet
}

// ---- forms ------------------------------------------------------------------
// Run a form's submit: busy button, status text, errors routed to their control.
// opts.clear lists the [alert, field] pairs this form owns; they are reset first.
// opts.wait is the status slot that explains a long wait (opts.msg when there is none).
// opts.auth marks the sign-in forms: only one way of signing in runs at a time.
function onSubmit(formId, btnId, opts, fn) {
  $(formId).addEventListener("submit", async ev => {
    ev.preventDefault();
    const btn = $(btnId), wait = opts.wait || opts.msg;
    if (isBusy(btn) || btn.getAttribute("aria-disabled") === "true") return;
    for (const [slot, field] of opts.clear) setErr(slot, "", field);
    if (opts.msg) setMsg(opts.msg, "");
    busy(btn, true, opts.working);
    if (opts.auth) authLock(btn);
    // The button's label says what is happening. If that lasts, one sentence says why, once.
    const slow = wait && !opts.ownWait ? setTimeout(() => setMsg(wait, WAKING_FORM), window.prepgapNet.TIMING.slowAfter) : 0;
    const quiet = () => { clearTimeout(slow); if (wait && $(wait).textContent === WAKING_FORM) setMsg(wait, ""); };
    try {
      const done = await fn();
      quiet();
      // One announcement per result: the inline status slot when its card is on
      // screen, otherwise (no slot, or the card is not shown) the toast.
      if (opts.msg && $(formId).offsetParent !== null) setMsg(opts.msg, done, true);
      else if (done) toast(done);
    } catch (e) { quiet(); showError(e, opts.err); }
    busy(btn, false);
    if (opts.auth) authLock(null);
    if (formId === "goalForm" || formId === "lcForm") renderPlan();   // the button's label depends on the step, or on whether counts are saved
  });
}
onSubmit("goalForm", "saveProfile", {err: "profileErr", clear: [["profileErr"], ["weeksErr", "weeks"], ["companiesErr"]], msg: "profileMsg", working: "Saving"}, async () => {
  const weeks = Number($("weeks").value);
  if (!$("weeks").value.trim() || !Number.isInteger(weeks) || weeks < 1 || weeks > 104)
    throw fieldError("Enter weeks left as a whole number from 1 to 104.", "weeksErr", "weeks");
  const {companies, merged} = readCompanies();
  if (Object.keys(companies).length > 20) throw fieldError("At most 20 companies can be saved.", "companiesErr");
  // The role list is asked for when the page starts; if that failed, this press asks again.
  if (!$("role").value) { await loadRoles(); if (!$("role").value) throw fieldError(ROLES_FAILED, "profileErr"); }
  let r;
  try { r = await api("/api/me/profile", {role: $("role").value, weeks, companies, keep_unknown: [...keptTopics]}); }
  catch (e) { throw unconfirmed(e); }
  // Nothing was saved: a topic is not one prepgap knows and has not been confirmed. Ask, next to the inputs.
  if (r.saved === false) {
    askTopics(r.confirm);
    const e = new Error("Unconfirmed topics."); e.shown = true;
    throw e;
  }
  $("topicCheck").replaceChildren();
  // The form shows what was just saved, in the spelling it was saved in: a topic LeetCode has as a tag is stored
  // in LeetCode's spelling. The inputs stay (and the keyboard with them); only their text changes.
  const savedAs = r.profile && r.profile.companies || {};
  for (const row of $("companies").children) {
    const [nameIn, topicsIn] = row.querySelectorAll("input"), name = nameIn.value.trim();
    const typed = topicsIn.value.split(",").map(t => t.trim()).filter(Boolean);
    if (!Object.hasOwn(savedAs, name) || !typed.length) continue;
    const spelled = asSaved(typed, savedAs[name]).join(", ");
    if (spelled !== typed.join(", ")) topicsIn.value = spelled;
  }
  await loadReport({fillForm: false});   // the form already shows exactly what was just saved
  // A typo would otherwise sit at a 100% gap forever, so name what did not match.
  const done = "Goal saved."
    + (merged.length ? ` Listed twice, topics merged: ${merged.join(", ")}.` : "")
    + (r.unknown_topics.length ? ` Kept as you typed ${r.unknown_topics.length === 1 ? "it" : "them"}: ${r.unknown_topics.join(", ")}.` : "")
    + ((r.dropped_targets || []).length ? ` Edited targets removed with their topics: ${r.dropped_targets.join(", ")}.` : "");
  // First run: the goal is step 1; the skills are next. The line goes where the open half of the card can show it.
  if (!hasReport()) { setStep(2, true); setMsg(lcInfo().enabled ? "lcMsg" : "skillsMsg", done + (lcInfo().enabled ? " Now bring in your LeetCode skills." : " Now paste your Skills panel."), true); return ""; }
  return done;
});
const DIFF = [["easy", "Easy"], ["medium", "Medium"], ["hard", "Hard"]];
onSubmit("skillsForm", "saveSkills", {err: "skillsErr", clear: [["skillsErr", "skills"], ["diffErr", "easy"], ["diffErr", "medium"], ["diffErr", "hard"]], msg: "skillsMsg", working: "Saving"}, async () => {
  const body = {text: $("skills").value};
  if (!body.text.trim()) throw fieldError("Paste your Skills panel text first, or load the example data.", "skillsErr", "skills");
  if (Array.from(body.text).length > 20000) throw fieldError("That paste is longer than 20,000 characters. Paste only the Skills panel.", "skillsErr", "skills");
  // Each count must be a whole number, 0 or more; the error goes to the box that is wrong.
  const counts = {};
  for (const [id, key] of DIFF) {
    const raw = $(id).value.trim(), n = Number(raw);
    if ($(id).validity.badInput || (raw && (!Number.isInteger(n) || n < 0)))
      throw fieldError(`${key} must be a whole number, 0 or more.`, "diffErr", id);
    if (n > 100000) throw fieldError(`${key} must be 100,000 or less.`, "diffErr", id);
    counts[key] = raw ? n : 0;
  }
  // Send the difficulty split only if at least one box was filled: all-empty means "not given", not "zero".
  if (DIFF.some(([id]) => $(id).value.trim())) body.difficulty = counts;
  const firstRun = !hasReport();
  let r;
  try { r = await api("/api/me/skills", body); }
  catch (e) {
    if (/difficulty/i.test(e.message)) throw fieldError("Difficulty counts must be whole numbers, 0 or more.", "diffErr", "easy");
    if (e.status === 422) throw fieldError(e.message, "skillsErr", "skills");
    throw unconfirmed(e);
  }
  await loadReport({fillForm: false});
  for (const [id, key] of DIFF) if (r.difficulty) $(id).value = r.difficulty[key];
  $("exampleTag").hidden = true;
  // What is in the box is now what is saved: say so, and stop treating it as a draft.
  skillsDraft = false;
  savedNote(view ? skillsNote(view.rep) : "");
  clearImportFailure();   // the paste did what the failed import could not
  // Does the text look incomplete? The save has already happened; this only says so and points at the step that fixes it.
  // Only a paste that still holds the words "Show more" (doubt.strong) reopens the guide and is named in the message:
  // a small honest profile gets the quiet note under the box and nothing else.
  const doubt = pasteDoubts(body.text, r.parsed), own = !(view && view.rep.example_data), loud = own && !!doubt && doubt.strong;
  showPasteCheck(own ? doubt : null);
  if (own) $("findGuide").open = loud;
  const miss = r.missing_goal_topics.length;
  const done = `${plural(r.parsed, "topic", "topics")} read.` + (miss ? ` ${plural(miss, "goal topic", "goal topics")} not in the paste, counted as 0.` : "")
    + (r.difficulty_carried_forward ? " Difficulty counts kept from your last save." : "");
  // First run: the report now exists, so go and show it.
  if (firstRun) {
    go("overview", {focus: true});
    toast(done + (loud ? " The paste may be cut short." : ""), loud ? {action: {label: "See why", name: "See why the paste may be cut short", run: () => {
      go("plan", {push: true, focus: false}); showPaste(true);
      $("pasteCheck").scrollIntoView({block: "center", behavior: "auto"}); $("pasteCheckGo").focus({preventScroll: true});
    }}} : {});
    return "";
  }
  return done + (loud ? " It may be cut short: see the note under the box." : "");
});

let cfTimer;
onSubmit("cfForm", "syncCf", {err: "cfErr", clear: [["cfErr", "handle"]], msg: "cfMsg", ownWait: true, working: "Syncing"}, async () => {
  const handle = $("handle").value.trim();
  if (!handle) throw fieldError("Enter your Codeforces handle.", "cfErr", "handle");
  const asked = epoch;
  // Designed wait: one announcement in the live region, plus a bar that fills
  // over the expected 8 seconds (it stops short so it never claims to be done).
  setMsg("cfMsg", "Contacting Codeforces. This takes about 8 seconds.");
  $("cfProgress").hidden = false; width($("cfBar"), 0);
  const t0 = Date.now();
  cfTimer = setInterval(() => width($("cfBar"), Math.min(0.95, (Date.now() - t0) / 8000)), 500);
  try {
    const d = await api("/api/me/codeforces", {handle});
    if (asked === epoch) { renderCf(d, d.synced); if (view) { view.rep.cf_handle = d.handle; view.rep.cf_sync = {synced: d.synced, result: d}; if (current === "plan") renderPlan(); } }   // a sync takes seconds: never draw it into a later session
  }
  catch (e) {
    if (e.shown) throw e;
    // Codeforces answers an unknown handle with HTTP 400, which the server passes on as a 502 with its own sentence.
    const unknown = e.status === 502 && /does not know that handle/.test(e.message);
    // Only a wrong handle marks the field; a rate limit or an outage is not the handle's fault.
    throw fieldError(unknown ? `Codeforces does not know the handle \u201C${handle}\u201D. Check the spelling, then try again in a minute.` : e.message, "cfErr", unknown || e.status === 422 ? "handle" : undefined);
  }
  finally { clearInterval(cfTimer); $("cfProgress").hidden = true; setMsg("cfMsg", ""); }
  return `Synced ${handle}.`;
});

$("addco").addEventListener("click", () => companyRow().querySelector("input").focus());
// "Try again" stays where it is while it works (hiding it would drop keyboard focus); on success focus moves to the page.
$("retry").addEventListener("click", async () => {
  const btn = $("retry");
  if (isBusy(btn)) return;
  busy(btn, true, "Loading");
  try { await loadReport(); busy(btn, false); $("main").focus({preventScroll: true}); }
  catch (e) { busy(btn, false); if (!loaded) { state = "error"; redraw(); } showError(e); }
});
for (const [id, err] of [["loginUser", "loginUserErr"], ["loginPass", "loginPassErr"], ["signupUser", "signupUserErr"], ["signupPass", "signupPassErr"], ["deletePass", "deleteErr"], ["deleteUser", "deleteUserErr"],
    ["skills", "skillsErr"], ["handle", "cfErr"], ["weeks", "weeksErr"], ["easy", "diffErr"], ["medium", "diffErr"], ["hard", "diffErr"]])
  $(id).addEventListener("input", () => { if ($(id).hasAttribute("aria-invalid")) setErr(err, "", id); });
$("skills").addEventListener("input", () => { showPasteCheck(null); $("exampleTag").hidden = true; skillsDraft = !!$("skills").value.trim(); savedNote($("skillsSaved").textContent); });

// Example data: the text of data/skills_sample.txt. It only fills the form;
// nothing is stored until the user presses "Save paste".
const EXAMPLE = ["Advanced", "Dynamic Programming x17", "Divide and Conquer x8", "Backtracking x6", "Quickselect x2", "Trie x2",
  "Monotonic Stack x2", "Data Stream x1", "Game Theory x1", "Intermediate", "Math x79", "Hash Table x55", "Database x28",
  "Bit Manipulation x27", "Binary Search x26", "Greedy x22", "Recursion x12", "Sliding Window x7", "Fundamental", "Array x121",
  "String x94", "Two Pointers x44", "Sorting x32", "Simulation x27", "Linked List x17", "Stack x16", "Enumeration x7"].join("\n");
$("example").addEventListener("click", () => {
  showPaste(true);   // the example goes into the paste box, so that is opened first
  $("skills").value = EXAMPLE; $("easy").value = 222; $("medium").value = 98; $("hard").value = 8;
  $("exampleTag").hidden = false; setErr("skillsErr", "", "skills"); setErr("diffErr", "");
  skillsDraft = true; savedNote($("skillsSaved").textContent);
  for (const [id] of DIFF) $(id).removeAttribute("aria-invalid");
  setMsg("skillsMsg", "Example filled in. Nothing is saved until you press Save paste.");
  $("saveSkills").focus();
});

// ---- the skills card: import by username first, paste by hand second -----------
// One card, two ways in. The import is first: a username, one button. The paste by hand is a region under
// it that stays shut until the person asks for it ("Paste it by hand instead") or an import fails. The six
// steps and the screenshot ("Show me where to find it", a <details>) are shut everywhere by default: they
// open by themselves only when an import has failed, or when the note about a cut-short paste points at a step.
//
// The page never contacts LeetCode. The import is a POST to our own server (/api/me/leetcode/import), sent
// once per press of a button and never by itself: nothing here runs on a timer, on load or on a refresh.
// Its answer also says which problems the recent accepted submissions of that username marked Solved
// (recentWords, showRecent): the card names them and offers one Undo for exactly those.
//
// The username is kept in this browser, next to the name of the prepgap account that typed it, so a second
// person who signs in on the same computer is not shown it. The server also notes, with the account, which
// username the last import was for (the report sends it back as leetcode_import.last).
// The rules are lcRead and lcWrite in the guide block above; these two only hand them this browser's storage and
// the signed-in account. Reaching for localStorage can itself be refused, so that sits inside the try as well.
function lcSaved() {
  try { return lcRead(localStorage, me && me.username); } catch (e) { return ""; }
}
function lcStore(name) {
  try { return lcWrite(localStorage, me && me.username, name); }
  catch (e) { return false; }   // private mode: the name lasts for this visit only
}
// The username a Refresh uses without asking: the one this browser kept, else the one the account's last
// import was for (another browser, or storage that was cleared). Checked again either way.
function lcKnown() {
  const kept = lcSaved();
  if (kept) return kept;
  const last = lcInfo().last;
  return last && typeof last.username === "string" ? lcProfile(last.username).name || "" : "";
}
// The one outbound link of the card. It is an ordinary link the person opens: nothing here requests it.
function paintLc(name) {
  const p = lcProfile(name), mine = !p.error && !!p.name;
  $("lcOpen").href = mine ? p.url : LC_HOME;
  $("lcOpenText").textContent = mine ? "Open my LeetCode profile" : "Open LeetCode";
  $("lcOpenNote").textContent = mine ? `Goes to leetcode.com/u/${p.name}/. Look for the heading Skills on that page.`
    : "Then open the menu under your picture at the top right and go to your profile.";
}
// The paste by hand: a region its button shows and hides. aria-expanded on the button says which.
function showPaste(on) {
  $("pasteBox").hidden = !on;
  $("pasteToggle").setAttribute("aria-expanded", String(!!on));
}
$("pasteToggle").addEventListener("click", () => showPaste($("pasteBox").hidden));
function clearImportFailure() { $("lcFail").replaceChildren(); }
// An import failed, and the server said why (f comes from lcFailure). The reason and what to do next are
// written into the alert, the paste by hand and its guide are opened, and the keyboard goes to where the
// person acts next: the username box when the name is what is wrong, otherwise the top of the paste.
function showImportFailure(f, name) {
  if (current !== "plan") go("plan", {push: true, focus: false});
  if (f.off && view) { view.rep.leetcode_import = {enabled: false, last: lcInfo().last}; paintCard(view.rep); if (hasReport()) renderOverview(); }
  // The name stays in the box to be corrected. A name LeetCode did not accept is not made into a profile link.
  if (!f.off) { $("lcUser").value = name; paintLc(f.field ? "" : name); }
  $("lcFail").replaceChildren(el("p", {class: "lc-fail-t"}, f.reason),
    el("p", null, f.next, f.link ? " " : null, f.link ? ext(LC_HOME, null, "Open LeetCode to look it ", el("span", {class: "nb"}, "up", ico("ext"))) : null));
  showPaste(f.paste); $("findGuide").open = f.guide;
  if (f.field) $("lcUser").setAttribute("aria-invalid", "true");
  const to = f.field ? $("lcUser") : f.off ? $("h-paste") : $("pasteToggle");
  $("lcFail").scrollIntoView({block: "center", behavior: "auto"});
  to.focus({preventScroll: true});
}
// What a wait for the import is called once it has lasted a few seconds (net.js decides when). Two things can
// be slow here and the page cannot tell which, so it names both.
const LC_SLOW = "Still waiting for the import. LeetCode may be slow to answer, or prepgap\u2019s server may be waking up, which can take up to a minute.";
// Ask our server to import the public counts of `name`. Called from a press of a button and from nowhere else.
// `say` shows a line while it runs (the slow notice) and is cleared with "". Returns the sentence for a
// success; a failure the server explained is shown in the card and thrown as already shown.
let lcRunning = false;
async function importSkills(name, say) {
  if (lcRunning) { const e = new Error("An import is already running."); e.shown = true; throw e; }
  lcRunning = true;
  const asked = epoch, firstRun = !hasReport();
  clearImportFailure(); paintRecent("", false);
  lcStore(name); paintLc(name);
  let r;
  try { r = await api("/api/me/leetcode/import", {username: name}, {slow: () => { if (asked === epoch) say(LC_SLOW); }}); }
  catch (e) {
    lcRunning = false;
    if (asked !== epoch) e.shown = true;
    if (e.shown) throw e;
    say("");
    const f = lcFailure(e, ownCounts());
    if (f) {
      if (f.code === "unknown_user") lcStore("");   // a name LeetCode does not know is not worth remembering
      // Only a wait: one line where the person is (the card's status line, or a toast on Overview). Nothing
      // opens, the view does not change and the keyboard stays where it was.
      if (f.calm) say(`${f.reason} ${f.next}`);
      else showImportFailure(f, name);
      e.shown = true; throw e;
    }
    // No reason from our server: it did not answer, or the connection is gone. Whether the import ran is not known.
    if (unsure(e)) e.message = "We could not confirm that the import ran: the server did not answer. Try again in a minute.";
    throw e;
  }
  lcRunning = false;
  if (asked !== epoch) { const e = new Error("Signed out."); e.shown = true; throw e; }
  say("");
  // The recent accepted submissions that came with the counts: which problems they marked Solved, if any.
  const marks = recentWords(r.recent, emptySaid());
  for (const slug of marks ? marks.slugs : []) noteStatus(slug, "solved");
  await loadReport({fillForm: false});   // Practice and "Solved here" are drawn from this report: the marks show at once
  showRecent(marks, r.recent);
  // The answer carries the Easy, Medium and Hard totals: the boxes of the paste by hand show what is now saved.
  for (const [id, key] of DIFF) if (r.difficulty) { $(id).value = r.difficulty[key]; $(id).removeAttribute("aria-invalid"); }
  setErr("diffErr", "");
  $("lcUser").value = r.username; $("lcUser").removeAttribute("aria-invalid"); paintLc(r.username);
  // The cut-short check is about a paste. An import lists every topic, so the note is taken away and never shown for one.
  showPasteCheck(null); $("findGuide").open = false;
  if (!skillsDraft) showPaste(!lcInfo().enabled);   // a paste someone is in the middle of stays where it is
  savedNote(view ? skillsNote(view.rep) : "");
  const miss = r.missing_goal_topics.length;
  const done = `${plural(r.parsed, "topic", "topics")} read from LeetCode for ${r.username}.`
    + (miss ? ` ${plural(miss, "goal topic", "goal topics")} not listed by LeetCode, counted as 0.` : "")
    + (r.difficulty_carried_forward ? " LeetCode sent no Easy, Medium and Hard totals, so the ones you saved last are kept." : "");
  // First run: the report now exists, so go and show it.
  if (firstRun) { go("overview", {focus: true}); toastImport(done, marks); return {text: "", marks}; }
  return {text: done, marks};
}
// What the import marked, where the import's result is shown. In the card: a status line, ONE Undo for exactly
// those problems, and a note on how little the list can know. On Overview (toastImport): the same sentence and the
// same Undo in the toast; the card holds them too, for when the toast is gone.
let lastMarks = null;   // {slugs, before}: what the last import marked and the status each had before it (from the server), until undone
function paintRecent(text, undo) {
  $("lcRecentText").textContent = text || "";
  $("lcRecentUndo").hidden = !undo; $("lcRecentNote").hidden = !undo;
  $("lcRecentUndo").setAttribute("aria-label", undo && lastMarks ? `Undo: unmark the ${plural(lastMarks.slugs.length, "problem", "problems")} this import marked as Solved` : "Undo");
  $("lcRecent").hidden = !text;
}
function showRecent(marks, recent) {
  lastMarks = marks && marks.slugs.length ? {slugs: marks.slugs, before: marks.was} : null;
  if (marks && recent.status === "empty") emptyNote();   // said once per account in this browser
  paintRecent(marks ? marks.text : "", !!lastMarks);
}
function toastImport(done, marks) {
  toast(marks ? `${done} ${marks.text}` : done, marks && marks.slugs.length
    ? {action: {label: "Undo", name: `Undo: unmark the ${plural(marks.slugs.length, "problem", "problems")} this import marked as Solved`, run: () => undoMarks(true)}} : {});
}
// The one Undo: every problem the last import marked goes back to what it was, one ordinary status change each
// (undoPlan says which and to what). Nothing else is touched. `viaToast`: pressed in the toast, so the result is a toast too.
let undoing = false;
// The toast's own button is removed the moment it is pressed, and the keyboard with it. Put it on the button the
// toast answered (Refresh on Overview) when that is on screen, otherwise on the page, as a dismissed toast does.
function focusAfterToast() {
  if (!me || (document.activeElement && document.activeElement !== document.body)) return;
  const refresh = $("ovRefresh");
  (refresh.offsetParent !== null ? refresh : $("main")).focus({preventScroll: true});
}
async function undoMarks(viaToast) {
  if (viaToast) focusAfterToast();
  if (!lastMarks || undoing || !view) return;
  const asked = epoch, btn = $("lcRecentUndo"), plan = undoPlan(lastMarks.slugs, view.rep.solved_here, lastMarks.before);
  undoing = true; busy(btn, true, "Undoing");
  let n = 0, why = "";
  for (const step of plan) {
    try { await api("/api/me/progress", step); n++; noteStatus(step.slug, step.status); }
    catch (e) { if (e.shown || asked !== epoch) { undoing = false; return; } why = e.message; break; }
  }
  try { if (n) await loadReport({fillForm: false}); } catch (e) { if (e.shown) { undoing = false; return; } }
  undoing = false;
  if (asked !== epoch) return;
  busy(btn, false);
  const all = n === plan.length, text = undoWords(n, plan.length, why);
  if (all) lastMarks = null;
  paintRecent(text, !all);
  if (viaToast || $("lcRecent").offsetParent === null) toast(text);
  else if (all) $("lcImport").focus({preventScroll: true});   // the Undo button is gone: the keyboard stays in the card
}
$("lcRecentUndo").addEventListener("click", () => undoMarks(false));
// Whether the quiet line about an empty list has been read by this account in this browser (emptyRead and
// emptyWrite hold the rule; storage that refuses falls back to once per visit).
let emptyOnce = false;
function emptySaid() { try { return emptyOnce || emptyRead(localStorage, me && me.username); } catch (e) { return emptyOnce; } }
function emptyNote() { emptyOnce = true; try { emptyWrite(localStorage, me && me.username); } catch (e) {} }
function emptyForget() { emptyOnce = false; try { emptyWrite(localStorage, ""); } catch (e) {} }
onSubmit("lcForm", "lcImport", {err: "lcUserErr", clear: [["lcUserErr", "lcUser"]], msg: "lcMsg", ownWait: true, working: "Importing"}, async () => {
  const p = lcProfile($("lcUser").value);
  if (p.error) throw fieldError(p.error, "lcUserErr", "lcUser");
  if (!p.name) throw fieldError("Type your LeetCode username first. It is the name at the end of your profile address, leetcode.com/u/your-username/.", "lcUserErr", "lcUser");
  $("lcUser").value = p.name;   // a pasted profile address is replaced by the username taken from it
  return (await importSkills(p.name, text => setMsg("lcMsg", text))).text;
});
// Refresh from LeetCode, on Overview: one press, with the username that is already known. Without one it
// leads to the card. A failure is shown in the card, where the paste by hand is.
$("ovRefresh").addEventListener("click", async () => {
  const btn = $("ovRefresh"), name = lcKnown();
  if (isBusy(btn)) return;
  if (!name) {
    go("plan", {anchor: "lcUser", focus: true, push: true});
    setMsg("lcMsg", "Type your LeetCode username, then press the button next to it.");
    return;
  }
  busy(btn, true, ownCounts() ? "Refreshing" : "Importing");
  try { const r = await importSkills(name, text => { if (text) toast(text); }); if (r.text) toastImport(r.text, r.marks); }
  catch (e) { if (!e.shown) toast(e.message); }
  busy(btn, false);
  paintRefresh();   // the label was left alone while the button was busy
});
// The link to the profile follows the box, and a mark from a failed import leaves when the name is edited.
$("lcUser").addEventListener("input", () => { setMsg("lcMsg", ""); if ($("lcUser").hasAttribute("aria-invalid")) setErr("lcUserErr", "", "lcUser"); });
$("lcUser").addEventListener("change", () => { const p = lcProfile($("lcUser").value); paintLc(p.error ? "" : p.name); });
// What the card shows when a report arrives: the import where the server has it on, the paste alone where it is
// off. The paste by hand is shut (open where it is the only way) and the guide is shut, whoever the person is.
function paintCard(rep) {
  const on = !!(rep.leetcode_import && rep.leetcode_import.enabled);
  $("lcForm").hidden = !on; $("lcIntro").hidden = !on; $("lcLimits").hidden = !on; $("lcOff").hidden = on; $("pasteToggle").hidden = !on;
  // Sentences of the paste by hand that speak of the username box or of an import: not said where there is neither.
  $("findStep1Box").hidden = !on; $("diffWhyImport").hidden = !on;
  showPaste(!on); $("findGuide").open = false; clearImportFailure();
  const name = on ? lcKnown() : "";
  $("lcUser").value = name; paintLc(name);
  setErr("lcUserErr", "", "lcUser"); setMsg("lcMsg", "");
}
// After a save: why the paste may be cut short, and a button to the step that fixes it. A note, never a refusal.
let doubtStep = 3;
function showPasteCheck(doubt) {
  $("pasteCheck").hidden = !doubt;
  $("pasteCheckText").textContent = doubt ? doubt.text : "";
  if (doubt) doubtStep = doubt.step;
}
function showFindStep(n) {
  showPaste(true); $("findGuide").open = true;
  const step = $("findStep" + n);
  step.scrollIntoView({block: "center", behavior: "auto"});
  step.focus({preventScroll: true});
}
$("pasteCheckGo").addEventListener("click", () => showFindStep(doubtStep));

// ---- theme toggle -----------------------------------------------------------
// One toggle in the landing page's bar and one in the app's sidebar. aria-pressed
// says whether dark is on; the icon shows the current theme.
const isDark = () => root.dataset.theme !== "light";
function paintTheme() {
  for (const b of document.querySelectorAll("[data-theme-toggle]")) b.setAttribute("aria-pressed", String(isDark()));
  for (const s of document.querySelectorAll(".menu-state")) s.textContent = isDark() ? "On" : "Off";   // the phone sheet's "Dark theme" row
  const m = document.querySelector('meta[name="theme-color"]');
  if (m) m.setAttribute("content", getComputedStyle(root).getPropertyValue("--theme-color").trim());
}
// `want` is the theme the user has asked for. It flips synchronously on every
// activation, so rapid presses always end on the right theme even though each
// wipe applies it a frame later.
let want = isDark() ? "dark" : "light";
let held = false;   // a key held down auto-repeats: count it as one press
let wipe = null, cut = false;
document.addEventListener("keydown", ev => { if (ev.target.closest && ev.target.closest("[data-theme-toggle]")) held = ev.repeat; });
document.addEventListener("keyup", () => { held = false; });
document.addEventListener("click", ev => {
  const btn = ev.target.closest("[data-theme-toggle]");
  if (!btn || held) return;
  want = want === "dark" ? "light" : "dark";
  const apply = () => { root.dataset.theme = want; paintTheme(); };
  try { localStorage.setItem("prepgap-theme", want); } catch (e) { /* private mode: the choice lasts for this page only */ }
  // Circular wipe only where the API exists and the user has not asked for less motion.
  if (!document.startViewTransition || calm()) return apply();
  const b = btn.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
  root.style.setProperty("--wipe-x", x + "px");
  root.style.setProperty("--wipe-y", y + "px");
  root.style.setProperty("--wipe-r", Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y)) + "px");
  // A newer toggle skips a wipe that is still running; that rejection is expected.
  // For the length of the wipe nothing else animates and the bars give up their blur (app.css .wiping):
  // the page is rendered twice for the two snapshots, so nothing else should need a repaint.
  root.classList.add("wiping");
  const t = wipe = document.startViewTransition(apply);
  for (const pr of [t.ready, t.finished, t.updateCallbackDone]) pr.catch(() => {});
  t.finished.finally(() => { if (wipe === t) wipe = null; if (!wipe) root.classList.remove("wiping"); });
});
// While a wipe runs, its snapshot layer takes all pointer hits, so a press
// lands on <html> instead of the control under the pointer. Pressing anywhere
// ends the wipe at once (the new theme is already applied underneath) and the
// click that follows is handed to the control it was aimed at.
root.addEventListener("pointerdown", () => { cut = !!wipe; if (wipe) { wipe.skipTransition(); wipe = null; root.classList.remove("wiping"); } }, true);
root.addEventListener("click", ev => {
  if (!cut || ev.target !== root) return;
  cut = false;
  const under = document.elementFromPoint(ev.clientX, ev.clientY);
  const control = under && under.closest("button, a[href], label, summary");
  if (control) control.click();
}, true);
// With no saved choice the page follows the system setting, also when it changes while the page is open.
matchMedia("(prefers-color-scheme: light)").addEventListener("change", ev => {
  let saved = null;
  try { saved = localStorage.getItem("prepgap-theme"); } catch (e) {}
  if (saved === "light" || saved === "dark") return;
  want = ev.matches ? "light" : "dark"; root.dataset.theme = want; paintTheme();
});
paintTheme();

// ---- account: which block is on screen --------------------------------------
// Exactly one of three blocks is visible: the loader (asking the server who we
// are), the landing page, or the app. The "was signed in" hint only chooses
// which one is painted first on the next visit (theme.js).
function hint(on) { try { if (on) localStorage.setItem("prepgap-session", "1"); else localStorage.removeItem("prepgap-session"); } catch (e) {} }
function showView(name) {
  root.classList.toggle("has-session", name === "boot");
  paintTheme();
  // A modal dialog keeps the rest of the page inert even once its own block is hidden: close the sign-in dialog
  // before the landing page goes, or the app would arrive unclickable.
  if (name !== "landing" && $("authDialog").open) $("authDialog").close();
  $("landing").hidden = name !== "landing";
  $("appView").hidden = name !== "app";
  $("skip").href = name === "app" ? "#main" : "#landMain";
  if (name === "landing") {
    document.title = "prepgap | Find the gap in your interview prep";
    // The landing page sets up its motion when it starts; it was not laid out while hidden, so measure again.
    window.prepgapLanding.start();
    dispatchEvent(new Event("resize"));
  }
}
// Everything one account put on screen is removed before the next one can see
// the page: on a shared computer the second person must find nothing behind.
function resetApp() {
  for (const id of ["skills", "easy", "medium", "hard", "handle", "deletePass", "deleteUser", "lcUser"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["covPct", "covScale", "covScaleCap", "covKey", "covGrid", "fixList", "todayOv", "insightsTop", "insights", "emhBody", "daysBody", "movedBody", "outBody", "focusList", "gaps", "todayLead", "thenList", "solvedList", "cf", "planMeter", "planFacts", "targets", "cfSaved", "finding"])
    $(id).replaceChildren();
  view = null; loaded = false; state = "loading"; current = "overview"; focusTab = "fix"; setupStep = 1;
  $("lcTopics").textContent = ""; $("lcTopics").hidden = true;
  histDone = ++histSeq; hist = null; histState = "loading"; paintNav();
  $("trendBody").replaceChildren(); $("trendMeta").textContent = ""; $("h-trend").textContent = "Since your first saved day"; $("trendCard").hidden = false; $("ovBand").classList.remove("is-one"); $("scoreFold").open = false;
  tgtShown = ""; tgtQueue = Promise.resolve(); $("targetsReset").hidden = true; setMsg("targetsMsg", ""); setErr("targetsErr", ""); estimateNotes();
  closedRungs.clear(); openRows.clear(); openWhy.clear(); keptTopics.clear(); saidCoverage = false; solvedAll = false; setSort("priority", "descending");
  pauseSetup(false);
  for (const id of ["skillsErr", "diffErr", "cfErr", "reportErr", "deleteErr", "deleteUserErr", "toast", "reportMsg", "sortMsg", "pasteMeta", "covN", "missN", "totN", "covScaleEnd", "fixNote", "covKeyNote", "mapUnitNote", "ovKeep",
      "emhTotal", "fixLead", "todayMeta", "thenMeta", "solvedCount", "planCov", "planMiss", "planTot", "accountRole", "gapsNote", "topicsNote"]) $(id).textContent = "";
  setMsg("skillsMsg", ""); setMsg("profileMsg", ""); setMsg("cfMsg", ""); setMsg("acctMsg", ""); setErr("acctErr", "");
  fillProfile({role: "sde-general", weeks: 12, companies: {}});
  skillsDraft = false; savedNote(""); $("exampleTag").hidden = true; $("cfEmpty").hidden = false; $("cfFold").open = false;
  // The skills card: the username leaves the page (it stays in this browser's storage unless the person signed out or deleted the account).
  paintLc(""); showPasteCheck(null); $("findGuide").open = false; setErr("lcUserErr", ""); setMsg("lcMsg", "");
  clearImportFailure(); showPaste(false); $("lcForm").hidden = false; $("lcIntro").hidden = false; $("lcLimits").hidden = false; $("lcOff").hidden = true; $("pasteToggle").hidden = false;
  $("findStep1Box").hidden = false; $("diffWhyImport").hidden = false; $("ovRefresh").textContent = "Refresh from LeetCode";
  $("ovRefresh").hidden = false; $("ovUpdate").hidden = true; lcRunning = false;
  // What came from LeetCode's lists and from the last import's marks belongs to the account that asked for it.
  moreLists.clear(); daily = null; dailyAsked = ""; dailyAt = 0; dailySeq++; $("dailyCard").hidden = true; $("dailyBody").replaceChildren(); $("dailyMeta").textContent = "";
  lastMarks = null; undoing = false; emptyOnce = false; if (isBusy($("lcRecentUndo"))) busy($("lcRecentUndo"), false); paintRecent("", false); $("solvedHowImport").hidden = false;
  closeMenu();
  if ($("deleteDialog").open) $("deleteDialog").close();
}
function clearAuthForms() {
  // Typed passwords do not stay in the DOM after use, and the fields go back to hidden text.
  for (const id of ["loginUser", "loginPass", "signupUser", "signupPass"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["loginUserErr", "loginPassErr", "loginErr", "signupUserErr", "signupPassErr", "signupErr", "providerErr", "heroErr", "startErr"]) $(id).textContent = "";
  for (const b of document.querySelectorAll(".pw-toggle")) maskPassword(b, true);
  setMsg("heroMsg", "");   // a notice kept there after the dialog closed (below) belongs to the account that left
}
// The sign-in / create-account card is a modal dialog on the landing page. Opening it
// selects the tab and focuses the first field; closing it gives focus back to what opened it.
let authOpener = null;
function openAuth(which, focus = true) {
  selectTab(which);
  const d = $("authDialog");
  if (!d.open) { authOpener = document.activeElement; d.showModal(); }
  linkNotice();
  if (focus) $(which === "login" ? "loginUser" : "signupUser").focus({preventScroll: true});
}
$("authClose").addEventListener("click", () => $("authDialog").close());
// Escape closes it natively. A click on the backdrop does not: a stray click would hide a half-typed form.
// After a sign-out, a deletion or an expired session the dialog opens by itself and its opener is a control of the
// app, now hidden: focus then goes to the hero's "Username and password", and the notice stays readable there.
$("authDialog").addEventListener("close", () => {
  if (!me && !$("landing").hidden) {
    const back = authOpener && authOpener.isConnected && $("landing").contains(authOpener) ? authOpener : document.querySelector(".hero a[data-auth]");
    back.focus();
    const said = $("authNotice").textContent;
    if (said) setMsg("heroMsg", said);
  }
  authOpener = null;
});
// The notice is written while the dialog is still closed, when its live region cannot be heard. It is therefore also
// part of the description of the field that takes the focus, and only while it says something.
function linkNotice() {
  const said = !!$("authNotice").textContent;
  for (const [id, own] of [["loginUser", "loginUserErr"], ["signupUser", "signupUserErr signupUserHelp"]]) $(id).setAttribute("aria-describedby", said ? "authNotice " + own : own);
}
function showSignedOut(notice, toForm = true, expired = false) {
  resume = expired && me && loaded ? {user: me.username, view: current} : null;
  me = null; epoch++; hint(false);
  resetApp(); clearAuthForms();
  $("authNotice").textContent = notice || "";
  if (location.hash && VIEWS.includes(location.hash.slice(1))) history.replaceState(null, "", location.pathname);
  showView("landing");
  if (toForm) openAuth("login"); else selectTab("signup");
}
// The account picture: the provider's photo when the server has one, else the
// first letter of the name. The server only ever sends an https address on an
// allowed host (oauth.picture_url) and the CSP refuses any other; the check
// here is a third lock. If the image does not load, the letter comes back.
function showAvatar(user) {
  const box = $("avatar"), letter = user.username.slice(0, 1).toUpperCase();
  box.textContent = letter;
  if (typeof user.avatar !== "string" || !user.avatar.startsWith("https://")) return;
  const img = new Image();
  img.alt = "";                        // decorative: the name is next to it
  img.referrerPolicy = "no-referrer";  // the picture host does not learn which page asked
  img.decoding = "async";
  img.addEventListener("load", () => box.replaceChildren(img));
  img.src = user.avatar;
}
function showApp(user) {
  me = user; epoch++; hint(true);
  lcSaved();   // drops a LeetCode username another account left in this browser, before anything else happens
  resetApp(); clearAuthForms(); $("authNotice").textContent = "";
  for (const id of ["accountName", "menuName", "deleteName", "acctName"]) $(id).textContent = user.username;
  showAvatar(user);
  showView("app");
  scrollTo(0, 0);
  // A returning user gets their report, not a flash of the empty state.
  loadReport().catch(e => showError(e));
  loadRoles();   // does nothing when the list is already here
}

// ---- account: sign in / create account --------------------------------------
// Tabs, as in the ARIA authoring practices: one tab stop, arrow keys move
// between tabs, the panel follows the selected tab.
const TABS = ["signup", "login"];
function selectTab(name, focus) {
  for (const t of TABS) {
    const on = t === name;
    $("tab-" + t).setAttribute("aria-selected", String(on));
    $("tab-" + t).tabIndex = on ? 0 : -1;
    $("panel-" + t).hidden = !on;
  }
  $("authTitle").textContent = name === "login" ? "Sign in" : "Create an account";
  if (focus) $("tab-" + name).focus();
}
for (const t of TABS) {
  $("tab-" + t).addEventListener("click", () => { $("authNotice").textContent = ""; selectTab(t); });
  $("tab-" + t).addEventListener("keydown", ev => {
    const i = TABS.indexOf(t);
    const to = {ArrowRight: TABS[(i + 1) % TABS.length], ArrowLeft: TABS[(i + TABS.length - 1) % TABS.length], Home: TABS[0], End: TABS[TABS.length - 1]}[ev.key];
    if (to) { ev.preventDefault(); selectTab(to, true); }
  });
}
// Every "Create account" and "Sign in" on the landing page leads to the card.
document.addEventListener("click", ev => {
  const a = ev.target.closest("a[data-auth]");
  if (!a || me) return;
  ev.preventDefault();
  $("authNotice").textContent = "";
  openAuth(a.dataset.auth);
});
// Show / hide for a password field. The button's own text is its name
// ("Show password" / "Hide password"), so what is seen is what is announced.
function maskPassword(btn, masked) {
  $(btn.dataset.for).type = masked ? "password" : "text";
  btn.firstElementChild.textContent = masked ? "Show" : "Hide";
}
for (const b of document.querySelectorAll(".pw-toggle"))
  b.addEventListener("click", () => maskPassword(b, $(b.dataset.for).type !== "password"));

// The same rules the server enforces (auth.py). Checking here only saves a
// round trip and gives the message at the right field: the server never trusts it.
const USERNAME_RE = /^[a-z0-9_-]{3,32}$/;
// A sign-in or sign-up whose reply was lost is not known to have failed. One
// question settles it: who does the server say we are now? Returns the account
// when it is the one that was asked for, otherwise null.
let maybeCreated = "";   // the username of a sign-up whose outcome could not be confirmed
async function confirmSession(e, username) {
  if (!unsure(e)) return null;
  try { const r = await api("/api/auth/me", undefined, {budget: 30000}); return r.user && r.user.username === username ? r.user : null; }
  catch (err) { return null; }
}
onSubmit("loginForm", "loginBtn", {err: "loginErr", clear: [["loginErr"], ["loginUserErr", "loginUser"], ["loginPassErr", "loginPass"]], wait: "loginWait", auth: true, working: "Signing in"}, async () => {
  $("authNotice").textContent = "";
  const username = $("loginUser").value.trim().toLowerCase(), password = $("loginPass").value;
  if (!username) throw fieldError("Enter your username.", "loginUserErr", "loginUser");
  if (!password) throw fieldError("Enter your password.", "loginPassErr", "loginPass");
  let r;
  try { r = await api("/api/auth/login", {username, password}); }
  catch (e) {
    // Wrong username and wrong password are one message from the server on
    // purpose; it is shown for the form as a whole, with focus on the password.
    // A 429 (too many attempts) is the server's own sentence and goes to the same place.
    if (e.status === 401) { setErr("loginErr", e.message); $("loginPass").focus(); $("loginPass").select(); e.shown = true; }
    // No reply: the server may have signed us in all the same. Ask before saying it failed.
    r = {user: await confirmSession(e, username)};
    if (!r.user) throw e;
  }
  showApp(r.user); $("main").focus({preventScroll: true});
  return `Signed in as ${r.user.username}.`;
});
onSubmit("signupForm", "signupBtn", {err: "signupErr", clear: [["signupErr"], ["signupUserErr", "signupUser"], ["signupPassErr", "signupPass"]], wait: "signupWait", auth: true, working: "Creating account"}, async () => {
  $("authNotice").textContent = "";
  const username = $("signupUser").value.trim().toLowerCase(), password = $("signupPass").value;
  if (!USERNAME_RE.test(username)) throw fieldError("Use 3 to 32 characters: a-z, 0-9, _ or -.", "signupUserErr", "signupUser");
  // Array.from counts characters the way the server does (not UTF-16 halves).
  const n = Array.from(password).length;
  if (n < 10) throw fieldError(`Use at least 10 characters. This one has ${n}.`, "signupPassErr", "signupPass");
  if (n > 256) throw fieldError("Use at most 256 characters.", "signupPassErr", "signupPass");
  let r;
  try { r = await api("/api/auth/signup", {username, password}); }
  catch (e) {
    // "Taken" for the very name whose creation we could not confirm a moment ago: it was most
    // likely created then. Lead to the sign-in form instead of telling them to pick another name.
    if (e.status === 409 && username === maybeCreated) {
      maybeCreated = ""; e.shown = true;
      $("loginUser").value = username; selectTab("login", true);
      $("authNotice").textContent = "That username already exists. If you just created it, sign in instead.";
      throw e;
    }
    if (e.status === 409 || (e.status === 422 && /username/i.test(e.message))) throw fieldError(e.message, "signupUserErr", "signupUser");
    if (e.status === 422 && /password/i.test(e.message)) throw fieldError(e.message, "signupPassErr", "signupPass");
    // No reply: the account may exist and the session cookie may have arrived. Ask before guessing.
    r = {user: await confirmSession(e, username)};
    if (!r.user) {
      if (unsure(e)) { maybeCreated = username; e.message = "We could not confirm whether the account was created. Try signing in with that username and password; if that fails, create it again."; }
      throw e;
    }
  }
  maybeCreated = "";
  showApp(r.user); $("main").focus({preventScroll: true});
  return `Account ${r.user.username} created. You are signed in.`;
});

// ---- account: menu, sign out, delete ----------------------------------------
function closeMenu() { $("accountMenu").hidden = true; $("accountBtn").setAttribute("aria-expanded", "false"); }
$("accountBtn").addEventListener("click", () => {
  const open = $("accountMenu").hidden;
  $("accountMenu").hidden = !open; $("accountBtn").setAttribute("aria-expanded", String(open));
});
// Escape closes the menu and hands focus back to its button; a press or a
// focus move anywhere outside closes it too.
$("account").addEventListener("keydown", ev => {
  if (ev.key === "Escape" && !$("accountMenu").hidden) { closeMenu(); $("accountBtn").focus(); }
});
document.addEventListener("pointerdown", ev => { if (!$("account").contains(ev.target)) closeMenu(); });
$("account").addEventListener("focusout", ev => { const to = ev.relatedTarget; if (to && !$("accountBtn").contains(to) && !$("accountMenu").contains(to)) closeMenu(); });

// Sign out and Delete account sit in the sidebar's account menu and, for phones
// (where the sidebar is a tab bar), in the Account card of Your plan.
async function signOut(opener) {
  closeMenu();
  try { await api("/api/auth/logout", {}); }
  catch (e) {
    // Not signed out on the server: say so instead of pretending. (A 401 here
    // has already taken us to the sign-in form.)
    if (!e.shown) { toast(e.kind === "offline" ? "You are offline, so you are still signed in here. Sign out when you are connected." : "Could not sign out. " + e.message); opener.focus(); }
    return;
  }
  emptyForget();
  lcStore("");   // a sign-out leaves nothing behind on a shared computer; a session that ended by itself keeps it for the same person
  showSignedOut("You are signed out.");
}
$("signOut").addEventListener("click", () => signOut($("accountBtn")));
$("signOut2").addEventListener("click", () => signOut($("signOut2")));
// Download your data: everything the account stored, as one JSON file. It is asked for like any
// other reply (so an ended session leads to the sign-in form, not to a saved error page) and then
// handed to the browser as a file from memory. Nothing is sent anywhere else.
async function exportData(btn) {
  if (isBusy(btn)) return;
  const asked = epoch, inCard = btn.id === "exportData2";
  closeMenu();
  setMsg("acctMsg", ""); setErr("acctErr", "");
  if (inCard) busy(btn, true, "Preparing"); else $("accountBtn").focus();   // the menu item is hidden with its menu
  try {
    const data = await api("/api/me/export");
    if (asked !== epoch) return;
    const name = `prepgap-export-${String(data.exported || "").slice(0, 10) || "data"}.json`;
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], {type: "application/json"}));
    const a = el("a", {href: url, download: name, hidden: true});
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    const done = `The download of ${name} has started.`;
    if (inCard) setMsg("acctMsg", done, true); else toast(done);
  } catch (e) {
    if (e.shown || asked !== epoch) return;
    const text = "Your data could not be downloaded. " + e.message;
    if (inCard) setErr("acctErr", text); else toast(text);
  } finally { if (inCard && isBusy(btn)) busy(btn, false); }
}
$("exportData").addEventListener("click", () => exportData($("exportData")));
$("exportData2").addEventListener("click", () => exportData($("exportData2")));
// An account made through Google or GitHub has no password. It confirms by
// typing its username: a guard against a stray click, checked again by the server.
const deleteField = () => me && me.has_password === false ? "deleteUser" : "deletePass";
let deleteOpener = null;
function openDelete(opener) {
  closeMenu(); deleteOpener = opener;
  $("deletePass").value = ""; setErr("deleteErr", "", "deletePass");
  $("deleteUser").value = ""; setErr("deleteUserErr", "", "deleteUser");
  $("deleteByName").hidden = deleteField() !== "deleteUser";
  $("deleteByPass").hidden = deleteField() !== "deletePass";
  maskPassword($("deleteDialog").querySelector(".pw-toggle"), true);
  $("deleteDialog").showModal();
  $(deleteField()).focus();
}
$("deleteOpen").addEventListener("click", () => openDelete($("accountBtn")));
$("deleteOpen2").addEventListener("click", () => openDelete($("deleteOpen2")));
$("deleteCancel").addEventListener("click", () => $("deleteDialog").close());
// However the dialog closes (Cancel, Escape, done), the password leaves the field
// and focus returns to the control that opened it.
$("deleteDialog").addEventListener("close", () => { $("deletePass").value = ""; $("deleteUser").value = ""; if (me && deleteOpener) deleteOpener.focus(); });
onSubmit("deleteForm", "deleteBtn", {err: "deleteErr", clear: [["deleteErr", "deletePass"], ["deleteUserErr", "deleteUser"]], working: "Deleting"}, async () => {
  const name = me.username, byName = deleteField() === "deleteUser";
  const slot = byName ? "deleteUserErr" : "deleteErr";
  let body;
  if (byName) {
    const username = $("deleteUser").value.trim().toLowerCase();
    if (username !== name) throw fieldError(`Type ${name} exactly to confirm.`, slot, "deleteUser");
    body = {username};
  } else {
    const password = $("deletePass").value;
    if (!password) throw fieldError("Enter your password to confirm.", slot, "deletePass");
    body = {password};
  }
  try { await api("/api/auth/delete", body); }
  catch (e) {
    if (e.shown) throw e;
    throw fieldError(e.message, slot, e.status === 403 ? deleteField() : undefined);
  }
  emptyForget();
  lcStore("");
  showSignedOut(`The account ${name} and its data were deleted.`);
});

// Another tab may have signed out, or signed in as someone else, while this
// one was in the background. When the tab is shown again, ask the server who
// the cookie belongs to now, so this tab never writes into the wrong account.
document.addEventListener("visibilitychange", async () => {
  if (document.visibilityState !== "visible" || !me) return;
  const was = me.username, asked = epoch;
  try {
    const r = await api("/api/auth/me");
    if (asked !== epoch) return;
    if (!r.user) showSignedOut("Your session has ended. Sign in again to continue.", true, true);
    else if (r.user.username !== was) showApp(r.user);
  } catch (e) { /* a network error changes nothing */ }
});

// ---- account: sign in with a provider ----------------------------------------
// A failed provider sign-in comes back as /?auth_error=<code>. The code only
// SELECTS one of these fixed sentences. The text in the address bar is never
// put on the page: anyone can craft a link with any query they like, and
// showing it would let them put their own words in our sign-in form.
const AUTH_ERRORS = {
  denied: "Sign-in was cancelled on the Google or GitHub page. Nothing was changed.",
  state: "That sign-in attempt expired or did not start in this browser. Try again.",
  failed: "Google or GitHub could not confirm your account. Try again in a minute.",
  limit: "Too many sign-in attempts from this network. Try again later.",
};
function takeAuthError() {
  const code = new URLSearchParams(location.search).get("auth_error");
  if (code === null) return "";
  // Clean the address bar, so a reload or a bookmark does not repeat the message.
  history.replaceState(null, "", location.pathname);
  return Object.hasOwn(AUTH_ERRORS, code) ? AUTH_ERRORS[code] : "Sign-in with Google or GitHub did not finish. Try again.";
}
// Only one way of signing in runs at a time: while one request is in flight the
// other buttons (both forms' and both providers') are aria-disabled, so a second
// flow cannot be started beside it. A provider button is also off until the
// server has said that the provider is configured.
const PROVIDER_NAMES = {google: "Google", github: "GitHub"};
const PROVIDER_OFF = "Sign-in with Google or GitHub is not available right now. Use a username and password.";
const providerButtons = [...document.querySelectorAll("button[data-provider]")];
let authBusy = null, providersKnown = false;
function paintAuth() {
  for (const b of [...providerButtons, $("loginBtn"), $("signupBtn")]) {
    if (b === authBusy || isBusy(b)) continue;
    if (authBusy || (b.dataset.provider && !providersKnown)) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
  }
}
function authLock(btn) { authBusy = btn; paintAuth(); }
function resetProvider(btn) {
  btn.querySelector("span").textContent = "Continue with " + PROVIDER_NAMES[btn.dataset.provider];
  btn.removeAttribute("aria-busy"); btn.removeAttribute("aria-disabled");
}
// Starting a provider sign-in: ask the server (a POST, which only this page can
// send) for the provider's address, then go there. The server sets the
// short-lived `state` cookie in the same answer. Asking twice changes nothing
// (a newer state cookie replaces the older one), so unlike every other POST
// this one is retried while the server wakes up.
for (const btn of providerButtons) {
  btn.addEventListener("click", async () => {
    if (btn.getAttribute("aria-disabled") === "true") return;   // busy, not checked yet, or another sign-in is running
    // The landing page has a copy of each button in its hero and its last fold: what happens is said next to the one pressed.
    const msgId = btn.dataset.msg || "providerMsg", errId = btn.dataset.err || "providerErr";
    setErr(errId, ""); setMsg(msgId, "");
    // Not busy(): that helper replaces the button's whole content.
    btn.querySelector("span").textContent = "Opening\u2026"; btn.setAttribute("aria-disabled", "true"); btn.setAttribute("aria-busy", "true");
    authLock(btn);
    try {
      const r = await api("/api/auth/" + btn.dataset.provider + "/start", {}, {retry: true,
        slow: () => setMsg(msgId, `The server is slow to answer; waking it can take up to a minute. You will then be sent to ${PROVIDER_NAMES[btn.dataset.provider]}.`)});
      hint(true);                 // on the way back, paint the loader instead of the landing page
      location.assign(r.url);     // on success the button stays busy until the page is left
    } catch (e) {
      resetProvider(btn); authLock(null);
      // A provider switched off after the check answers 404 with a bare "not configured": say it as a sentence.
      setMsg(msgId, ""); setErr(errId, e.status === 404 ? PROVIDER_OFF : e.message);
    }
  });
}
// Coming back with the browser's Back button can show the page as it was left
// (the "back/forward cache"), with the button still busy. Reset it.
window.addEventListener("pageshow", () => {
  const left = providerButtons.filter(isBusy);
  if (!left.length) return;
  left.forEach(resetProvider);
  for (const id of ["providerMsg", "heroMsg", "startMsg"]) setMsg(id, "");
  for (const id of ["providerErr", "heroErr", "startErr"]) setErr(id, "");
  authLock(null);
});
// Which provider buttons to offer. Their place is kept from the start (the
// buttons are there, switched off), so nothing in the form moves when the
// answer arrives late from a server that was asleep. A provider that is not
// configured is then removed; if the question itself fails, the block says so
// and offers to ask again. Password sign-in never depends on any of this.
// The landing page's own copies of the buttons (hero, last fold) are hidden the same way; with none left, its
// "Username and password" link is drawn as the main button (.no-prov), so the hero is never empty.
// Said once on the landing page, in the hero (and in the dialog, which is silent while closed): the closing fold's
// status line also announces itself, so it keeps to what its own buttons report.
function provSay(text) { for (const id of ["providerMsg", "heroMsg"]) setMsg(id, text); }
function showRowProviders(on) {
  let any = false;
  for (const b of providerButtons) if (!$("auth").contains(b)) { b.hidden = on[b.dataset.provider] !== true; any = any || !b.hidden; }
  $("landing").classList.toggle("no-prov", !any);
}
async function loadProviders() {
  $("providerRetry").hidden = true;
  // A wait this short is not worth a sentence; a longer one is.
  const say = setTimeout(() => provSay("Checking which sign-in options are available\u2026"), 800);
  let on;
  try { on = await api("/api/auth/providers"); }
  catch (e) {
    clearTimeout(say); provSay("");
    $("providerList").hidden = true; $("providerRetry").hidden = false;
    showRowProviders({});
    setMsg("providerMsg", "Sign-in with Google or GitHub could not be checked: the server did not answer. Signing in with a password does not need it.");
    return false;
  }
  clearTimeout(say);
  let any = false;
  for (const name of Object.keys(PROVIDER_NAMES)) { $("p-" + name).hidden = on[name] !== true; any = any || on[name] === true; }
  showRowProviders(on);
  providersKnown = true;
  $("providerList").hidden = false; $("providers").hidden = !any;
  provSay(""); paintAuth();
  return any;
}
$("providerRetry").addEventListener("click", async () => {
  const btn = $("providerRetry");
  if (isBusy(btn)) return;
  busy(btn, true, "Checking");
  const any = await loadProviders();
  busy(btn, false);
  // The button is gone when the check worked: keep the keyboard in the block, or at the form when no provider is on.
  if (providersKnown) { const to = any ? providerButtons.find(b => $("auth").contains(b) && !b.parentElement.hidden) : $("tab-signup"); to.focus({preventScroll: true}); }
  else btn.focus();
});

// ---- start-up ---------------------------------------------------------------
// The role list is public (it holds no user data), so it loads in either view,
// beside the session check and not before it.
const ROLES_FAILED = "The list of roles did not load. Press Save goal to try again.";
let rolesAsked = null;   // the request in flight or done; null when there is none or it failed
function loadRoles() {
  if (!rolesAsked) rolesAsked = (async () => {
    try {
      const r = await api("/api/roles");
      $("knownTopics").textContent = r.topics.join(", ");
      for (const name of r.roles) $("role").append(el("option", {value: name}, roleName(name)));
      // The report may have arrived first: show the saved role, not the first one in the list.
      $("role").value = view ? view.rep.profile.role : "sde-general";
      if ($("profileErr").textContent === ROLES_FAILED) setErr("profileErr", "");
    } catch (e) { rolesAsked = null; setErr("profileErr", ROLES_FAILED); }
  })();
  return rolesAsked;
}

// Who are we? Asked once when the page starts, and again from "Try again".
// - A browser that was signed in last time waits behind the loader. If the wait
//   lasts, the loader says why; if it fails, it says so and offers to try again.
// - Any other browser is already looking at the landing page and keeps it,
//   whatever happens to this request: a visitor must not lose the page, or
//   what they typed into its form, to a check running in the background.
// - A reply that arrives after someone has signed in (or out) through a form
//   is about a state that no longer exists, and is dropped.
let authError = null;   // the reason a provider sign-in failed; null until the address bar has been read, "" once shown
let bootTimer = 0;
function sayAuthError() {
  if (authError) { $("authNotice").textContent = authError; openAuth("login"); }
  authError = "";
}
async function boot(again) {
  const asked = epoch, loader = root.classList.contains("has-session");
  if (authError === null) authError = takeAuthError();
  $("bootMsg").textContent = "Loading\u2026"; $("bootErrBox").hidden = true;
  let r;
  try {
    // Nobody signed in is an ordinary answer ({user: null}), not an error.
    r = await api("/api/auth/me", undefined, {
      slow: () => {
        if (!loader || asked !== epoch) return;
        $("boot").classList.add("is-slow"); $("bootMsg").textContent = WAKING;
        // One more line for a long wake, and then no more: a status that keeps changing is read out again and again.
        bootTimer = setTimeout(() => { $("bootMsg").textContent = "Still waking up. Thank you for waiting."; }, 26000);
      },
      settled: () => { clearTimeout(bootTimer); $("boot").classList.remove("is-slow"); }});
  } catch (e) {
    if (asked !== epoch) return;
    if (!loader) return sayAuthError();
    $("bootMsg").textContent = ""; $("bootErr").textContent = "Could not start. " + e.message; $("bootErrBox").hidden = false;
    $("bootRetry").focus();   // the only control on the screen
    return;
  }
  if (asked !== epoch) return;
  if (r.user) {
    showApp(r.user);
    if (again) $("main").focus({preventScroll: true});   // "Try again" is gone: put the keyboard on the page, not nowhere
    if (authError) toast(authError);
    authError = "";
  } else if (loader) {
    // No focus move on a plain first load: the page has only just appeared. A failed provider
    // sign-in goes to the form, with its reason; so does "Try again", whose button is gone.
    const reason = authError; authError = "";
    showSignedOut(reason, !!reason || again === true);
  } else { hint(false); sayAuthError(); }
}
$("bootRetry").addEventListener("click", () => boot(true));

// ---- offline, and a server that went back to sleep ----------------------------
// navigator.onLine is only trusted when it says "offline" (it says "online" on
// a network that leads nowhere). Offline is a state, not an event, so it gets a
// line that stays for as long as it lasts instead of a toast.
const BACK_ONLINE = "You are connected again. Your entries are still here; save again.";
function paintOffline() {
  $("offline").textContent = navigator.onLine === false ? "You are offline. Nothing can be loaded or saved until you reconnect." : "";
}
addEventListener("offline", paintOffline);
addEventListener("online", () => {
  paintOffline();
  // A save tried while offline left "You are offline..." under its form or its row. That is no longer true.
  for (const slot of document.querySelectorAll(".err, .tg-fb")) if (slot.textContent === window.prepgapNet.TEXT.offline) slot.textContent = BACK_ONLINE;
  // Whatever gave up while the connection was away is asked for again, without a press.
  if (!$("bootErrBox").hidden && root.classList.contains("has-session")) boot(true);
  else if (me && state === "error" && !isBusy($("retry"))) $("retry").click();
  if (!providersKnown && !$("providerRetry").hidden) loadProviders();
  if (me) loadRoles();
});
// A tab left open goes stale: after a while without visitors the server is
// asleep again. When the person comes back to the tab, or starts typing or
// pointing in it, one quiet request starts the wake while they are still busy
// (net.js sends it only after ten minutes without any answer from the server).
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") net.warm(); });
for (const type of ["focusin", "pointerdown", "keydown"]) document.addEventListener(type, () => net.warm(), {capture: true, passive: true});

(function init() {
  companyRow();
  paintOffline(); paintAuth();
  // A first-time visitor sees the landing page at once; only a browser that was signed in last time waits behind the loader.
  if (!root.classList.contains("has-session")) {
    window.prepgapLanding.start();
    // The page has just woken the server, but not the database: the session check below does not touch it
    // for a visitor without a cookie. Wake it now, so the first sign-up does not have to.
    net.warm(true);
  }
  // Three independent questions, asked together: none of them waits for another.
  loadRoles(); loadProviders(); boot();
})();
