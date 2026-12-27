/* Runs before the first paint, so a chosen theme never flashes. Light unless the reader chose dark or system. */
(() => {
  let choice = null;
  try { choice = localStorage.getItem("yuno.theme"); } catch { /* storage is off */ }
  if (choice !== "system") document.documentElement.dataset.theme = choice === "dark" ? "dark" : "light";
})();
