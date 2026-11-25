// 往期版次：早晚两期列表、归档弹层、相邻版次翻页与按需载入。
import {
  editionLabel, editionSortKey, publicEditions, publicRole, publicLabel,
  dateMD, esc, editionKind, fmtClock, writeHash,
} from "./util.js";
import { fetchImmutableJSON, fetchLiveJSON } from "./data-cache.js";

/* ---------- 版次翻页与往期 ---------- */
const WEEK = "日一二三四五六";
const bjToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(new Date());

export function createArchive({ state, getEl, onResetUi, onRender, onFail }) {
  const archiveModal = getEl("archiveModal");
  // 窄屏顶栏放不下「11月24日 15:00 收盘」，换成紧凑的「11/24 收盘」
  const narrow = matchMedia("(max-width: 420px)");
  // 观众只看每天早报 / 晚报两期（加最新一版）：翻页、往期弹层都走这份列表
  const pubList = () => publicEditions(state.index.length ? state.index : state.ed ? [{ id: state.ed.id }] : []);
  const latestId = () => state.index[0]?.id ?? state.ed?.id;
  const edLabel = (id) => publicLabel(id, latestId(), { compact: narrow.matches });
  narrow.addEventListener("change", () => { if (state.ed) getEl("edLabel").textContent = edLabel(state.ed.id); });

  function renderArchive() {
    // 弹层说明写在 index.html 的静态文案里，按现行 7 档排期就地纠正
    const entries = pubList();
    if (state.ed?.id && !entries.some((x) => x.id === state.ed.id)) {
      entries.push({ id: state.ed.id, generated: state.ed.generated, headline: state.ed.headline, stories: state.ed.stats?.stories ?? state.ed.stories?.length });
    }
    const days = new Map();
    for (const x of entries.sort((a, b) => editionSortKey(b.id) - editionSortKey(a.id) || String(b.id).localeCompare(String(a.id)))) {
      const day = String(x.id).slice(0, 10);
      if (!days.has(day)) days.set(day, []);
      days.get(day).push(x);
    }
    const today = bjToday();
    getEl("archiveList").innerHTML = days.size ? [...days].map(([day, rows]) => {
      const [y, m, d] = day.split("-").map(Number);
      const wd = Number.isFinite(y) ? `周${WEEK[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]}` : "";
      return `<section class="ar-day"><h3><span>${dateMD(day, "zh") || esc(day)}</span>${wd ? `<em>${wd}</em>` : ""}${day === today ? `<em class="ar-today">今天</em>` : ""}</h3>
        <div class="ar-row">${rows.map((x) => {
          const role = publicRole(x.id, latestId());
          const kind = role.kind || editionKind(x);
          const isCur = x.id === state.ed?.id;
          const isNew = x.id === latestId();
          const n = Number(x.stories);
          return `<button type="button" class="ar-item k-${kind}${isCur ? " is-cur" : ""}" data-archive-id="${esc(x.id)}"${isCur ? ` aria-current="true"` : ""}>
            <span class="ar-top"><span class="ed-kind" data-kind="${kind}">${esc(role.zh)}</span>${isNew && role.zh !== "最新" ? `<span class="ar-cur">最新</span>` : ""}${x.generated ? `<span class="num">${fmtClock(x.generated)} 更新</span>` : ""}${Number.isFinite(n) && n > 0 ? `<span class="num">${n} 件</span>` : ""}${isCur ? `<span class="ar-cur">正在看</span>` : ""}</span>
            <span class="ar-hl">${esc(x.headline || editionLabel(x.id))}</span>
          </button>`;
        }).join("")}</div></section>`;
    }).join("") : `<p class="empty">暂无往期版次。</p>`;
  }

  function openArchive() {
    renderArchive();
    if (!archiveModal.open) archiveModal.showModal();
    document.body.classList.add("modal-on");
    archiveModal.querySelector(".is-cur")?.scrollIntoView({ block: "nearest" });
  }
  function closeArchive() {
    if (archiveModal.open) archiveModal.close();
  }
  archiveModal.addEventListener("close", () => document.body.classList.remove("modal-on"));

  // step = 1 往更早，-1 往更新；只在早晚两期（+最新）之间翻
  function switchEditionBy(step) {
    const key = editionSortKey(state.ed?.id);
    const pub = pubList();
    const next = step > 0 ? pub.find((x) => editionSortKey(x.id) < key) : [...pub].reverse().find((x) => editionSortKey(x.id) > key);
    if (next) loadAndApply(next.id);
  }
  // 切到某一版：最新版不写 #e=，往期写 #e=<id> 方便分享
  async function loadAndApply(id) {
    const latest = state.index[0]?.id;
    try {
      const ed = await loadEdition(id, latest);
      const keepE = ed.id !== latest;
      applyEdition(ed, { keepE });
      writeHash({ e: keepE ? ed.id : null });
      closeArchive();
    } catch (err) { onFail(err); }
  }
  /* ---------- 载入 ---------- */
  async function loadEdition(id, latest, { revalidate = true } = {}) {
    if (!id || (latest && id === latest)) return fetchLiveJSON("data/latest.json", { revalidate, priority: "high" });
    try { return await fetchImmutableJSON(`data/editions/${encodeURIComponent(id)}.json`, { priority: "high" }); }
    catch (err) { if (latest) return fetchLiveJSON("data/latest.json", { revalidate, priority: "high" }); throw err; }
  }
  function applyEdition(ed, { keepE = false, prefetched = null } = {}) {
    state.ed = ed;
    state.keepE = keepE;
    onResetUi?.(keepE);
    onRender?.(prefetched);
  }

  document.addEventListener("click", (e) => {
    const t = e.target;
    const nav = t.closest("[data-ed-nav]");
    if (nav) { switchEditionBy(nav.dataset.edNav === "prev" ? 1 : -1); return; }
    if (t.closest("#edPick")) { openArchive(); return; }
    // 点遮罩（dialog 自身，内容区之外）或关闭键收起
    if (t === archiveModal || t.closest("#archiveClose")) { closeArchive(); return; }
    const item = t.closest("[data-archive-id]");
    if (item) {
      if (item.dataset.archiveId === state.ed?.id) closeArchive();
      else loadAndApply(item.dataset.archiveId);
    }
  });

  return { narrow, pubList, latestId, edLabel, renderArchive, openArchive, closeArchive, switchEditionBy, loadAndApply, loadEdition, applyEdition };
}
