// Runs in <head>, before first paint (no defer). It decides three things from
// what this browser already knows, so the first frame is the right one:
//   data-theme   the saved choice, or else the system setting
//   .motion      unless the user asked for reduced motion
//   .has-session this browser was signed in last time: show the loader, not
//                the landing page, while the server is asked who we are.
// The session itself lives in an HttpOnly cookie this script cannot read; the
// hint is only "1" and decides nothing but which placeholder is painted.
(function () {
  var d = document.documentElement, t = null, s = null;
  try { t = localStorage.getItem("prepgap-theme"); s = localStorage.getItem("prepgap-session"); } catch (e) {}
  if (t !== "light" && t !== "dark") t = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  d.setAttribute("data-theme", t);
  d.classList.add("js");
  if (!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) d.classList.add("motion");
  if (s === "1") d.classList.add("has-session");
})();
