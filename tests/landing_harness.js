"use strict";
// Runs prepgap/static/landing.js under node against a small stand-in for the page, so its motion and its hint ladder
// can be checked without a browser. Started by tests/test_landing.py, which reads the one JSON line this prints:
// [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "prepgap", "static", "landing.js"), "utf8");

// Just enough of the DOM: elements with attributes, classes, hidden, style, children found by class or attribute.
class El {
  constructor(cls, attrs = {}) {
    this.classes = new Set(cls ? cls.split(" ") : []); this.attrs = Object.assign({}, attrs); this.kids = []; this.hidden = false;
    this.style = {}; this.listeners = {}; this.removed = false; this.parent = null;
    this.classList = {contains: c => this.classes.has(c), toggle: (c, on) => { if (on === undefined ? !this.classes.has(c) : on) this.classes.add(c); else this.classes.delete(c); }};
  }
  add(...kids) { for (const k of kids) { k.parent = this; this.kids.push(k); } return this; }
  all() { return this.kids.flatMap(k => k.removed ? [] : [k, ...k.all()]); }
  matches(sel) { return sel.startsWith(".") ? this.classes.has(sel.slice(1)) : sel === "[data-ladder]" ? "data-ladder" in this.attrs : false; }
  querySelector(sel) { return this.all().find(e => e.matches(sel)) || null; }
  querySelectorAll(sel) { return this.all().filter(e => e.matches(sel)); }
  getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  removeAttribute(n) { delete this.attrs[n]; }
  remove() { this.removed = true; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  click() { for (const fn of this.listeners.click || []) fn({}); }
}

function page({motion = true, timeline = false, scrollY = 0, innerHeight = 900, k = "0.72"} = {}) {
  const scene = new El("l-scene"), rig = new El("l-rig"), floor = new El("l-floor");
  scene.add(rig.add(floor));
  const ids = {};
  const rung = (i, locked) => {
    const b = new El("l-rung-b", Object.assign({"aria-expanded": i === 1 ? "true" : "false", "aria-controls": "l-rung-" + i},
      locked ? {"aria-disabled": "true", "aria-describedby": "l-lock-" + i} : {}));
    if (locked) b.add(new El("l-rung-lock"));
    const panel = new El("l-rung-c"); panel.hidden = i !== 1; ids["l-rung-" + i] = panel;
    return new El("l-rung" + (i === 1 ? " is-open" : "")).add(b, panel);
  };
  const ladder = new El("l-ladder", {"data-ladder": ""}).add(rung(1), rung(2), rung(3, true));
  const land = new El("land").add(scene, ladder);
  ids.landing = land;
  const listeners = {};
  const frames = [];
  const win = {
    scrollY, innerHeight,
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    requestAnimationFrame: fn => frames.push(fn),
  };
  const ctx = {
    window: win, requestAnimationFrame: win.requestAnimationFrame,
    document: {documentElement: new El(motion ? "motion" : ""), getElementById: id => ids[id] || null},
    getComputedStyle: el => ({getPropertyValue: n => (el === scene && n === "--k" ? " " + k : "")}),
    CSS: {supports: q => timeline && q === "animation-timeline: scroll()"},
  };
  ctx.window.CSS = ctx.CSS;
  new Function(...Object.keys(ctx), source)(...Object.values(ctx));
  const flush = () => { while (frames.length) frames.shift()(); };
  return {win, land, rig, floor, ladder, ids, listeners, frames, flush, start: () => win.prepgapLanding.start()};
}

const cases = [
  ["the contract app.js relies on", () => {
    const p = page();
    assert.equal(typeof p.win.prepgapLanding.start, "function");
    assert.deepEqual(Object.keys(p.win.prepgapLanding), ["start"]);
  }],
  ["without a scroll timeline the slab follows the scroll, at most once a frame", () => {
    const p = page();
    p.start();
    assert.equal(p.listeners.scroll.length, 1);
    assert.equal(p.rig.style.transform, "translateY(0.00px) scale(0.7200) rotateX(50.00deg) rotateZ(28.00deg) translateY(-30.00px)");
    assert.equal(p.floor.style.opacity, "1.000");
    p.win.scrollY = 99;                          // half of 22% of 900 px
    p.listeners.scroll[0](); p.listeners.scroll[0](); p.listeners.scroll[0]();
    assert.equal(p.frames.length, 1);            // three scroll events, one frame
    p.flush();
    assert.equal(p.rig.style.transform, "translateY(22.00px) scale(0.6480) rotateX(25.00deg) rotateZ(14.00deg) translateY(-15.00px)");
    assert.equal(p.floor.style.opacity, "0.700");
    p.win.scrollY = 5000; p.listeners.scroll[0](); p.flush();
    assert.equal(p.rig.style.transform, "translateY(44.00px) scale(0.5760) rotateX(0.00deg) rotateZ(0.00deg) translateY(0.00px)");
  }],
  ["start is idempotent and measures again", () => {
    const p = page();
    p.start(); p.start(); p.start();
    assert.equal(p.listeners.scroll.length, 1);
    assert.equal(p.listeners.resize.length, 1);
    assert.equal(p.ladder.querySelectorAll(".l-rung-b")[1].listeners.click.length, 1);   // the ladder is wired once
  }],
  ["the scale per width comes from landing.css", () => {
    const p = page({k: "0.36"});
    p.start();
    assert.match(p.rig.style.transform, /scale\(0\.3600\)/);
  }],
  ["nothing moves while the landing page is hidden", () => {
    const p = page();
    p.start();
    p.land.hidden = true; p.rig.style.transform = "kept";
    p.win.scrollY = 300; p.listeners.scroll[0](); p.flush();
    assert.equal(p.rig.style.transform, "kept");
  }],
  ["reduced motion: no listener, the slab keeps the tilt landing.css gives it", () => {
    const p = page({motion: false});
    p.start();
    assert.equal(p.listeners.scroll, undefined);
    assert.equal(p.rig.style.transform, undefined);
  }],
  ["with a scroll timeline, CSS does it and the script does nothing per frame", () => {
    const p = page({timeline: true});
    p.start();
    assert.equal(p.listeners.scroll, undefined);
    assert.equal(p.rig.style.transform, undefined);
  }],
  ["a hint opens only after the one before it", () => {
    const p = page();
    p.start();
    const [b1, b2, b3] = p.ladder.querySelectorAll(".l-rung-b");
    assert.equal(b3.getAttribute("aria-disabled"), "true");
    b3.click();
    assert.equal(p.ids["l-rung-3"].hidden, true);                // locked: nothing opens
    b2.click();
    assert.equal(b2.getAttribute("aria-expanded"), "true");
    assert.equal(p.ids["l-rung-2"].hidden, false);
    assert.equal(b3.getAttribute("aria-disabled"), null);       // now open to press, and its note is gone
    assert.equal(b3.getAttribute("aria-describedby"), null);
    assert.equal(b3.querySelector(".l-rung-lock"), null);
    b3.click();
    assert.equal(p.ids["l-rung-3"].hidden, false);
    b1.click();                                                  // a rung closes again
    assert.equal(b1.getAttribute("aria-expanded"), "false");
    assert.equal(p.ids["l-rung-1"].hidden, true);
  }],
];

const results = cases.map(([name, fn]) => {
  try { fn(); return {name, ok: true}; } catch (e) { return {name, ok: false, error: String(e && e.stack || e)}; }
});
process.stdout.write(JSON.stringify(results) + "\n");
