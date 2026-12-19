const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");

function applyTheme() {
  let theme = "dark";
  try {
    theme = localStorage.getItem("theme") || theme;
  } catch (error) {
    console.warn("Could not read the saved theme.", error);
  }

  const resolvedTheme =
    theme === "system" ? (systemTheme.matches ? "dark" : "light") : theme;
  const root = document.documentElement;
  root.classList.remove("light", "dark");
  root.classList.add(resolvedTheme);
  root.style.colorScheme =
    resolvedTheme === "light" || resolvedTheme === "dark" ? resolvedTheme : "dark";
}

applyTheme();
systemTheme.addEventListener("change", applyTheme);
window.addEventListener("storage", (event) => {
  if (event.key === "theme" || event.key === null) applyTheme();
});
