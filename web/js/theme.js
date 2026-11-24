// 浅色 / 深色主题：默认浅色，记在 localStorage。index.html 头部有一段同样逻辑的内联脚本，避免首屏闪烁。
const KEY = "jworld.theme";
const META = { light: "#f9f9f8", dark: "#111113" };  // sand-2 / slateDark-1

export const getTheme = () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

export function setTheme(t) {
  const theme = t === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", META[theme]);
  try { localStorage.setItem(KEY, theme); } catch { /* 无痕模式记不住，不影响切换 */ }
  syncButtons();
}

function syncButtons() {
  const t = getTheme();
  document.querySelectorAll("[data-theme-set]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.themeSet === t)));
}

export function initTheme(root) {
  setTheme(getTheme());
  root?.addEventListener("click", (e) => {
    const b = e.target.closest("[data-theme-set]");
    if (b) setTheme(b.dataset.themeSet);
  });
}
