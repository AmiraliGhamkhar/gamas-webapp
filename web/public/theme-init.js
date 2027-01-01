// Applies the saved theme before first paint. External file so the CSP needs no 'unsafe-inline'.
(function () {
  try {
    var saved = localStorage.getItem("gamas-theme");
    var theme = saved === "light" ? "light" : "dark";
    var root = document.documentElement;
    root.dataset.theme = theme;
    root.classList.toggle("dark", theme === "dark");
    root.classList.toggle("light", theme === "light");
    if (theme === "light") {
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", "#FFFFFF");
    }
  } catch (e) {}
})();
