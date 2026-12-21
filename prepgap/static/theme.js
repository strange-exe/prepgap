// Runs before first paint. A saved choice is applied as data-theme; with no
// saved choice the attribute stays unset and the CSS follows the system.
(function () {
  try {
    var t = localStorage.getItem("prepgap-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) {}
})();
