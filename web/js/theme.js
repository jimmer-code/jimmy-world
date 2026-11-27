// 浅色 / 深色主题：默认浅色，记在 localStorage。index.html 头部有一段同样逻辑的内联脚本，避免首屏闪烁。
// 地球 canvas 监听 <html data-theme> 的变化自己重读调色板，这里不用通知它。
const KEY = "jworld.theme";
const META = { light: "#f5f5f7", dark: "#07090e" };
const XMAS_META = { light: "#f6f2ea", dark: "#07100c" };

export const getTheme = () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

export function setTheme(t) {
  const theme = t === "dark" ? "dark" : "light";
  const r = document.documentElement;
  r.dataset.theme = theme;
  const pal = r.dataset.season === "xmas" ? XMAS_META : META;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", pal[theme]);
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
