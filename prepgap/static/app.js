"use strict";
// This file (and theme.js, app.css) is served from /static/ instead of sitting
// inline in the page: the server's Content-Security-Policy allows scripts only
// from our own origin, with no 'unsafe-inline'. Nothing here may use eval, a
// string passed to setTimeout, or style="" attributes. Sizes that come from data
// are set through the CSSOM (element.style.x = ...), which the policy allows.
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
const narrow = () => matchMedia("(max-width: 1180.98px)").matches;   // the setup forms sit below the report from here down
const phone = () => matchMedia("(max-width: 760.98px)").matches;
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
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 4500);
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

// ---- report model -----------------------------------------------------------
const CORE_WEIGHT = 4;   // same provisional line the server's zero-core insight uses
const SVG = "http://www.w3.org/2000/svg";
// s("circle", {cx: 1, class: "x"}, child...) -> SVG element. Geometry goes in
// SVG attributes and colour in classes: no style attribute is ever written.
function s(tag, attrs, ...kids) {
  const n = document.createElementNS(SVG, tag);
  for (const k in attrs || {}) if (attrs[k] != null) n.setAttribute(k, attrs[k]);
  for (const c of kids) if (c != null) n.append(c);
  return n;
}
function icon(name, cls) {
  return s("svg", {class: "icon " + (cls || ""), "aria-hidden": "true", focusable: "false"}, s("use", {href: "#i-" + name}));
}
const f1 = n => Math.round(n * 10) / 10;
const pct = (n, of) => of ? Math.round(100 * n / of) : 0;
// Coverage as a whole percent. It never rounds UP to 100: "100%" is only shown when the target is met.
const share = (n, of) => n >= of ? 100 : Math.min(99, Math.round(100 * n / Math.max(of, 1)));
const sum = (list, fn) => list.reduce((n, x) => n + fn(x), 0);
// Chart labels have little room: the long LeetCode names get a short form there.
// The full name is always in the tooltip, the accessible label and the table.
const SHORT = {"Depth-First Search": "DFS", "Breadth-First Search": "BFS", "Heap (Priority Queue)": "Heap", "Dynamic Programming": "Dynamic Prog.",
  "Topological Sort": "Topo. Sort", "Bit Manipulation": "Bit Manip.", "Divide and Conquer": "Divide & Conquer", "Minimum Spanning Tree": "Min. Span. Tree"};
const shortName = t => SHORT[t] || (t.length > 17 ? t.slice(0, 15).trimEnd() + "\u2026" : t);
// One row per goal topic, in the server's order (largest priority first).
// rank is that order; it names the spoke on small screens.
function topicRows(rep) {
  return rep.gaps.map((g, i) => ({topic: g.topic, short: shortName(g.topic), weight: g.weight, target: g.target, solved: g.solved, inPaste: g.in_paste,
    cov: Math.min(1, g.solved / g.target), left: Math.max(0, g.target - g.solved), past: Math.max(0, g.solved - g.target), priority: g.priority, rank: i + 1}));
}
function describe(r) {
  const lines = [r.left ? `${r.solved} / ${r.target} solved (${share(r.solved, r.target)}% of target)` : `${r.solved} / ${r.target} solved: target met`];
  if (!r.inPaste) lines.push("Not in the paste, counted as 0");
  else if (r.solved === 0) lines.push("In the paste with 0 solved");
  if (r.left) lines.push(`${r.left} left to target`);
  else if (r.past) lines.push(`${r.past} past the target`);
  lines.push(`Weight ${r.weight} \u00B7 priority ${r.priority.toFixed(2)}`);
  return lines;
}

// ---- charts: tooltip and keyboard -------------------------------------------
// One tooltip for every chart. It opens on hover, on keyboard focus and on tap;
// Escape closes it; the pointer can move onto it without it closing.
const tip = $("tip");
const tips = new WeakMap();
let tipFor = null, tipTimer = 0, tipFrame = 0;
// Writing the tooltip's text and measuring it happen in different frames: one layout per move, not two.
const queueTip = () => { if (!tipFrame) tipFrame = requestAnimationFrame(() => { tipFrame = 0; placeTip(); }); };
function placeTip() {
  if (!tipFor) return;
  const d = tips.get(tipFor), b = tipFor.getBoundingClientRect();
  // A hovered or tapped mark that has left the viewport takes its tooltip with it. A mark that holds
  // keyboard focus keeps it: the browser is still scrolling that mark into view, and this runs again on scroll.
  if ((b.bottom < 0 || b.top > innerHeight) && document.activeElement !== tipFor) return hideTip(null);
  const t = tip.getBoundingClientRect();
  let x, y;
  const a = d.anchor && d.anchor();
  if (a) {
    // Anchored marks (the spokes of the coverage map) say where their outer end is and which way is
    // "away from the chart": the tooltip sits beyond that point, so it never covers the chart's centre.
    const reach = Math.abs(a.ux) * t.width / 2 + Math.abs(a.uy) * t.height / 2 + 10;
    x = a.x + a.ux * reach - t.width / 2; y = a.y + a.uy * reach - t.height / 2;
  } else {
    x = b.left + b.width / 2 - t.width / 2; y = b.top - t.height - 10;
    if (y < 76) y = b.bottom + 10;
  }
  x = Math.max(8, Math.min(x, innerWidth - t.width - 8));
  y = Math.max(8, Math.min(y, innerHeight - t.height - 8));
  tip.style.transform = `translate(${Math.round(x)}px,${Math.round(y)}px)`;
  tip.style.visibility = "visible";
}
function showTip(node) {
  clearTimeout(tipTimer);
  const d = tips.get(node); if (!d) return;
  if (tipFor !== node) {
    if (tipFor) tipFor.classList.remove("hot");
    tipFor = node;
    tip.replaceChildren(el("b", null, d.title), ...d.lines.map(l => el("span", null, l)));
    if (tip.hidden) { tip.style.visibility = "hidden"; tip.hidden = false; }   // shown once it has been placed
    node.classList.add("hot");
  }
  queueTip();
}
function hideTip(node) {
  if (node && tipFor !== node) return node.classList.remove("hot");
  clearTimeout(tipTimer);
  if (tipFor) tipFor.classList.remove("hot");
  tip.hidden = true; tipFor = null;
}
const hideTipSoon = node => { clearTimeout(tipTimer); tipTimer = setTimeout(() => hideTip(node), 200); };
// A mark is one datum: it gets a name for assistive technology and the tooltip.
// `anchor` (optional) returns {x, y, ux, uy}: a viewport point and the unit direction the tooltip should take from it.
function mark(node, title, lines, anchor) {
  node.classList.add("mark");
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", title + ": " + lines.join("; "));
  tips.set(node, {title, lines, anchor});
  node.addEventListener("pointerenter", () => showTip(node));
  // A finger lifts straight after a tap: keep the tooltip until the next tap elsewhere.
  node.addEventListener("pointerleave", ev => { if (ev.pointerType === "mouse") hideTipSoon(node); });
  node.addEventListener("focus", () => showTip(node));
  node.addEventListener("blur", () => hideTip(node));
  return node;
}
// The tooltip itself can be pointed at (and read under magnification) without closing.
tip.addEventListener("pointerenter", () => clearTimeout(tipTimer));
tip.addEventListener("pointerleave", () => { if (tipFor && document.activeElement !== tipFor) hideTipSoon(tipFor); });
document.addEventListener("pointerdown", ev => { if (tipFor && !tipFor.contains(ev.target) && !tip.contains(ev.target)) hideTip(null); });
document.addEventListener("keydown", ev => { if (ev.key === "Escape" && tipFor) hideTip(null); });
addEventListener("scroll", () => { if (tipFor) queueTip(); }, {passive: true});
// One tab stop per chart; the arrow keys, Home and End walk its marks.
const roving = new WeakSet();
function rove(box) {
  const marks = () => [...box.querySelectorAll(".mark")];
  marks().forEach((m, i) => m.setAttribute("tabindex", i ? "-1" : "0"));
  if (roving.has(box)) return;
  roving.add(box);
  box.addEventListener("keydown", ev => {
    const all = marks(), i = all.indexOf(document.activeElement);
    if (i < 0) return;
    const j = {ArrowRight: (i + 1) % all.length, ArrowDown: (i + 1) % all.length, ArrowLeft: (i - 1 + all.length) % all.length,
      ArrowUp: (i - 1 + all.length) % all.length, Home: 0, End: all.length - 1}[ev.key];
    if (j === undefined) return;
    ev.preventDefault();
    all[i].setAttribute("tabindex", "-1"); all[j].setAttribute("tabindex", "0"); all[j].focus();
  });
}
// Redrawing a chart must not drop keyboard focus from the mark it was on.
function redraw(box, draw) {
  const i = [...box.querySelectorAll(".mark")].indexOf(document.activeElement);
  if (tipFor && box.contains(tipFor)) hideTip(null);
  draw();
  if (i >= 0) { const m = box.querySelectorAll(".mark")[i]; if (m) { m.setAttribute("tabindex", "0"); m.focus({preventScroll: true}); } }
}
function chartRole(svg, label) { svg.setAttribute("role", "group"); svg.setAttribute("aria-roledescription", "chart"); svg.setAttribute("aria-label", label); }
const textW = (str, px) => str.length * px * 0.54;   // a width estimate, good enough to keep labels apart

// ---- chart 1: coverage map --------------------------------------------------
// Radial bars. One spoke per goal topic, clockwise from the top in priority
// order. A spoke's length is solved / target, capped at the dashed target ring,
// so length is always proportional to coverage. A topic that is not in the
// paste is drawn as a different FORM (dashed hollow spoke with a diamond), not
// as an empty bar: it was counted as 0, not measured as 0.
// opt.plain draws the bare disc (sign-in example, empty state): no labels, no marks.
function drawRadar(svg, stage, rows, opt = {}) {
  const W = Math.round(stage.clientWidth);
  if (!W) return false;
  const N = rows.length, compact = !opt.plain && W < 560, lines = N <= 24 ? 2 : 1;
  let R, H, disc;
  if (opt.plain) { R = W / 2 - 16; H = W; disc = R + 12; }
  else if (compact) { R = Math.min(160, W / 2 - 30); H = 2 * R + 60; disc = R + 28; }
  else { R = Math.max(110, Math.min(210, (W - 300) / 2)); H = 2 * R + 180; disc = R + 14; }
  const cx = W / 2, cy = H / 2, r0 = R * 0.44, span = R - r0, hub = r0 - (compact ? 6 : 8);
  const bw = Math.max(3, Math.min(compact ? 9 : 14, 2 * Math.PI * r0 / Math.max(N, 1) * 0.55));
  svg.replaceChildren();
  stage.classList.toggle("compact", compact || !!opt.plain);
  stage.style.aspectRatio = `${W} / ${H}`;
  stage.style.setProperty("--disc", 200 * disc / W + "%");
  stage.style.setProperty("--hub", 200 * hub / W + "%");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  for (const f of [0.25, 0.5, 0.75]) svg.append(s("circle", {cx, cy, r: f1(r0 + span * f), class: "s-grid"}));
  svg.append(s("circle", {cx, cy, r: R, class: "s-ring"}));
  const step = 360 / Math.max(N, 1), rad = d => d * Math.PI / 180;
  rows.forEach((r, i) => {
    const a = (i + 0.5) * step, len = span * r.cov, x = cx - bw / 2, yb = cy - r0, q = Math.min(4, bw / 2);
    const g = s("g", {transform: `rotate(${f1(a)} ${cx} ${cy})`});
    const over = compact ? 22 : 18;
    g.append(s("rect", {x: f1(x - 5), y: f1(cy - R - over), width: f1(bw + 10), height: f1(span + over + 4), rx: 7, class: "halo"}));
    // Three different tracks: measured (plain), measured as 0 (outlined), not in the paste (dashed, hollow).
    const edge = !r.inPaste || r.solved === 0;
    g.append(s("rect", {x: f1(x + (edge ? 0.5 : 0)), y: f1(cy - R + (edge ? 0.5 : 0)), width: f1(bw - (edge ? 1 : 0)), height: f1(span - (edge ? 1 : 0)), rx: q, class: !r.inPaste ? "s-absent" : r.solved === 0 ? "s-zero" : "s-track"}));
    if (len > 0) {
      const yt = yb - len, qq = Math.min(q, len);
      g.append(s("path", {class: "s-solved spoke-fill", d: `M${f1(x)} ${f1(yb)}V${f1(yt + qq)}Q${f1(x)} ${f1(yt)} ${f1(x + qq)} ${f1(yt)}H${f1(x + bw - qq)}Q${f1(x + bw)} ${f1(yt)} ${f1(x + bw)} ${f1(yt + qq)}V${f1(yb)}Z`}));
    }
    if (!r.inPaste) { const d = Math.max(3, Math.min(5, bw * 0.42)), my = yb - d - 3; g.append(s("path", {class: "s-absent-mark", d: `M${cx} ${f1(my - d)}L${f1(cx + d * 0.8)} ${f1(my)}L${cx} ${f1(my + d)}L${f1(cx - d * 0.8)} ${f1(my)}Z`})); }
    if (r.left === 0) g.append(s("circle", {cx, cy: f1(cy - R - (compact || opt.plain ? 5 : 8)), r: compact || opt.plain ? 2.5 : 4, class: "s-met"}));
    if (opt.plain) return svg.append(g);
    g.append(s("rect", {x: f1(x - 5), y: f1(cy - R - over), width: f1(bw + 10), height: f1(span + over + 4), class: "hit"}));
    const sn = Math.sin(rad(a)), cs = Math.cos(rad(a));
    // The tooltip hangs off the spoke's outer end, pointing away from the hub.
    mark(g, r.topic, describe(r), () => { const b = svg.getBoundingClientRect(), k = b.width / W, ra = R + (compact ? 26 : 12); return {x: b.left + k * (cx + ra * sn), y: b.top + k * (cy - ra * cs), ux: sn, uy: -cs}; });
    svg.append(g);
    // Small screens: no room for names around the disc, so each spoke carries its rank number.
    if (compact) return svg.append(s("text", {x: f1(cx + (R + 18) * sn), y: f1(cy - (R + 18) * cs + 4), "text-anchor": "middle", class: "t-rank", "aria-hidden": "true"}, r.rank));
    if (N > 34 && r.left === 0) return;
    const rl = R + 27 + (Math.abs(cs) > 0.97 ? 18 : 0), lx = cx + rl * sn, ly = cy - rl * cs;
    const anchor = Math.abs(sn) < 0.05 ? "middle" : sn > 0 ? "start" : "end";
    const y1 = lines === 2 ? ly - 2 - cs * 12 : ly + 4;
    svg.append(s("text", {x: f1(lx), y: f1(y1), "text-anchor": anchor, class: r.priority > 0 ? "t-strong" : null, "aria-hidden": "true"}, r.short));
    if (lines === 2) svg.append(s("text", {x: f1(lx), y: f1(y1 + 14), "text-anchor": anchor, class: "t2", "aria-hidden": "true"}, `${r.solved} / ${r.target}` + (r.inPaste ? "" : " \u00B7 not in paste")));
  });
  if (!opt.plain) rove(svg);
  return compact;
}

// ---- chart 2: priority landscape --------------------------------------------
// Rows are weights (importance), columns are coverage, circle AREA is the
// problems left to the target (radius = K * sqrt(left), one K for the chart).
// Three zones: "Nothing solved" (circles lined up, position carries no value),
// "Partly covered" on a true 0-100% axis, and "Target met" as a plain list,
// because a met topic has nothing left to size a circle by.
function drawLandscape(svg, rows) {
  const W = Math.round(svg.getBoundingClientRect().width);
  if (!W) return;
  svg.replaceChildren();
  const compact = W < 600;
  const maxLeft = Math.max(1, ...rows.map(r => r.left));
  const K = Math.min(compact ? 4.4 : 5.6, (compact ? 22 : 30) / Math.sqrt(maxLeft));
  const rOf = n => K * Math.sqrt(n);
  const lanes = [5, 4, 3, 2, 1].map(w => {
    const mine = rows.filter(r => r.weight === w);
    return {w, empty: mine.filter(r => r.solved === 0).sort((a, b) => b.left - a.left || a.topic.localeCompare(b.topic)),
      part: mine.filter(r => r.solved > 0 && r.left > 0).sort((a, b) => a.cov - b.cov), met: mine.filter(r => r.left === 0)};
  });
  const label = r => r.short + (rOf(r.left) >= 13 ? "" : " \u00B7 " + r.left);
  const bubble = (r, x, y, side) => {
    const rr = rOf(r.left), g = s("g"), inside = rr >= 13, name = label(r);
    g.append(s("circle", {cx: f1(x), cy: f1(y), r: f1(rr + 5), class: "halo"}));
    g.append(s("circle", {cx: f1(x), cy: f1(y), r: f1(rr), class: r.inPaste ? "s-gap" : "s-gap-absent"}));
    if (inside) g.append(s("text", {x: f1(x), y: f1(y + 4), "text-anchor": "middle", class: "t-in" + (r.inPaste ? "" : " hollow"), "aria-hidden": "true"}, r.left));
    if (side === "below") g.append(s("text", {x: f1(x), y: f1(y + rr + 15), "text-anchor": "middle", "aria-hidden": "true"}, name));
    else if (side === "right") g.append(s("text", {x: f1(x + rr + 7), y: f1(y + 4), "aria-hidden": "true"}, name));
    else g.append(s("text", {x: f1(x - rr - 7), y: f1(y + 4), "text-anchor": "end", "aria-hidden": "true"}, name));
    g.append(s("circle", {cx: f1(x), cy: f1(y), r: f1(Math.max(rr + 5, 14)), class: "hit"}));
    return mark(g, r.topic, describe(r));
  };
  // "Nothing solved": circles in rows, largest first, wrapping at the zone's edge.
  // Returns the height used; draw(yTop) places the marks.
  const emptyBlock = (list, x0, x1) => {
    const rowsOut = []; let row = null, c = x0;
    for (const r of list) {
      const rr = rOf(r.left), w = Math.max(2 * rr, textW(label(r), 12.5));
      if (!row || (c + w > x1 && row.items.length)) { row = {items: [], rmax: 0}; rowsOut.push(row); c = x0; }
      row.items.push({r, x: c + w / 2}); row.rmax = Math.max(row.rmax, rr); c += w + 10;
    }
    const height = sum(rowsOut, o => 2 * o.rmax + 26);
    return {height, draw: yTop => { let y = yTop; for (const o of rowsOut) { for (const it of o.items) svg.append(bubble(it.r, it.x, y + o.rmax, "below")); y += 2 * o.rmax + 26; } }};
  };
  // "Partly covered": x is solved / target. Circles whose labels would collide move to a second line.
  const partBlock = (list, p0, p1, lo, hi) => {
    const subs = [];
    for (const r of list) {
      const rr = rOf(r.left), x = p0 + (p1 - p0) * r.cov, lw = textW(label(r), 12.5) + 7;
      let side = r.cov > 0.5 ? "left" : "right";
      if (side === "left" && x - rr - lw < lo) side = "right";
      if (side === "right" && x + rr + lw > hi) side = x - rr - lw >= lo ? "left" : "below";
      const a = side === "left" ? x - rr - lw : side === "below" ? x - Math.max(rr, lw / 2) : x - rr;
      const b = side === "right" ? x + rr + lw : side === "below" ? x + Math.max(rr, lw / 2) : x + rr;
      let sub = subs.find(o => o.items.every(it => b + 6 < it.a || a - 6 > it.b));
      if (!sub) { sub = {items: [], h: 0}; subs.push(sub); }
      sub.items.push({r, x, a, b, side}); sub.h = Math.max(sub.h, 2 * rr + (side === "below" ? 26 : 10), 30);
    }
    const height = sum(subs, o => o.h);
    return {height, draw: yTop => { let y = yTop; for (const o of subs) { for (const it of o.items) svg.append(bubble(it.r, it.x, y + (it.side === "below" ? rOf(it.r.left) + 4 : o.h / 2), it.side)); y += o.h; } }};
  };
  const metItem = (r, x, y) => {
    const g = s("g"), w = textW(r.short, 11.5) + 24;
    g.append(s("rect", {x: x - 4, y: y - 13, width: f1(w), height: 19, rx: 5, class: "halo"}));
    g.append(s("circle", {cx: x + 5, cy: y - 4, r: 5, class: "s-metdot"}));
    g.append(s("path", {d: `M${x + 2.6} ${y - 4}l1.8 1.8 3-3.4`, class: "s-check"}));
    g.append(s("text", {x: x + 16, y, class: "t2", "aria-hidden": "true"}, r.short));
    g.append(s("rect", {x: x - 4, y: y - 15, width: f1(w), height: 24, class: "hit"}));
    return mark(g, r.topic, describe(r));
  };
  const hasCore = lanes.some(L => L.w >= CORE_WEIGHT);
  let H;
  if (!compact) {
    // One coverage axis across the whole plot: a lane for exactly 0%, then a true scale to 100%,
    // then the met topics listed at the 100% line. The scale takes all the width the two ends leave.
    const metW = Math.max(0, ...rows.filter(r => r.left === 0).map(r => textW(r.short, 11.5) + 30));
    const gut = 84, E0 = gut, E1 = Math.round(gut + (W - gut) * 0.36), P0 = E1 + 34, P1 = Math.round(W - metW - 22), M0 = P1 + 22, top = 30;
    for (const L of lanes) {
      L.e = emptyBlock(L.empty, E0 + 14, E1 - 4); L.p = partBlock(L.part, P0, P1, E1 + 14, P1 - 4);
      L.pad = L.w === 5 && hasCore ? 22 : 0;          // room for the zone's own label
      L.h = Math.max(L.e.height + L.pad, L.p.height, L.met.length * 20, L.empty.length + L.part.length + L.met.length ? 48 : 34) + 18;
    }
    const total = sum(lanes, L => L.h);
    H = top + total + 28;
    svg.append(s("text", {x: E0 + 12, y: 19, class: "t-head"}, "Nothing solved"));
    svg.append(s("text", {x: P0, y: 19, class: "t-head"}, "Partly covered (solved \u00F7 target) \u2192"));
    svg.append(s("text", {x: M0 - 6, y: 19, class: "t-head"}, "Target met"));
    const coreH = sum(lanes.filter(L => L.w >= CORE_WEIGHT), L => L.h);
    svg.append(s("rect", {x: E0 + 3, y: top + 3, width: E1 - E0 - 2, height: coreH - 6, rx: 10, class: "s-zone"}));
    svg.append(s("text", {x: E0 + 14, y: top + 19, class: "t-head"}, "Important and empty"));
    svg.append(s("path", {d: `M${E1 + 10} ${top}V${top + total}`, class: "s-grid"}));
    svg.append(s("text", {x: f1((E0 + E1) / 2 + 6), y: H - 9, "text-anchor": "middle", class: "t2"}, "0%"));
    for (const f of [0.25, 0.5, 0.75, 1]) {
      const x = f1(P0 + (P1 - P0) * f);
      // The 100% line is the target: the same dashed stroke as the target ring of the coverage map.
      svg.append(s("path", {d: `M${x} ${top}V${top + total}`, class: f === 1 ? "s-ring" : "s-grid"}));
      svg.append(s("text", {x, y: H - 9, "text-anchor": "middle", class: "t2"}, Math.round(f * 100) + "%"));
    }
    let y = top;
    lanes.forEach((L, i) => {
      const mid = y + L.h / 2;
      if (i) svg.append(s("path", {d: `M0 ${y}H${W}`, class: "s-grid"}));
      svg.append(s("text", {x: 10, y: mid + (i === 0 || i === 4 ? -3 : 4), class: "t-strong"}, "Weight " + L.w));
      if (i === 0) svg.append(s("text", {x: 10, y: mid + 13, class: "t2"}, "highest"));
      if (i === 4) svg.append(s("text", {x: 10, y: mid + 13, class: "t2"}, "lowest"));
      L.e.draw(y + L.pad + (L.h - L.pad - L.e.height) / 2 + 4);
      L.p.draw(y + (L.h - L.p.height) / 2);
      L.met.forEach((r, j) => svg.append(metItem(r, M0 - 6, f1(mid + 4 + (j - (L.met.length - 1) / 2) * 20))));
      y += L.h;
    });
  } else {
    const P0 = 24, P1 = W - 24;
    let y = 0;
    lanes.forEach((L, i) => {
      const y0 = y, core = L.w >= CORE_WEIGHT;
      if (i) svg.append(s("path", {d: `M0 ${y0}H${W}`, class: "s-grid"}));
      svg.append(s("text", {x: 8, y: y0 + 20, class: "t-strong"}, "Weight " + L.w + (i === 0 ? " \u00B7 highest" : i === 4 ? " \u00B7 lowest" : "")));
      y += 30;
      if (L.empty.length) {
        const e = emptyBlock(L.empty, 14, W - 12);
        if (core) svg.append(s("rect", {x: 3, y, width: W - 6, height: e.height + 26, rx: 10, class: "s-zone"}));
        svg.append(s("text", {x: 12, y: y + 16, class: "t-head"}, core ? "Important and empty" : "Nothing solved"));
        e.draw(y + 26); y += e.height + 32;
      }
      if (L.part.length) {
        const p = partBlock(L.part, P0, P1, 4, W - 4);
        svg.append(s("text", {x: 12, y: y + 12, class: "t-head"}, "Partly covered"));
        y += 18;
        for (const f of [0, 0.5, 1]) { const x = f1(P0 + (P1 - P0) * f); svg.append(s("path", {d: `M${x} ${y}V${y + p.height}`, class: "s-grid"})); svg.append(s("text", {x, y: y + p.height + 14, "text-anchor": "middle", class: "t2"}, Math.round(f * 100) + "%")); }
        p.draw(y); y += p.height + 24;
      }
      if (L.met.length) {
        let x = 12; y += 14;
        for (const r of L.met) { const w = textW(r.short, 11.5) + 32; if (x + w > W - 4 && x > 12) { x = 12; y += 24; } svg.append(metItem(r, x, y)); x += w; }
        y += 12;
      }
      if (!L.empty.length && !L.part.length && !L.met.length) { svg.append(s("text", {x: W - 8, y: y0 + 20, "text-anchor": "end", class: "t2"}, "no topics")); }
      y += 6;
    });
    H = y;
  }
  svg.setAttribute("viewBox", `0 0 ${W} ${Math.ceil(H)}`);
  const worst = rows.filter(r => r.weight >= CORE_WEIGHT && r.solved === 0).map(r => `${r.topic} (${r.left} left)`);
  chartRole(svg, "Priority landscape: goal topics by weight and coverage; circle area is the problems left to the target. "
    + (worst.length ? `Important and empty, weight ${CORE_WEIGHT} or more with nothing solved: ${worst.join(", ")}. ` : `No topic of weight ${CORE_WEIGHT} or more is empty. `)
    + "Arrow keys move between topics; the full data is in the Topics table.");
  rove(svg);
  // The size key uses the same K, so it is to scale with the chart above it.
  const key = $("sizeKey"), sizes = maxLeft >= 25 ? [5, 15, 25] : maxLeft >= 10 ? [2, 5, 10] : [1, 3, 5];
  let x = 1; const tall = 2 * rOf(sizes[2]) + 2;
  key.replaceChildren();
  for (const n of sizes) { const r = rOf(n); key.append(s("circle", {cx: f1(x + r), cy: f1(tall - 1 - r), r: f1(r), class: "s-gap"})); x += 2 * r + 3; }
  key.setAttribute("viewBox", `0 0 ${Math.ceil(x)} ${Math.ceil(tall)}`); key.setAttribute("width", Math.ceil(x)); key.setAttribute("height", Math.ceil(tall));
  $("sizeKeyText").textContent = `Circle area = problems left: ${sizes.join(", ")}.`;
}

// ---- chart 3: difficulty mix ------------------------------------------------
// A half ring read from the left: Hard, then Medium, in two brass steps, then
// Easy as the neutral remainder. So the brass sweep IS the Medium + Hard share
// in the centre, and it can be compared with the dashed 50% line at the top.
// Each sweep is proportional to its count; 2px gaps; every arc is named on the chart.
function drawDial(d) {
  const total = d ? d.Easy + d.Medium + d.Hard : 0, has = total > 0;
  for (const id of ["dialBox", "dialKeys", "mixCue"]) $(id).hidden = !has;
  $("mixEmpty").hidden = has;
  const svg = $("dial"); svg.replaceChildren(); $("dialKeys").replaceChildren();
  if (!has) return;
  // Drawn at the box's real width (the viewBox is in screen pixels), so the labels never shrink with the chart.
  const W = Math.max(240, Math.min(420, Math.round($("dialBox").clientWidth) || 380));
  const ro = Math.round(Math.min(132, W / 2 - 68)), ri = Math.round(ro * 0.8), cx = W / 2, cy = ro + 44, H = cy + 26, rm = (ro + ri) / 2, share = pct(d.Medium + d.Hard, total);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  $("dialBox").style.aspectRatio = `${W} / ${H}`;
  const centre = $("dialBox").querySelector(".dial-centre");
  centre.style.bottom = (100 * 24 / H).toFixed(2) + "%";
  centre.style.setProperty("--num", Math.round(Math.min(44, ri * 0.44)) + "px");
  $("mixSub").hidden = ri < 72;
  chartRole(svg, `Difficulty mix of ${total} solved problems: Easy ${d.Easy}, Medium ${d.Medium}, Hard ${d.Hard}. Medium plus Hard is ${share}%, ${share < 50 ? "below" : "at or above"} the provisional 50% line.`);
  $("mixPct").textContent = share; $("mixSub").textContent = `${d.Medium + d.Hard} of ${total}`;
  $("mixCue").textContent = `The brass sweep from the left is Medium + Hard. It ${share < 50 ? "stops short of" : "reaches"} the dashed 50% line, the provisional line the insight uses. Easy is the grey remainder.`;
  const pt = (r, t) => f1(cx - r * Math.cos(t)) + " " + f1(cy - r * Math.sin(t));     // t = 0 at the left end, PI at the right
  const band = (r0, r1, a0, a1) => `M${pt(r1, a0)}A${r1} ${r1} 0 0 1 ${pt(r1, a1)}L${pt(r0, a1)}A${r0} ${r0} 0 0 0 ${pt(r0, a0)}Z`;
  const parts = [["Hard", "hard"], ["Medium", "med"], ["Easy", "easy"]].filter(([name]) => d[name] > 0);
  const pad = 1 / rm;                                                                 // 1px each side of a join = a 2px gap
  // The gaps are taken off the whole arc first, so the sweeps stay exactly proportional to the counts.
  const usable = Math.PI - (parts.length - 1) * 2 * pad;
  let acc = 0, lastLeftY = Infinity;
  const groups = parts.map(([name, cls], i) => {
    const a0 = usable * acc / total + i * 2 * pad; acc += d[name];
    const a1 = usable * acc / total + i * 2 * pad, mid = (a0 + a1) / 2;
    const g = s("g");
    g.append(s("path", {class: "halo", d: band(ri - 5, ro + 5, Math.max(0, a0 - 5 / rm), Math.min(Math.PI, a1 + 5 / rm))}));
    g.append(s("path", {class: "seg-" + cls, d: band(ri, ro, a0, a1)}));
    // Direct label outside the arc, with a short leader; a label never sits on the 50% mark or on another label.
    let lx = cx - (ro + 14) * Math.cos(mid), ly = cy - (ro + 14) * Math.sin(mid) + 4;
    if (Math.abs(lx - cx) < 46 && ly < cy - ro + 30) lx = cx + (lx < cx ? -46 : 46);
    if (lx < cx) { ly = Math.min(ly, lastLeftY - 15); lastLeftY = ly; }
    ly = Math.min(ly, cy + 2);
    g.append(s("path", {class: "s-lead", d: `M${pt(ro + 2, mid)}L${pt(ro + 8, mid)}`}));
    g.append(s("text", {x: f1(lx), y: f1(ly), "text-anchor": lx < cx - 20 ? "end" : lx > cx + 20 ? "start" : "middle", "aria-hidden": "true"},
      s("tspan", {class: "t-strong"}, name), " " + d[name]));
    // The pointer target is at least 26px along the arc, however thin the slice.
    const half = Math.max((a1 - a0) / 2, 13 / rm);
    g.append(s("path", {class: "hit", d: band(ri - 8, ro + 8, Math.max(0, mid - half), Math.min(Math.PI, mid + half))}));
    return mark(g, name, [`${d[name]} of ${total} solved`, `${pct(d[name], total)}% of the mix`]);
  });
  // Easy is drawn first and Hard last, so the thinnest slice keeps its pointer target on top.
  for (const g of [...groups].reverse()) svg.append(g);
  svg.append(s("path", {d: `M${cx} ${cy - ro - 7}V${cy - ri + 7}`, class: "s-ring"}));
  svg.append(s("text", {x: cx, y: cy - ro - 13, "text-anchor": "middle", class: "t2", "aria-hidden": "true"}, "50%"));
  rove(svg);
  for (const [name, cls] of [["Hard", "hard"], ["Medium", "med"], ["Easy", "easy"]])
    $("dialKeys").append(el("li", null, el("i", {class: "k-" + cls, "aria-hidden": "true"}), el("span", null, name), el("b", null, String(d[name])), el("span", {class: "pc"}, pct(d[name], total) + "%")));
}

// ---- chart 4: where the effort went -----------------------------------------
// Every tag-count in the paste, split three ways: toward a target, past a
// target that is already met, and on topics the goal does not ask for.
// These are TAG-counts (a problem carries several tags), and say so.
function drawEffort(rows, off) {
  const toward = sum(rows, r => Math.min(r.solved, r.target)), past = sum(rows, r => r.past), outside = sum(off, o => o.solved), total = toward + past + outside;
  const parts = [["toward", "Toward a target", toward], ["past", "Past a target already met", past], ["off", "Outside the goal", outside]];
  const split = $("split"); split.replaceChildren(); $("splitKeys").replaceChildren();
  split.setAttribute("role", "group"); split.setAttribute("aria-roledescription", "chart");
  split.setAttribute("aria-label", `${total} tag-counts in your paste: ` + parts.map(([, name, v]) => `${v} ${name.toLowerCase()} (${pct(v, total)}%)`).join(", ") + ".");
  for (const [cls, name, v] of parts) {
    if (v > 0) { const seg = el("div", {class: cls}); seg.style.flex = `${v} 1 0px`; split.append(mark(seg, name, [`${v} of ${total} tag-counts`, `${pct(v, total)}%`])); }
    $("splitKeys").append(el("li", {class: cls}, el("i", {"aria-hidden": "true"}), el("span", null, name), el("b", null, String(v)), el("span", {class: "pc"}, pct(v, total) + "%")));
  }
  rove(split);
  // Two ranked lists on ONE scale, so a bar in one can be compared with a bar in the other.
  const fold = (list, n) => { const top = list.slice(0, n), rest = list.slice(n); return rest.length > 1 ? [...top, [`${rest.length} others`, sum(rest, x => x[1]), true]] : [...top, ...rest]; };
  const pastRows = fold(rows.filter(r => r.past > 0).sort((a, b) => b.past - a.past).map(r => [r.topic, r.past]), 4);
  const offRows = fold(off.map(o => [o.topic, o.solved]), 4);
  const max = Math.max(1, ...pastRows.map(x => x[1]), ...offRows.map(x => x[1]));
  const fill = (box, list, sign, none) => {
    box.replaceChildren();
    if (!list.length) return box.append(el("li", {class: "none"}, none));
    for (const [name, v, other] of list) {
      const bar = el("i", {"aria-hidden": "true"});
      bar.style.width = `calc((100% - 3.4rem) * ${(v / max).toFixed(4)})`;
      box.append(el("li", {class: other ? "other" : null, title: name}, el("span", null, name), el("span", {class: "bar"}, bar, el("b", null, sign + v))));
    }
  };
  fill($("pastList"), pastRows, "+", "No topic is past its target.");
  fill($("offList"), offRows, "", "Nothing in the paste is outside the goal.");
}

// ---- headline, summary, insights --------------------------------------------
function figure(label, value, sub, cls) {
  return el("div", {class: "fig"}, el("dt", null, label),
    el("dd", {class: "val " + (cls || "")}, value, label === "Medium + Hard" ? el("span", {class: "sr"}, " of solved problems") : null), sub ? el("dd", {class: "sub"}, sub) : null);
}
function renderSummary(rep, rows) {
  // The page opens with the finding, in words, before any chart.
  const N = rows.length, zero = rows.filter(r => r.solved === 0).length, short = rows.filter(r => r.left > 0).length;
  $("finding").textContent = zero ? `${zero} of ${N} goal topics ${zero === 1 ? "has" : "have"} nothing counted yet.`
    : short ? `${short} of ${N} goal topics ${short === 1 ? "is" : "are"} still short of target.` : `Every target in this goal is met.`;
  const covered = sum(rows, r => Math.min(r.solved, r.target)), target = sum(rows, r => r.target);
  $("covPct").textContent = share(covered, target);
  $("covSub").textContent = `${covered} of ${target}`;
  const box = $("summary"); box.replaceChildren();
  const d = rep.difficulty, total = d ? d.Easy + d.Medium + d.Hard : 0;
  if (d && total) {
    box.append(figure("Problems solved", String(total), "From the counts you entered"),
      figure("Medium + Hard", pct(d.Medium + d.Hard, total) + "%", `${d.Medium + d.Hard} of ${total} solved`));
  } else {
    box.append(figure("Problems solved", "\u2013", "Add difficulty counts to see this", "none"),
      figure("Medium + Hard", "\u2013", "Needs difficulty counts", "none"));
  }
  const core = rows.filter(r => r.weight >= CORE_WEIGHT && r.solved === 0);
  const missing = core.filter(r => !r.inPaste).length;
  box.append(figure("Core topics at zero", String(core.length),
    core.length ? (missing ? `Weight ${CORE_WEIGHT}+; ${missing} not in your paste` : `Weight ${CORE_WEIGHT}+ with 0 solved`) : `No weight ${CORE_WEIGHT}+ topic is at 0`));
  const top = rows.find(r => r.priority > 0);
  // Two unbreakable halves, so a narrow figure wraps between them and never mid-phrase.
  const topSub = top && el("span", null, el("span", null, `${top.solved} / ${top.target} solved`), " ", el("span", null, `\u00B7 priority ${top.priority.toFixed(2)}`));
  box.append(top ? figure("Top gap", top.topic, topSub, "text")
    : figure("Top gap", "None", "Every target in this goal is met", "text none"));
}

const SEVERITY = {high: "High", medium: "Medium", info: "Note"};
function renderInsights(rep) {
  const box = $("insights"); box.replaceChildren();
  const item = (cls, kind, word, text) => el("li", {class: cls, "data-kind": kind},
    el("span", {class: "sev"}, icon(cls === "high" ? "high" : cls === "medium" ? "medium" : "info"), word), el("p", null, text));
  if (!rep.insights.length) return box.append(item("info", null, "Note", "No rule was triggered by the current data."));
  for (const i of rep.insights) {
    // The thin-data caveat qualifies everything after it: styled as a caveat, not as a finding.
    const caveat = i.kind === "thin-data";
    box.append(item(caveat ? "caveat" : i.severity, i.kind, caveat ? "Caveat" : (SEVERITY[i.severity] || i.severity), i.text));
  }
}

// ---- chart 5: the topics table ----------------------------------------------
// The accessible, sortable detail behind every chart: a real table with the
// numerals. The bar repeats solved / target as a shape.
let sortKey = "priority", sortDir = "descending";
function renderGaps(rep, rows) {
  const miss = rep.missing_goal_topics || [];
  const note = $("gapsNote"); note.replaceChildren(); note.hidden = !miss.length;
  if (miss.length) note.append(
    s("svg", {viewBox: "0 0 28 14", width: 28, height: 14, "aria-hidden": "true", focusable: "false"}, s("rect", {x: 8.5, y: 4.5, width: 18, height: 5, rx: 2.5, class: "s-absent"}), s("path", {d: "M4.5 3 8 7 4.5 11 1 7Z", class: "s-absent-mark"})),
    el("span", null, `${plural(miss.length, "goal topic is", "goal topics are")} not in your paste and counted as 0. The Skills panel hides topics behind "Show more": expand it and paste again if you have solved any.`));
  $("topicsNote").textContent = `Solved against target for ${rows.length === 1 ? "the one goal topic" : `all ${rows.length} goal topics`}. Sort by any column.`;
  const sorted = [...rows].sort((a, b) => {
    const d = sortKey === "topic" ? a.topic.localeCompare(b.topic) : sortKey === "cov" ? a.solved / a.target - b.solved / b.target : a[sortKey] - b[sortKey];
    return (sortDir === "ascending" ? d : -d) || a.rank - b.rank;
  });
  $("gaps").replaceChildren(...sorted.map(r => {
    const meter = el("span", {class: "meter" + (!r.inPaste ? " missing" : r.solved === 0 ? " zero" : ""), "aria-hidden": "true"});
    if (r.solved > 0) { const fill = el("i"); fill.style.width = (100 * r.cov).toFixed(1) + "%"; meter.append(fill); }
    // A topic missing from the paste was not measured as 0: say so in words and draw a dashed, empty track.
    const state = !r.inPaste ? el("span", {class: "state"}, icon("absent"), "not in paste")
      : r.left === 0 ? el("span", {class: "state"}, "target met") : el("span", {class: "state"}, share(r.solved, r.target) + "% of target");
    const dots = el("span", {class: "dots", "aria-hidden": "true"}, ...[1, 2, 3, 4, 5].map(n => el("i", {class: n <= r.weight ? "on" : ""})));
    // Explicit roles: the narrow layout sets display:grid on rows, which would
    // otherwise strip the table semantics in some browsers.
    return el("tr", {role: "row"},
      el("th", {scope: "row", role: "rowheader"}, el("span", {class: "rank", "aria-hidden": "true"}, r.rank), ext(topicUrl(rep, r.topic), r.topic)),
      el("td", {class: "bar", role: "cell"}, el("span", {class: "covbar"}, meter, state)),
      el("td", {class: "nums r num", role: "cell"}, el("b", null, String(r.solved)), el("span", null, ` / ${r.target}`)),
      el("td", {class: "left r num", role: "cell", "data-label": r.left ? "Left" : null}, r.left ? el("b", null, String(r.left)) : el("span", {class: "note"}, r.past ? `+${r.past} past` : "0"), el("span", {class: "sr"}, r.left ? " left to target" : " left")),
      el("td", {class: "w num", role: "cell", "data-label": "Weight"}, dots, `${r.weight}`, el("span", {class: "sr"}, " of 5")),
      el("td", {class: "prio r num" + (r.priority ? "" : " zero"), role: "cell", "data-label": "Priority"}, r.priority.toFixed(2)));
  }));
}
// Sorting has two faces on one state: the column headings (wide screens) and one "Sort by" control (phones).
// First choice of a key: largest first for numbers, A to Z for names; choosing it again flips the direction.
const firstDir = key => key === "topic" ? "ascending" : "descending";
function setSort(key, dir, say) {
  sortKey = key; sortDir = dir;
  for (const b of document.querySelectorAll("#topicTable thead button")) b.closest("th").setAttribute("aria-sort", b.dataset.key === key ? dir : "none");
  $("sortBy").value = key;
  $("sortDir").textContent = key === "topic" ? (dir === "ascending" ? "A to Z" : "Z to A") : (dir === "descending" ? "Largest first" : "Smallest first");
  if (view) renderGaps(view.rep, view.rows);
  if (say) $("sortMsg").textContent = `Sorted by ${$("sortBy").selectedOptions[0].textContent.toLowerCase()}, ${dir}.`;
}
const flip = dir => dir === "ascending" ? "descending" : "ascending";
for (const b of document.querySelectorAll("#topicTable thead button")) b.addEventListener("click", () =>
  setSort(b.dataset.key, sortKey === b.dataset.key ? flip(sortDir) : firstDir(b.dataset.key), true));
$("sortBy").addEventListener("change", () => setSort($("sortBy").value, firstDir($("sortBy").value), true));
$("sortDir").addEventListener("click", () => setSort(sortKey, flip(sortDir), true));
// The gap rows carry no URL; practice entries do. For other topics build the
// same LeetCode tag URL the server does (report.leetcode_topic_url).
function topicUrl(rep, topic) {
  const p = rep.practice.find(x => x.topic === topic);
  return p ? p.topic_url : "https://leetcode.com/tag/" + encodeURIComponent(topic.toLowerCase().replace(/[()]/g, "").replace(/ /g, "-")) + "/";
}

// ---- chart 6: practice progress ---------------------------------------------
// One tab per practice topic. Its ring is that topic's coverage in the paste
// (arc = solved / target, the number = problems left), so the six differ before
// any practice exists. Under it, one glyph pair per listed problem: its status
// (to do, attempting) and its hint ladder (hints revealed, of three). Problems
// marked solved here leave the list (the server sends the next pick), so they
// are a count beside the glyphs, never an extra arc.
let openTopic = null;
function ringSvg(g) {
  const R = 21, C = 2 * Math.PI * R, cov = Math.min(1, g.solved / g.target), edge = "r-edge" + (g.in_paste ? "" : " absent");
  const svg = s("svg", {class: "ring", viewBox: "0 0 52 52", "aria-hidden": "true", focusable: "false"},
    s("circle", {cx: 26, cy: 26, r: R, class: "r-band"}), s("circle", {cx: 26, cy: 26, r: R + 3, class: edge}), s("circle", {cx: 26, cy: 26, r: R - 3, class: edge}));
  if (cov > 0) svg.append(s("circle", {cx: 26, cy: 26, r: R, class: "r-on", transform: "rotate(-90 26 26)", "stroke-dasharray": `${f1(C * cov)} ${f1(C)}`}));
  svg.append(s("text", {x: 26, y: 32, "text-anchor": "middle"}, Math.max(0, g.target - g.solved)));
  return svg;
}
function statusSvg(state) {
  const svg = s("svg", {viewBox: "0 0 14 14", width: 14, height: 14, "aria-hidden": "true", focusable: "false"});
  if (state === "solved") svg.append(s("circle", {cx: 7, cy: 7, r: 6, class: "st-done"}), s("path", {d: "m4.2 7.2 2 2 3.6-4.2", class: "st-tick"}));
  else { if (state === "attempting") svg.append(s("path", {d: "M7 2a5 5 0 0 0 0 10Z", class: "st-half"})); svg.append(s("circle", {cx: 7, cy: 7, r: 5, class: "st-dot"})); }
  return svg;
}
function rungSvg(level) {
  return s("svg", {class: "rungs", viewBox: "0 0 20 14", "aria-hidden": "true", focusable: "false"},
    ...[[1, 9, 4], [7.5, 5, 8], [14, 1, 12]].map(([x, y, h], i) => s("rect", {x, y: y + 0.5, width: 5, height: h, rx: 1, class: i < level ? "s-rung on" : "s-rung"})));
}
function drawRings(rep) {
  const box = $("rings"), had = box.contains(document.activeElement);
  box.replaceChildren();
  box.hidden = !rep.practice.length; $("ringKey").hidden = !rep.practice.length;
  rep.practice.forEach((t, i) => {
    const g = rep.gaps.find(x => x.topic === t.topic), on = t.topic === openTopic, left = Math.max(0, g.target - g.solved);
    const trying = t.problems.filter(p => p.status === "attempting").length, todo = t.problems.length - trying;
    const words = [trying ? `${trying} attempting` : null, todo ? `${todo} to do` : null, t.solved_here_count ? `${t.solved_here_count} solved here` : null].filter(Boolean).join(", ") || "no problems listed";
    const tab = el("button", {class: "ptab", type: "button", role: "tab", id: `ptab-${i}`, "aria-selected": String(on), "aria-controls": "practicePanel", tabindex: on ? "0" : "-1", "data-topic": t.topic},
      ringSvg(g),
      el("span", null, el("span", {class: "name"}, t.topic), el("span", {class: "sub"}, `${g.solved} / ${g.target} solved`),
        el("span", {class: "sr"}, `, ${left} left to target${g.in_paste ? "" : ", not in the paste"}. Problems: ${words}.`
          + (t.problems.length ? ` Hints revealed: ${t.problems.map(p => `${p.max_hint} of 3`).join(", ")}.` : ""))),
      el("span", {class: "picks", "aria-hidden": "true"}, ...t.problems.map(p => el("span", {class: "pick"}, statusSvg(p.status), rungSvg(p.max_hint))),
        t.solved_here_count ? el("span", {class: "here"}, statusSvg("solved"), `${t.solved_here_count} solved here`) : null));
    tab.addEventListener("click", () => openGroup(t.topic));
    box.append(tab);
  });
  if (had) { const now = box.querySelector('[aria-selected="true"]'); if (now) now.focus({preventScroll: true}); }
}
// Tabs as in the ARIA authoring practices: one tab stop, arrow keys move and select.
$("rings").addEventListener("keydown", ev => {
  const all = [...$("rings").children], i = all.indexOf(document.activeElement);
  if (i < 0) return;
  const j = {ArrowRight: (i + 1) % all.length, ArrowDown: (i + 1) % all.length, ArrowLeft: (i - 1 + all.length) % all.length, ArrowUp: (i - 1 + all.length) % all.length, Home: 0, End: all.length - 1}[ev.key];
  if (j === undefined) return;
  ev.preventDefault();
  openGroup(all[j].dataset.topic); all[j].focus();
});
function openGroup(topic) {
  if (!view || topic === openTopic) return;
  openTopic = topic;
  for (const tab of $("rings").children) { const on = tab.dataset.topic === topic; tab.setAttribute("aria-selected", String(on)); tab.tabIndex = on ? 0 : -1; }
  renderGroup(view.rep);
}

const STATUS = [["todo", "To do"], ["attempting", "Attempting"], ["solved", "Solved"]];
const HINT_NAMES = ["Nudge", "Approach", "Key step"];
const BARS = {Easy: 1, Medium: 2, Hard: 3};
function problemNode(p) {
  const hints = el("ol", {class: "hints", "aria-live": "polite", "aria-label": "Revealed hints for " + p.title});
  const addHint = (n, text) => hints.appendChild(el("li", {tabindex: "-1"}, el("b", null, `${n}. ${HINT_NAMES[n - 1]}`), el("span", null, text)));
  p.hints.forEach((h, i) => addHint(i + 1, h));
  let shown = p.max_hint;
  let current = p.status;   // the status the server holds; what a failed change rolls back to
  let pending = false;
  const steps = [1, 2, 3].map(() => el("i"));
  const count = el("span", {class: "h-count"});
  const info = el("p", {class: "err ladder-msg", role: "alert"});
  const btn = el("button", {class: "btn quiet sm", type: "button", id: `hint-${p.slug}`});
  // The button is never disabled (that would throw keyboard focus back to the
  // top of the page): while a request runs and once all three hints are shown
  // it is aria-disabled and ignores activation.
  const refresh = () => {
    steps.forEach((st, i) => st.classList.toggle("on", i < shown));
    count.textContent = `${shown} of 3 hints`;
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
      // Keep the drawn progress in step without reloading the report.
      p.max_hint = shown; p.status = current;
      if (view) drawRings(view.rep);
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
  const bars = [...Array(BARS[p.difficulty] || 0)].map(() => el("i", {"aria-hidden": "true"}));
  return el("li", {class: "prob"},
    el("div", {class: "prob-title"}, ext(p.url, p.title, true), el("span", {class: "pill " + p.difficulty}, ...bars, p.difficulty)),
    seg, el("div", {class: "ladder"}, el("span", {class: "steps", "aria-hidden": "true"}, ...steps), count, btn),
    info, hints);
}
// The one open panel: the selected topic's problems.
function renderGroup(rep) {
  const box = $("practice"), panel = $("practicePanel"); box.replaceChildren();
  const i = rep.practice.findIndex(t => t.topic === openTopic), t = rep.practice[i];
  if (!t) {
    panel.removeAttribute("role"); panel.removeAttribute("aria-labelledby");
    // Every target met means there is no gap to list (not "six gaps of 0").
    return box.append(el("p", {class: "plain mb-2"}, "Every target in this goal is met, so no topic is listed. Raise the goal (longer timeline, company topics) to see more."));
  }
  panel.setAttribute("role", "tabpanel"); panel.setAttribute("aria-labelledby", `ptab-${i}`);
  const g = rep.gaps.find(x => x.topic === t.topic);
  box.append(el("div", {class: "group-head"}, el("h3", null, t.topic),
    el("span", {class: "meta num"}, `${g.solved} / ${g.target} solved \u00B7 weight ${g.weight}` + (g.in_paste ? "" : " \u00B7 not in the paste")),
    el("a", {href: t.topic_url, target: "_blank", rel: "noopener noreferrer"}, el("span", {class: "sr"}, `${t.topic}: `),
      "All on LeetCode", icon("ext", "sm"), el("span", {class: "sr"}, " (opens in new tab)"))));
  if (!t.problems.length) box.append(el("p", {class: "plain pt-3 mb-2"}, "No curated problems for this topic yet. Use the topic link."));
  else box.append(el("ul", null, ...t.problems.map(problemNode)));
  if (t.also_counts_toward.length) box.append(el("p", {class: "also"}, `Usually also counts toward ${t.also_counts_toward.join(", ")}.`));
}
function renderPractice(rep) {
  if (!rep.practice.some(t => t.topic === openTopic)) openTopic = rep.practice.length ? rep.practice[0].topic : null;
  drawRings(rep); renderGroup(rep);
  // Solved problems are kept in a quiet list under the panel, so a mis-click can be undone.
  const n = rep.solved_here.length;
  $("solvedBox").hidden = !n;
  $("solvedSum").textContent = `Marked solved here (${n})`;
  $("solvedList").replaceChildren(...rep.solved_here.map(problemNode));
}

// ---- drawing the report -----------------------------------------------------
// `view` is the report on screen: the server's reply and the rows made from it.
// The two charts that depend on their box's width are redrawn when it changes.
let view = null, fresh = false;
setSort("priority", "descending");
function drawCoverage() {
  if (!view) return;
  redraw($("radar"), () => {
    const rows = view.rows, svg = $("radar");
    const compact = drawRadar(svg, $("radarStage"), rows);
    const covered = sum(rows, r => Math.min(r.solved, r.target)), target = sum(rows, r => r.target);
    const absent = rows.filter(r => !r.inPaste), met = rows.filter(r => r.left === 0).length, top = rows.find(r => r.priority > 0);
    chartRole(svg, `Coverage map: ${covered} of ${target} target problems covered (${share(covered, target)}%) across ${plural(rows.length, "goal topic", "goal topics")}. `
      + `${met} at target, ${absent.length} not in the paste and counted as 0. ${top ? `Largest gap: ${top.topic}. ` : ""}Arrow keys move between topics; the full data is in the Topics table.`);
    svg.classList.toggle("fresh", fresh);
    // Small screens number the spokes instead of naming them: say so, and name the missing ones right under the disc.
    $("appView").classList.toggle("compact-radar", compact);
    // Small screens number the spokes instead of naming them, and the key under the disc names all of them.
    const key = $("spokeKey"); key.replaceChildren(); key.hidden = !compact;
    $("spokeKeyNote").hidden = !compact || !absent.length;
    if (compact) {
      $("radarNote").textContent = "One numbered spoke per goal topic, largest priority first, clockwise from the top. Spoke length is solved \u00F7 target; the dashed ring is the target. Tap a spoke for its numbers.";
      key.style.gridTemplateRows = `repeat(${Math.ceil(rows.length / 2)}, auto)`;
      for (const r of rows) key.append(el("li", null, el("span", {class: "n"}, r.rank), el("span", {class: "t"}, r.short),
        el("span", {class: "v"}, r.inPaste ? null : icon("absent"), `${r.solved} / ${r.target}`, r.inPaste ? null : el("span", {class: "sr"}, " not in the paste"))));
    } else $("radarNote").textContent = "One spoke per goal topic, largest priority first, clockwise from the top. Spoke length is solved \u00F7 target; the dashed ring is the target.";
  });
}
function drawMix() { if (view) redraw($("dial"), () => drawDial(view.rep.difficulty)); }
function drawPriorities() { if (view) redraw($("land"), () => drawLandscape($("land"), view.rows)); }
function renderReport(rep) {
  const has = rep.has_skills;
  $("emptyState").hidden = has;
  for (const id of ["report", "topics", "practiceSec"]) $(id).hidden = !has;
  $("secNav").hidden = !has;
  $("reportMeta").textContent = `${me ? me.username : ""} \u00B7 ${rep.profile.role} \u00B7 ${plural(rep.profile.weeks, "week", "weeks")}`;
  $("goalState").textContent = `${rep.profile.role}, ${rep.profile.weeks} wk`;
  $("skillsState").textContent = has ? "Saved" : "Nothing saved";
  if (!has) { view = null; return drawGhost(); }
  fresh = !view;   // the spokes grow once, when a report first appears, not on every redraw
  view = {rep, rows: topicRows(rep)};
  renderSummary(rep, view.rows); renderInsights(rep);
  drawCoverage(); drawPriorities(); drawDial(rep.difficulty); drawEffort(view.rows, rep.off_goal || []);
  renderGaps(rep, view.rows); renderPractice(rep);
}
// The bare disc: the empty state's picture, and the sign-in view's example.
// The example is the bundled sample paste against the default goal: [solved, target, in the paste].
const DEMO = [[0, 20, 0], [0, 15, 0], [0, 20, 0], [0, 15, 0], [0, 25, 0], [0, 10, 0], [17, 30, 1], [0, 4, 0], [0, 5, 0], [7, 12, 1], [6, 10, 1], [2, 5, 1],
  [121, 40, 1], [26, 15, 1], [27, 8, 1], [22, 15, 1], [55, 30, 1], [17, 12, 1], [16, 12, 1], [94, 30, 1], [44, 15, 1]]
  .map(([solved, target, inPaste]) => ({solved, target, inPaste: !!inPaste, cov: Math.min(1, solved / target), left: Math.max(0, target - solved)}));
function drawGhost() { drawRadar($("ghostRadar"), $("ghostStage"), [], {plain: true}); }
function drawDemo() {
  drawRadar($("demoRadar"), $("demoStage"), DEMO, {plain: true});
  $("demoPct").textContent = share(sum(DEMO, r => Math.min(r.solved, r.target)), sum(DEMO, r => r.target));
}
// Redraw on a real change of width only (a ResizeObserver also fires when a box is first shown).
const widths = new WeakMap();
const sized = new ResizeObserver(entries => {
  for (const e of entries) {
    const w = Math.round(e.contentRect.width);
    if (!w || widths.get(e.target) === w) continue;
    widths.set(e.target, w);
    ({radarStage: drawCoverage, landWell: drawPriorities, ghostStage: drawGhost, demoStage: drawDemo, dialBox: drawMix})[e.target.id]();
  }
});
for (const id of ["radarStage", "landWell", "ghostStage", "demoStage", "dialBox"]) sized.observe($(id));
// The saved paste is not sent back, so the empty box says so in words.
function savedNote(text) { $("skillsSaved").textContent = text || ""; $("skillsSaved").hidden = !text; }

// fillForm: overwrite the goal form (and the difficulty boxes) with what is
// saved. True only for the first load after sign-in and for "Try again".
// Saving the goal or skills, or changing a problem's status, must NOT do it:
// that would wipe goal edits the user had typed but not saved yet.
let loaded = false;   // a report (or the true empty state) has been drawn for this session
function pauseSetup(on) {
  $("railNote").hidden = !on;
  for (const id of ["skillsBox", "goalBox"]) $(id).inert = on;
  if (on) { $("goalState").textContent = "Not loaded"; $("skillsState").textContent = "Not loaded"; }
}
async function loadReport({fillForm = true} = {}) {
  const asked = epoch;
  const keep = document.activeElement && document.activeElement.id;   // re-rendering must not drop keyboard focus
  $("report").setAttribute("aria-busy", "true");
  $("reportErr").textContent = "";
  // Announced only while nothing is on screen yet. A refresh behind a report that is already
  // shown (after a status change, a hint, a save) is silent: the action's own message is the news.
  if (!view) $("reportMsg").textContent = "Loading report\u2026";
  let rep;
  try { rep = await api("/api/me/report"); }
  catch (e) {
    $("reportMsg").textContent = "";
    // Nothing loaded yet in this session: show the error state, NOT the empty state (the saved data
    // still exists), and pause the setup forms so their defaults cannot be saved over it.
    // With a report already on screen the error is left to the control that asked for the refresh.
    if (!e.shown && asked === epoch && !loaded) {
      // The server's raw detail is not a sentence for a person; say what kind of failure it was.
      $("reportErr").textContent = e.status ? `The server answered with an error (HTTP ${e.status}).` : e.message;
      $("emptyState").hidden = true; $("reportErrBox").hidden = false; pauseSetup(true);
      e.shown = true;
    }
    throw e;
  } finally { $("report").removeAttribute("aria-busy"); }
  if (asked !== epoch) { const e = new Error("Signed out."); e.shown = true; throw e; }   // a reply for a previous session: never draw it
  $("reportMsg").textContent = "";
  loaded = true; $("reportErrBox").hidden = true; pauseSetup(false);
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
    $("cf").replaceChildren(); $("cfEmpty").hidden = false; setErr("cfErr", "", "handle"); setMsg("cfMsg", "");
  }
  renderReport(rep);
  const back = keep && $(keep);
  if (back) {
    // A problem marked solved moves into the folded "Marked solved here" list: open it so focus can follow.
    const fold = back.closest("#solvedBox"); if (fold) fold.open = true;
    if (document.activeElement !== back) back.focus({preventScroll: true});
    // A status change can move the row (to "Marked solved here"): keep the focused control in view.
    if (back.closest("#practicePanel")) reveal(back.closest(".prob") || back);
  }
  return rep;
}

// ---- Codeforces -------------------------------------------------------------
// Weak tags as bars on one shared scale: a bar's length is the problems
// attempted under that tag, its filled part the ones solved. So both the
// evidence (how many tries) and the rate (how much is filled) can be read.
function renderCf(d) {
  const left = el("div", {class: "col"},
    el("section", null, el("h3", null, "Median rating of solved problems"), el("p", {class: "val"}, String(d.level)),
      el("p", {class: "help"}, "Not your Codeforces rating: the median rating of rated problems you solved (800 if none).")));
  const weak = el("section", null, el("h3", null, "Weakest tags: attempted and solved"));
  if (d.weak_tags.length) {
    const max = Math.max(...d.weak_tags.map(w => w.attempted));
    const ul = el("ul", {class: "cf-bars well", role: "group", "aria-roledescription": "chart",
      "aria-label": `Weakest Codeforces tags, attempted and solved problems per tag. Weakest first: ${d.weak_tags.map(w => `${w.tag} ${w.solved} of ${w.attempted}`).join(", ")}.`});
    for (const w of d.weak_tags) {
      const att = el("span", {class: "att"}, el("span", {class: "sol"}));
      att.style.width = (100 * w.attempted / max).toFixed(1) + "%";
      att.firstChild.style.width = (100 * w.solve_rate).toFixed(1) + "%";
      const rate = `${Math.round(w.solve_rate * 100)}% solved, plausibly at most ${Math.round(w.rate_upper * 100)}%`;
      ul.append(mark(el("li", null, el("span", {class: "tagname"}, w.tag), el("span", {class: "bar", "aria-hidden": "true"}, att),
        el("span", {class: "nums"}, `${w.solved} of ${w.attempted} solved \u00B7 ${Math.round(w.solve_rate * 100)}%, at most ${Math.round(w.rate_upper * 100)}%`)),
        w.tag, [`${w.solved} of ${w.attempted} attempted problems solved`, rate]));
    }
    rove(ul);
    weak.append(ul, el("p", {class: "cf-axis", "aria-hidden": "true"}, el("span", null, "0"), el("span", null, `${max} attempted`)),
      el("p", {class: "cf-key"}, el("span", null, el("i", {class: "att", "aria-hidden": "true"}), "Attempted"), el("span", null, el("i", {"aria-hidden": "true"}), "Solved")),
      el("details", {class: "more mt-2"}, el("summary", null, "How tags are ranked"), el("div", null, el("p", null, d.note))));
  } else weak.append(el("p", {class: "plain"}, `No tag qualifies: a tag needs ${d.min_attempted}+ attempted problems and a solve rate below 100% (provisional rule). Suggestions follow your LeetCode gap topics instead.`));
  left.append(weak);
  const sug = el("section", null, el("h3", null, "Suggested problems"),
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
  $("cfEmpty").hidden = true;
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
// "Try again" stays where it is while it works (hiding it would drop keyboard focus); on success focus moves to the report.
$("retry").addEventListener("click", async () => {
  const btn = $("retry");
  if (isBusy(btn)) return;
  busy(btn, true, "Loading");
  try { await loadReport(); busy(btn, false); $("main").focus({preventScroll: true}); }
  catch (e) { busy(btn, false); showError(e); }
});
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
const fitRail = () => rail.classList.toggle("fits", rail.offsetHeight <= innerHeight - 108);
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
  // For the length of the wipe the lamp stops and the bar gives up its blur (app.css .wiping):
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
let wipe = null, cut = false;
root.addEventListener("pointerdown", () => { cut = !!wipe; if (wipe) { wipe.skipTransition(); wipe = null; root.classList.remove("wiping"); } }, true);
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


// ---- spatial motion ----------------------------------------------------------
// The coverage disc leans a few degrees toward a fine pointer. Only the disc:
// the spokes, their labels and the hub figure stay flat, so text is never
// transformed while it is being read. Not for touch, and not when the user has
// asked for less motion. The stage is measured on entry (and again after a
// scroll or resize), not on every frame.
(function tilt() {
  const stage = $("radarStage");
  if (!matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  let frame = 0, box = null, px = 0, py = 0;
  const forget = () => { box = null; };
  addEventListener("scroll", forget, {passive: true}); addEventListener("resize", forget);
  stage.addEventListener("pointerenter", () => { box = stage.getBoundingClientRect(); });
  stage.addEventListener("pointermove", ev => {
    px = ev.clientX; py = ev.clientY;
    if (frame || calm()) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (!box) box = stage.getBoundingClientRect();
      stage.style.setProperty("--rx", (-((py - box.top) / box.height - 0.5) * 7).toFixed(2) + "deg");
      stage.style.setProperty("--ry", (((px - box.left) / box.width - 0.5) * 7).toFixed(2) + "deg");
    });
  });
  stage.addEventListener("pointerleave", () => { cancelAnimationFrame(frame); frame = 0; for (const p of ["--rx", "--ry"]) stage.style.removeProperty(p); });
})();
// The field's lamp does not drift while nobody can see it.
const pauseField = () => root.classList.toggle("paused", document.hidden);
document.addEventListener("visibilitychange", pauseField);
pauseField();

// ---- section links ----------------------------------------------------------
// The link of the section that is in view is marked as the current location.
const navLinks = [...document.querySelectorAll("#secNav a")];
const spy = new IntersectionObserver(entries => {
  for (const e of entries) e.target.dataset.seen = e.isIntersecting ? "1" : "";
  const now = navLinks.find(a => { const t = $(a.hash.slice(1)); return t && t.dataset.seen; });
  for (const a of navLinks) { if (a === now) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current"); }
  // On phones the links scroll sideways inside the bar: keep the current one in sight.
  if (now && phone()) { const nav = $("secNav"); nav.scrollLeft = Math.max(0, now.offsetLeft - nav.offsetLeft - 24); }
}, {rootMargin: "-25% 0px -60% 0px"});
for (const a of navLinks) { const t = $(a.hash.slice(1)); if (t) spy.observe(t); }

// ---- account: views ---------------------------------------------------------
// Exactly one of three blocks is visible: boot (asking the server who we are),
// the signed-out view, or the app.
function showView(name) {
  $("boot").hidden = name !== "boot";
  $("authView").hidden = name !== "auth";
  $("appView").hidden = name !== "app";
  $("account").hidden = name !== "app";
  if (name !== "app") $("secNav").hidden = true;
  $("skip").href = name === "app" ? "#main" : "#authView";
  $("skip").textContent = name === "app" ? "Skip to report" : "Skip to content";
}
// Everything one account put on screen is removed before the next one can see
// the page: on a shared computer the second person must find nothing behind.
function resetApp() {
  for (const id of ["skills", "easy", "medium", "hard", "handle", "deletePass", "deleteUser"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["summary", "insights", "gaps", "rings", "practice", "cf", "radar", "land", "dial", "split", "splitKeys", "pastList", "offList", "dialKeys", "spokeKey", "solvedList"]) $(id).replaceChildren();
  view = null; loaded = false; openTopic = null; hideTip(null); setSort("priority", "descending");
  pauseSetup(false); $("solvedBox").hidden = true; $("solvedBox").open = false;
  for (const id of ["skillsErr", "diffErr", "cfErr", "reportErr", "deleteErr", "deleteUserErr", "reportMeta", "goalState", "skillsState", "toast", "reportMsg", "finding", "covPct", "covSub", "sortMsg"]) $(id).textContent = "";
  setMsg("skillsMsg", ""); setMsg("profileMsg", ""); setMsg("cfMsg", "");
  fillProfile({role: "sde-general", weeks: 12, companies: {}});
  savedNote(""); $("exampleTag").hidden = true; $("reportErrBox").hidden = true;
  for (const id of ["report", "topics", "practiceSec", "secNav"]) $(id).hidden = true;
  $("emptyState").hidden = false; $("cfEmpty").hidden = false;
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
  $("emptyState").hidden = true;
  loadReport().catch(e => showError(e));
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
    if (asked !== epoch) return;
    if (!r.user) showSignedOut("Your session has ended. Sign in again to continue.");
    else if (r.user.username !== was) showApp(r.user);
  } catch (e) { /* a network error changes nothing */ }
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
    // Nobody signed in is an ordinary answer ({user: null}), not an error.
    const r = await api("/api/auth/me");
    // No focus move on first load: the page has only just appeared.
    if (!r.user) return showSignedOut(authError, false);
    showApp(r.user);
    if (authError) toast(authError);
  } catch (e) {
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
