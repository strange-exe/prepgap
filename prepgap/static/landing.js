// The landing page's own script, and all of it: the example gap map lowers from its tilt to the flat, top-down map
// over the first 22% of a screen of scroll, and the example hint ladder opens one rung at a time.
// It reads nothing from the server and writes no markup: the page is static, labelled example data.
// app.js calls window.prepgapLanding.start() each time the landing page is shown (and dispatches a resize).
(function () {
  "use strict";
  var root = document.documentElement;
  var started = false, follow = false, queued = false, k = 0.72;
  var land, scene, rig, floor;

  // Where scroll-driven animations exist, landing.css moves the slab by itself (animation-timeline) and this script
  // does nothing per frame. Elsewhere it writes the same two values, at most once a frame: the rig's transform and
  // the floor shadow's opacity. Nothing inside the slab changes, so no cube is styled or laid out again.
  function paint() {
    queued = false;
    if (!follow || land.hidden) return;
    var p = Math.min(1, Math.max(0, window.scrollY / (window.innerHeight * 0.22)));
    var q = 1 - p;
    rig.style.transform = "translateY(" + (44 * p).toFixed(2) + "px) scale(" + (k * (1 - 0.2 * p)).toFixed(4) + ") rotateX(" + (50 * q).toFixed(2) +
      "deg) rotateZ(" + (28 * q).toFixed(2) + "deg) translateY(" + (-30 * q).toFixed(2) + "px)";
    floor.style.opacity = (1 - 0.6 * p).toFixed(3);
  }
  function queue() { if (!queued) { queued = true; requestAnimationFrame(paint); } }

  // The slab's scale per width lives in landing.css (--k on .l-scene); read it again whenever the page is shown or resized.
  function measure() {
    var v = parseFloat(getComputedStyle(scene).getPropertyValue("--k"));
    if (v > 0) k = v;
    paint();
  }

  // Hint ladder: a rung opens only after the one before it, as in the app.
  function ladder(list) {
    var rungs = Array.prototype.slice.call(list.querySelectorAll(".l-rung"));
    function lock() {
      rungs.forEach(function (r, i) {
        var b = r.querySelector(".l-rung-b"), note = b.querySelector(".l-rung-lock");
        if (i === 0 || rungs[i - 1].classList.contains("is-open")) {
          b.removeAttribute("aria-disabled"); b.removeAttribute("aria-describedby");
          if (note) note.remove();
        }
      });
    }
    rungs.forEach(function (r) {
      var b = r.querySelector(".l-rung-b");
      b.addEventListener("click", function () {
        if (b.getAttribute("aria-disabled") === "true") return;
        var open = b.getAttribute("aria-expanded") !== "true";
        b.setAttribute("aria-expanded", String(open));
        document.getElementById(b.getAttribute("aria-controls")).hidden = !open;
        r.classList.toggle("is-open", open);
        lock();
      });
    });
    lock();
  }

  function start() {
    if (!started) {
      started = true;
      land = document.getElementById("landing");
      scene = land.querySelector(".l-scene"); rig = land.querySelector(".l-rig"); floor = land.querySelector(".l-floor");
      var list = land.querySelector("[data-ladder]");
      if (list) ladder(list);
      // Reduced motion (no .motion, set by theme.js): the slab keeps its tilt and nothing listens to scroll.
      var timeline = window.CSS && CSS.supports && CSS.supports("animation-timeline: scroll()");
      follow = !!(scene && rig && floor) && root.classList.contains("motion") && !timeline;
      if (follow) {
        window.addEventListener("scroll", queue, {passive: true});
        window.addEventListener("resize", measure);
      }
    }
    if (follow) measure();
  }
  window.prepgapLanding = {start: start};
})();
