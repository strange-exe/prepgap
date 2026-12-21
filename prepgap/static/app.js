"use strict";
// This file (and theme.js, app.css) is served from /static/ instead of sitting
// inline in the page: the server's Content-Security-Policy allows scripts only
// from our own origin, with no 'unsafe-inline'. Nothing here may use eval, a
// string passed to setTimeout, or style="" attributes.
// ---- helpers ----------------------------------------------------------------
const $ = id => document.getElementById(id);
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
function icon(name, cls) {
  const s = document.createElementNS(SVG, "svg");
  s.setAttribute("class", "icon " + (cls || "")); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
  const u = document.createElementNS(SVG, "use"); u.setAttribute("href", "#i-" + name); s.append(u);
  return s;
}
// External links: new tab, noopener so the opened site gets no handle on this
// page, and the new-tab behaviour is announced to screen readers. Only https
// URLs become links; anything else (a javascript: URL, say) is shown as text.
function ext(url, text, withIcon) {
  let ok = false;
  try { ok = new URL(url).protocol === "https:"; } catch (e) {}
  if (!ok) return el("span", null, text);
  return el("a", {href: url, target: "_blank", rel: "noopener noreferrer"},
    // The no-break space keeps the icon on the same line as the last word.
    text, withIcon ? "\u00A0" : null, withIcon ? icon("ext", "sm") : null, el("span", {class: "sr"}, " (opens in new tab)"));
}
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const narrow = () => matchMedia("(max-width: 1023.98px)").matches;
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
// Bring an element into view if any part of it is outside the viewport.
function reveal(node) {
  const r = node.getBoundingClientRect();
  if (r.top < 0 || r.bottom > innerHeight) node.scrollIntoView({block: "center", behavior: "auto"});
}

let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 7000);
}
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
async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? {} :
      {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  } catch (e) { throw new Error("Could not reach the server. Check that it is running."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    // FastAPI sends {detail: "text"} for our errors and {detail: [{msg, loc}]} for schema errors.
    const d = data.detail;
    const e = new Error(Array.isArray(d) ? d.map(x => `${(x.loc || []).slice(-1)}: ${x.msg}`).join("; ") : (d || r.statusText));
    e.status = r.status;
    // 401 means "no valid session" on every route except the login form itself
    // (there it means wrong credentials). If we believed we were signed in, the
    // session expired or was ended elsewhere: go back to the sign-in view.
    if (r.status === 401 && path !== "/api/auth/login" && me) {
      e.shown = true;
      showSignedOut("Your session has ended. Sign in again to continue.");
    }
    throw e;
  }
  return data;
}

// `me` is the signed-in account ({username}) or null. Only the theme is kept in
// the browser's storage; who you are lives in the session cookie.
// `epoch` goes up on every sign-in and sign-out. A reply that was requested
// under an older epoch belongs to a previous session and is thrown away.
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
  const clear = ev => { ev.target.removeAttribute("aria-invalid"); $("companiesErr").textContent = ""; nameRows(); };
  const row = el("div", {class: "company", role: "group"},
    el("div", null, el("label", {for: `co-name-${n}`, class: "sr"}, "Company name"),
      el("input", {id: `co-name-${n}`, placeholder: "Company", maxlength: 60, value: name, autocomplete: "off", "aria-describedby": "companiesErr", oninput: clear})),
    el("button", {class: "btn quiet icon-only", type: "button", title: "Remove",
      onclick: () => { row.remove(); $("companiesErr").textContent = ""; nameRows(); $("addco").focus(); }}, icon("x")),
    el("div", {class: "topics"}, el("label", {for: `co-topics-${n}`, class: "sr"}, "Topics, comma separated"),
      el("input", {id: `co-topics-${n}`, placeholder: "Topics, e.g. Graph, Trie", value: topics.join(", "), autocomplete: "off", "aria-describedby": "companiesErr", oninput: clear})));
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
    const list = topicsIn.value.split(",").map(t => t.trim()).filter(Boolean);
    if (!name && !list.length) continue;
    if (!name) throw fieldError("Name the company these topics are for, or remove the row.", "companiesErr", nameIn.id);
    if (!list.length) throw fieldError(`Add at least one topic for ${name}, or remove the row.`, "companiesErr", topicsIn.id);
    const long = list.find(t => t.length > 60);
    if (long) throw fieldError(`A topic for ${name} is longer than 60 characters: "${long.slice(0, 24)}\u2026".`, "companiesErr", topicsIn.id);
    if (list.length > 30) throw fieldError(`${name} has ${list.length} topics. The limit is 30.`, "companiesErr", topicsIn.id);
    if (name in out) { merged.push(name); out[name] = [...new Set([...out[name], ...list])]; }
    else out[name] = list;
  }
  return {companies: out, merged: [...new Set(merged)]};
}
function fillProfile(p) {
  $("role").value = p.role; $("weeks").value = p.weeks;
  $("companies").replaceChildren();
  for (const [c, ts] of Object.entries(p.companies || {})) companyRow(c, ts);
  if (!$("companies").children.length) companyRow();
  for (const id of ["weeksErr", "companiesErr", "profileErr"]) $(id).textContent = "";
  $("weeks").removeAttribute("aria-invalid");
}

// ---- report rendering -------------------------------------------------------
const CORE_WEIGHT = 4;   // same provisional line the server's zero-core insight uses

function figure(label, value, sub, cls, extra) {
  return el("div", {class: "fig"}, el("dt", null, label),
    el("dd", {class: "val " + (cls || "")}, value, label === "Medium + Hard" ? el("span", {class: "sr"}, " of solved problems") : null), extra || null, sub ? el("dd", {class: "sub"}, sub) : null);
}
function renderSummary(rep) {
  const box = $("summary"); box.replaceChildren();
  const d = rep.difficulty, total = d ? d.Easy + d.Medium + d.Hard : 0;
  if (d && total) {
    const share = Math.round(100 * (d.Medium + d.Hard) / total);
    const mix = el("dd", null,
      el("div", {class: "mix", "aria-hidden": "true"}, ...[["e", d.Easy], ["m", d.Medium], ["h", d.Hard]].filter(x => x[1] > 0)
        .map(([c, n]) => { const i = el("i", {class: c}); i.style.flex = `${n} 0 0`; return i; })),
      el("div", {class: "mix-key num"}, ...[["e", "Easy", d.Easy], ["m", "Medium", d.Medium], ["h", "Hard", d.Hard]]
        .map(([c, name, n]) => el("span", null, el("i", {class: "sw " + c, "aria-hidden": "true"}), `${name} ${n}`))));
    box.append(figure("Problems solved", String(total), "From the counts you entered"),
      figure("Medium + Hard", share + "%", null, "", mix));
  } else {
    box.append(figure("Problems solved", "\u2013", "Add difficulty counts to see this", "none"),
      figure("Medium + Hard", "\u2013", "Needs difficulty counts", "none"));
  }
  const zero = rep.gaps.filter(g => g.weight >= CORE_WEIGHT && g.solved === 0);
  const missing = zero.filter(g => !g.in_paste).length;
  box.append(figure("Core topics at zero", String(zero.length),
    zero.length ? (missing ? `Weight ${CORE_WEIGHT}+; ${missing} not in your paste` : `Weight ${CORE_WEIGHT}+ with 0 solved`) : `No weight ${CORE_WEIGHT}+ topic is at 0`));
  const top = rep.gaps.find(g => g.priority > 0);
  // Two unbreakable halves, so a narrow figure wraps between them and never mid-phrase.
  const topSub = top && el("span", null, el("span", null, `${top.solved} / ${top.target} solved`), " ", el("span", null, `\u00B7 priority ${top.priority.toFixed(2)}`));
  box.append(top ? figure("Top gap", top.topic, topSub, "text")
    : figure("Top gap", "None", "Every target in this goal is met", "text none"));
}

const SEVERITY = {high: "High", medium: "Medium", info: "Note"};
function renderInsights(rep) {
  const box = $("insights"); box.replaceChildren();
  if (!rep.insights.length) return box.append(el("li", {class: "info"}, el("span", {class: "sev"}, "Note"), el("p", null, "No rule was triggered by the current data.")));
  for (const i of rep.insights) {
    // The thin-data caveat qualifies everything after it: styled as a caveat, not as a finding.
    const caveat = i.kind === "thin-data";
    box.append(el("li", {class: caveat ? "caveat" : i.severity, "data-kind": i.kind},
      el("span", {class: "sev"}, caveat ? "Caveat" : (SEVERITY[i.severity] || i.severity)), el("p", null, i.text)));
  }
}

let metOpen = false;   // survives re-renders, so a status change does not fold the list again
function showMet(open) {
  metOpen = open;
  $("gapsMet").hidden = !open;
  $("metToggle").setAttribute("aria-expanded", String(open));
}
function renderGaps(rep) {
  const body = $("gaps"), met = $("gapsMet"); body.replaceChildren(); met.replaceChildren();
  const miss = rep.missing_goal_topics || [];
  const note = $("gapsNote"); note.replaceChildren(); note.hidden = !miss.length;
  if (miss.length) note.append(el("span", {class: "meter missing", "aria-hidden": "true"}),
    el("span", null, `${plural(miss.length, "goal topic is", "goal topics are")} not in your paste and counted as 0. The Skills panel hides topics behind "Show more": expand it and paste again if you have solved any.`));
  for (const g of rep.gaps) {
    const pct = Math.round((1 - g.gap) * 100);
    const done = g.gap === 0;
    // The bar repeats "solved / target" as a shape; the numerals beside it are the data.
    const meter = el("div", {class: "meter" + (g.in_paste ? "" : " missing"), "aria-hidden": "true"});
    if (g.solved > 0) { const fill = el("i"); fill.style.width = pct + "%"; meter.append(fill); }
    const dots = el("span", {class: "dots", "aria-hidden": "true"}, ...[1, 2, 3, 4, 5].map(n => el("i", {class: n <= g.weight ? "on" : ""})));
    // A topic missing from the paste was not measured as 0: say so in words and draw a hatched, empty track.
    const flag = !g.in_paste ? "Not in your paste, counted as 0" : (done ? "Target met" : null);
    // Explicit roles: the narrow layout sets display:grid on rows, which would
    // otherwise strip the table semantics in some browsers.
    // Rows with a gap are the report; rows at target go to a second, folded body.
    (done ? met : body).append(el("tr", {role: "row", class: done ? "met" : null},
      el("th", {scope: "row", role: "rowheader"}, ext(topicUrl(rep, g.topic), g.topic), flag ? el("span", {class: "flag"}, flag) : null),
      el("td", {class: "bar", role: "cell"}, meter, el("span", {class: "sr"}, `${pct}% of target`)),
      el("td", {class: "nums r num", role: "cell"}, el("b", null, String(g.solved)), el("span", null, ` / ${g.target}`)),
      el("td", {class: "w num", role: "cell", "data-label": "Weight"}, dots, `${g.weight}`, el("span", {class: "sr"}, " of 5")),
      el("td", {class: "prio r num", role: "cell", "data-label": "Priority"}, g.priority.toFixed(2))));
  }
  const nMet = met.children.length, nGap = body.children.length;
  $("metToggle").hidden = !nMet || !nGap;
  $("metLabel").textContent = `${plural(nMet, "topic", "topics")} at target`;
  showMet(nGap ? metOpen : true);   // with no gaps at all, the met rows are the whole table
}
// The gap rows carry no URL; practice entries do. For other topics build the
// same LeetCode tag URL the server does (report.leetcode_topic_url).
function topicUrl(rep, topic) {
  const p = rep.practice.find(x => x.topic === topic);
  return p ? p.topic_url : "https://leetcode.com/tag/" + encodeURIComponent(topic.toLowerCase().replace(/[()]/g, "").replace(/ /g, "-")) + "/";
}

const STATUS = [["todo", "To do"], ["attempting", "Attempting"], ["solved", "Solved"]];
const HINT_NAMES = ["Nudge", "Approach", "Key step"];
function problemNode(p) {
  const hints = el("ol", {class: "hints", "aria-live": "polite", "aria-label": "Revealed hints for " + p.title});
  const addHint = (n, text) => hints.appendChild(el("li", {tabindex: "-1"}, el("b", null, `${n}. ${HINT_NAMES[n - 1]}`), el("span", null, text)));
  p.hints.forEach((h, i) => addHint(i + 1, h));
  let shown = p.max_hint;
  let current = p.status;   // the status the server holds; what a failed change rolls back to
  let pending = false;
  const steps = [1, 2, 3].map(n => el("i", null, String(n)));
  const count = el("span", {class: "sr"});
  const info = el("p", {class: "err ladder-msg", role: "alert"});
  const btn = el("button", {class: "btn quiet sm", type: "button", id: `hint-${p.slug}`});
  // The button is never disabled (that would throw keyboard focus back to the
  // top of the page): while a request runs and once all three hints are shown
  // it is aria-disabled and ignores activation.
  const refresh = () => {
    steps.forEach((s, i) => s.classList.toggle("on", i < shown));
    count.textContent = `${shown} of 3 hints revealed.`;
    btn.textContent = shown < 3 ? `Show hint ${shown + 1}` : "All hints shown";
    btn.setAttribute("aria-label", shown < 3 ? `Show hint ${shown + 1} of 3 for ${p.title}` : `All 3 hints shown for ${p.title}`);
    if (shown >= 3 || pending) btn.setAttribute("aria-disabled", "true"); else btn.removeAttribute("aria-disabled");
  };
  const radios = {};
  btn.addEventListener("click", async () => {
    if (pending || shown >= 3) return;
    pending = true; info.textContent = ""; refresh();
    try {
      const r = await api("/api/me/hint", {slug: p.slug, level: shown + 1});
      shown = r.level; addHint(r.level, r.hint);
      // The server moves a to-do problem to attempting on its first hint (see /hint).
      if (current === "todo") { current = "attempting"; radios.attempting.checked = true; }
    } catch (e) { if (!e.shown) info.textContent = e.message; }
    pending = false; refresh();
  });
  const seg = el("fieldset", {class: "seg"}, el("legend", {class: "sr"}, "Status of " + p.title));
  for (const [v, text] of STATUS) {
    const id = `st-${p.slug}-${v}`;
    const input = el("input", {type: "radio", name: `st-${p.slug}`, id, value: v});
    input.checked = p.status === v;
    input.addEventListener("change", async () => {
      info.textContent = "";
      try {
        await api("/api/me/progress", {slug: p.slug, status: v});
        current = v;
        await loadReport({fillForm: false});
        toast(`${p.title}: ${text.toLowerCase()}.`);
      } catch (e) { radios[current].checked = true; if (!e.shown) info.textContent = e.message; }
    });
    radios[v] = input;
    seg.append(input, el("label", {for: id}, text));
  }
  refresh();
  return el("li", {class: "prob"},
    el("div", {class: "prob-title"}, ext(p.url, p.title, true), el("span", {class: "pill " + p.difficulty}, p.difficulty)),
    el("div", {class: "ladder"}, el("span", {class: "steps", "aria-hidden": "true"}, ...steps), count, btn),
    seg, info, hints);
}
function renderPractice(rep) {
  const box = $("practice"); box.replaceChildren();
  // Every target met means there is no gap to list (not "six gaps of 0").
  if (!rep.practice.length) box.append(el("p", {class: "plain"}, "Every target in this goal is met, so no topic is listed. Raise the goal (longer timeline, company topics) to see more."));
  for (const t of rep.practice) {
    const g = rep.gaps.find(x => x.topic === t.topic);
    const group = el("section", {class: "group"},
      el("div", {class: "group-head"}, el("h4", null, t.topic),
        el("span", {class: "meta num"}, `${g.solved} / ${g.target} solved \u00B7 weight ${g.weight}`),
        // Each topic link names its topic, so six links do not read the same out of context.
        el("a", {href: t.topic_url, target: "_blank", rel: "noopener noreferrer"}, el("span", {class: "sr"}, `${t.topic}: `),
          "All on LeetCode", icon("ext", "sm"), el("span", {class: "sr"}, " (opens in new tab)"))));
    const list = el("ul");
    for (const p of t.problems) list.append(problemNode(p));
    if (!t.problems.length) group.append(el("p", {class: "plain pt-3"}, "No curated problems for this topic yet. Use the topic link."));
    else group.append(list);
    if (t.also_counts_toward.length) group.append(el("p", {class: "also"}, `Usually also counts toward ${t.also_counts_toward.join(", ")}.`));
    box.append(group);
  }
  if (rep.solved_here.length) {
    const list = el("ul");
    for (const p of rep.solved_here) list.append(problemNode(p));
    box.append(el("section", {class: "group"},
      el("div", {class: "group-head"}, el("h4", null, "Marked solved here"),
        el("span", {class: "meta num"}, `${rep.solved_here.length} \u00B7 change the status to move one back`)), list));
  }
}

function renderReport(rep) {
  $("emptyState").hidden = rep.has_skills;
  $("emptyLead").hidden = rep.has_skills;
  $("report").hidden = !rep.has_skills;
  $("reportMeta").textContent = `${me ? me.username : ""} \u00B7 ${rep.profile.role} \u00B7 ${plural(rep.profile.weeks, "week", "weeks")}`;
  $("goalState").textContent = `${rep.profile.role}, ${rep.profile.weeks} wk`;
  $("skillsState").textContent = rep.has_skills ? "Saved" : "Nothing saved";
  if (!rep.has_skills) return;
  renderSummary(rep); renderInsights(rep); renderGaps(rep); renderPractice(rep);
}
// The saved paste is not sent back, so the empty box says so in words.
function savedNote(text) { $("skillsSaved").textContent = text || ""; $("skillsSaved").hidden = !text; }

// fillForm: overwrite the goal form (and the difficulty boxes) with what is
// saved. True only for the first load after sign-in and for "Try again".
// Saving the goal or skills, or changing a problem's status, must NOT do it:
// that would wipe goal edits the user had typed but not saved yet.
async function loadReport({fillForm = true} = {}) {
  const asked = epoch;
  const keep = document.activeElement && document.activeElement.id;   // re-rendering must not drop keyboard focus
  $("report").setAttribute("aria-busy", "true");
  $("reportErrBox").hidden = true; $("reportErr").textContent = "";
  $("reportMsg").textContent = "Loading report\u2026";
  let rep;
  try { rep = await api("/api/me/report"); }
  catch (e) {
    $("reportMsg").textContent = "";
    if (!e.shown && asked === epoch) { $("reportErr").textContent = "Could not load the report. " + e.message; $("reportErrBox").hidden = false; }
    e.shown = true; throw e;
  } finally { $("report").removeAttribute("aria-busy"); }
  if (asked !== epoch) { const e = new Error("Signed out."); e.shown = true; throw e; }   // a reply for a previous session: never draw it
  $("reportMsg").textContent = "";
  if (fillForm) {
    fillProfile(rep.profile);
    // Show the saved difficulty split so the user can see (and correct) what the insight uses.
    const d = rep.difficulty;
    for (const [id, key] of [["easy", "Easy"], ["medium", "Medium"], ["hard", "Hard"]]) $(id).value = d ? d[key] : "";
    setErr("diffErr", ""); for (const id of ["easy", "medium", "hard"]) $(id).removeAttribute("aria-invalid");
    setMsg("skillsMsg", ""); setMsg("profileMsg", "");
    savedNote(rep.has_skills ? "Skills are saved. Paste again to replace them." : "");
    // Narrow screens: setup is open while there is nothing saved, folded away once there is.
    if (narrow()) { $("goalBox").open = !rep.has_skills; $("skillsBox").open = !rep.has_skills; }
  }
  if (fillForm) {
    $("handle").value = rep.cf_handle || "";
    $("cf").replaceChildren(); setErr("cfErr", "", "handle"); setMsg("cfMsg", "");
  }
  renderReport(rep);
  const back = keep && $(keep);
  if (back) {
    if (document.activeElement !== back) back.focus({preventScroll: true});
    // A status change can move the row (to "Marked solved here"): keep the focused control in view.
    if (back.closest("#report")) reveal(back.closest(".prob, tr") || back);
  }
  return rep;
}

// ---- Codeforces -------------------------------------------------------------
function renderCf(d) {
  const left = el("div", {class: "col"},
    el("section", null, el("h4", null, "Median rating of solved problems"), el("p", {class: "val"}, String(d.level)),
      el("p", {class: "help"}, "Not your Codeforces rating: the median rating of rated problems you solved (800 if none).")));
  const weak = el("section", null, el("h4", null, "Weakest tags"));
  if (d.weak_tags.length) {
    const ul = el("ul", {class: "rows num"});
    for (const w of d.weak_tags) ul.append(el("li", null, el("span", null, w.tag),
      el("span", null, `${w.solved} of ${w.attempted} solved \u00B7 ${Math.round(w.solve_rate * 100)}%, at most ${Math.round(w.rate_upper * 100)}%`)));
    weak.append(ul, el("details", {class: "more mt-2"}, el("summary", null, "How tags are ranked"), el("div", null, el("p", null, d.note))));
  } else weak.append(el("p", {class: "plain"}, `No tag qualifies: a tag needs ${d.min_attempted}+ attempted problems and a solve rate below 100% (provisional rule). Suggestions follow your LeetCode gap topics instead.`));
  left.append(weak);
  const sug = el("section", null, el("h4", null, "Suggested problems"),
    el("p", {class: "help"}, "Provisional rating band: your median up to 200 above it, or 800-1200 without history."));
  for (const s of d.suggestions) {
    // Name the Codeforces tag that was really queried: "Backtracking" problems are in fact "brute force" results.
    sug.append(el("p", {class: "rows-head num"}, s.basis === "gap-topic" ? `${s.for} \u2192 ${s.cf_tag}` : s.cf_tag,
      el("span", null, ` \u00B7 ${s.basis === "gap-topic" ? "closest tag, approximate \u00B7 " : ""}rating ${s.lo}-${s.hi}`)));
    const ul = el("ul", {class: "rows num"});
    for (const p of s.problems) ul.append(el("li", null, ext(p.url, p.name), el("span", null, String(p.rating))));
    if (!s.problems.length) ul.append(el("li", null, el("span", {class: "plain"}, "No unsolved problem found in this band."), el("span")));
    sug.append(ul);
  }
  if (!d.suggestions.length) sug.append(el("p", {class: "plain"}, "None available."));
  $("cf").replaceChildren(left, sug);
}

// ---- wiring -----------------------------------------------------------------
// Run a form's submit: busy button, status text, errors routed to their control.
// opts.clear lists the [alert, field] pairs this form owns; they are reset first.
function onSubmit(formId, btnId, opts, fn) {
  $(formId).addEventListener("submit", async ev => {
    ev.preventDefault();
    const btn = $(btnId);
    if (isBusy(btn)) return;
    for (const [slot, field] of opts.clear) setErr(slot, "", field);
    if (opts.msg) setMsg(opts.msg, "");
    busy(btn, true, opts.working);
    try {
      const done = await fn();
      // One announcement per result: the inline status slot when it is on
      // screen, otherwise (no slot, or its section is folded) the toast.
      const fold = opts.msg && $(opts.msg).closest("details");
      if (opts.msg && !(fold && !fold.open)) setMsg(opts.msg, done, true);
      else if (done) toast(done);
    } catch (e) { showError(e, opts.err); }
    busy(btn, false);
  });
}
onSubmit("goalForm", "saveProfile", {err: "profileErr", clear: [["profileErr"], ["weeksErr", "weeks"], ["companiesErr"]], msg: "profileMsg", working: "Saving"}, async () => {
  const weeks = Number($("weeks").value);
  if (!$("weeks").value.trim() || !Number.isInteger(weeks) || weeks < 1 || weeks > 104)
    throw fieldError("Enter weeks left as a whole number from 1 to 104.", "weeksErr", "weeks");
  const {companies, merged} = readCompanies();
  if (Object.keys(companies).length > 20) throw fieldError("At most 20 companies can be saved.", "companiesErr");
  const r = await api("/api/me/profile", {role: $("role").value, weeks, companies});
  await loadReport({fillForm: false});   // the form already shows exactly what was just saved
  // A typo would otherwise sit at a 100% gap forever, so name what did not match.
  return "Goal saved."
    + (merged.length ? ` Listed twice, topics merged: ${merged.join(", ")}.` : "")
    + (r.unknown_topics.length ? ` Not a known label, kept as typed: ${r.unknown_topics.join(", ")}.` : "");
});
const DIFF = [["easy", "Easy"], ["medium", "Medium"], ["hard", "Hard"]];
onSubmit("skillsForm", "saveSkills", {err: "skillsErr", clear: [["skillsErr", "skills"], ["diffErr", "easy"], ["diffErr", "medium"], ["diffErr", "hard"]], msg: "skillsMsg", working: "Analysing"}, async () => {
  const body = {text: $("skills").value};
  if (!body.text.trim()) throw fieldError("Paste your Skills panel text first, or load the example data.", "skillsErr", "skills");
  // Each count must be a whole number, 0 or more; the error goes to the box that is wrong.
  const counts = {};
  for (const [id, key] of DIFF) {
    const raw = $(id).value.trim(), n = Number(raw);
    if ($(id).validity.badInput || (raw && (!Number.isInteger(n) || n < 0)))
      throw fieldError(`${key} must be a whole number, 0 or more.`, "diffErr", id);
    counts[key] = raw ? n : 0;
  }
  // Send the difficulty split only if at least one box was filled: all-empty means "not given", not "zero".
  if (DIFF.some(([id]) => $(id).value.trim())) body.difficulty = counts;
  let r;
  try { r = await api("/api/me/skills", body); }
  catch (e) {
    if (/difficulty/i.test(e.message)) throw fieldError("Difficulty counts must be whole numbers, 0 or more.", "diffErr", "easy");
    if (e.status === 422) throw fieldError(e.message, "skillsErr", "skills");
    throw e;
  }
  await loadReport({fillForm: false});
  for (const [id, key] of DIFF) if (r.difficulty) $(id).value = r.difficulty[key];
  $("exampleTag").hidden = true;
  // What is in the box is now what is saved: say so, and stop treating it as a draft.
  savedNote(`${plural(r.parsed, "topic", "topics")} saved. Paste again to replace them.`);
  if (narrow()) {   // fold the setup away and bring the report into view
    $("goalBox").open = false; $("skillsBox").open = false;
    $("main").focus({preventScroll: true}); $("main").scrollIntoView({behavior: calm() ? "auto" : "smooth", block: "start"});
  }
  const miss = r.missing_goal_topics.length;
  return `Saved ${plural(r.parsed, "topic", "topics")}.` + (miss ? ` ${plural(miss, "goal topic", "goal topics")} not in the paste, counted as 0.` : "")
    + (r.difficulty_carried_forward ? " Difficulty counts kept from your last save." : "");
});

let cfTimer;
onSubmit("cfForm", "syncCf", {err: "cfErr", clear: [["cfErr", "handle"]], msg: "cfMsg", working: "Syncing"}, async () => {
  const handle = $("handle").value.trim();
  if (!handle) throw fieldError("Enter your Codeforces handle.", "cfErr", "handle");
  const asked = epoch;
  // Designed wait: one announcement in the live region, plus a bar that fills
  // over the expected 8 seconds (it stops short so it never claims to be done).
  setMsg("cfMsg", "Contacting Codeforces. This takes about 8 seconds.");
  $("cfProgress").hidden = false; $("cfBar").style.width = "0%";
  const t0 = Date.now();
  cfTimer = setInterval(() => { $("cfBar").style.width = Math.min(95, (Date.now() - t0) / 80) + "%"; }, 500);
  try {
    const d = await api("/api/me/codeforces", {handle});
    if (asked === epoch) renderCf(d);   // a sync takes seconds: never draw it into a later session
  }
  catch (e) {
    if (e.shown) throw e;
    // Codeforces answers an unknown handle with HTTP 400, which the server passes on as a 502.
    const unknown = e.status === 502 && /HTTP Error 400/.test(e.message);
    // Only a wrong handle marks the field; a rate limit or an outage is not the handle's fault.
    throw fieldError(unknown ? `Codeforces does not know the handle "${handle}". Check the spelling.` : e.message, "cfErr", unknown || e.status === 422 ? "handle" : undefined);
  }
  finally { clearInterval(cfTimer); $("cfProgress").hidden = true; setMsg("cfMsg", ""); }
  return `Synced ${handle}.`;
});

$("addco").addEventListener("click", () => companyRow().querySelector("input").focus());
$("retry").addEventListener("click", () => loadReport().catch(e => showError(e)));
$("metToggle").addEventListener("click", () => showMet(!metOpen));
for (const [id, err] of [["loginUser", "loginUserErr"], ["loginPass", "loginPassErr"], ["signupUser", "signupUserErr"], ["signupPass", "signupPassErr"], ["deletePass", "deleteErr"], ["deleteUser", "deleteUserErr"],
    ["skills", "skillsErr"], ["handle", "cfErr"], ["weeks", "weeksErr"], ["easy", "diffErr"], ["medium", "diffErr"], ["hard", "diffErr"]])
  $(id).addEventListener("input", () => { if ($(id).hasAttribute("aria-invalid")) setErr(err, "", id); });
// The desktop empty state follows the paste box: once there is text to analyse,
// its primary action becomes saving it and the example button steps aside.
function syncEmpty() {
  const has = !!$("skills").value.trim();
  $("emptyPaste").textContent = has ? "Save and analyse" : "Paste skills";
  $("emptyExample").hidden = has;
  $("emptyText").textContent = has
    ? ($("exampleTag").hidden ? "Your paste is ready. Nothing is saved until you analyse it." : "The example is filled in. Nothing is saved until you analyse it.")
    : "Paste your LeetCode Skills panel and the gaps against your goal appear here.";
}
$("skills").addEventListener("input", () => { $("exampleTag").hidden = true; syncEmpty(); });

// Example data: the text of data/skills_sample.txt. It only fills the form;
// nothing is stored until the user presses "Save and analyse".
const EXAMPLE = ["Advanced", "Dynamic Programming x17", "Divide and Conquer x8", "Backtracking x6", "Quickselect x2", "Trie x2",
  "Monotonic Stack x2", "Data Stream x1", "Game Theory x1", "Intermediate", "Math x79", "Hash Table x55", "Database x28",
  "Bit Manipulation x27", "Binary Search x26", "Greedy x22", "Recursion x12", "Sliding Window x7", "Fundamental", "Array x121",
  "String x94", "Two Pointers x44", "Sorting x32", "Simulation x27", "Linked List x17", "Stack x16", "Enumeration x7"].join("\n");
function openSkills() { $("skillsBox").open = true; }
function loadExample() {
  openSkills();
  $("skills").value = EXAMPLE; $("easy").value = 222; $("medium").value = 98; $("hard").value = 8;
  $("exampleTag").hidden = false; setErr("skillsErr", "", "skills"); setErr("diffErr", "");
  for (const id of ["easy", "medium", "hard"]) $(id).removeAttribute("aria-invalid");
  syncEmpty();
  setMsg("skillsMsg", "Example filled in. Nothing is saved until you press Save and analyse.");
  $("saveSkills").focus(); reveal($("saveSkills"));
}
$("example").addEventListener("click", loadExample);
$("emptyExample").addEventListener("click", loadExample);
$("emptyPaste").addEventListener("click", () => {
  openSkills();
  if ($("skills").value.trim()) $("skillsForm").requestSubmit(); else $("skills").focus();
});

// The rail is sticky only while all of it fits in the viewport; a taller rail
// scrolls with the page instead of hiding its lower controls.
const rail = document.querySelector(".rail");
const fitRail = () => rail.classList.toggle("fits", rail.offsetHeight <= innerHeight - 32);
new ResizeObserver(fitRail).observe(rail);
addEventListener("resize", fitRail);

// ---- theme toggle -----------------------------------------------------------
// aria-pressed says whether dark is on; the icon shows the current theme.
const root = document.documentElement;
const isDark = () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
function paintThemeButton() { $("theme").setAttribute("aria-pressed", String(isDark())); }
// `want` is the theme the user has asked for. It flips synchronously on every
// activation, so rapid presses always end on the right theme even though each
// wipe applies it a frame later.
let want = isDark() ? "dark" : "light";
let held = false;   // a key held down auto-repeats: count it as one press
$("theme").addEventListener("keydown", ev => { held = ev.repeat; });
$("theme").addEventListener("keyup", () => { held = false; });
$("theme").addEventListener("click", () => {
  if (held) return;
  want = want === "dark" ? "light" : "dark";
  const apply = () => { root.dataset.theme = want; paintThemeButton(); };
  try { localStorage.setItem("prepgap-theme", want); } catch (e) { /* private mode: the choice lasts for this page only */ }
  // Circular wipe only where the API exists and the user has not asked for less motion.
  if (!document.startViewTransition || calm()) return apply();
  const b = $("theme").getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
  root.style.setProperty("--wipe-x", x + "px");
  root.style.setProperty("--wipe-y", y + "px");
  root.style.setProperty("--wipe-r", Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y)) + "px");
  // A newer toggle skips a wipe that is still running; that rejection is expected.
  const t = wipe = document.startViewTransition(apply);
  for (const pr of [t.ready, t.finished, t.updateCallbackDone]) pr.catch(() => {});
  t.finished.finally(() => { if (wipe === t) wipe = null; });
});
// While a wipe runs, its snapshot layer takes all pointer hits, so a press
// lands on <html> instead of the control under the pointer. Pressing anywhere
// ends the wipe at once (the new theme is already applied underneath) and the
// click that follows is handed to the control it was aimed at.
let wipe = null, cut = false;
root.addEventListener("pointerdown", () => { cut = !!wipe; if (wipe) { wipe.skipTransition(); wipe = null; } }, true);
root.addEventListener("click", ev => {
  if (!cut || ev.target !== root) return;
  cut = false;
  const under = document.elementFromPoint(ev.clientX, ev.clientY);
  const control = under && under.closest("button, a[href], label, summary");
  if (control) control.click();
}, true);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (!root.dataset.theme) want = isDark() ? "dark" : "light"; });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintThemeButton);
paintThemeButton();


// ---- account: views ---------------------------------------------------------
// Exactly one of three blocks is visible: boot (asking the server who we are),
// the signed-out view, or the app.
function showView(name) {
  $("boot").hidden = name !== "boot";
  $("authView").hidden = name !== "auth";
  $("appView").hidden = name !== "app";
  $("account").hidden = name !== "app";
  $("skip").href = name === "app" ? "#main" : "#authView";
  $("skip").textContent = name === "app" ? "Skip to report" : "Skip to content";
}
// Everything one account put on screen is removed before the next one can see
// the page: on a shared computer the second person must find nothing behind.
function resetApp() {
  for (const id of ["skills", "easy", "medium", "hard", "handle", "deletePass", "deleteUser"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["summary", "insights", "gaps", "gapsMet", "practice", "cf"]) $(id).replaceChildren();
  for (const id of ["skillsErr", "diffErr", "cfErr", "reportErr", "deleteErr", "deleteUserErr", "reportMeta", "goalState", "skillsState", "toast", "reportMsg"]) $(id).textContent = "";
  setMsg("skillsMsg", ""); setMsg("profileMsg", ""); setMsg("cfMsg", "");
  fillProfile({role: "sde-general", weeks: 12, companies: {}});
  savedNote(""); $("exampleTag").hidden = true; $("reportErrBox").hidden = true;
  $("report").hidden = true; $("emptyState").hidden = false; $("emptyLead").hidden = false;
  $("skillsBox").open = true; $("goalBox").open = true;
  syncEmpty(); closeMenu();
  if ($("deleteDialog").open) $("deleteDialog").close();
}
function clearAuthForms() {
  // Typed passwords do not stay in the DOM after use, and the fields go back to hidden text.
  for (const id of ["loginUser", "loginPass", "signupUser", "signupPass"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["loginUserErr", "loginPassErr", "loginErr", "signupUserErr", "signupPassErr", "signupErr"]) $(id).textContent = "";
  for (const b of document.querySelectorAll(".pw-toggle")) maskPassword(b, true);
}
function showSignedOut(notice, focus = true) {
  me = null; epoch++;
  resetApp(); clearAuthForms(); selectTab("login");
  $("authNotice").textContent = notice || "";
  showView("auth");
  if (focus) $("loginUser").focus();
}
function showApp(user) {
  me = user; epoch++;
  resetApp(); clearAuthForms(); $("authNotice").textContent = "";
  $("accountName").textContent = user.username; $("menuName").textContent = user.username; $("deleteName").textContent = user.username;
  showView("app");
  // A returning user gets their report, not a flash of the empty state.
  $("emptyState").hidden = true; $("emptyLead").hidden = true;
  loadReport().catch(e => { if (me) { $("emptyState").hidden = false; $("emptyLead").hidden = false; } showError(e); });
}

// ---- account: sign in / create account --------------------------------------
// Tabs, as in the ARIA authoring practices: one tab stop, arrow keys move
// between tabs, the panel follows the selected tab.
const TABS = ["login", "signup"];
function selectTab(name, focus) {
  for (const t of TABS) {
    const on = t === name;
    $("tab-" + t).setAttribute("aria-selected", String(on));
    $("tab-" + t).tabIndex = on ? 0 : -1;
    $("panel-" + t).hidden = !on;
  }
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
onSubmit("loginForm", "loginBtn", {err: "loginErr", clear: [["loginErr"], ["loginUserErr", "loginUser"], ["loginPassErr", "loginPass"]], working: "Signing in"}, async () => {
  $("authNotice").textContent = "";
  const username = $("loginUser").value.trim().toLowerCase(), password = $("loginPass").value;
  if (!username) throw fieldError("Enter your username.", "loginUserErr", "loginUser");
  if (!password) throw fieldError("Enter your password.", "loginPassErr", "loginPass");
  let r;
  try { r = await api("/api/auth/login", {username, password}); }
  catch (e) {
    // Wrong username and wrong password are one message from the server on
    // purpose; it is shown for the form as a whole, with focus on the password.
    if (e.status === 401) { setErr("loginErr", e.message); $("loginPass").focus(); $("loginPass").select(); e.shown = true; }
    throw e;
  }
  showApp(r.user); $("main").focus({preventScroll: true});
  return `Signed in as ${r.user.username}.`;
});
onSubmit("signupForm", "signupBtn", {err: "signupErr", clear: [["signupErr"], ["signupUserErr", "signupUser"], ["signupPassErr", "signupPass"]], working: "Creating account"}, async () => {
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
    if (e.status === 409 || (e.status === 422 && /username/i.test(e.message))) throw fieldError(e.message, "signupUserErr", "signupUser");
    if (e.status === 422 && /password/i.test(e.message)) throw fieldError(e.message, "signupPassErr", "signupPass");
    throw e;
  }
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
$("account").addEventListener("focusout", ev => { if (ev.relatedTarget && !$("account").contains(ev.relatedTarget)) closeMenu(); });

$("signOut").addEventListener("click", async () => {
  closeMenu();
  try { await api("/api/auth/logout", {}); }
  catch (e) {
    // Not signed out on the server: say so instead of pretending. (A 401 here
    // has already taken us to the sign-in view.)
    if (!e.shown) { toast("Could not sign out. " + e.message); $("accountBtn").focus(); }
    return;
  }
  showSignedOut("You are signed out.");
});
// An account made through Google or GitHub has no password. It confirms by
// typing its username: a guard against a stray click, checked again by the server.
const deleteField = () => me && me.has_password === false ? "deleteUser" : "deletePass";
$("deleteOpen").addEventListener("click", () => {
  closeMenu();
  $("deletePass").value = ""; setErr("deleteErr", "", "deletePass");
  $("deleteUser").value = ""; setErr("deleteUserErr", "", "deleteUser");
  $("deleteByName").hidden = deleteField() !== "deleteUser";
  $("deleteByPass").hidden = deleteField() !== "deletePass";
  maskPassword($("deleteDialog").querySelector(".pw-toggle"), true);
  $("deleteDialog").showModal();
  $(deleteField()).focus();
});
$("deleteCancel").addEventListener("click", () => $("deleteDialog").close());
// However the dialog closes (Cancel, Escape, done), the password leaves the field
// and focus returns to the control that opened the menu.
$("deleteDialog").addEventListener("close", () => { $("deletePass").value = ""; $("deleteUser").value = ""; if (me) $("accountBtn").focus(); });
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
    if (asked === epoch && r.user.username !== was) showApp(r.user);
  } catch (e) { /* 401 has already switched the view; a network error changes nothing */ }
});

// ---- account: sign in with a provider ----------------------------------------
// A failed provider sign-in comes back as /?auth_error=<code>. The code only
// SELECTS one of these fixed sentences. The text in the address bar is never
// put on the page: anyone can craft a link with any query they like, and
// showing it would let them put their own words in our sign-in form.
const AUTH_ERRORS = {
  denied: "Sign-in was cancelled at the provider. Nothing was changed.",
  state: "That sign-in attempt expired or did not start in this browser. Try again.",
  failed: "The provider could not confirm who you are. Try again in a minute.",
  limit: "Too many sign-in attempts from this network. Try again later.",
};
function takeAuthError() {
  const code = new URLSearchParams(location.search).get("auth_error");
  if (code === null) return "";
  // Clean the address bar, so a reload or a bookmark does not repeat the message.
  history.replaceState(null, "", location.pathname);
  return Object.hasOwn(AUTH_ERRORS, code) ? AUTH_ERRORS[code] : "Sign-in with the provider did not finish. Try again.";
}
// Starting a provider sign-in: ask the server (a POST, which only this page can
// send) for the provider's address, then go there. The server sets the
// short-lived `state` cookie in the same answer.
for (const btn of document.querySelectorAll("button[data-provider]")) {
  btn.addEventListener("click", async () => {
    const label = btn.querySelector("span");
    if (btn.getAttribute("aria-busy") === "true") return;
    setErr("providerErr", "");
    // Not busy(): that helper replaces the button's whole content, icon included.
    const text = label.textContent;
    label.textContent = "Opening\u2026"; btn.setAttribute("aria-disabled", "true"); btn.setAttribute("aria-busy", "true");
    try {
      const r = await api("/api/auth/" + btn.dataset.provider + "/start", {});
      location.assign(r.url);     // on success the button stays busy until the page is left
    } catch (e) {
      label.textContent = text; btn.removeAttribute("aria-disabled"); btn.removeAttribute("aria-busy");
      setErr("providerErr", e.message);
    }
  });
}
// Coming back with the browser's Back button can show the page as it was left
// (the "back/forward cache"), with the button still busy. Reset it.
window.addEventListener("pageshow", () => {
  for (const btn of document.querySelectorAll("button[data-provider][aria-busy]")) {
    btn.querySelector("span").textContent = "Continue with " + (btn.dataset.provider === "google" ? "Google" : "GitHub");
    btn.removeAttribute("aria-disabled"); btn.removeAttribute("aria-busy");
  }
});
// Which provider buttons to show. Off (and taking no space) unless the server
// says a provider is configured; a failed request leaves them off.
async function loadProviders() {
  let any = false;
  try {
    const on = await api("/api/auth/providers");
    for (const name of ["google", "github"]) { $("p-" + name).hidden = on[name] !== true; any = any || on[name] === true; }
  } catch (e) { /* password sign-in still works without them */ }
  $("providers").hidden = !any;
}

async function boot() {
  showView("boot");
  $("bootMsg").textContent = "Loading\u2026"; $("bootErrBox").hidden = true;
  const authError = takeAuthError();
  try {
    const r = await api("/api/auth/me");
    showApp(r.user);
    if (authError) toast(authError);
  } catch (e) {
    // No focus move on first load: the page has only just appeared.
    if (e.status === 401) return showSignedOut(authError, false);
    $("bootMsg").textContent = ""; $("bootErr").textContent = "Could not start. " + e.message; $("bootErrBox").hidden = false;
  }
}
$("bootRetry").addEventListener("click", boot);

(async function init() {
  companyRow();
  // The role list is public (it holds no user data), so it loads in either view.
  try {
    const {roles, topics} = await api("/api/roles");
    $("knownTopics").textContent = topics.join(", ");
    for (const r of roles) $("role").append(el("option", {value: r}, r));
    $("role").value = "sde-general";
  } catch (e) { setErr("profileErr", "Could not load role types. " + e.message); }
  loadProviders();
  boot();
})();
