// 五件大事、要闻、主线、事件关联、数据面板。
import {
  CAT, CAT_KEYS, REGIONS, color, esc, sev, oneSentence,
  CP_ZH, CUR_ZH, DISASTER_ZH, fmtClock, editionLabel,
} from "./util.js";

const YIELD_ZH = { US: "美国", DE: "德国", JP: "日本" };

function curveD(curve, w, h, pad = 6) {
  const vs = curve.map((p) => p[2]);
  const lo = Math.min(...vs) - 0.05;
  const hi = Math.max(...vs) + 0.05;
  const X = (t) => pad + (Math.log(t + 1) / Math.log(31)) * (w - pad * 2);
  const Y = (v) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - pad * 2);
  return curve.map((p, i) => `${i ? "L" : "M"}${X(p[1]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join("");
}
const inverted = (v) => {
  const g2 = v.curve.find((p) => p[0] === "2Y")?.[2];
  const g10 = v.curve.find((p) => p[0] === "10Y")?.[2];
  return g2 != null && g10 != null && g2 > g10;
};

export function createPanels({ onPick, onRegion }) {
  const topEl = document.getElementById("top5");
  const panelsEl = document.getElementById("panels");
  const regionsEl = document.getElementById("regions");

  let ed = null;
  let byId = new Map();
  let links = [];
  let threads = [];
  let region = "global";
  let cat = "all";
  let sel = null;

  /* ---------- 地区 / 类别 ---------- */
  const regionChips = () => REGIONS.map((r) =>
    `<button type="button" data-region="${r.id}" aria-pressed="${r.id === region}">${r.zh}</button>`).join("");

  function setRegion(id, { notify = true } = {}) {
    region = REGIONS.some((r) => r.id === id) ? id : "global";
    syncChips();
    renderNews();
    if (notify) onRegion(region);
  }

  function syncChips() {
    if (regionsEl) regionsEl.innerHTML = regionChips();
    const nr = document.getElementById("newsRegions");
    if (nr) nr.innerHTML = REGIONS.map((r) =>
      `<button type="button" data-region="${r.id}" aria-pressed="${r.id === region}">${r.zh}</button>`).join("");
    const cc = document.getElementById("catChips");
    if (cc) {
      const cats = ["all", ...CAT_KEYS.filter((c) => (ed.stories || []).some((s) => s.cat === c))];
      cc.innerHTML = cats.map((c) =>
        `<button type="button" data-cat="${c}" aria-pressed="${c === cat}">${c === "all" ? "全部" : CAT[c]}</button>`).join("");
    }
  }

  /* ---------- 五件大事 ---------- */
  function renderTop5() {
    const list = (ed.top || []).map((id) => byId.get(id)).filter(Boolean);
    const five = list.length ? list.slice(0, 5) : [...(ed.stories || [])].sort((a, b) => (b.imp || 0) - (a.imp || 0)).slice(0, 5);
    topEl.innerHTML = five.map((s, i) => {
      const [sv, sc] = sev(s.imp);
      return `<button class="topcard${s.id === sel ? " sel" : ""}" type="button" data-id="${s.id}" style="--card-cat:${color(s.cat)}">
        <span class="topcard-top"><span class="topcard-num mono">${i + 1}</span><span class="topcard-sev" style="background:${sc}">${sv}</span></span>
        <span class="topcard-title">${esc(s.title)}</span>
        <span class="topcard-brief">${esc(oneSentence(s.brief))}</span>
        <span class="topcard-place mono">${esc(s.place)}</span>
      </button>`;
    }).join("");
  }

  /* ---------- 要闻 ---------- */
  function row(s, extra = false) {
    const [sv, sc] = sev(s.imp);
    return `<button class="row${s.id === sel ? " sel" : ""}${extra ? " extra" : ""}" type="button" data-id="${s.id}">
      <span class="bar" style="background:${color(s.cat)}"></span>
      <span class="row-main"><span class="row-title">${esc(s.title)}</span>
      <span class="row-meta">${esc(s.place)} · ${s.n || 0} 篇报道</span></span>
      <span class="sev" style="background:${sc}">${sv}</span>
    </button>`;
  }

  function renderNews() {
    if (!ed) return;
    const list = (ed.stories || [])
      .filter((s) => (cat === "all" || s.cat === cat) && (region === "global" || s.region === region))
      .sort((a, b) => (b.imp || 0) - (a.imp || 0) || a.id - b.id);
    const n = document.getElementById("newsN");
    if (n) n.textContent = `${list.length} 件`;
    const body = document.getElementById("newsList");
    const panel = document.getElementById("p-news");
    if (panel) panel.classList.remove("more-open");
    if (body) {
      if (!list.length) {
        body.innerHTML = `<p class="muted-note">这个筛选下今天没有事件，换一个地区或类别看看。</p>`;
        return;
      }
      const cap = 12;
      const rows = list.map((s, i) => row(s, i >= cap)).join("");
      const more = list.length > cap
        ? `<button class="more" type="button" data-more="news">还有 ${list.length - cap} 件，点开看全部</button>`
        : "";
      body.innerHTML = rows + more;
    }
  }

  /* ---------- 面板 ---------- */
  function threadPanel() {
    if (!threads.length) return "";
    return `<article class="panel">
      <header><h3>主线</h3><span class="tag">${threads.length} 条</span></header>
      <div class="body">${threads.map((t) => {
        const ids = (t.story_ids || []).map((id) => byId.get(id)).filter(Boolean);
        const hist = (t.history || []).map((h) =>
          `<div>${esc(editionLabel(h.edition))}：${esc(h.note)}</div>`).join("");
        return `<div class="thread">
          <div class="thread-h"><b>${esc(t.name)}</b><span>${ids.length} 件事</span></div>
          <p>${esc(t.note)}</p>
          <div class="th-ids">${ids.map((s) =>
            `<button class="mini" type="button" data-id="${s.id}">${esc(s.title)}</button>`).join("")}</div>
          ${hist ? `<div class="th-hist">前几版：${hist}</div>` : ""}
        </div>`;
      }).join("")}</div>
    </article>`;
  }

  function linkPanel() {
    if (!links.length) return "";
    const cap = 8;
    return `<article class="panel" id="p-links">
      <header><h3>事件关联</h3><span class="tag">${links.length} 条</span></header>
      <div class="body">${links.map((l, i) => {
        const A = byId.get(l.a);
        const B = byId.get(l.b);
        if (!A || !B) return "";
        return `<button class="link${i >= cap ? " extra" : ""}" type="button" data-id="${A.id}">
          <span class="link-r">${esc(l.reason)}</span>
          <span class="link-ab">${esc(A.title)}<i>↔</i>${esc(B.title)}</span>
        </button>`;
      }).join("")}${links.length > cap
        ? `<button class="more" type="button" data-more="links">还有 ${links.length - cap} 条，点开看全部</button>` : ""}</div>
    </article>`;
  }

  function cpPanel() {
    const cps = (ed.data?.chokepoints || []).filter((c) => c.base >= 2)
      .sort((a, b) => Math.abs((b.week - b.base) / b.base) - Math.abs((a.week - a.base) / a.base));
    if (!cps.length) return "";
    const rows = cps.slice(0, 16).map((c, i) => {
      const ch = ((c.week - c.base) / Math.max(c.base, 1)) * 100;
      const col = Math.abs(ch) < 8 ? "inherit" : ch < 0 ? "#ff7a6b" : "#36d6c3";
      const sp = c.spark || [];
      const mx = Math.max(...sp, 1);
      const pts = sp.map((v, i) =>
        `${((i / Math.max(sp.length - 1, 1)) * 76).toFixed(1)},${(16 - (v / mx) * 14).toFixed(1)}`).join(" ");
      return `<tr class="${i >= 10 ? "extra" : ""}">
        <td class="zh">${esc(c.name_zh || CP_ZH[c.name] || c.name)}</td>
        <td class="n">${c.week}</td>
        <td class="n" style="color:${col}">${ch >= 0 ? "+" : ""}${ch.toFixed(0)}%</td>
        <td><svg width="76" height="18" viewBox="0 0 76 18" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${col === "inherit" ? "#6b727d" : col}" stroke-width="1.2"/></svg></td>
      </tr>`;
    }).join("");
    return `<article class="panel">
      <header><h3>海上咽喉</h3><span class="tag">PORTWATCH</span></header>
      <p class="note">${esc(ed.data_notes?.chokepoints || "")}</p>
      <div class="body"><table class="d">
        <thead><tr><th>通道</th><th>日均</th><th>变化</th><th>六周走势</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>${cps.length > 10 ? `<button class="more" type="button" data-more="cp">还有 ${cps.length - 10} 条通道</button>` : ""}</div>
      <div class="panel-foot">近 7 天日均船舶通过量 vs 前 4 周 · IMF PortWatch</div>
    </article>`;
  }

  function yieldPanel() {
    const ys = Object.entries(ed.data?.yields || {}).filter(([k]) => YIELD_ZH[k]);
    if (!ys.length) return "";
    const cards = ys.map(([k, v]) => {
      const inv = inverted(v);
      const d = curveD(v.curve, 200, 84, 8);
      const pts = v.curve.map((p) => {
        const vs = v.curve.map((x) => x[2]);
        const lo = Math.min(...vs) - 0.05;
        const hi = Math.max(...vs) + 0.05;
        const x = 8 + (Math.log(p[1] + 1) / Math.log(31)) * (200 - 16);
        const y = 84 - 8 - ((p[2] - lo) / (hi - lo || 1)) * (84 - 16);
        return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.1" fill="#e8eaed"/>`;
      }).join("");
      const picks = v.curve.filter((p) => ["2Y", "10Y", "30Y"].includes(p[0]));
      return `<div><b>${YIELD_ZH[k]}国债</b>
        <div class="v">${esc(v.date)} · ${inv ? '<span style="color:var(--crit)">倒挂</span>' : "正常"}</div>
        <svg viewBox="0 0 200 84" preserveAspectRatio="none" aria-hidden="true">
          <path d="${d}" fill="none" stroke="${inv ? "#ff4d4f" : "#ffc53d"}" stroke-width="2" vector-effect="non-scaling-stroke"/>${pts}
        </svg>
        <div class="v">${picks.map((p) => `${p[0]} ${p[2].toFixed(2)}%`).join(" · ")}</div></div>`;
    }).join("");
    return `<article class="panel">
      <header><h3>国债收益率曲线</h3><span class="tag">RATES</span></header>
      <p class="note">${esc(ed.data_notes?.yields || "")}</p>
      <div class="body"><div class="curves">${cards}</div></div>
      <div class="panel-foot">美国财政部 · 德国联邦银行 · 日本财务省</div>
    </article>`;
  }

  function fxPanel() {
    const fx = ed.data?.fx;
    const change = fx?.change || {};
    const rows = Object.entries(change).filter(([c]) => CUR_ZH[c]).sort((a, b) => b[1] - a[1]);
    if (!rows.length) return "";
    const max = Math.max(...rows.map(([, v]) => Math.abs(v)), 0.5);
    const bars = rows.map(([c, v], i) => {
      const w = Math.max((Math.abs(v) / max) * 50, 0.8);
      return `<div class="fxbar${i >= 12 ? " extra" : ""}"><span>${CUR_ZH[c]}</span>
        <span class="track"><span class="fill" style="${v >= 0 ? "left:50%" : `left:${50 - w}%`};width:${w}%;background:${v >= 0 ? "var(--up)" : "var(--down)"}"></span></span>
        <span class="n" style="color:${v >= 0 ? "var(--up)" : "var(--down)"}">${v > 0 ? "+" : ""}${v.toFixed(2)}%</span></div>`;
    }).join("");
    return `<article class="panel">
      <header><h3>汇率一周（对美元）</h3><span class="tag">FX</span></header>
      <p class="note">${esc(ed.data_notes?.fx || "")}</p>
      <div class="body" style="padding-block:6px">${bars}${rows.length > 12 ? `<button class="more" type="button" data-more="fx">还有 ${rows.length - 12} 种货币</button>` : ""}</div>
      <div class="panel-foot">${esc(fx.from)} → ${esc(fx.to)} · 欧洲央行参考汇率</div>
    </article>`;
  }

  function dangerPanel() {
    const quakes = [...(ed.data?.quakes || [])].sort((a, b) => b.mag - a.mag).slice(0, 12);
    const disasters = (ed.data?.disasters || []).slice(0, 8);
    if (!quakes.length && !disasters.length) return "";
    const qItems = quakes.map((q, i) => `<div class="danger-item${i >= 6 ? " extra" : ""}">
      <span class="mag" style="color:var(--high)">${q.mag.toFixed(1)}</span>
      <span class="nm">${esc(q.place_zh || q.place)}</span>
      <span class="mt">${fmtClock(q.time)} 北京 · 深 ${Math.round(q.depth)} 公里</span>
    </div>`).join("");
    const dItems = disasters.map((d, i) => `<div class="danger-item${i >= 4 ? " extra" : ""}">
      <span class="mag" style="color:var(--c-society)">${esc(DISASTER_ZH[d.type] || d.type)}</span>
      <span class="nm">${esc(d.name)}</span>
      <span class="mt">${esc(d.country)} · ${esc(d.level)}</span>
    </div>`).join("");
    return `<article class="panel">
      <header><h3>地震与灾害</h3><span class="tag">USGS · GDACS</span></header>
      <p class="note">${esc(ed.data_notes?.quakes || "")}</p>
      <div class="body danger-list">
        ${quakes.length ? `<div class="danger-head">地震（按震级）</div>${qItems}` : ""}
        ${disasters.length ? `<div class="danger-head">灾害预警</div>${dItems}` : ""}
        ${quakes.length + disasters.length > 10 ? `<button class="more" type="button" data-more="danger">还有 ${quakes.length + disasters.length - 10} 条</button>` : ""}
      </div>
    </article>`;
  }

  function renderPanels() {
    const parts = [
      `<article class="panel wide" id="p-news">
        <header><h3>全部要闻</h3><span class="tag" id="newsN"></span></header>
        <div class="chips" id="catChips"></div>
        <div class="chips regions-row" id="newsRegions"></div>
        <div class="body" id="newsList"></div>
        <div class="panel-foot">按重要程度排 · 标题来自各家媒体的公开报道</div>
      </article>`,
      threadPanel(),
      linkPanel(),
      cpPanel(),
      yieldPanel(),
      fxPanel(),
      dangerPanel(),
    ].filter(Boolean);
    panelsEl.innerHTML = parts.join("");
  }

  /* ---------- 交互 ---------- */
  topEl.addEventListener("click", (e) => {
    const c = e.target.closest("[data-id]");
    if (c) onPick(Number(c.dataset.id), { fromCard: true });
  });

  panelsEl.addEventListener("click", (e) => {
    const more = e.target.closest("[data-more]");
    if (more) {
      const panel = more.closest(".panel");
      if (panel) panel.classList.add("more-open");
      return;
    }
    const r = e.target.closest("[data-region]");
    if (r) { setRegion(r.dataset.region); return; }
    const c = e.target.closest("[data-cat]");
    if (c) { cat = c.dataset.cat; syncChips(); renderNews(); return; }
    const b = e.target.closest("[data-id]");
    if (b) onPick(Number(b.dataset.id));
  });

  if (regionsEl) {
    regionsEl.addEventListener("click", (e) => {
      const b = e.target.closest("[data-region]");
      if (b) setRegion(b.dataset.region);
    });
  }

  function render(edition) {
    ed = edition;
    byId = new Map((ed.stories || []).map((s) => [s.id, s]));
    links = (ed.links || []).filter((l) => byId.has(l.a) && byId.has(l.b));
    threads = ed.threads || [];
    sel = null;
    region = "global";
    cat = "all";
    renderTop5();
    renderPanels();
    syncChips();
    renderNews();
  }

  function setSelected(id) {
    sel = id;
    topEl.querySelectorAll(".topcard").forEach((c) => c.classList.toggle("sel", Number(c.dataset.id) === id));
    panelsEl.querySelectorAll(".row").forEach((r) => r.classList.toggle("sel", Number(r.dataset.id) === id));
  }

  return { render, setSelected, setRegion, getRegion: () => region };
}
