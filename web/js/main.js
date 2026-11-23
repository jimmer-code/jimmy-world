// 入口：加载数据、组装页面、维护 URL 状态。
import { getJSON, parseHash, writeHash, editionLabel, bjParts, esc, debounce, prefersReducedMotion } from "./util.js";
import { createMap } from "./map.js";
import { createDetail } from "./detail.js";
import { createPanels } from "./panels.js";
import { initSpeak } from "./speak.js";

const state = {
  index: [],
  countries: null,
  edition: null,
  editionId: null,
  sel: null,
  keepE: false,
};

const mapEl = document.getElementById("map");
const map = createMap({
  el: mapEl,
  onSelect: (id) => { if (id == null) deselect(); else selectStory(id); },
});
const detail = createDetail(document.getElementById("detail"), {
  onPick: (id) => selectStory(id),
  onClose: () => deselect(),
});
const panels = createPanels({
  onPick: (id, opts) => selectStory(id, opts),
  onRegion: (id) => map.flyToRegion(id),
});
const speak = initSpeak(document.getElementById("speakBtn"), () => state.edition);

const LAYER_DEFS = [
  ["story", "今日要事", "var(--elev)"],
  ["links", "事件关联", "var(--c-politics)"],
  ["war", "冲突地区", "var(--crit)"],
  ["quake", "地震与灾害", "var(--high)"],
  ["ships", "海上咽喉", "var(--c-tech)"],
  ["yields", "国债曲线", "var(--elev)"],
  ["fx", "汇率涨跌", "var(--up)"],
];
const LAYERS_ON = { story: true, links: true, war: true, quake: true, ships: true, yields: true, fx: false };
const lyBox = document.getElementById("lyItems");

/* ---------- 骨架 ---------- */
function skeletons() {
  document.getElementById("top5").innerHTML = Array.from({ length: 5 }, () =>
    `<div class="sk-card"><div class="sk big"></div><div class="sk t"></div><div class="sk"></div><div class="sk" style="width:62%"></div></div>`).join("");
  document.getElementById("panels").innerHTML = Array.from({ length: 3 }, () =>
    `<div class="sk-panel"><div class="sk h"></div><div class="sk"></div><div class="sk"></div><div class="sk" style="width:82%"></div><div class="sk" style="width:68%"></div><div class="sk" style="width:74%"></div></div>`).join("");
}

/* ---------- 选中 / 取消 ---------- */
function selectStory(id, opts = {}) {
  const ed = state.edition;
  if (!ed) return;
  const s = (ed.stories || []).find((x) => x.id === id);
  if (!s) return;
  state.sel = id;
  panels.setSelected(id);
  map.select(id);
  detail.show(s, {
    links: ed.links || [],
    threads: ed.threads || [],
    byId: new Map((ed.stories || []).map((x) => [x.id, x])),
  });
  map.setInset(window.matchMedia("(max-width: 760px)").matches ? 0 : 400);
  writeHash({ e: state.keepE ? state.editionId : null, s: id });
  if (opts.fromCard) {
    document.getElementById("mapbox").scrollIntoView({
      behavior: prefersReducedMotion() ? "auto" : "smooth",
      block: "start",
    });
  }
}

function deselect() {
  state.sel = null;
  panels.setSelected(null);
  map.select(null, { fly: false });
  map.setInset(0);
  detail.hide();
  writeHash({ e: state.keepE ? state.editionId : null, s: null });
}

/* ---------- 图层面板 ---------- */
function buildLayers() {
  const avail = map.available();
  lyBox.innerHTML = LAYER_DEFS.filter(([k]) => avail[k]).map(([k, t, c]) =>
    `<label><input type="checkbox" data-layer="${k}"${LAYERS_ON[k] ? " checked" : ""}><span class="sw" style="background:${c}"></span>${t}</label>`).join("");
  for (const [k] of LAYER_DEFS) if (avail[k]) map.setLayer(k, LAYERS_ON[k]);
}

lyBox.addEventListener("change", (e) => {
  const k = e.target.dataset.layer;
  if (!k) return;
  LAYERS_ON[k] = e.target.checked;
  map.setLayer(k, e.target.checked);
});

document.getElementById("lyToggle").addEventListener("click", (e) => {
  const box = document.getElementById("layers");
  const open = box.classList.toggle("open");
  const btn = e.currentTarget;
  btn.setAttribute("aria-expanded", open ? "true" : "false");
  btn.innerHTML = `图层 <span class="ly-caret">${open ? "▴" : "▾"}</span>`;
  map.relabel();
});

/* ---------- 第一次访问的小提示 ---------- */
const HINT_KEY = "jworld.hint.dots";
function setupFirstTip() {
  const box = document.getElementById("firstTip");
  const close = document.getElementById("firstTipClose");
  if (!box || !close) return;
  let seen = false;
  try { seen = localStorage.getItem(HINT_KEY) === "1"; } catch { seen = false; }
  if (seen) { box.hidden = true; return; }
  box.hidden = false;
  close.addEventListener("click", () => {
    box.hidden = true;
    try { localStorage.setItem(HINT_KEY, "1"); } catch { /* 无痕模式就用不了记忆，提示照常关掉 */ }
  });
}
setupFirstTip();

/* ---------- 渲染 ---------- */
function renderAll() {
  const ed = state.edition;
  const p = bjParts(ed.generated);

  const sel = document.getElementById("edSel");
  const opts = (state.index.length ? state.index : [{ id: ed.id }]);
  sel.innerHTML = opts.map((x) =>
    `<option value="${esc(x.id)}">${esc(editionLabel(x.id))}</option>`).join("");
  if (!opts.some((x) => x.id === ed.id)) {
    sel.insertAdjacentHTML("beforeend", `<option value="${esc(ed.id)}">${esc(editionLabel(ed.id))}</option>`);
  }
  sel.value = ed.id;
  sel.disabled = false;

  document.getElementById("edMeta").textContent = p
    ? `${editionLabel(ed.id)} · ${p.hh}:${p.mm} 更新`
    : editionLabel(ed.id);

  document.getElementById("headline").textContent = ed.headline || "今天的世界简报。";

  const stats = [
    `${(ed.stories || []).length} 件事`,
    `${(ed.links || []).length} 条关联`,
    `${(ed.threads || []).length} 条主线`,
  ];
  if (ed.stats?.headlines) stats.push(`${ed.stats.headlines} 篇报道归并`);
  document.getElementById("stats").textContent = stats.join(" · ");

  document.getElementById("mapSkeleton").hidden = true;
  map.mount(ed, state.countries);
  buildLayers();
  panels.render(ed);

  document.getElementById("footMeta").textContent =
    `由 ${ed.model || "—"} 生成 · 版次 ${ed.id}${p ? ` · ${p.month}月${p.day}日 ${p.hh}:${p.mm} 更新` : ""}`;
}

/* ---------- 载入 ---------- */
async function loadEdition(id, latestId) {
  if (!id || (latestId && id === latestId)) return getJSON("data/latest.json");
  try {
    return await getJSON(`data/editions/${encodeURIComponent(id)}.json`);
  } catch (err) {
    if (latestId) return getJSON("data/latest.json");
    throw err;
  }
}

function applyEdition(edition, { keepE = false, write = true } = {}) {
  state.edition = edition;
  state.editionId = edition.id;
  state.sel = null;
  state.keepE = !!keepE;
  speak?.stop();
  detail.hide();
  renderAll();
  if (write) writeHash({ e: state.keepE ? edition.id : null, s: null });
}

function fail(err) {
  console.error(err);
  state.edition = null;
  speak?.refresh();
  document.getElementById("edSel").innerHTML = "<option>正在加载…</option>";
  document.getElementById("bootError").hidden = false;
  document.getElementById("mapbox").hidden = true;
  document.getElementById("top5").hidden = true;
  document.getElementById("panels").hidden = true;
  document.getElementById("speakBtn").hidden = true;
  document.getElementById("headline").textContent = "今天的世界简报还没准备好。";
  document.getElementById("stats").textContent = "";
  document.getElementById("edMeta").textContent = "—";
}

function clearFail() {
  document.getElementById("bootError").hidden = true;
  document.getElementById("mapbox").hidden = false;
  document.getElementById("top5").hidden = false;
  document.getElementById("panels").hidden = false;
}

async function boot() {
  clearFail();
  document.getElementById("mapSkeleton").hidden = false;
  skeletons();
  try {
    const [index, countries] = await Promise.all([
      getJSON("data/index.json").catch(() => []),
      getJSON("data/countries.json"),
    ]);
    state.index = Array.isArray(index) ? index : [];
    state.countries = countries;
    const latestId = state.index[0]?.id || null;
    const h = parseHash();
    const edition = await loadEdition(h.e, latestId);
    applyEdition(edition, { keepE: !!h.e && edition.id === h.e, write: false });
    speak?.refresh();
    if (h.s != null) selectStory(h.s);
  } catch (err) {
    fail(err);
  }
}

/* ---------- URL 与版次切换 ---------- */
document.getElementById("edSel").addEventListener("change", async (e) => {
  const id = e.target.value;
  if (!id || id === state.editionId) return;
  try {
    const edition = await loadEdition(id, state.index[0]?.id || null);
    applyEdition(edition, { keepE: true });
  } catch (err) {
    fail(err);
  }
});

window.addEventListener("hashchange", async () => {
  const h = parseHash();
  if (h.e && h.e !== state.editionId) {
    try {
      const edition = await loadEdition(h.e, state.index[0]?.id || null);
      applyEdition(edition, { keepE: true, write: false });
      if (h.s != null) selectStory(h.s);
    } catch (err) {
      fail(err);
    }
    return;
  }
  if (h.s != null) {
    if (h.s !== state.sel && state.edition) selectStory(h.s);
  } else if (state.sel != null) {
    deselect();
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.sel != null) deselect();
});

document.getElementById("retryBtn").addEventListener("click", () => boot());

/* ---------- 尺寸变化 ---------- */
let lastW = 0;
let lastH = 0;
const onResize = debounce(() => {
  if (!state.edition) return;
  const w = mapEl.clientWidth;
  const h = mapEl.clientHeight;
  if (w === lastW && h === lastH) return;
  lastW = w;
  lastH = h;
  map.resize();
}, 160);
new ResizeObserver(onResize).observe(mapEl);

boot();
