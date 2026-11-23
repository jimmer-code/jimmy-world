// 地图：以 150°E 为中心的平面世界地图，事件点、关联弧线、数据图层、缩放与飞行。
import { color, esc, CP_ZH, CUR_ZH, ISO_CUR, clamp, prefersReducedMotion, fmtClock } from "./util.js";

const YIELD_AT = {
  US: { zh: "美国", lat: 39.5, lng: -98.4 },
  DE: { zh: "德国", lat: 51.2, lng: 10.4 },
  JP: { zh: "日本", lat: 36.2, lng: 138.2 },
};
const MAJOR_CP = new Set([
  "Strait of Hormuz", "Suez Canal", "Bab el-Mandeb Strait", "Malacca Strait",
  "Panama Canal", "Taiwan Strait",
]);
const COUNTRY_LABELS = ["CHN", "USA", "RUS", "BRA", "IND", "AUS", "CAN", "DZA", "KAZ", "COD", "MNG", "SAU", "IRN", "IDN", "MEX", "ARG", "SDN", "LBY", "EGY", "NER", "MLI", "TCD", "AGO", "GRL", "NZL", "PER"];
// 地区包围盒（西经, 南纬, 东经, 北纬）；只用来决定飞到哪儿
const REGION_BOX = {
  asia: [26, -11, 150, 56],
  europe: [-12, 35, 46, 71],
  mideast: [24, 11, 64, 42],
  africa: [-19, -36, 52, 37],
  americas: [-168, -56, -31, 72],
  oceania: [110, -49, 179, -6],
};
export function createMap({ el, onSelect }) {
  const svg = d3.select(el).append("svg")
    .attr("class", "world")
    .attr("role", "img")
    .attr("aria-label", "世界地图：今天的大事发生在哪里");
  const gRoot = svg.append("g");
  const gGrat = gRoot.append("g");
  const gLand = gRoot.append("g");
  const gCLab = gRoot.append("g");
  const gArc = gRoot.append("g");
  const gShip = gRoot.append("g");
  const gYield = gRoot.append("g");
  const gQuake = gRoot.append("g");
  const gEv = gRoot.append("g");
  const gLab = gRoot.append("g");
  const tipEl = document.getElementById("tip");

  let edition = null;
  let geo = null;
  let stories = [];
  let byId = new Map();
  let links = [];
  let warIso = new Set();
  let fxChange = {};
  let proj = d3.geoNaturalEarth1().rotate([-150, 0]);
  let path = d3.geoPath(proj);
  let W = 0, H = 0, K = 1, selId = null;
  let markers = [];
  let pinned = false;
  let rightInset = 0;

  const layer = { story: true, links: true, war: true, quake: true, ships: true, yields: true, fx: false };

  /* ---------- 投影与尺寸 ---------- */
  let homeT = d3.zoomIdentity;

  function bandBox() {
    // 经纬度包围带在地图上的像素范围（x 只取一条纬线采样，避免跨 180° 的跳变）
    let x0 = Infinity, x1 = -Infinity;
    for (let lng = -180; lng <= 180; lng += 1) {
      const x = proj([lng, 0])[0];
      if (!Number.isFinite(x)) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
    }
    const yTop = proj([0, 84])[1];
    const yBot = proj([0, -58])[1];
    return { x0, x1, y0: Math.min(yTop, yBot), y1: Math.max(yTop, yBot) };
  }

  function fit() {
    W = el.clientWidth || 800;
    H = el.clientHeight || 500;
    svg.attr("viewBox", `0 0 ${W} ${H}`);
    const pad = 10;
    const narrow = isNarrow();
    // 旋转中心：桌面固定 150°E；手机按五件大事的经度范围取弧中点，必要时把亚洲一起带进画面
    let rot = 150;
    const pts = topStories(5);
    if (narrow && pts.length) {
      const lngs = pts.map((s) => s.lng);
      const arc = lngArc(lngs);
      const off = ((ASIA_LNG - arc.center + 540) % 360) - 180;
      if (Math.abs(off) > arc.span / 2) lngs.push(ASIA_LNG);
      rot = lngArc(lngs).center;
    } else if (narrow) {
      rot = ASIA_LNG;
    }
    proj.rotate([-rot, 0]).scale(100).translate([0, 0]);
    path = d3.geoPath(proj);
    const b = bandBox();
    const bw = b.x1 - b.x0;
    const bh = b.y1 - b.y0;
    const kw = (W - pad * 2) / bw;
    const kh = (H - pad * 2) / bh;
    // 基准比例：整条纬度带都放进视野（手机再用五件大事的包围盒换初始视野）
    const k = Math.min(kw, kh);
    const bw2 = bw * k;
    const bh2 = bh * k;
    const tx = pad + (W - pad * 2 - bw2) / 2 - b.x0 * k;
    const ty = pad + (H - pad * 2 - bh2) / 2 - b.y0 * k;
    proj.scale(100 * k).translate([tx, ty]);
    path = d3.geoPath(proj);
    zoom.translateExtent([[b.x0 * k + tx, b.y0 * k + ty], [b.x1 * k + tx, b.y1 * k + ty]]);
    homeT = d3.zoomIdentity;
    if (narrow) {
      // 初始视野：五件大事 + 亚洲锚点的投影包围盒，四周留边距，保证都在画面里
      const anchors = pts.map((s) => proj([s.lng, s.lat])).filter((p) => Number.isFinite(p[0]));
      anchors.push(proj([ASIA_LNG, 22]));
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const p of anchors) {
        if (!Number.isFinite(p[0])) continue;
        x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]);
        y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]);
      }
      if (Number.isFinite(x0)) {
        const m = 24;
        const bk = clamp(Math.min(
          (W - m * 2) / Math.max(x1 - x0, 1),
          (H - m * 2) / Math.max(y1 - y0, 1),
        ), 1, 2.6);
        const cx = (x0 + x1) / 2;
        const cy = (y0 + y1) / 2;
        homeT = d3.zoomIdentity.translate(W / 2 - cx * bk, H / 2 - cy * bk).scale(bk);
      }
    }
  }

  const P = (s) => proj([s.lng, s.lat]);
  const isNarrow = () => window.matchMedia("(max-width: 760px)").matches;

  const ASIA_LNG = 105;
  function topStories(n = 5) {
    return (edition?.top || []).slice(0, n)
      .map((id) => byId.get(id))
      .filter((s) => s && Number.isFinite(s.lng) && Number.isFinite(s.lat));
  }
  // 几个经度里最短的一段弧：弧中点和弧宽（0～360°）
  function lngArc(lngs) {
    const a = [...new Set(lngs.map((v) => (((v % 360) + 540) % 360) - 180))].sort((x, y) => x - y);
    if (!a.length) return { center: 150, span: 0 };
    if (a.length === 1) return { center: a[0], span: 0 };
    let gap = -1, idx = 0;
    for (let i = 0; i < a.length; i++) {
      const next = i + 1 < a.length ? a[i + 1] : a[0] + 360;
      if (next - a[i] > gap) { gap = next - a[i]; idx = (i + 1) % a.length; }
    }
    const span = 360 - gap;
    let center = a[idx] + span / 2;
    center = (((center % 360) + 540) % 360) - 180;
    return { center, span };
  }

  /* ---------- 屏幕大小恒定的标记 ---------- */
  function setPos(node, x, y) {
    node.__p = [x, y];
    node.setAttribute("transform", `translate(${x},${y}) scale(${1 / K})`);
  }
  function rescale() {
    const inv = 1 / K;
    for (const n of markers) {
      if (n.__p) n.setAttribute("transform", `translate(${n.__p[0]},${n.__p[1]}) scale(${inv})`);
    }
  }
  function collectMarkers() {
    markers = [
      ...gEv.selectAll("g.ev").nodes(),
      ...gLab.selectAll("g.ev-label").nodes(),
      ...gShip.selectAll("g.ship").nodes(),
      ...gYield.selectAll("g.yieldcard").nodes(),
      ...gQuake.selectAll("g.q").nodes(),
      ...gCLab.selectAll("g.clab").nodes(),
    ];
  }

  /* ---------- 缩放 ---------- */
  const zoom = d3.zoom()
    .scaleExtent([1, 14])
    .on("zoom", (ev) => {
      K = ev.transform.k;
      gRoot.attr("transform", ev.transform);
      rescale();
      applyVisibility();
    })
    .on("end", () => {
      placeLabels();
      rescale();
      cull();
    });
  svg.call(zoom).on("dblclick.zoom", null);

  function flyTo(t, dur = 650) {
    svg.transition().duration(prefersReducedMotion() ? 0 : dur).call(zoom.transform, t);
  }
  function zoomBy(f) {
    const t = d3.zoomTransform(svg.node());
    const k = clamp(t.k * f, 1, 14);
    const cx = W / 2;
    const cy = H / 2;
    flyTo(d3.zoomIdentity
      .translate(cx - (cx - t.x) * (k / t.k), cy - (cy - t.y) * (k / t.k))
      .scale(k), 260);
  }
  function reset() {
    flyTo(homeT, 450);
  }
  function resetNow() {
    svg.call(zoom.transform, homeT);
  }

  /* ---------- 绘制 ---------- */
  function drawCountries() {
    const feats = geo.features.filter((f) => f.properties.iso !== "ATA");
    gLand.selectAll("path.country")
      .data(feats, (f) => f.properties.iso)
      .join("path")
      .attr("class", "country")
      .attr("d", path)
      .attr("tabindex", -1)
      .on("pointermove", function (ev, f) {
        if (ev.pointerType === "touch" || pinned) return;
        countryTip(ev, f);
      })
      .on("pointerleave", function () {
        if (!pinned) hideTip();
      })
      .on("click", function (ev, f) {
        ev.stopPropagation();
        countryCard(ev, f);
      });
  }

  function drawCountryLabels() {
    const feats = geo.features.filter((f) => COUNTRY_LABELS.includes(f.properties.iso));
    gCLab.selectAll("g.clab")
      .data(feats, (f) => f.properties.iso)
      .join("g")
      .attr("class", "clab")
      .each(function (f) {
        const c = path.centroid(f);
        if (!Number.isFinite(c[0]) || !Number.isFinite(c[1])) return;
        setPos(this, c[0], c[1]);
        d3.select(this).selectAll("text").data([f]).join("text")
          .attr("class", "clabel")
          .attr("dy", "0.35em")
          .text(f.properties.zh || "");
      });
  }

  const arcD = (l) => {
    const A = byId.get(l.a);
    const B = byId.get(l.b);
    if (!A || !B) return null;
    return path({ type: "LineString", coordinates: [[A.lng, A.lat], [B.lng, B.lat]] });
  };
  function drawArcs() {
    gArc.selectAll("path.arc")
      .data(links, (l) => `${l.a}-${l.b}`)
      .join("path")
      .attr("class", "arc")
      .attr("stroke", (l) => color(byId.get(l.a).cat))
      .attr("d", arcD)
      .attr("tabindex", -1)
      .on("pointermove", (ev, l) => {
        if (pinned) return;
        const A = byId.get(l.a);
        const B = byId.get(l.b);
        tipAt(ev.clientX, ev.clientY,
          `<b>${esc(l.reason)}</b><span class="tip-m">${esc(A.title)} ↔ ${esc(B.title)}</span>`);
      })
      .on("pointerleave", () => { if (!pinned) hideTip(); })
      .on("click", (ev, l) => { ev.stopPropagation(); onSelect(l.a); });
  }

  function textW(str, fs) {
    let w = 0;
    for (const ch of String(str)) w += /[\u2e80-\u9fff\uff00-\uffef]/.test(ch) ? fs : fs * 0.6;
    return w;
  }

  function drawShips() {
    const all = edition.data?.chokepoints || [];
    const cps = all.filter((c) => c.base >= 2 || MAJOR_CP.has(c.name));
    const sel = gShip.selectAll("g.ship")
      .data(cps, (c) => c.name)
      .join((enter) => {
        const g = enter.append("g").attr("class", "ship").attr("tabindex", 0).attr("role", "button");
        g.append("rect");
        g.append("text");
        return g;
      });
    sel.each(function (c) {
      const name = (c.name_zh || CP_ZH[c.name] || c.name).replace(/海峡|运河|通道/, "");
      const ch = ((c.week - c.base) / Math.max(c.base, 1)) * 100;
      const col = Math.abs(ch) < 8 ? "#949ba6" : ch < 0 ? "#ff7a6b" : "#36d6c3";
      const label = `◆ ${name} ${ch >= 0 ? "+" : ""}${ch.toFixed(0)}%`;
      const p = proj([c.lng, c.lat]);
      this.__w = textW(label, 11) + 16;
      this.__h = 20;
      // 分级：六个主要通道常在；其余通道变化 ≥20% 且日均 ≥5 艘的也常在，其余放大后才出现
      this.__base = MAJOR_CP.has(c.name) || (Math.abs(ch) >= 20 && c.base >= 5);
      this.__rank = MAJOR_CP.has(c.name) ? 0 : 1;
      this.__abs = Math.abs(ch);
      setPos(this, p[0], p[1]);
      const n = d3.select(this);
      n.select("rect").attr("stroke", col);
      n.select("text").attr("fill", col).text(label);
      n.attr("aria-label", `${CP_ZH[c.name] || c.name_zh || c.name}，近 7 天日均 ${c.week} 艘`);
    })
      .on("pointermove", (ev, c) => {
        if (pinned) return;
        const ch = ((c.week - c.base) / Math.max(c.base, 1)) * 100;
        tipAt(ev.clientX, ev.clientY,
          `<b>${esc(c.name_zh || CP_ZH[c.name] || c.name)}</b>` +
          `<span class="tip-m">近 7 天日均 ${c.week} 艘，前 4 周 ${c.base} 艘（${ch >= 0 ? "+" : ""}${ch.toFixed(0)}%）</span>` +
          `<span class="tip-m">油轮 ${c.tanker} · 集装箱 ${c.container} · 截至 ${esc(c.asof)}</span>`);
      })
      .on("pointerleave", () => { if (!pinned) hideTip(); })
      .on("keydown", (ev, c) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          const p = proj([c.lng, c.lat]);
          const r = el.getBoundingClientRect();
          tipAt(r.left + p[0], r.top + p[1],
            `<b>${esc(c.name_zh || CP_ZH[c.name] || c.name)}</b><span class="tip-m">近 7 天日均 ${c.week} 艘，前 4 周 ${c.base} 艘</span>`, true);
        }
      });
  }

  // 芯片的候选位置：左右上下 + 四个斜角，事件点/标题优先，芯片换着放
  const CHIP_SIDES = [
    ["right", 4, 0], ["left", -4, 0], ["below", 0, 4], ["above", 0, -4],
    ["right-up", 4, -14], ["right-down", 4, 14], ["left-up", -4, -14], ["left-down", -4, 14],
    ["right-up", 4, -30], ["right-down", 4, 30], ["left-up", -4, -30], ["left-down", -4, 30],
  ];
  function chipLayout(node, side) {
    const w = node.__w;
    const h = node.__h;
    const mode = side[0], dx = side[1], dy = side[2];
    const n = d3.select(node);
    const rect = n.select("rect");
    const text = n.select("text");
    let x, y, tx, ty;
    if (mode === "left") { x = dx - w; y = dy - h / 2; tx = x + 6; ty = dy + 4; }
    else if (mode === "right") { x = dx; y = dy - h / 2; tx = x + 6; ty = dy + 4; }
    else if (mode === "above") { x = dx - w / 2; y = dy - h; tx = x + 6; ty = y + 14; }
    else { x = dx - w / 2; y = dy; tx = x + 6; ty = y + 14; }
    rect.attr("x", x).attr("y", y).attr("width", w).attr("height", h).attr("rx", 3);
    text.attr("x", tx).attr("y", ty).attr("text-anchor", "start");
  }
  function chipBox(p, w, h, side, k) {
    const ow = w / k, oh = h / k, ox = side[1] / k, oy = side[2] / k;
    if (side[0] === "left") return { x1: p[0] + ox - ow, y1: p[1] + oy - oh / 2, x2: p[0] + ox, y2: p[1] + oy + oh / 2 };
    if (side[0] === "right") return { x1: p[0] + ox, y1: p[1] + oy - oh / 2, x2: p[0] + ox + ow, y2: p[1] + oy + oh / 2 };
    if (side[0] === "above") return { x1: p[0] + ox - ow / 2, y1: p[1] + oy - oh, x2: p[0] + ox + ow / 2, y2: p[1] + oy };
    return { x1: p[0] + ox - ow / 2, y1: p[1] + oy, x2: p[0] + ox + ow / 2, y2: p[1] + oy + oh };
  }

  function curveD(curve, x0, y0, w, h) {
    const vs = curve.map((p) => p[2]);
    const lo = Math.min(...vs) - 0.05;
    const hi = Math.max(...vs) + 0.05;
    const X = (t) => x0 + (Math.log(t + 1) / Math.log(31)) * w;
    const Y = (v) => y0 + h - ((v - lo) / (hi - lo || 1)) * h;
    return curve.map((p, i) => `${i ? "L" : "M"}${X(p[1]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join("");
  }

  const inverted = (v) => {
    const g2 = v.curve.find((p) => p[0] === "2Y")?.[2];
    const g10 = v.curve.find((p) => p[0] === "10Y")?.[2];
    return g2 != null && g10 != null && g2 > g10;
  };

  function drawYields() {
    const rows = Object.entries(edition.data?.yields || {}).filter(([k]) => YIELD_AT[k]);
    const sel = gYield.selectAll("g.yieldcard")
      .data(rows, (d) => d[0])
      .join((enter) => {
        const g = enter.append("g").attr("class", "yieldcard").attr("tabindex", 0).attr("role", "button");
        g.append("g").attr("class", "inner");
        const inner = g.select(".inner");
        inner.append("rect");
        inner.append("text").attr("class", "t1");
        inner.append("path");
        return g;
      });
    sel.each(function ([key, v]) {
      const at = YIELD_AT[key];
      const p = proj([at.lng, at.lat]);
      setPos(this, p[0], p[1]);
      const ten = v.curve.find((x) => x[0] === "10Y") || v.curve[v.curve.length - 1];
      const inv = inverted(v);
      const n = d3.select(this);
      n.select("rect").attr("width", 94).attr("height", 50).attr("stroke", inv ? "#ff4d4f" : "#4a515c");
      n.select("text.t1")
        .attr("x", 7).attr("y", 13)
        .text(`${at.zh} 10年 ${ten[2].toFixed(2)}%`);
      n.select("path").attr("d", curveD(v.curve, 7, 20, 80, 22));
      this.__w = 94;
      this.__h = 50;
      n.attr("aria-label", `${at.zh}国债收益率曲线，10 年期 ${ten[2].toFixed(2)}%`);
    })
      .on("pointermove", (ev, [key, v]) => {
        if (pinned) return;
        tipAt(ev.clientX, ev.clientY,
          `<b>${YIELD_AT[key].zh}国债收益率 · ${esc(v.date)}</b>` +
          `<span class="tip-m">${v.curve.map((p) => `${p[0]} ${p[2].toFixed(2)}%`).join(" · ")}</span>` +
          (inverted(v) ? `<span class="tip-m" style="color:var(--crit)">短期利率高于长期，曲线倒挂</span>` : ""));
      })
      .on("pointerleave", () => { if (!pinned) hideTip(); });
  }

  function drawQuakes() {
    const quakes = (edition.data?.quakes || []).slice(0, 40);
    const disasters = (edition.data?.disasters || []).slice(0, 12);
    const items = [
      ...quakes.map((q) => ({ kind: "q", d: q })),
      ...disasters.map((d) => ({ kind: "d", d })),
    ];
    const sel = gQuake.selectAll("g.q")
      .data(items, (it) => `${it.kind}-${it.d.lat}-${it.d.lng}`)
      .join((enter) => {
        const g = enter.append("g").attr("class", "q");
        g.append("circle").attr("class", "quake");
        g.append("path").attr("class", "disaster");
        return g;
      });
    sel.each(function (it) {
      const p = proj([it.d.lng, it.d.lat]);
      if (!Number.isFinite(p[0])) return;
      setPos(this, p[0], p[1]);
      const n = d3.select(this);
      if (it.kind === "q") {
        n.select("circle.quake")
          .style("display", null)
          .attr("r", clamp(2 + (it.d.mag - 4) * 2.4, 2.5, 16));
        n.select("path.disaster").style("display", "none");
      } else {
        n.select("circle.quake").style("display", "none");
        n.select("path.disaster").style("display", null)
          .attr("d", "M0,-6L5.5,4.5L-5.5,4.5Z")
          .attr("fill", it.d.level === "Red" ? "rgba(255,77,79,.28)" : "rgba(196,139,255,.22)");
      }
    })
      .on("pointermove", (ev, it) => {
        if (pinned) return;
        if (it.kind === "q") {
          tipAt(ev.clientX, ev.clientY,
            `<b>${it.d.mag.toFixed(1)} 级地震</b><span class="tip-m">${esc(it.d.place_zh || it.d.place)}</span>` +
            `<span class="tip-m">深 ${Math.round(it.d.depth)} 公里 · ${fmtClock(it.d.time)}（北京）</span>`);
        } else {
          tipAt(ev.clientX, ev.clientY,
            `<b>${esc(it.d.name)}</b><span class="tip-m">${esc(it.d.country)} · ${it.d.level} 级</span>`);
        }
      })
      .on("pointerleave", () => { if (!pinned) hideTip(); });
  }

  function drawEvents() {
    const sel = gEv.selectAll("g.ev")
      .data(stories, (s) => s.id)
      .join((enter) => {
        const g = enter.append("g").attr("class", "ev").attr("tabindex", 0).attr("role", "button");
        g.append("circle").attr("class", "halo");
        g.append("circle").attr("class", "core");
        return g;
      });
    sel.each(function (s) {
      const p = P(s);
      setPos(this, p[0], p[1]);
    });
    const r = (s) => 3 + (Number(s.imp) || 5) * 0.5;
    sel.select("circle.core").attr("r", r).attr("fill", (s) => color(s.cat));
    sel.select("circle.halo").attr("r", r).attr("stroke", (s) => color(s.cat));
    sel.select("circle.halo").style("display", (s) => Number(s.imp) >= 9 ? null : "none");
    sel.attr("aria-label", (s) => `${s.title}，${s.place}`)
      .on("pointermove", (ev, s) => {
        if (ev.pointerType === "touch" || pinned) return;
        tipAt(ev.clientX, ev.clientY,
          `<b>${esc(s.title)}</b><span class="tip-m">${esc(s.place)} · ${esc(s.cat === "conflict" ? "冲突" : "")}</span>`);
      })
      .on("pointerleave", () => { if (!pinned) hideTip(); })
      .on("click", (ev, s) => { ev.stopPropagation(); onSelect(s.id); })
      .on("keydown", (ev, s) => {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onSelect(s.id); }
      });

    gLab.selectAll("g.ev-label")
      .data(stories, (s) => s.id)
      .join("g")
      .attr("class", "ev-label")
      .each(function (s) {
        setPos(this, P(s)[0], P(s)[1]);
        d3.select(this).selectAll("text").data([s]).join("text").text(s.title);
      });
  }

  // 被地图边缘切掉一半的标签、海峡芯片、曲线卡直接藏起来，别露半截
  function cull() {
    const r = el.getBoundingClientRect();
    const inside = (node) => {
      const b = node.getBoundingClientRect();
      if (b.width < 1 || b.height < 1) return true;
      return b.left >= r.left - 1 && b.right <= r.right + 1 && b.top >= r.top - 1 && b.bottom <= r.bottom + 1;
    };
    gShip.selectAll("g.ship").each(function () {
      if (this.style.display === "none") return;
      this.style.visibility = inside(this) ? "" : "hidden";
    });
    gYield.selectAll("g.yieldcard").each(function () {
      this.style.visibility = this.__placed === false ? "hidden" : (inside(this) ? "" : "hidden");
    });
    gCLab.selectAll("g.clab").each(function () { this.style.visibility = inside(this) ? "" : "hidden"; });
    gLab.selectAll("g.ev-label").each(function () {
      if (this.style.display === "none") return;
      this.style.visibility = inside(this) ? "" : "hidden";
    });
  }

  /* ---------- 标签、芯片、国债卡的防重叠 ---------- */
  function overlayBlocks() {
    const r = el.getBoundingClientRect();
    const out = [];
    for (const node of [document.getElementById("layers"), document.querySelector(".zoombox")]) {
      if (!node) continue;
      const b = node.getBoundingClientRect();
      if (b.width < 8 || b.height < 8) continue;
      out.push({ x1: b.left - r.left - 6, y1: b.top - r.top - 6, x2: b.right - r.left + 6, y2: b.bottom - r.top + 6 });
    }
    return out;
  }

  function placeLabels() {
    if (!stories.length) return;
    const t = d3.zoomTransform(svg.node());
    const k = t.k || 1;
    const vis = { x1: (0 - t.x) / k, y1: (0 - t.y) / k, x2: (W - t.x) / k, y2: (H - t.y) / k };
    // 地图上浮着的 HTML 控件，标签/芯片都不要藏到后面去（屏幕坐标换算到地图坐标）
    const screenBlocks = overlayBlocks();
    if (rightInset > 0 && !isNarrow()) screenBlocks.push({ x1: W - rightInset - 14, y1: 0, x2: W, y2: H });
    const blocks = screenBlocks.map((b) => ({
      x1: (b.x1 - t.x) / k, y1: (b.y1 - t.y) / k, x2: (b.x2 - t.x) / k, y2: (b.y2 - t.y) / k,
    }));
    const hit = (a, b) => !(a.x2 <= b.x1 || a.x1 >= b.x2 || a.y2 <= b.y1 || a.y1 >= b.y2);
    const inView = (b, m = 3) => b.x1 >= vis.x1 + m && b.x2 <= vis.x2 - m && b.y1 >= vis.y1 + m && b.y2 <= vis.y2 - m;

    // 事件点先占位：标题和芯片都要让开
    const pointBoxes = [];
    const seen = new Set();
    for (const s of stories) {
      const p = P(s);
      if (!Number.isFinite(p[0])) continue;
      const key = `${Math.round(p[0] / 10)},${Math.round(p[1] / 10)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const r = 3 + (3 + (Number(s.imp) || 5) * 0.5) / k;
      pointBoxes.push({ id: s.id, cx: p[0], cy: p[1], x1: p[0] - r, y1: p[1] - r, x2: p[0] + r, y2: p[1] + r });
    }

    // 事件标题（五件大事优先；芯片和曲线卡后放，让位给标题）
    const shown = new Set();
    const boxes = [];
    const order = [...stories].sort((a, b) =>
      (b.id === selId ? 1 : 0) - (a.id === selId ? 1 : 0) || (Number(b.imp) || 0) - (Number(a.imp) || 0));
    const cap = k >= 2 ? stories.length : 20;
    const fs = 13.5;
    const topIds = new Set((edition?.top || []).slice(0, 5));
    const titled = new Set(); // 同一件事被流水线拆成多条时，地图上只标一次
    const spots = new Set();  // 同一地点（几像素内）也只标一次，免得几条标签叠在一起

    for (const s of order) {
      const p0 = P(s);
      const spot = `${Math.round(p0[0] / 26)},${Math.round(p0[1] / 26)}`;
      if (titled.has(s.title)) continue;
      const isTop = topIds.has(s.id);
      if (spots.has(spot) || titled.has(s.title)) continue;
      titled.add(s.title);
      spots.add(spot);
      const forced = s.id === selId;
      if (!forced) {
        if (k < 2 && Number(s.imp) < 7) continue;
        if (shown.size >= cap) break;
      }
      const p = P(s);
      const title = k < 2 && isNarrow() && s.title.length > 11 ? `${s.title.slice(0, 10)}…` : s.title;
      const tw = (textW(title, fs) + 14) / k;
      const th = 19 / k;
      const cands = [
        { x1: p[0] + 8 / k, y1: p[1] - th / 2, x2: p[0] + 8 / k + tw, y2: p[1] + th / 2, a: { x: 8, y: 4.3, anchor: "start" } },
        { x1: p[0] - 8 / k - tw, y1: p[1] - th / 2, x2: p[0] - 8 / k, y2: p[1] + th / 2, a: { x: -8, y: 4.3, anchor: "end" } },
        { x1: p[0] - tw / 2, y1: p[1] + 9 / k, x2: p[0] + tw / 2, y2: p[1] + 9 / k + th, a: { x: 0, y: 20, anchor: "middle" } },
        { x1: p[0] - tw / 2, y1: p[1] - 9 / k - th, x2: p[0] + tw / 2, y2: p[1] - 9 / k, a: { x: 0, y: -10, anchor: "middle" } },
      ];
      let pick = null;
      for (const c of cands) {
        if (!inView(c)) continue;
        if (boxes.some((b) => hit(c, b))) continue;
        // 五件大事的标题优先：别的点可以压在下面（点照样能点），标题不能被挤掉
        if (!isTop && pointBoxes.some((b) => Math.abs(b.cx - p[0]) > 2 || Math.abs(b.cy - p[1]) > 2 ? hit(c, b) : false)) continue;
        if (blocks.some((b) => hit(c, b))) continue;
        pick = c;
        break;
      }
      if (!pick && forced) pick = cands[0];
      if (!pick) continue;
      boxes.push(pick);
      shown.add(s.id);
      const g = gLab.selectAll("g.ev-label").filter((d) => d.id === s.id);
      g.select("text")
        .attr("x", pick.a.x).attr("y", pick.a.y)
        .attr("text-anchor", pick.a.anchor)
        .text(title);
    }
    gLab.selectAll("g.ev-label").style("display", (s) => (shown.has(s.id) ? null : "none"));

    // 国债曲线卡：先放在点附近，被浮层（图层面板展开时）挡住就往下挪，别被盖住
    const yieldBoxes = [];
    gYield.selectAll("g.yieldcard").each(function () {
      const p = this.__p;
      if (!p) return;
      // 国家本身不在视野里就别单独飘一张卡片
      if (p[0] < vis.x1 || p[0] > vis.x2 || p[1] < vis.y1 || p[1] > vis.y2) {
        this.__placed = false;
        this.style.visibility = "hidden";
        return;
      }
      const w = this.__w || 94, h = this.__h || 50;
      const cols = [-47, 10, -104, 64, -152, 122, 180];
      const rows = [-62, -80, -104, 16, 48, 62, 86, 110];
      const cands = [];
      for (const oy of rows) for (const ox of cols) cands.push([ox, oy]);
      let pick = null;
      for (let [ox, oy] of cands) {
        let box = { x1: p[0] + ox / k, y1: p[1] + oy / k, x2: p[0] + (ox + w) / k, y2: p[1] + (oy + h) / k };
        if (!inView(box)) continue;
        for (let i = 0; i < 3; i++) {
          const b = blocks.find((x) => hit(box, x));
          if (!b) break;
          const dy = (b.y2 - box.y1) + 6 / k;
          box = { x1: box.x1, y1: box.y1 + dy, x2: box.x2, y2: box.y2 + dy };
          oy += dy * k;
        }
        if (!inView(box)) continue;
        if (blocks.some((b) => hit(box, b))) continue;
        if (boxes.some((b) => hit(box, b))) continue;
        if (pointBoxes.some((b) => hit(box, b))) continue;
        if (yieldBoxes.some((b) => hit(box, b))) continue;
        pick = { box, ox, oy };
        break;
      }
      if (!pick) { this.__placed = false; this.style.visibility = "hidden"; return; }
      this.__placed = true;
      this.style.visibility = "";
      d3.select(this).select(".inner").attr("transform", `translate(${pick.ox},${pick.oy})`);
      yieldBoxes.push(pick.box);
    });

    // 咽喉芯片：事件点、事件标题、曲线卡、浮层都优先；换个方向放，放不下就不显示（放大后再排）
    const chipBoxes = [];
    const chipNodes = gShip.selectAll("g.ship").nodes();
    for (const n of chipNodes) {
      if (!n.__show) { n.style.display = "none"; continue; }
      n.style.display = "";
    }
    const chips = chipNodes
      .filter((n) => n.__show && n.__p)
      .sort((a, b) => (a.__rank - b.__rank) || (b.__abs - a.__abs));
    const sides = CHIP_SIDES;
    for (const n of chips) {
      const p = n.__p;
      if (p[0] < vis.x1 || p[0] > vis.x2 || p[1] < vis.y1 || p[1] > vis.y2) { n.style.display = "none"; continue; }
      let pick = null;
      for (const side of sides) {
        const box = chipBox(p, n.__w, n.__h, side, k);
        if (!inView(box)) continue;
        if (blocks.some((b) => hit(box, b))) continue;
        if (boxes.some((b) => hit(box, b))) continue;
        if (pointBoxes.some((b) => hit(box, b))) continue;
        if (yieldBoxes.some((b) => hit(box, b))) continue;
        if (chipBoxes.some((b) => hit(box, b))) continue;
        pick = { box, side };
        break;
      }
      if (!pick) { n.style.display = "none"; continue; }
      n.style.display = "";
      chipLayout(n, pick.side);
      chipBoxes.push(pick.box);
    }

    // 国家名最后放，和上面任何东西撞上就不显示
    const clabBoxes = [];
    gCLab.selectAll("g.clab").each(function (f) {
      const p = this.__p;
      if (!p) return;
      const w = ((f.properties.zh || "").length * 10) / k;
      const box = { x1: p[0] - w / 2 - 2, y1: p[1] - 7 / k, x2: p[0] + w / 2 + 2, y2: p[1] + 7 / k };
      const blocked = boxes.some((b) => hit(box, b)) || pointBoxes.some((b) => hit(box, b)) ||
        chipBoxes.some((b) => hit(box, b)) || yieldBoxes.some((b) => hit(box, b)) ||
        clabBoxes.some((b) => hit(box, b)) || blocks.some((b) => hit(box, b));
      this.style.display = blocked ? "none" : "";
      if (!blocked) clabBoxes.push(box);
    });
  }

  /* ---------- 图层 ---------- */
  function restyleCountries() {
    gLand.selectAll("path.country")
      .classed("war", (f) => layer.war && warIso.has(f.properties.iso))
      .attr("fill", (f) => {
        if (!layer.fx) return null;
        if (layer.war && warIso.has(f.properties.iso)) return null;
        const cur = ISO_CUR[f.properties.iso];
        const v = cur == null ? null : fxChange[cur];
        if (v == null) return null;
        const t = clamp(v / 2, -1, 1);
        const a = 0.12 + Math.abs(t) * 0.45;
        return t >= 0 ? `rgba(255,179,71,${a})` : `rgba(78,168,255,${a})`;
      });
  }

  function legend() {
    const items = [
      ["var(--crit)", "冲突"],
      ["var(--c-politics)", "政治外交"],
      ["var(--c-economy)", "经济"],
      ["var(--c-tech)", "科技"],
      ["var(--high)", "灾害"],
    ];
    if (layer.war) items.push(["rgba(255,77,79,.5)", "红色国家：今天有战事"]);
    if (layer.fx) items.push(["var(--up)", "本币升值"], ["var(--down)", "本币贬值"]);
    const box = document.getElementById("legend");
    if (box) box.innerHTML = items.map(([c, t]) =>
      `<span><i style="background:${c}"></i>${t}</span>`).join("");
  }

  // 手机上的小屏幕先不放曲线卡，放大后再出现，免得糊成一团
  let lastTier = "";
  function applyVisibility() {
    const roomy = !isNarrow() || K >= 1.6;
    const tier = K < 2 ? "main" : "all";
    gEv.style("display", layer.story ? null : "none");
    gLab.style("display", layer.story ? null : "none");
    gArc.style("display", layer.links ? null : "none");
    gShip.style("display", layer.ships ? null : "none");
    // 咽喉芯片分级：k<2 只留六个主要通道和变化大的，放大后其余才出来
    gShip.selectAll("g.ship").each(function () {
      this.__show = layer.ships && (tier === "all" || this.__base);
    });
    gYield.style("display", layer.yields && roomy ? null : "none");
    gQuake.style("display", layer.quake ? null : "none");
    if (tier !== lastTier) {
      lastTier = tier;
      if (stories.length) placeLabels();
    }
  }

  function applyLayers() {
    applyVisibility();
    restyleCountries();
    legend();
  }

  function available() {
    const d = edition?.data || {};
    return {
      story: stories.length > 0,
      links: links.length > 0,
      war: warIso.size > 0,
      quake: (d.quakes?.length || 0) + (d.disasters?.length || 0) > 0,
      ships: (d.chokepoints?.length || 0) > 0,
      yields: Object.keys(d.yields || {}).length > 0,
      fx: Object.keys(fxChange).length > 0,
    };
  }

  /* ---------- 选中 ---------- */
  function select(id, { fly = true } = {}) {
    selId = id;
    gEv.selectAll("g.ev").classed("sel", (s) => s.id === id);
    gArc.selectAll("path.arc")
      .classed("on", (l) => id != null && (l.a === id || l.b === id))
      .classed("dim", (l) => id != null && l.a !== id && l.b !== id);
    placeLabels();
    rescale();
    if (id != null && fly) {
      const s = byId.get(id);
      if (s) flyToStory(s);
    }
  }

  function flyToStory(s) {
    const p = P(s);
    const k = Math.max(K, isNarrow() ? 2.1 : 2.3);
    const cx = isNarrow() ? W / 2 : (W - 400) / 2;
    const cy = isNarrow() ? H * 0.28 : H / 2;
    const t = d3.zoomIdentity.translate(cx - p[0] * k, cy - p[1] * k).scale(k);
    flyTo(t, 650);
  }

  function flyToRegion(region) {
    hideTip();
    if (!region || region === "global" || !REGION_BOX[region]) { reset(); return; }
    const [w, s0, e, n0] = REGION_BOX[region];
    const b = path.bounds({ type: "Polygon", coordinates: [[[w, s0], [w, n0], [e, n0], [e, s0], [w, s0]]] });
    let x0 = b[0][0], y0 = b[0][1], x1 = b[1][0], y1 = b[1][1];
    for (const s of stories) {
      if (s.region !== region) continue;
      const p = P(s);
      if (!Number.isFinite(p[0])) continue;
      x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]);
      x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]);
    }
    const bw = Math.max(x1 - x0, 1);
    const bh = Math.max(y1 - y0, 1);
    const k = clamp(Math.min((W * 0.9) / bw, (H * 0.86) / bh), 1, 9);
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    const viewCx = (W - (rightInset > 0 && !isNarrow() ? rightInset : 0)) / 2;
    flyTo(d3.zoomIdentity.translate(viewCx - cx * k, H / 2 - cy * k).scale(k), 700);
  }

  /* ---------- 提示与国家级小卡片 ---------- */
  function tipAt(clientX, clientY, html, pin = false) {
    const r = el.getBoundingClientRect();
    tipEl.innerHTML = html;
    tipEl.hidden = false;
    tipEl.classList.toggle("pin", pin);
    const tw = tipEl.offsetWidth;
    const th = tipEl.offsetHeight;
    let left = clientX - r.left + 14;
    let top = clientY - r.top + 14;
    if (left + tw > r.width - 8) left = Math.max(8, clientX - r.left - tw - 14);
    if (top + th > r.height - 8) top = Math.max(8, clientY - r.top - th - 14);
    tipEl.style.left = `${left}px`;
    tipEl.style.top = `${top}px`;
  }
  function hideTip() {
    pinned = false;
    tipEl.hidden = true;
    tipEl.classList.remove("pin");
  }
  function countryTip(ev, f) {
    const iso = f.properties.iso;
    const list = stories.filter((s) => s.iso3 === iso);
    const cur = ISO_CUR[iso];
    const v = cur == null ? null : fxChange[cur];
    tipAt(ev.clientX, ev.clientY,
      `<b>${esc(f.properties.zh || iso)}</b>` +
      `<span class="tip-m">${list.length ? `今天 ${list.length} 件事` : "今天没有事件"}</span>` +
      (v != null ? `<span class="tip-m">${esc(CUR_ZH[cur])} 一周${v >= 0 ? "升值" : "贬值"} ${Math.abs(v).toFixed(2)}%</span>` : "") +
      `<span class="tip-hint">点一下看这里的事</span>`);
  }
  function countryCard(ev, f) {
    const iso = f.properties.iso;
    const list = stories.filter((s) => s.iso3 === iso).sort((a, b) => (Number(b.imp) || 0) - (Number(a.imp) || 0));
    const cur = ISO_CUR[iso];
    const v = cur == null ? null : fxChange[cur];
    const html =
      `<b>${esc(f.properties.zh || iso)}</b>` +
      `<span class="tip-m">${list.length ? `今天 ${list.length} 件事` : "今天没有事件"}</span>` +
      (v != null ? `<span class="tip-m">${esc(CUR_ZH[cur])} 一周${v >= 0 ? "升值" : "贬值"} ${Math.abs(v).toFixed(2)}%</span>` : "") +
      list.slice(0, 6).map((s) => `<button type="button" data-story="${s.id}">${esc(s.title)}</button>`).join("") +
      (list.length > 6 ? `<span class="tip-hint">只列最重要的 6 件</span>` : "");
    pinned = true;
    tipAt(ev.clientX, ev.clientY, html, true);
  }

  tipEl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-story]");
    if (b) {
      hideTip();
      onSelect(Number(b.dataset.story));
    }
  });

  svg.on("pointerdown", () => { if (pinned) hideTip(); });
  svg.on("click", (ev) => {
    if (ev.target.closest("g.ev, g.ship, g.quake, g.q, path.country, path.arc, .yieldcard, .tip, button, a")) return;
    hideTip();
    onSelect(null);
  });

  /* ---------- 挂载 ---------- */
  function mount(ed, geoData) {
    edition = ed;
    geo = geoData;
    stories = (ed.stories || []).slice();
    byId = new Map(stories.map((s) => [s.id, s]));
    links = (ed.links || []).filter((l) => byId.has(l.a) && byId.has(l.b) && l.a !== l.b);
    warIso = new Set(stories.filter((s) => s.cat === "conflict" && s.iso3).map((s) => s.iso3));
    fxChange = ed.data?.fx?.change || {};
    selId = null;
    K = 1;
    hideTip();
    [gGrat, gLand, gCLab, gArc, gShip, gYield, gQuake, gEv, gLab].forEach((g) => g.selectAll("*").remove());
    markers = [];
    fit();
    resetNow();
    gGrat.append("path").attr("class", "graticule").attr("d", path(d3.geoGraticule10()));
    drawCountries();
    drawCountryLabels();
    drawArcs();
    drawShips();
    drawYields();
    drawQuakes();
    drawEvents();
    collectMarkers();
    applyLayers();
    placeLabels();
    rescale();
    cull();
  }

  function resize() {
    if (!edition) return;
    fit();
    gGrat.select("path").attr("d", path(d3.geoGraticule10()));
    gLand.selectAll("path.country").attr("d", path);
    gCLab.selectAll("g.clab").each(function (f) {
      const c = path.centroid(f);
      if (Number.isFinite(c[0])) setPos(this, c[0], c[1]);
    });
    gArc.selectAll("path.arc").attr("d", arcD);
    gEv.selectAll("g.ev").each(function (s) {
      const p = P(s);
      setPos(this, p[0], p[1]);
    });
    gLab.selectAll("g.ev-label").each(function (s) {
      const p = P(s);
      setPos(this, p[0], p[1]);
    });
    gShip.selectAll("g.ship").each(function (c) {
      const p = proj([c.lng, c.lat]);
      setPos(this, p[0], p[1]);
    });
    gYield.selectAll("g.yieldcard").each(function ([key]) {
      const at = YIELD_AT[key];
      const p = proj([at.lng, at.lat]);
      setPos(this, p[0], p[1]);
    });
    gQuake.selectAll("g.q").each(function (it) {
      const p = proj([it.d.lng, it.d.lat]);
      if (Number.isFinite(p[0])) setPos(this, p[0], p[1]);
    });
    resetNow();
    applyVisibility();
    placeLabels();
    rescale();
    cull();
  }

  document.getElementById("zoomIn")?.addEventListener("click", () => zoomBy(1.7));
  document.getElementById("zoomOut")?.addEventListener("click", () => zoomBy(1 / 1.7));
  document.getElementById("zoomReset")?.addEventListener("click", () => { reset(); onSelect(null); });

  return {
    mount, resize, select, flyToRegion, reset, applyLayers, available,
    setLayer(key, on) { layer[key] = !!on; applyLayers(); },
    setInset(px) { if (rightInset !== px) { rightInset = px; placeLabels(); } },
    relabel() { placeLabels(); rescale(); cull(); },
    clearTip: hideTip,
    get hasSelection() { return selId != null; },
  };
}
