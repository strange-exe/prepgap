/* prepgap landing: the product object (hero and exploded view), highlights carousel, hint demo.
   Everything here is enhancement. Without JS, or with reduced motion, the page is static and complete. */
window.prepgapLanding = (function () {
  'use strict';
  var started = false;
  function start() {
  if (started) return;
  started = true;
  var root = document.documentElement;
  var MOTION = root.classList.contains('motion');
  var W = 1240, H = 776;
  var clamp = function (v, a, b) { return Math.min(b, Math.max(a, v)); };
  var lerp = function (a, b, t) { return a + (b - a) * t; };
  var smooth = function (t) { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var desk = window.matchMedia('(min-width: 735px)');
  var fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches;

  /* One frame loop for the whole page. Every animated write (stage, carousel, counters, scrubbed bars, tile light)
     asks for the next frame here, so there is a single requestAnimationFrame callback per frame and no two
     writers interleave reads and writes. A task that wants to keep running asks again from inside its own call. */
  var onFrame = (function () {
    var q = [], id = 0;
    var tick = function (now) { id = 0; var run = q; q = []; for (var i = 0; i < run.length; i++) run[i](now); };
    return function (fn) { if (q.indexOf(fn) < 0) q.push(fn); if (!id) id = requestAnimationFrame(tick); };
  })();
  // style writes are skipped when the value has not changed
  var put = function (el, prop, v) { var c = el._s || (el._s = {}); if (c[prop] !== v) { c[prop] = v; el.style[prop] = v; } };
  var unput = function (el) { if (el) { el._s = null; el.removeAttribute('style'); } };

  /* ---------------------------------------------------------------
     The pinned stage: one object under one camera.

     The object is the whole Overview window: a plate, five parts that sit in sockets on it, the slab's underside, the
     shadows the parts throw when they lift, a reflection under its foot. A pose of the camera is two angles, a scale and
     a place (a, b, st, tx, ty) plus a lift for each part. The stage has six poses: hero, pulled apart, three close-ups
     (coverage, fix first, today's problem) and the whole window, flat. Between two poses everything is interpolated, so
     the parts never jump and never cross: a close-up is the same object with the camera pushed in and the other parts
     faded out around the one that is being shown. There are no copies of anything.

     Sharpness: every part is a direct child of the element that holds the perspective (no preserve-3d group), so
     Chromium rasterises it at the density it is shown at, on any screen. In a flat pose (the close-ups and the last
     view) the parts carry no transform at all and are drawn like any other text on the page.

     Cost: only transform and opacity change, on eleven elements, from this one function. A part at opacity 0 is also
     taken out with visibility. No filters, backdrop filters or animated shadows anywhere on the stage.
     --------------------------------------------------------------- */
  if (MOTION) {
    var stage = $('.stage');
    var S = { pos: $('.obj-pos', stage), obj: $('.obj', stage), light: $('.obj-light', stage), copy: $('.hero-copy', stage), L: {}, X: {}, caps: [], cur: 0, tgt: 0, live: true };
    var NAMES = ['head', 'side', 'cov', 'fix', 'hint'], XTRA = ['floor', 'edge', 'plate', 'casts', 'paste'], CAPS = ['apart', 'cov', 'fix', 'hint', 'whole'];
    NAMES.forEach(function (n) { S.L[n] = $('[data-layer="' + n + '"]', stage); });
    XTRA.forEach(function (n) { S.X[n] = $('[data-o="' + n + '"]', stage); });
    CAPS.forEach(function (n) { S.caps.push($('[data-cap="' + n + '"]', stage)); });
    var rung2 = $$('.rung', S.L.hint)[1];
    var PERSP = 2200, CX = W / 2, CY = H / 2, RAD = Math.PI / 180;
    var REST = { head: 4, side: 2, cov: 8, fix: 12, hint: 12 };             // lift at rest, in px
    var FLAT = { head: 0, side: 0, cov: 0, fix: 0, hint: 0 };
    // Lift when pulled apart. With the object lying back and turned to the right, a lifted part moves up and to the
    // right on screen, so parts further up and further right are lifted more: no part then crosses another's content.
    var APART = { side: 70, cov: 150, hint: 235, fix: 320, head: 400 };
    var XZ = { floor: -52, edge: -24, plate: 0, casts: 0, paste: 70 };      // depth of everything that is not a part
    // design boxes of the parts (the same numbers as in landing.css)
    var BOX = { head: [244, 56, 968, 108], side: [0, 40, 216, 736], cov: [244, 180, 604, 572], fix: [868, 180, 344, 240], hint: [868, 440, 344, 312] };
    // the close-ups. hf: the share of the stage height a part may take. max: its largest zoom on a 1440 px window (it grows with wider ones).
    var BEATS = [{ n: 'cov', hf: 0.86, max: 1.35 }, { n: 'fix', hf: 0.86, max: 2.3 }, { n: 'hint', hf: 0.86, max: 1.9 }];
    // scroll timeline in units: hero, pulled apart, three close-ups, the whole window. [start of hold, end of hold].
    // The stage is sized (landing.css) so that one unit is 0.8 of a page step: the middle of every hold is a whole number
    // of Page Down presses from the top, and paging never rests between two beats.
    var U = 3.75, HOLD = [[0, 0.06], [0.5, 0.78], [1.08, 1.5], [1.8, 2.12], [2.4, 2.8], [3.2, U]];
    var LIGHT = 330;                                                        // lit diameter of .obj-light at scale 1
    var g = {}, K = [], LT = [], ptr = { x: 0, y: 0, cx: 0, cy: 0 }, queued = false, last = 0, slow = 0;
    var narrowMq = window.matchMedia('(max-width: 1099px)');
    g.lite = /[?&]lite\b/.test(location.search);
    if (g.lite) stage.classList.add('lite');

    // where a point of the object lands on screen, relative to the object's centre, before the camera's scale
    var project = function (x, y, z, a, b) {
      x -= CX; y -= CY;
      var ca = Math.cos(a * RAD), sa = Math.sin(a * RAD), cb = Math.cos(b * RAD), sb = Math.sin(b * RAD);
      var x1 = x * cb + z * sb, z1 = -x * sb + z * cb, y2 = y * ca - z1 * sa, z2 = y * sa + z1 * ca, k = PERSP / (PERSP - z2);
      return { x: x1 * k, y: y2 * k, k: k };
    };
    var corners = function (r) { return [[r.x, r.y], [r.x + r.w, r.y], [r.x, r.y + r.h], [r.x + r.w, r.y + r.h]]; };
    var pose = function (a, b, zs) { var k = { a: a, b: b, z: {} }; NAMES.forEach(function (n) { k.z[n] = zs[n]; }); return k; };
    // the extent of a pose on screen at scale 1: the plate and every part at its lift
    var extent = function (k) {
      var x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      var add = function (r, z) { corners(r).forEach(function (c) { var p = project(c[0], c[1], z, k.a, k.b); x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }); };
      add({ x: 0, y: 0, w: W, h: H }, 0);
      NAMES.forEach(function (n) { add(g.rect[n], k.z[n]); });
      return { x0: x0, y0: y0, x1: x1, y1: y1, w: x1 - x0, h: y1 - y0 };
    };
    // the key light sits behind the upper left of whatever is shown, so that edge reads against it
    var lit = function (x, y, w, h, o) { return { x: x + w * 0.34, y: y + h * 0.14, s: Math.max(w, h * 1.3) * 1.02 / LIGHT, o: o }; };
    // scale and place a whole pose so that everything it shows fits a region of the stage
    var fit = function (k, region, cap, vAlign) {
      var ex = extent(k);
      k.st = Math.min(region.w / ex.w, region.h / ex.h, cap);
      k.tx = region.x + region.w / 2 - k.st * (ex.x0 + ex.x1) / 2;
      k.ty = region.y + (region.h - k.st * ex.h) * vAlign - k.st * ex.y0;
      k.bh = k.st * ex.h;
      k.lt = lit(k.tx + k.st * ex.x0, k.ty + k.st * ex.y0, k.st * ex.w, k.bh, 1);
      return ex;
    };

    var measure = function () {
      var vw = root.clientWidth, vh = window.innerHeight, nav = 52, k, ex;
      g.vw = vw; g.vh = vh; g.desk = desk.matches; g.narrow = narrowMq.matches;
      if (!g.desk) return;
      g.travel = stage.offsetHeight - vh;
      g.rect = {}; NAMES.forEach(function (n) { var b = BOX[n]; g.rect[n] = { x: b[0], y: b[1], w: b[2], h: b[3] }; });
      // the problem card grows downward when its second hint opens: the close-up is framed for that height
      var was = rung2.open; rung2.open = true; var hint2 = S.L.hint.offsetHeight; rung2.open = was;
      var capTop = S.caps[0].offsetTop, side = Math.max(30, vw * 0.035);
      K = [];
      // 0 hero: laid back under the copy, whole, and as wide as the first screen allows. Its foot runs past the fold.
      var top0 = S.copy.offsetTop + S.copy.offsetHeight + (vh < 760 ? 20 : 34), avail = vh - top0;
      k = pose(23, -4, REST);
      ex = fit(k, { x: side, y: top0, w: vw - side * 2, h: avail / (vh < 720 ? 0.62 : 0.76) }, clamp(vw / 1300, 1, 1.4), 0);
      if (k.bh < avail * 0.86) {
        // a tall, narrow window: the object is sized by the room under the copy instead, and runs off the right edge
        k.st = Math.min(avail * 1.03 / ex.h, 0.9); k.bh = k.st * ex.h;
        k.tx = Math.max(side - k.st * ex.x0, vw / 2 - k.st * (ex.x0 + ex.x1) / 2); k.ty = top0 - k.st * ex.y0;
        k.lt = lit(k.tx + k.st * ex.x0, top0, Math.min(k.st * ex.w, vw), k.bh, 1);
      }
      K.push(k);
      // 1 pulled apart: turned, every part off the plate, the whole object in frame under its caption
      k = pose(11.5, 20, APART);
      var top1 = capTop + S.caps[0].offsetHeight + 26;
      fit(k, { x: 44, y: top1, w: vw - 88, h: vh - top1 - 30 }, clamp(vh / 900 * 0.92, 0.92, 1.25), 0.5);
      K.push(k);
      // 2-4 the close-ups: flat, the part at the largest size its region allows, on a whole pixel. The caption owns a
      // column (or, on a narrow stage, a band above) and the part never enters it.
      BEATS.forEach(function (bt, j) {
        var cap = S.caps[j + 1], left = cap.classList.contains('cap-l'), bx = g.rect[bt.n], bh = bt.n === 'hint' ? hint2 : bx.h, region, gut = 0, m = 0, x, capDx = 0;
        if (g.narrow) {
          var t = cap.offsetTop + cap.offsetHeight + 28;
          region = { x: 32, y: t, w: vw - 64, h: vh - t - 40 };
        } else {
          gut = clamp(vw * 0.05, 56, 96); m = left ? cap.offsetLeft : vw - cap.offsetLeft - cap.offsetWidth;
          region = { w: vw - 2 * m - cap.offsetWidth - gut, y: nav + 32, h: vh - nav - 64 };
        }
        var cz = Math.min(region.w / bx.w, Math.min(region.h, vh * bt.hf) / bh, bt.max * clamp(vw / 1440, 1, 1.7));
        cz = Math.max(0.6, Math.floor(cz * 100) / 100);
        var w = bx.w * cz, h = bh * cz, y = Math.round(region.y + (region.h - h) * (g.narrow ? 0.4 : 0.5));
        if (g.narrow) x = Math.round(region.x + (region.w - w) / 2);
        else {
          // caption and part are one pair, centred on the stage: whatever width the part does not use is shared between the two margins
          var sh = Math.round(Math.max(0, region.w - w) / 2);
          capDx = left ? sh : -sh;
          x = Math.round(left ? m + sh + cap.offsetWidth + gut : vw - m - sh - cap.offsetWidth - gut - w);
        }
        k = pose(0, 0, FLAT); k.st = cz; k.tx = x - cz * (bx.x - CX); k.ty = y - cz * (bx.y - CY); k.capDx = capDx;
        k.lt = lit(x, y, w, h, 0.9); k.lt.s = Math.max(w, h) * 1.75 / LIGHT;
        K.push(k);
      });
      // 5 the whole window again, flat: the one view where every part is in its socket and drawn like a page
      k = pose(0, 0, FLAT);
      var top5 = capTop + S.caps[4].offsetHeight + 30;
      fit(k, { x: 48, y: top5, w: vw - 96, h: vh - top5 - 40 }, clamp(vh / 900, 1, 1.4), 0.5);
      k.tx = Math.round(k.tx - k.st * CX) + k.st * CX; k.ty = Math.round(k.ty - k.st * CY) + k.st * CY;
      K.push(k);
      LT = K.map(function (q) { return q.lt; });
    };

    var GEO = ['a', 'b', 'tx', 'ty', 'st'];
    var mix = function (A, Z, e, ez) {
      var k = { z: {} }, i;
      for (i = 0; i < GEO.length; i++) k[GEO[i]] = lerp(A[GEO[i]], Z[GEO[i]], e);
      for (i = 0; i < NAMES.length; i++) k.z[NAMES[i]] = lerp(A.z[NAMES[i]], Z.z[NAMES[i]], ez);
      return k;
    };
    var ease = function (t) { t = clamp(t, 0, 1); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };

    // entrance: the slab settles into its pose over about a second, driven here so it never fights the scroll pose
    var t0 = performance.now(), INTRO = 1300;
    var intro = function () { var t = clamp((performance.now() - t0) / INTRO, 0, 1); return Math.pow(1 - t, 4); };
    var T3 = function (x, y, z) { return 'translate3d(' + x.toFixed(2) + 'px,' + y.toFixed(2) + 'px,' + z.toFixed(1) + 'px)'; };
    var O = function (el, v) { put(el, 'opacity', v < 0.004 ? '0' : v > 0.996 ? '1' : v.toFixed(3)); };
    var show = function (el, v) { O(el, v); put(el, 'visibility', v < 0.004 ? 'hidden' : 'visible'); };
    // what a part is doing while the camera is on it: a step number in data-step, read by landing.css
    var step = function (el, v) { if (el._st !== v) { el._st = v; if (v < 0) el.removeAttribute('data-step'); else el.setAttribute('data-step', v); } };
    var openSecond = function (on) {
      if (rung2.open === on) return;
      if (on) { rung2.classList.add('is-shut'); rung2.open = true; void rung2.offsetHeight; rung2.classList.remove('is-shut'); } else rung2.open = false;
    };

    var draw = function (p) {
      var u = p * U, iv = intro(), i, n, seg = 0;
      while (seg < HOLD.length - 1 && u >= HOLD[seg + 1][0]) seg++;
      var nx = HOLD[seg + 1], t = nx ? clamp((u - HOLD[seg][1]) / (nx[0] - HOLD[seg][1]), 0, 1) : 0;   // 0 while seg holds, then 0..1 on the way to the next
      var hf = clamp((u - HOLD[seg][0]) / (HOLD[seg][1] - HOLD[seg][0]), 0, 1);                        // how far through the hold

      // ---- the camera. Hero to pulled apart: the object stands up and turns first, and the parts come off it in the second half.
      var k = K[seg];
      if (t > 0) k = seg === 0 ? mix(K[0], K[1], smooth(t / 0.9), smooth((t - 0.25) / 0.65)) : mix(K[seg], K[seg + 1], ease(t), ease(t));

      // ---- who is on stage. "rest" is the window around the part that is being shown.
      var rest = 1, on = { cov: 0, fix: 0, hint: 0 };
      if (seg === 1) { rest = 1 - smooth((t - 0.02) / 0.32); on.cov = 1; }
      // two parts of one object never share pixels, so the one that leaves and the one that arrives overlap in time: the stage is never empty
      else if (seg === 2) { rest = 0; on.cov = 1 - smooth((t - 0.22) / 0.44); on.fix = smooth((t - 0.2) / 0.4); }
      else if (seg === 3) { rest = 0; on.fix = 1 - smooth((t - 0.22) / 0.44); on.hint = smooth((t - 0.2) / 0.4); }
      else if (seg === 4) { on.hint = 1; rest = smooth((t - 0.16) / 0.44); }

      var free = g.lite || seg ? 0 : 1 - smooth(u / 0.5);
      var a = k.a - ptr.cy * 2.6 * free + 7 * iv, b = k.b + ptr.cx * 4.2 * free;
      var flat = Math.abs(a) < 0.004 && Math.abs(b) < 0.004;
      var rot = flat ? '' : 'rotateX(' + a.toFixed(2) + 'deg) rotateY(' + b.toFixed(2) + 'deg)';
      var tf = function (z) { return g.lite || (flat && Math.abs(z) < 0.05) ? 'none' : rot + ' translateZ(' + z.toFixed(1) + 'px)'; };
      put(S.pos, 'transform', T3(k.tx, k.ty + 44 * iv, 0) + ' scale(' + (k.st * (1 - 0.05 * iv)).toFixed(5) + ')');
      put(S.obj, 'transform', g.lite && !flat ? rot : 'none');   // the lighter stage turns the window as one flat layer
      for (i = 0; i < NAMES.length; i++) { n = NAMES[i]; show(S.L[n], Math.max(rest, on[n] || 0)); put(S.L[n], 'transform', tf(k.z[n])); }
      var lift = clamp((k.z.head - REST.head) / (APART.head - REST.head), 0, 1);
      for (i = 0; i < XTRA.length; i++) { n = XTRA[i]; show(S.X[n], n === 'casts' ? rest * lift : rest); put(S.X[n], 'transform', tf(n === 'casts' ? 0.2 * lift : XZ[n])); }

      // ---- the key light follows whatever is shown, and leans a little with the pointer in the hero
      var la = LT[seg], lb = LT[seg + 1] || la, le = t > 0 ? ease(t) : 0;
      put(S.light, 'transform', T3(lerp(la.x, lb.x, le) - ptr.cx * 36 * free, lerp(la.y, lb.y, le) + 44 * iv - ptr.cy * 22 * free, 0) + ' scale(' + lerp(la.s, lb.s, le).toFixed(3) + ')');
      O(S.light, lerp(la.o, lb.o, le) * (1 - 0.5 * iv));

      // ---- what the part under the camera is doing
      var sc = seg === 2 ? (t > 0 ? 3 : hf < 0.14 ? -1 : hf < 0.43 ? 1 : hf < 0.72 ? 2 : 3) : -1;
      step(S.L.cov, sc); step(S.caps[1], sc);
      step(S.L.fix, seg === 2 ? (t < 0.3 ? 0 : 1) : seg === 3 ? (t > 0 ? 3 : hf < 0.34 ? 1 : hf < 0.67 ? 2 : 3) : -1);
      openSecond(seg === 4 && t <= 0 && hf > 0.36);

      // ---- copy and captions. A caption is gone 20% into the move that leaves its hold; the next comes in over the last
      // quarter of that move, once the part it belongs to has all but landed. Two captions are never up together, and
      // while neither is, a part is on stage at full strength.
      var c0 = clamp((u - 0.03) / 0.17, 0, 1);
      O(S.copy, 1 - c0);
      put(S.copy, 'transform', T3(0, -u * 150, 0));
      put(S.copy, 'visibility', c0 >= 1 ? 'hidden' : '');
      for (i = 0; i < S.caps.length; i++) {
        var h = HOLD[i + 1], pv = HOLD[i], nxt = HOLD[i + 2], tin = (u - pv[1]) / (h[0] - pv[1]);
        var inn = i === 0 ? smooth((u - 0.2) / 0.22) : i === 4 ? smooth((tin - 0.82) / 0.18) : smooth((tin - 0.72) / 0.25);
        var out = nxt ? smooth((u - h[1]) / (0.2 * (nxt[0] - h[1]))) : 0, sd = !g.narrow && S.caps[i].classList.contains('cap-side');
        show(S.caps[i], clamp(inn - out, 0, 1));
        put(S.caps[i], 'transform', 'translate3d(' + (sd ? K[i + 1].capDx : 0) + 'px,calc(' + (sd ? '-50% + ' : '') + ((1 - inn) * 18 - out * 14).toFixed(1) + 'px),0)');
      }
    };

    var target = function () { if (g.desk) S.tgt = clamp((window.scrollY - stage.offsetTop) / g.travel, 0, 1); };
    var goLite = function () { if (g.lite) return; g.lite = true; stage.classList.add('lite'); measure(); if (g.desk) draw(S.cur); };
    var frame = function (now) {
      queued = false;
      var dt = last ? Math.min(now - last, 64) : 16; last = now;
      if (!g.desk) { last = 0; return; }
      var f = 1 - Math.exp(-dt / 22), fp = 1 - Math.exp(-dt / 130), moving = false;
      var d = S.tgt - S.cur;
      if (Math.abs(d) > 0.0002) { S.cur += d * f; moving = true; } else S.cur = S.tgt;
      var dx = ptr.x - ptr.cx, dy = ptr.y - ptr.cy;
      if (Math.abs(dx) > 0.002 || Math.abs(dy) > 0.002) { ptr.cx += dx * fp; ptr.cy += dy * fp; moving = true; }
      if (intro() > 0.0005) moving = true;
      if (S.live) draw(S.cur);
      // A machine that cannot keep up gets the lighter stage (see landing.css). ?lite forces it, and so does
      // prepgapStage.lite(); automated browsers are not switched by timing, so measurements are of the full stage.
      if (moving && dt > 48 && !navigator.webdriver) { if (++slow > 24) goLite(); } else if (dt < 30) slow = 0;
      if (moving && S.live) kick(); else last = 0;
    };
    var kick = function () { if (!queued) { queued = true; onFrame(frame); } };
    var clearStyles = function () {
      [S.pos, S.obj, S.light, S.copy].concat(S.caps).forEach(unput);
      NAMES.forEach(function (n) { unput(S.L[n]); step(S.L[n], -1); });
      XTRA.forEach(function (n) { unput(S.X[n]); });
      step(S.caps[1], -1); openSecond(false);
    };
    var setup = function () {
      measure();
      if (!g.desk) { clearStyles(); return; }
      target(); S.cur = S.tgt; draw(S.cur); kick();
    };
    setup();
    window.addEventListener('scroll', function () { target(); kick(); }, { passive: true });
    window.addEventListener('resize', setup);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(setup);

    // the stage does no work once it has left the screen
    new IntersectionObserver(function (es) {
      S.live = es[0].isIntersecting;
      target(); kick();
    }, { rootMargin: '10% 0px' }).observe(stage);

    if (fine) {
      window.addEventListener('pointermove', function (e) {
        if (!S.live || !g.desk || g.lite || S.cur * U > 0.5) return;
        ptr.x = e.clientX / g.vw * 2 - 1; ptr.y = e.clientY / g.vh * 2 - 1;
        kick();
      }, { passive: true });
    }

    // "Inside" lands on the pulled-apart view, which is a scroll position inside the pinned stage
    var toInside = function () { if (g.desk) window.scrollTo(0, stage.offsetTop + g.travel * (HOLD[1][0] + HOLD[1][1]) / 2 / U); };
    document.addEventListener('click', function (e) {
      var a = e.target.closest('a[href="#inside"]');
      if (!a || !g.desk) return;
      e.preventDefault(); toInside(); history.replaceState(null, '', '#inside');
    });
    if (location.hash === '#inside') window.setTimeout(toInside, 0);
    // read by the screenshot and measurement scripts; lite() forces the slow-frame fallback
    window.prepgapStage = { U: U, HOLD: HOLD, lite: goLite, poses: function () { return K; } };

    /* load: the import (a username and the counts read for it) lands in the window, then everything read from it appears: bars fill, figures count up. Plays once. */
    if (g.desk && window.scrollY < 40) {
      var ticks = $$('.obj [data-tick]', stage);
      ticks.forEach(function (t) { t.textContent = '\u2013'; });
      var runTicks = function () {
        var t0 = performance.now(), dur = 800;
        var stepT = function (now) {
          var k = clamp((now - t0) / dur, 0, 1), ez = 1 - Math.pow(1 - k, 4);
          ticks.forEach(function (t) { var v = String(Math.round(ez * +t.getAttribute('data-tick'))); if (t.textContent !== v) t.textContent = v; });
          if (k < 1) onFrame(stepT);
        };
        onFrame(stepT);
      };
      var later = function (ms, fn) { window.setTimeout(fn, ms); };
      later(200, function () { stage.classList.add('s-paste'); });
      later(1150, function () { stage.classList.add('s-paste-out'); });
      later(1300, function () { stage.classList.add('filled'); runTicks(); });
      later(2500, function () { stage.classList.add('pasted'); });
    } else {
      stage.classList.add('filled', 'pasted');
    }

    /* phones: the narrow layout stands tilted under the headline and comes upright as it is scrolled into view. One layer, transform only. */
    var ph = $('.pobj-hero .pobj', stage);
    if (ph) {
      var phq = false;
      var phDraw = function () {
        phq = false;
        if (desk.matches) { if (ph._s) unput(ph); return; }
        var r = ph.parentNode.getBoundingClientRect(), vh = window.innerHeight;
        var p = smooth(clamp((vh * 0.56 - r.top) / (vh * 0.4), 0, 1));
        put(ph, 'transform', p > 0.996 ? 'none' : 'rotateX(' + (18 * (1 - p)).toFixed(2) + 'deg) scale(' + (0.94 + 0.06 * p).toFixed(4) + ')');
      };
      var phKick = function () { if (!phq) { phq = true; onFrame(phDraw); } };
      window.addEventListener('scroll', phKick, { passive: true });
      window.addEventListener('resize', phKick);
      phDraw();
    }
  }

  /* the nav takes the ground of whatever band is under it */
  (function () {
    var nav = $('.lnav'), bands = $$('[data-flip]'), pinned = MOTION ? $('.stage') : null; if (!nav || !bands.length) return;
    var q = 0;
    var check = function () {
      q = 0;
      var on = bands.some(function (b) { var r = b.getBoundingClientRect(); return r.top <= 26 && r.bottom > 26; });
      nav.classList.toggle('t-flip', on);
      // over the animated stage the bar is solid: a backdrop blur there would be recomputed on every frame of the scroll
      if (pinned) { var sr = pinned.getBoundingClientRect(); nav.classList.toggle('is-solid', desk.matches && sr.top <= 52 && sr.bottom > 52); }
    };
    window.addEventListener('scroll', function () { if (!q) { q = 1; onFrame(check); } }, { passive: true });
    check();
  })();

  /* ---------------------------------------------------------------
     Reveals, counting figures, the goal bar and the word-by-word statement
     --------------------------------------------------------------- */
  if (MOTION && 'IntersectionObserver' in window) {
    var count = function (el) {
      var to = +el.getAttribute('data-count'), t0 = performance.now(), dur = 900;
      var step = function (now) {
        var k = clamp((now - t0) / dur, 0, 1);
        el.textContent = String(Math.round((1 - Math.pow(1 - k, 3)) * to));
        if (k < 1) onFrame(step);
      };
      onFrame(step);
    };
    var rv = new IntersectionObserver(function (es) {
      es.forEach(function (en) {
        if (!en.isIntersecting) return;
        en.target.classList.add('in'); rv.unobserve(en.target);
        $$('[data-count]', en.target).forEach(count);
      });
    }, { rootMargin: '0px 0px -12% 0px' });
    $$('[data-rv], [data-lines]').forEach(function (el) { rv.observe(el); });

    var scrubs = [];
    var st = $('[data-words]');
    if (st) {
      var ws = $$('.w', st);
      scrubs.push({ el: st, on: false, draw: function (r, vh) {
        var p = clamp((vh * 0.88 - r.top) / (vh * 0.5 + r.height), 0, 1) * (ws.length + 4);
        for (var i = 0; i < ws.length; i++) ws[i].style.opacity = lerp(0.22, 1, clamp((p - i) / 4, 0, 1)).toFixed(3);
      } });
    }
    var gb = $('[data-gbar]');
    if (gb) {
      var covR = $('.m-cov', gb), miss = $$('.m-miss', gb), tr = $('.gbar-track', gb), gp = 0;
      /* the bar fills with the scroll and stays filled: a figure that has been read out does not empty again on the way back up */
      scrubs.push({ el: gb, on: false, draw: function (r, vh) {
        var tt = tr.getBoundingClientRect().top;
        var p = gp = Math.max(gp, clamp((vh * 0.9 - tt) / (vh * 0.46), 0, 1));
        covR.style.transform = 'scaleX(' + (1 - Math.pow(1 - clamp(p / 0.6, 0, 1), 3)).toFixed(4) + ')';
        for (var i = 0; i < miss.length; i++) miss[i].style.opacity = clamp((p - 0.5 - i * 0.03) / 0.12, 0, 1).toFixed(3);
        gb.classList.toggle('done', p > 0.9);
      } });
    }
    var sRaf = 0;
    var drawScrubs = function () { sRaf = 0; var vh = window.innerHeight; scrubs.forEach(function (s) { if (s.on) s.draw(s.el.getBoundingClientRect(), vh); }); };
    var sIO = new IntersectionObserver(function (es) {
      es.forEach(function (en) { scrubs.forEach(function (s) { if (s.el === en.target) s.on = en.isIntersecting; }); });
      drawScrubs();
    }, { rootMargin: '20% 0px' });
    scrubs.forEach(function (s) { sIO.observe(s.el); });
    window.addEventListener('scroll', function () { if (!sRaf) { sRaf = 1; onFrame(drawScrubs); } }, { passive: true });
  }

  /* ---------------------------------------------------------------
     Highlights carousel
     --------------------------------------------------------------- */
  (function () {
    var wrap = $('.hl-wrap'); if (!wrap) return;
    var track = $('.hl-track', wrap), slides = $$('.hl-slide', wrap), dots = $$('.dot', wrap), caps = slides.map(function (s) { return $('.hl-cap', s); });
    var prev = $('[data-hl="prev"]', wrap), next = $('[data-hl="next"]', wrap), play = $('[data-hl="play"]', wrap), bar = $('.ctl-bar', wrap);
    var idx = -1, animating = false, run = 0, inView = false, hover = false, N = slides.length;
    var leftOf = function (i) { return slides[i].offsetLeft - (track.clientWidth - slides[i].offsetWidth) / 2; };
    var setActive = function (i) {
      if (i === idx) return;
      idx = i;
      dots.forEach(function (d, j) { d.setAttribute('aria-selected', j === i ? 'true' : 'false'); d.tabIndex = j === i ? 0 : -1; d.style.transform = 'translateX(' + (j * 24 + (j > i ? 40 : 0)) + 'px)'; });
      slides.forEach(function (s, j) { s.classList.toggle('is-on', j === i); });
      // at either end an arrow is marked unavailable but stays focusable, so keyboard focus is not dropped to the page
      prev.setAttribute('aria-disabled', i === 0 ? 'true' : 'false'); next.setAttribute('aria-disabled', i === N - 1 ? 'true' : 'false');
    };
    // captions trail their slide a little, and settle as it arrives
    var parallax = function () {
      if (!MOTION || !desk.matches) return;
      var pitch = slides.length > 1 ? slides[1].offsetLeft - slides[0].offsetLeft : 1, x = track.scrollLeft;
      for (var i = 0; i < N; i++) {
        var d = clamp((leftOf(i) - x) / pitch, -1, 1);
        caps[i].style.transform = 'translate3d(' + (d * 70).toFixed(1) + 'px,0,0)';
        caps[i].style.opacity = (1 - Math.min(1, Math.abs(d) * 1.25)).toFixed(3);
      }
    };
    var go = function (i) {
      i = clamp(i, 0, N - 1);
      setActive(i);
      var from = track.scrollLeft, to = leftOf(i), mine = ++run;   // a newer move, or the user, retires this one
      if (!MOTION || Math.abs(to - from) < 2) { animating = false; track.style.scrollSnapType = ''; track.scrollLeft = to; return; }
      // stage speed: about one second on a symmetric ease, as measured in the study
      var t0 = performance.now(), dur = 1000;
      animating = true; track.style.scrollSnapType = 'none';
      var step = function (now) {
        if (mine !== run) return;
        var k = clamp((now - t0) / dur, 0, 1), ez = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        track.scrollLeft = from + (to - from) * ez;
        if (k < 1) onFrame(step); else { track.style.scrollSnapType = ''; animating = false; }
      };
      onFrame(step);
    };
    track.addEventListener('scroll', function () {
      parallax();
      if (animating) return;
      var best = 0, bd = Infinity;
      for (var i = 0; i < N; i++) { var d = Math.abs(leftOf(i) - track.scrollLeft); if (d < bd) { bd = d; best = i; } }
      setActive(best);
    }, { passive: true });
    // the user taking over cancels a programmatic move
    ['pointerdown', 'wheel', 'touchstart'].forEach(function (ev) { track.addEventListener(ev, function () { if (animating) { run++; animating = false; track.style.scrollSnapType = ''; } }, { passive: true }); });
    prev.addEventListener('click', function () { go(idx - 1); });
    next.addEventListener('click', function () { go(idx + 1); });
    var keyTo = function (e) {
      var n = e.key === 'ArrowRight' ? idx + 1 : e.key === 'ArrowLeft' ? idx - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? N - 1 : -9;
      if (n === -9) return -1;
      e.preventDefault(); n = clamp(n, 0, N - 1); go(n); return n;
    };
    dots.forEach(function (d, i) {
      d.addEventListener('click', function () { go(i); });
      d.addEventListener('keydown', function (e) { var n = keyTo(e); if (n >= 0) dots[n].focus(); });
    });
    track.addEventListener('keydown', keyTo);
    var setPlaying = function (on) {
      wrap.classList.toggle('is-playing', on);
      play.setAttribute('aria-label', on ? 'Pause highlights' : 'Play highlights');
    };
    play.addEventListener('click', function () {
      var on = !wrap.classList.contains('is-playing');
      if (on && idx === N - 1) go(0);
      setPlaying(on);
    });
    // the progress fill on the active dot is the autoplay clock; it stops on the last slide
    wrap.addEventListener('animationend', function (e) {
      if (e.animationName !== 'dotfill') return;
      if (idx === N - 1) setPlaying(false); else go(idx + 1);
    });
    // held only while off screen, while the pointer is on the controls, or while the keyboard is in the slides
    var hold = function () {
      var a = document.activeElement, kb = a === track || (a && a.classList.contains('dot') && a.matches(':focus-visible'));
      wrap.classList.toggle('is-held', !inView || document.hidden || hover || !!kb);
    };
    new IntersectionObserver(function (es) { inView = es[0].isIntersecting && es[0].intersectionRatio > 0.5; hold(); }, { threshold: [0, 0.5, 1] }).observe(track);
    [bar, prev, next, play].forEach(function (el) {
      el.addEventListener('pointerenter', function () { hover = true; hold(); });
      el.addEventListener('pointerleave', function () { hover = false; hold(); });
    });
    ['focusin', 'focusout'].forEach(function (ev) { wrap.addEventListener(ev, function () { window.setTimeout(hold, 0); }); });
    document.addEventListener('visibilitychange', hold);
    window.addEventListener('resize', function () { caps.forEach(function (c) { c.removeAttribute('style'); }); parallax(); });
    setActive(0); parallax();
    setPlaying(MOTION); hold();
  })();

  /* ---------------------------------------------------------------
     Hint demo: three problems, one ladder each, the first hint open. The panel is as tall as what is open.
     --------------------------------------------------------------- */
  (function () {
    var tabs = $$('.demo-tabs [role="tab"]'); if (!tabs.length) return;
    var panels = tabs.map(function (t) { return document.getElementById(t.getAttribute('aria-controls')); });
    var select = function (t, focus) {
      tabs.forEach(function (x, i) {
        var on = x === t;
        x.setAttribute('aria-selected', on ? 'true' : 'false'); x.tabIndex = on ? 0 : -1;
        panels[i].hidden = !on;
        panels[i].classList.toggle('is-in', on);
      });
      if (focus) t.focus();
    };
    tabs.forEach(function (t, i) {
      t.addEventListener('click', function () { select(t, false); });
      t.addEventListener('keydown', function (e) {
        var n = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? (i + 1) % tabs.length : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? (i + tabs.length - 1) % tabs.length : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : -1;
        if (n >= 0) { e.preventDefault(); select(tabs[n], true); }
      });
    });
    panels.forEach(function (p, i) { p.hidden = i !== 0; });
  })();

  /* ---------------------------------------------------------------
     The demo's ladders: rungs are native <details>. A rung stays locked until the one before it has been opened.
     (The app's own ladders are built in app.js: there a hint is fetched from the server when it is asked for.)
     --------------------------------------------------------------- */
  (function () {
    var land = document.getElementById('landing'); if (!land) return;
    var syncLadder = function (ladder) {
      var rungs = ladder.querySelectorAll('.rung'), reached = 0, i;
      for (i = 0; i < rungs.length; i++) if (rungs[i].open || rungs[i].hasAttribute('data-seen')) { rungs[i].setAttribute('data-seen', ''); reached = i + 1; }
      for (i = 0; i < rungs.length; i++) {
        var locked = i > reached, sm = rungs[i].querySelector('summary');
        rungs[i].classList.toggle('is-locked', locked);
        if (locked) sm.setAttribute('aria-disabled', 'true'); else sm.removeAttribute('aria-disabled');
      }
    };
    $$('[data-ladder]', land).forEach(function (ld) { if (!ld.closest('[inert]')) syncLadder(ld); });
    land.addEventListener('click', function (e) {
      var sm = e.target.closest('.rung summary'); if (!sm) return;
      var r = sm.parentNode;
      if (r.classList.contains('is-locked')) { e.preventDefault(); return; }
      // opening: start shut and release in the same task, so the text fades and settles in with no flash
      if (!r.open && MOTION) { e.preventDefault(); r.classList.add('is-shut'); r.open = true; void r.offsetHeight; r.classList.remove('is-shut'); }
    });
    land.addEventListener('toggle', function (e) {
      var r = e.target;
      if (r.classList && r.classList.contains('rung')) { var ld = r.closest('[data-ladder]'); if (ld) syncLadder(ld); }
    }, true);
  })();

  /* ---------------------------------------------------------------
     Bento: light follows the pointer, across the fill and along the edge
     --------------------------------------------------------------- */
  if (fine) {
    $$('.tile').forEach(function (tile) {
      var light = $('.tile-light', tile), edge = $('.tile-edge i', tile), r = null, q = 0, x = 0, y = 0;
      var place = function () { q = 0; var t = 'translate3d(' + x.toFixed(0) + 'px,' + y.toFixed(0) + 'px,0)'; light.style.transform = t; edge.style.transform = t; };
      tile.addEventListener('pointerenter', function () { r = tile.getBoundingClientRect(); });
      tile.addEventListener('pointermove', function (e) {
        if (!r) r = tile.getBoundingClientRect();
        x = e.clientX - r.left; y = e.clientY - r.top;
        if (!q) { q = 1; onFrame(place); }
        tile.classList.add('is-lit');
      });
      tile.addEventListener('pointerleave', function () { tile.classList.remove('is-lit'); r = null; });
    });
  }
  }
  return { start: start };
})();
