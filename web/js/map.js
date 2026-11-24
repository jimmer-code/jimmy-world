// 世界地图：米勒投影（以 105°E 为中心，可左右无缝循环拖动）、屏幕空间聚合、标签防碰撞、按需连线、专题模式。
import {
  color, solid, onSolid, esc, clamp, isDesktop, reducedMotion, REGION_BOX, ISO_CUR, CUR_ZH,
  cpShort, cpName, cpPct, CP_CORE, chg, chgCls, quakePlace, disasterZh, makeGeo, fmtNum, dateMD,
} from "./util.js";

const CENTER = 105;
const W = 1000;
const LAT_N = 85;
const LAT_S = -60;
const NS = "http://www.w3.org/2000/svg";

const miller = (l, p) => [l, 1.25 * Math.log(Math.tan(Math.PI / 4 + 0.4 * p))];
miller.invert = (x, y) => [x, 2.5 * Math.atan(Math.exp(0.8 * y)) - 0.625 * Math.PI];

const wrapDeg = (d) => ((((d + 180) % 360) + 360) % 360) - 180;
const textW = (t, fs) => [...String(t)].reduce((w, ch) => w + (ch.charCodeAt(0) > 255 ? fs : fs * 0.6), 0);
const city = (place) => String(place || "").split(/[，,]/)[0].trim();
const clip = (t, n) => ([...String(t)].length > n ? [...String(t)].slice(0, n - 1).join("") + "…" : String(t));

export function createMap({ el, on }) {
  const proj = d3.geoProjection(miller).rotate([-CENTER, 0]).scale(W / (2 * Math.PI)).translate([W / 2, 0]).precision(0.3);
  const path = d3.geoPath(proj);
  const yTop = proj([CENTER, LAT_N])[1];
  const yBot = proj([CENTER, LAT_S])[1];
  const H = yBot - yTop;

  const svg = d3.select(el).insert("svg", ":first-child").attr("class", "mapsvg").attr("role", "img").attr("aria-label", "世界地图");
  svg.append("rect").attr("class", "ocean").attr("width", "100%").attr("height", "100%");
  const gWorld = svg.append("g").attr("class", "world");
  const gBase = gWorld.append("g").attr("id", "jwBase");
  gWorld.append("use").attr("href", "#jwBase").attr("x", -W);
  gWorld.append("use").attr("href", "#jwBase").attr("x", W);
  const gArcs = svg.append("g").attr("class", "ov-arcs");
  const gMode = svg.append("g").attr("class", "ov-mode");
  const gNews = svg.append("g").attr("class", "ov-news");
  const gSel = svg.append("g").attr("class", "ov-sel");
  const gLabels = svg.append("g").attr("class", "ov-labels");
  const gEdge = svg.append("g").attr("class", "ov-edge");
  const tipEl = el.querySelector("#maptip");

  let vw = 1;
  let vh = 1;
  let T = d3.zoomIdentity;
  let home = d3.zoomIdentity;
  let kMin = 0.1;
  let ed = null;
  let stories = [];
  let byId = new Map();
  let topRank = new Map();
  let warIso = new Set();
  let storyIso = new Map();
  let geo = null;
  let countryPaths = null;
  let mountedCountries = null;
  const st = { mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [] };

  /* ---------- 坐标 ---------- */
  const normX = () => { const wk = W * T.k; return T.x - wk * Math.ceil(T.x / wk); };
  function screen(lng, lat) {
    const p = proj([lng, lat]);
    if (!p) return null;
    const wk = W * T.k;
    let x = p[0] * T.k + T.x;
    x -= wk * Math.floor((x - (vw / 2 - wk / 2)) / wk);
    return [x, p[1] * T.k + T.y];
  }
  const near = (x, ref) => { const wk = W * T.k; return x + wk * Math.round((ref - x) / wk); };
  function lngLatAt(sx, sy) {
    const bx = ((((sx - normX()) / T.k) % W) + W) % W;
    return proj.invert([bx, (sy - T.y) / T.k]);
  }

  function constrain(t) {
    const hk = H * t.k;
    let y = t.y;
    if (hk <= vh) y = (vh - hk) / 2 - yTop * t.k;
    else y = clamp(y, vh - yBot * t.k, -yTop * t.k);
    return d3.zoomIdentity.translate(t.x, y).scale(t.k);
  }

  const zoom = d3.zoom()
    .scaleExtent([0.05, 50])
    .constrain((t) => constrain(t))
    .on("start", () => hideTip())
    .on("zoom", (e) => { T = e.transform; render(); });
  svg.call(zoom).on("dblclick.zoom", null);

  function setView(t, dur = 750) {
    const target = constrain(t);
    if (!dur || reducedMotion()) svg.interrupt().call(zoom.transform, target);
    else svg.interrupt().transition().duration(dur).ease(d3.easeCubicOut).call(zoom.transform, target);
  }
  // 让视野中心移到 base 坐标 (bx, by)，选离当前最近的那份循环副本
  function centerOn(bx, by, k, dur) {
    const cx = (vw / 2 - T.x) / T.k;
    const x = bx + W * Math.round((cx - bx) / W);
    setView(d3.zoomIdentity.translate(vw / 2 - x * k, vh / 2 - by * k).scale(k), dur);
  }

  // 一组经纬度：找最紧凑的经度覆盖（考虑循环），返回中心经度和跨度
  function lonSpan(lngs, pref = CENTER, prefW = 0.3, range = [pref - 90, pref + 90]) {
    if (!lngs.length) return { c: pref, span: 0 };
    let best = { c: pref, span: 360, cost: Infinity };
    for (let c = range[0]; c <= range[1]; c += 2.5) {
      const span = 2 * Math.max(...lngs.map((l) => Math.abs(wrapDeg(l - c))));
      const cost = span + prefW * Math.abs(c - pref);
      if (cost < best.cost) best = { c, span, cost };
    }
    return best;
  }
  function fitPts(pts, { pad = 60, maxK = Infinity, minK = kMin, pref = CENTER, prefW = 0.3, range } = {}) {
    const { c, span } = lonSpan(pts.map((p) => p[0]), pref, prefW, range);
    const ys = pts.map((p) => proj([p[0], p[1]])[1]);
    const dx = Math.max(span, 1) * (W / 360);
    const dy = Math.max(Math.max(...ys) - Math.min(...ys), 1);
    const k = clamp(Math.min((vw - pad * 2) / dx, (vh - pad * 2) / dy), minK, maxK);
    return { bx: proj([c, 0])[0], by: (Math.max(...ys) + Math.min(...ys)) / 2, k };
  }

  function computeHome() {
    const kFillW = vw / W;
    const kFillH = vh / H;
    kMin = Math.max(kFillW, kFillH * (isDesktop() ? 0.62 : 0.5));
    zoom.scaleExtent([kMin, kMin * 16]);
    // 桌面：装下五件大事和较重要的事；手机：至少完整装下五个编号图钉
    const pts = stories.filter((s) => topRank.has(s.id) || (isDesktop() && Number(s.imp) >= 7))
      .filter((s) => Number.isFinite(s.lng) && Number.isFinite(s.lat)).map((s) => [s.lng, s.lat]);
    if (!pts.length) {
      home = constrain(d3.zoomIdentity.translate(vw / 2 - (W / 2) * kFillH, 0).scale(Math.max(kMin, kFillH)));
      return;
    }
    const pad = isDesktop() ? 36 : 46;
    const f = fitPts(pts, { pad, maxK: kFillH * 1.25, minK: kMin, prefW: 0.05, range: [100, 150] });
    // 纵向：在铺满高度的前提下，把视野放在北纬 20° 附近
    const by = proj([CENTER, 22])[1];
    home = constrain(d3.zoomIdentity.translate(vw / 2 - f.bx * f.k, vh / 2 - by * f.k).scale(f.k));
  }

  /* ---------- 底图 ---------- */
  function drawBase(countries) {
    gBase.selectAll("*").remove();
    const feats = (countries?.features || []).filter((f) => f.properties?.iso !== "ATA");
    gBase.append("path").attr("class", "grat").attr("d", path(d3.geoGraticule().step([20, 20]).extentMajor([[-180, LAT_S], [180, LAT_N]])()))
      .attr("vector-effect", "non-scaling-stroke").style("fill", "none").style("stroke", "var(--grat)");
    gBase.append("path").attr("class", "shore").attr("d", path({ type: "FeatureCollection", features: feats }))
      .attr("vector-effect", "non-scaling-stroke")
      .style("fill", "var(--shore)").style("stroke", "var(--shore)").style("stroke-width", "5px").style("stroke-linejoin", "round");
    countryPaths = gBase.append("g").attr("class", "countries").selectAll("path").data(feats).join("path")
      .attr("d", path).attr("vector-effect", "non-scaling-stroke")
      .style("stroke-width", "0.5px").style("stroke-linejoin", "round");
  }

  function restyle() {
    if (!countryPaths) return;
    const selIso = st.sel != null ? byId.get(st.sel)?.iso3 : null;
    const fx = ed?.data?.fx?.change || {};
    countryPaths.each(function (f) {
      const iso = f.properties.iso;
      let fill = "var(--land)";
      let stroke = "var(--coast)";
      if (st.mode === "news") {
        if (warIso.has(iso)) { fill = "var(--war-fill)"; stroke = "var(--war-line)"; }
        if (iso === selIso) fill = warIso.has(iso) ? "var(--war-sel)" : "var(--sel-fill)";
        if (st.region !== "global" && f.properties.region !== st.region) fill = "var(--land-dim)";
      } else if (st.mode === "fx") {
        const cur = ISO_CUR[iso];
        const v = cur && fx[cur];
        if (Number.isFinite(v) && Math.abs(v) >= 0.05) {
          // 按幅度分 4 档，直接取 Radix 第 4/6/8/9 阶（不做混色）
          const a = Math.abs(v);
          const step = a >= 2 ? 4 : a >= 1 ? 3 : a >= 0.4 ? 2 : 1;
          fill = `var(--${v > 0 ? "up" : "down"}-${step})`;
        }
      }
      this.style.fill = fill;
      this.style.stroke = stroke;
    });
  }

  /* ---------- 新闻点：聚合 ---------- */
  const dimmed = (s) =>
    (st.region !== "global" && s.region !== st.region) || (st.thread && !st.thread.has(s.id));
  const prio = (s) => (topRank.has(s.id) ? 100 - topRank.get(s.id) : 0) + (Number(s.imp) || 0);

  function clusters() {
    const R = isDesktop() ? 22 : 30;
    const out = [];
    const sorted = stories.filter((s) => Number.isFinite(s.lat) && Number.isFinite(s.lng)).sort((a, b) => prio(b) - prio(a));
    for (const s of sorted) {
      const p = screen(s.lng, s.lat);
      if (!p) continue;
      let hit = null;
      for (const c of out) {
        if (Math.hypot(near(p[0], c.x) - c.x, p[1] - c.y) < R) { hit = c; break; }
      }
      if (hit) hit.members.push(s);
      else out.push({ x: p[0], y: p[1], members: [s], leader: s });
    }
    for (const c of out) {
      c.tops = c.members.filter((s) => topRank.has(s.id)).sort((a, b) => topRank.get(a.id) - topRank.get(b.id));
      c.dim = c.members.every(dimmed);
      c.key = c.leader.id;
    }
    return out;
  }

  const pinR = () => (isDesktop() ? 13 : 15);

  const pinPos = new Map();
  function drawNews(cl) {
    const desk = isDesktop();
    const pr = pinR();
    const obstacles = [];
    pinPos.clear();
    const g = gNews.selectAll("g.cl").data(cl, (c) => c.key).join((enter) => enter.append("g").attr("class", "cl"));
    g.attr("transform", (c) => `translate(${c.x.toFixed(1)},${c.y.toFixed(1)})`)
      .classed("dim", (c) => c.dim);
    // 编号图钉永远画在最上层，不被聚合圆泡盖住
    g.sort((a, b) => (a.tops.length ? 1 : 0) - (b.tops.length ? 1 : 0) || (a.dim ? 0 : 1) - (b.dim ? 0 : 1));
    g.each(function (c) {
      const node = d3.select(this);
      node.selectAll("*").remove();
      const n = c.members.length;
      if (c.tops.length) {
        const step = pr * 2 + 4;
        c.tops.forEach((s, i) => {
          const dx = (i - (c.tops.length - 1) / 2) * step;
          const pin = node.append("g").attr("class", "pin").attr("data-id", s.id).attr("transform", `translate(${dx},0)`)
            .classed("hot", Number(s.imp) >= 9 && !c.dim);
          pin.append("circle").attr("class", "hit").attr("r", pr + 5);
          pin.append("circle").attr("class", "pin-c").attr("r", pr).style("fill", solid(s.cat));
          pin.append("text").attr("class", "pin-n").attr("dy", "0.36em").style("fill", onSolid(s.cat)).text(topRank.get(s.id) + 1);
          obstacles.push({ x: c.x + dx - pr, y: c.y - pr, w: pr * 2, h: pr * 2 });
          pinPos.set(s.id, [c.x + dx, c.y]);
        });
        const rest = n - c.tops.length;
        if (rest > 0) {
          const bx = ((c.tops.length - 1) / 2) * (pr * 2 + 4) + pr * 0.8;
          const b = node.append("g").attr("class", "more").attr("data-cluster", "1").attr("transform", `translate(${bx},${-pr * 0.8})`);
          b.append("circle").attr("class", "hit").attr("r", 13);
          const t = `+${rest}`;
          const w = Math.max(20, textW(t, 12) + 10);
          b.append("rect").attr("x", -w / 2).attr("y", -9).attr("width", w).attr("height", 18).attr("rx", 9);
          b.append("text").attr("dy", "0.35em").text(t);
        }
      } else if (n > 1) {
        const r = Math.min(10 + n * 1.2, 18) + (desk ? 0 : 2);
        const b = node.append("g").attr("class", "bub").attr("data-cluster", "1");
        b.append("circle").attr("class", "hit").attr("r", Math.max(r + 4, 18));
        b.append("circle").attr("class", "bub-o").attr("r", r + 4).style("stroke", color(c.leader.cat));
        b.append("circle").attr("class", "bub-c").attr("r", r).style("stroke", color(c.leader.cat));
        b.append("text").attr("dy", "0.36em").text(n);
        obstacles.push({ x: c.x - r, y: c.y - r, w: r * 2, h: r * 2 });
      } else {
        const s = c.leader;
        const r = 3.5 + clamp((Number(s.imp) || 5) - 5, 0, 5) * 0.6;
        const d = node.append("g").attr("class", "dot").attr("data-id", s.id);
        d.append("circle").attr("class", "hit").attr("r", desk ? 11 : 18);
        d.append("circle").attr("class", "dot-c").attr("r", r).style("fill", color(s.cat));
        obstacles.push({ x: c.x - r, y: c.y - r, w: r * 2, h: r * 2 });
      }
    });
    return obstacles;
  }

  /* ---------- 标签 ---------- */
  function bounds() {
    return { x0: 8, y0: 54, x1: vw - 8, y1: vh - 8 };
  }
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  function placeLabels(items, obstacles, extraBlock = []) {
    const B = bounds();
    const placed = [];
    const blocks = [...extraBlock];
    for (const it of items) {
      const fs = it.fs;
      const w = textW(it.text, fs) + 14;
      const h = fs + 10;
      const r = it.r;
      const opts = [
        [it.x + r + 6, it.y - h / 2], [it.x - r - 6 - w, it.y - h / 2],
        [it.x - w / 2, it.y - r - 6 - h], [it.x - w / 2, it.y + r + 6],
      ];
      let ok = null;
      for (const [x, y] of opts) {
        const box = { x, y, w, h };
        if (x < B.x0 || y < B.y0 || x + w > B.x1 || y + h > B.y1) continue;
        if (placed.some((p) => overlap(p, box)) || blocks.some((p) => overlap(p, box))) continue;
        if (obstacles.some((o) => o.own !== it.key && overlap(o, box))) continue;
        ok = box;
        break;
      }
      if (!ok && it.forced) {
        const [x, y] = opts[0];
        ok = { x: clamp(x, B.x0, B.x1 - w), y: clamp(y, B.y0, B.y1 - h), w, h };
      }
      if (ok) placed.push({ ...it, ...ok, w, h });
    }
    return placed;
  }

  function drawLabels(items) {
    gLabels.selectAll("g.lb").data(items, (d) => d.key).join((enter) => {
      const g = enter.append("g").attr("class", "lb");
      g.append("rect");
      g.append("text");
      return g;
    })
      .attr("class", (d) => `lb ${d.cls || ""}`)
      .attr("transform", (d) => `translate(${d.x.toFixed(1)},${d.y.toFixed(1)})`)
      .attr("data-id", (d) => d.id ?? null)
      .each(function (d) {
        const g = d3.select(this);
        g.select("rect").attr("width", d.w).attr("height", d.h).attr("rx", 6);
        g.select("text").attr("x", 7).attr("y", d.h / 2).attr("dy", "0.35em").html(d.html || esc(d.text));
      });
  }

  /* ---------- 连线 ---------- */
  function drawArcs() {
    const desk = isDesktop();
    const arcs = [];
    const edges = [];
    const B = { x0: 16, y0: 60, x1: vw - 16, y1: vh - 16 };
    for (const [a, b] of st.arcs) {
      const sa = byId.get(a);
      const sb = byId.get(b);
      if (!sa || !sb) continue;
      const pa = screen(sa.lng, sa.lat);
      const pb0 = screen(sb.lng, sb.lat);
      if (!pa || !pb0) continue;
      const pb = [near(pb0[0], pa[0]), pb0[1]];
      const dx = pb[0] - pa[0];
      const dy = pb[1] - pa[1];
      const d = Math.hypot(dx, dy);
      if (d < 6) continue;
      const bend = Math.min(0.32, 60 / d + 0.12);
      const cx = (pa[0] + pb[0]) / 2 + (dy * bend) * (dx > 0 ? 1 : -1) * 0.6;
      const cy = (pa[1] + pb[1]) / 2 - Math.abs(dx) * bend - 6;
      arcs.push({ key: `${a}-${b}`, d: `M${pa[0]},${pa[1]}Q${cx},${cy} ${pb[0]},${pb[1]}`, cat: sa.cat, end: pb, start: pa });
      const inView = (p) => p[0] >= B.x0 && p[0] <= B.x1 && p[1] >= B.y0 && p[1] <= B.y1;
      if (!inView(pb) && inView(pa)) {
        // 沿着从 a 指向 b 的方向，在视野边缘放一个指向标
        let t = 1;
        if (pb[0] > B.x1) t = Math.min(t, (B.x1 - pa[0]) / dx);
        if (pb[0] < B.x0) t = Math.min(t, (B.x0 - pa[0]) / dx);
        if (pb[1] > B.y1) t = Math.min(t, (B.y1 - pa[1]) / dy);
        if (pb[1] < B.y0) t = Math.min(t, (B.y0 - pa[1]) / dy);
        edges.push({ key: `${a}-${b}`, id: b, x: pa[0] + dx * t, y: pa[1] + dy * t, ang: Math.atan2(dy, dx), text: city(sb.place) });
      }
    }
    gArcs.selectAll("path").data(arcs, (d) => d.key).join(
      (enter) => enter.append("path").attr("class", "arc"),
    ).attr("d", (d) => d.d).style("stroke", (d) => color(d.cat)).style("stroke-width", desk ? 2 : 1.8);
    gArcs.selectAll("circle").data(arcs, (d) => d.key).join("circle").attr("class", "arc-end")
      .attr("cx", (d) => d.end[0]).attr("cy", (d) => d.end[1]).attr("r", 4).style("stroke", (d) => color(d.cat));
    const ge = gEdge.selectAll("g.edge").data(edges, (d) => d.key).join((enter) => {
      const g = enter.append("g").attr("class", "edge");
      g.append("path").attr("d", "M-6,-6L6,0L-6,6Z");
      g.append("text");
      return g;
    });
    ge.attr("transform", (d) => `translate(${d.x},${d.y})`).attr("data-id", (d) => d.id);
    ge.select("path").attr("transform", (d) => `rotate(${(d.ang * 180) / Math.PI})`);
    ge.select("text").text((d) => d.text).attr("text-anchor", (d) => (Math.cos(d.ang) > 0 ? "end" : "start"))
      .attr("x", (d) => (Math.cos(d.ang) > 0 ? -10 : 10)).attr("dy", "0.35em");
  }

  /* ---------- 专题图层 ---------- */
  function drawMode() {
    gMode.selectAll("*").remove();
    const data = ed?.data || {};
    const items = [];
    const obstacles = [];
    if (st.mode === "ships") {
      for (const cp of data.chokepoints || []) {
        const p = screen(cp.lng, cp.lat);
        if (!p) continue;
        const pct = cpPct(cp);
        const big = Math.abs(pct ?? 0) >= 15;
        const g = gMode.append("g").attr("class", `cp ${chgCls(pct ?? 0)}${big ? " big" : ""}`).attr("data-cp", cp.name)
          .attr("transform", `translate(${p[0]},${p[1]})`);
        g.append("circle").attr("class", "hit").attr("r", 16);
        const s = big ? 8 : 6;
        g.append("rect").attr("x", -s).attr("y", -s).attr("width", s * 2).attr("height", s * 2).attr("rx", 2).attr("transform", "rotate(45)");
        obstacles.push({ x: p[0] - s - 2, y: p[1] - s - 2, w: s * 2 + 4, h: s * 2 + 4 });
        if (CP_CORE.has(cp.name) || big) {
          const ar = pct == null ? "" : pct > 0.5 ? "▲" : pct < -0.5 ? "▼" : "";
          const t = `${cpShort(cp)} ${ar}${pct == null ? "" : Math.abs(pct).toFixed(0) + "%"}`;
          items.push({ key: `cp-${cp.name}`, x: p[0], y: p[1], r: s + 2, fs: 12, text: t, cls: `cplb ${chgCls(pct ?? 0)}`,
            html: `${esc(cpShort(cp))} <tspan class="${chgCls(pct ?? 0)}">${ar}${pct == null ? "" : Math.abs(pct).toFixed(0) + "%"}</tspan>`,
            prio: (big ? 50 : 0) + Math.abs(pct ?? 0) });
        }
      }
    } else if (st.mode === "disaster") {
      const qs = [...(data.quakes || [])].sort((a, b) => a.mag - b.mag);
      for (const q of qs) {
        const p = screen(q.lng, q.lat);
        if (!p) continue;
        const r = 4 + Math.pow(Math.max(q.mag - 4, 0), 1.5) * 5;
        const strong = q.mag >= 5.5;
        const g = gMode.append("g").attr("class", `qk${strong ? " strong" : ""}`).attr("data-qk", qs.indexOf(q)).attr("transform", `translate(${p[0]},${p[1]})`);
        g.append("circle").attr("class", "hit").attr("r", Math.max(r, 14));
        g.append("circle").attr("class", "qk-c").attr("r", r);
        g.append("circle").attr("class", "qk-core").attr("r", 2.2);
        if (strong) items.push({ key: `q-${q.time}-${q.lng}`, x: p[0], y: p[1], r, fs: 12, text: `${q.mag.toFixed(1)}级 ${clip(quakePlace(q, geo), 8)}`, cls: "qklb", prio: q.mag * 10 });
      }
      (data.disasters || []).forEach((d, i) => {
        const p = screen(d.lng, d.lat);
        if (!p) return;
        const z = disasterZh(d, geo);
        const lv = (d.level || "Green").toLowerCase();
        const g = gMode.append("g").attr("class", `dz lv-${lv}`).attr("data-dz", i).attr("transform", `translate(${p[0]},${p[1]})`);
        g.append("circle").attr("class", "hit").attr("r", 16);
        g.append("path").attr("d", "M0,-10L9,6H-9Z");
        obstacles.push({ x: p[0] - 10, y: p[1] - 11, w: 20, h: 18 });
        if (z.rank >= 2) items.push({ key: `d-${i}`, x: p[0], y: p[1], r: 10, fs: 12, text: z.name, cls: `dzlb lv-${lv}`, prio: 60 + z.rank });
      });
    }
    items.sort((a, b) => b.prio - a.prio);
    return { items, obstacles };
  }

  /* ---------- 总渲染 ---------- */
  function render() {
    if (!ed) return;
    const nx = normX();
    gWorld.attr("transform", `translate(${nx},${T.y}) scale(${T.k})`);
    const desk = isDesktop();
    const news = st.mode === "news";
    gNews.classed("faded", !news);

    const cl = clusters();
    const obstacles = drawNews(cl);

    // 选中 / 悬停：在真实位置叠一个醒目标记
    const marks = [st.sel, st.hover].filter((id, i, a) => id != null && a.indexOf(id) === i).map((id) => byId.get(id)).filter(Boolean);
    const partners = new Set(st.arcs.flat());
    const posOf = (s) => pinPos.get(s.id) || screen(s.lng, s.lat);
    gSel.selectAll("g.mk").data(news ? marks : [], (s) => s.id).join((enter) => {
      const g = enter.append("g").attr("class", "mk");
      g.append("circle").attr("class", "mk-ring");
      g.append("circle").attr("class", "mk-c");
      g.append("text").attr("class", "mk-n").attr("dy", "0.36em");
      return g;
    }).each(function (s) {
      const p = posOf(s);
      const g = d3.select(this).attr("transform", `translate(${p[0]},${p[1]})`).attr("data-id", s.id)
        .classed("is-sel", s.id === st.sel);
      const top = topRank.has(s.id);
      const r = top ? pinR() + 2 : 8;
      g.select(".mk-ring").attr("r", r + 7).style("stroke", color(s.cat));
      g.select(".mk-c").attr("r", r).style("fill", top ? solid(s.cat) : color(s.cat));
      g.select(".mk-n").style("fill", onSolid(s.cat)).text(top ? topRank.get(s.id) + 1 : "");
    });
    gNews.selectAll("g.cl").classed("partner", (c) => c.members.some((s) => partners.has(s.id) && s.id !== st.sel));

    if (news) drawArcs(); else { gArcs.selectAll("*").remove(); gEdge.selectAll("*").remove(); }

    const { items: modeItems, obstacles: modeObs } = drawMode();

    // 标签：选中/悬停必显示；全局只放最重要的 6–8 条（手机端只显示选中的）
    // 字号与 CSS 一致：普通标签 --fs-sm 12px，选中/悬停 --fs-md 15px
    const fs = 12;
    const forced = marks.map((s) => ({
      key: `s-${s.id}`, id: s.id, x: posOf(s)[0], y: posOf(s)[1], r: (topRank.has(s.id) ? pinR() + 2 : 8) + 4,
      fs: 15, text: clip(s.title, 18), cls: s.id === st.sel ? "sel" : "hov", forced: true,
    }));
    let items = [];
    if (news) {
      const limit = desk ? Math.round(clamp(7 + Math.log2(T.k / home.k || 1) * 4, 6, 16)) : 0;
      const markIds = new Set(marks.map((s) => s.id));
      const cand = cl.filter((c) => !c.dim && !markIds.has(c.leader.id))
        .sort((a, b) => prio(b.leader) - prio(a.leader))
        .slice(0, limit)
        .map((c) => {
          const lead = c.tops[0] || c.leader;
          const span = c.tops.length ? ((c.tops.length - 1) / 2) * (pinR() * 2 + 4) + pinR() : c.members.length > 1 ? 16 : 6;
          return { key: `s-${lead.id}`, id: lead.id, x: c.x, y: c.y, r: span + (c.members.length > c.tops.length && c.tops.length ? 10 : 0), fs, text: clip(lead.title, 16), cls: topRank.has(lead.id) ? "top" : "" };
        });
      items = [...forced, ...cand];
    } else {
      items = modeItems;
    }
    const block = [];
    block.push({ x: vw - 60, y: vh - 140, w: 60, h: 140 });
    const placed = placeLabels(items, [...obstacles, ...modeObs].map((o) => ({ ...o, own: null })), block);
    drawLabels(placed);
  }

  /* ---------- 交互 ---------- */
  svg.on("click", (e) => {
    const t = e.target;
    const pin = t.closest?.(".pin, .dot, .mk, .lb[data-id], .edge");
    const clu = t.closest?.("[data-cluster]");
    if (clu) {
      const c = d3.select(clu.closest("g.cl")).datum();
      const ids = c.members.map((s) => s.id);
      const places = new Set(c.members.map((s) => city(s.place)));
      const lead = c.leader;
      on.cluster?.(ids, places.size === 1 ? city(lead.place) : `${city(lead.place)}一带`, [lead.lng, lead.lat]);
      return;
    }
    if (pin && pin.dataset.id != null) { on.story?.(Number(pin.dataset.id)); return; }
    const cp = t.closest?.("[data-cp]");
    if (cp) { const c = (ed.data.chokepoints || []).find((x) => x.name === cp.dataset.cp); if (c) showCpTip(c); return; }
    const qk = t.closest?.("[data-qk]");
    if (qk) { const qs = [...(ed.data.quakes || [])].sort((a, b) => a.mag - b.mag); showQuakeTip(qs[Number(qk.dataset.qk)]); return; }
    const dz = t.closest?.("[data-dz]");
    if (dz) { showDisasterTip(ed.data.disasters[Number(dz.dataset.dz)]); return; }
    hideTip();
    // 点在陆地上：该国今日事件 / 汇率
    const [x, y] = d3.pointer(e, el);
    const ll = lngLatAt(x, y);
    const f = ll && countryPaths?.data().find((ff) => d3.geoContains(ff, ll));
    if (!f) { on.background?.(); return; }
    const iso = f.properties.iso;
    if (st.mode === "news" && storyIso.has(iso)) on.country?.(storyIso.get(iso), f.properties.zh, ll);
    else if (st.mode === "fx") showFxTip(iso, f.properties.zh, x, y);
    else on.background?.();
  });
  svg.on("pointerover", (e) => {
    if (!isDesktop() || st.mode !== "news") return;
    const pin = e.target.closest?.(".pin, .dot");
    if (pin) { st.hover = Number(pin.dataset.id); render(); }
  });
  svg.on("pointerout", (e) => {
    const pin = e.target.closest?.(".pin, .dot");
    if (pin && st.hover != null && !pin.contains(e.relatedTarget)) { st.hover = null; render(); }
  });

  /* ---------- 地图小卡 ---------- */
  function showTip(html, x, y) {
    tipEl.innerHTML = `<button class="tip-x" type="button" aria-label="关闭">×</button>${html}`;
    tipEl.hidden = false;
    const w = tipEl.offsetWidth;
    const h = tipEl.offsetHeight;
    let left = x + 14;
    let top = y - h / 2;
    if (left + w > vw - 8) left = x - 14 - w;
    tipEl.style.left = `${clamp(left, 8, Math.max(8, vw - w - 8))}px`;
    tipEl.style.top = `${clamp(top, 54, Math.max(54, vh - h - 8))}px`;
  }
  function hideTip() { if (tipEl) tipEl.hidden = true; }
  tipEl?.addEventListener("click", (e) => { if (e.target.closest(".tip-x")) hideTip(); });

  function showCpTip(cp) {
    const p = screen(cp.lng, cp.lat);
    const pct = cpPct(cp);
    const sp = cp.spark || [];
    const kv = [
      ["常态", Number.isFinite(cp.base) ? `${fmtNum(cp.base, 1)} 艘/天` : null],
      ["油轮", cp.tanker != null ? `${fmtNum(cp.tanker, 1)} 艘/天` : null],
      ["集装箱船", cp.container != null ? `${fmtNum(cp.container, 1)} 艘/天` : null],
    ].filter(([, v]) => v);
    showTip(`<div class="tip-h">${esc(cpName(cp))}</div>
      <div class="tip-big">${fmtNum(cp.week, 1)}<small>艘/天</small>${chg(pct, 0)}</div>
      ${kv.length ? `<dl class="tip-kv">${kv.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>` : ""}
      ${sp.length > 1 ? `<svg class="tip-spark" viewBox="0 0 200 36" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkD(sp)}"/></svg>` : ""}
      ${cp.asof ? `<div class="tip-sub mono">截至 ${dateMD(cp.asof, "zh")}</div>` : ""}`, p[0], p[1]);
  }
  function showQuakeTip(q) {
    if (!q) return;
    const p = screen(q.lng, q.lat);
    showTip(`<div class="tip-h">${q.mag.toFixed(1)} 级地震</div>
      <div class="tip-sub">${esc(quakePlace(q, geo))}</div>
      <dl class="tip-kv">${Number.isFinite(q.depth) ? `<dt>震源深度</dt><dd>${Math.round(q.depth)} 公里</dd>` : ""}<dt>时间</dt><dd>${esc(dayClock(q.time))}</dd></dl>
      ${q.tsunami ? `<div class="tip-sub"><span class="lvtag lv-red">海啸预警</span></div>` : ""}`, p[0], p[1]);
  }
  function showDisasterTip(d) {
    if (!d) return;
    const p = screen(d.lng, d.lat);
    const z = disasterZh(d, geo);
    showTip(`<div class="tip-h">${esc(z.name)}</div>
      <div class="tip-sub"><span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span>${z.country ? `<span>${esc(z.country)}</span>` : ""}</div>`, p[0], p[1]);
  }
  function showFxTip(iso, zh, x, y) {
    const cur = ISO_CUR[iso];
    const v = cur && ed?.data?.fx?.change?.[cur];
    if (!cur) { showTip(`<div class="tip-h">${esc(zh)}</div><div class="tip-sub">暂无该国汇率数据</div>`, x, y); return; }
    showTip(`<div class="tip-h">${esc(zh)}</div>
      <div class="tip-big">${chg(v)}</div><div class="tip-sub">${esc(CUR_ZH[cur] || cur)}对美元近一周</div>`, x, y);
  }

  /* ---------- 对外 ---------- */
  function resize() {
    const r = el.getBoundingClientRect();
    const nw = Math.max(1, r.width);
    const nh = Math.max(1, r.height);
    const changed = Math.abs(nw - vw) > 1 || Math.abs(nh - vh) > 1;
    // 保持当前视野中心
    const cx = (vw / 2 - T.x) / T.k;
    const cy = (vh / 2 - T.y) / T.k;
    const wasHome = Math.abs(T.k - home.k) < 1e-6;
    vw = nw; vh = nh;
    if (!ed) return;
    computeHome();
    if (wasHome || !changed) svg.call(zoom.transform, home);
    else {
      const k = Math.max(T.k, kMin);
      svg.call(zoom.transform, constrain(d3.zoomIdentity.translate(vw / 2 - cx * k, vh / 2 - cy * k).scale(k)));
    }
  }
  new ResizeObserver(() => resize()).observe(el);

  return {
    mount(edition, countries) {
      ed = edition;
      stories = (ed.stories || []).filter((s) => s && s.id != null);
      byId = new Map(stories.map((s) => [s.id, s]));
      topRank = new Map((ed.top || []).filter((id) => byId.has(id)).slice(0, 5).map((id, i) => [id, i]));
      warIso = new Set(stories.filter((s) => s.cat === "conflict" && s.iso3).map((s) => s.iso3));
      storyIso = new Map();
      for (const s of stories) if (s.iso3) { if (!storyIso.has(s.iso3)) storyIso.set(s.iso3, []); storyIso.get(s.iso3).push(s.id); }
      if (!countryPaths || countries !== mountedCountries) { drawBase(countries); geo = makeGeo(countries); mountedCountries = countries; }
      Object.assign(st, { mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [] });
      hideTip();
      vw = 1; vh = 1;
      resize();
      restyle();
      render();
    },
    geo: () => geo,
    setMode(m) { st.mode = m; hideTip(); restyle(); render(); },
    setRegion(id) {
      st.region = REGION_BOX[id] ? id : "global";
      restyle();
      if (st.region === "global") setView(home);
      else {
        const [w, s, e, n] = REGION_BOX[st.region];
        const f = fitPts([[w, s], [e, n], [(w + e) / 2, (s + n) / 2]], { pad: 24, pref: (w + e) / 2, prefW: 0.01 });
        centerOn(f.bx, f.by, f.k);
      }
      render();
    },
    setThread(ids, arcs = []) {
      st.thread = ids ? new Set(ids) : null;
      st.arcs = arcs;
      render();
      if (ids?.length) {
        const pts = ids.map((id) => byId.get(id)).filter(Boolean).map((s) => [s.lng, s.lat]);
        if (pts.length) { const f = fitPts(pts, { pad: 80, maxK: home.k * 3, minK: kMin }); centerOn(f.bx, f.by, f.k); }
      }
    },
    select(id, arcs = [], { fly = true } = {}) {
      st.sel = id;
      st.arcs = arcs;
      restyle();
      render();
      const s = byId.get(id);
      if (!s || !fly) return;
      const pts = [[s.lng, s.lat], ...arcs.flat().filter((x) => x !== id).map((x) => byId.get(x)).filter(Boolean).map((o) => [o.lng, o.lat])];
      const f = fitPts(pts, { pad: isDesktop() ? 90 : 40, maxK: home.k * 2.4, minK: Math.max(kMin, Math.min(T.k, home.k)), pref: s.lng, prefW: 0.4 });
      const p = proj([s.lng, s.lat]);
      // 只有一个点时以它为中心；多个点时取覆盖中心
      if (pts.length === 1) centerOn(p[0], p[1], Math.max(T.k, home.k * 1.5)); else centerOn(f.bx, f.by, f.k);
    },
    clearSel() { st.sel = null; st.arcs = st.thread ? st.arcs : []; restyle(); render(); },
    setArcs(arcs) { st.arcs = arcs; render(); },
    hover(id) { if (st.hover === id) return; st.hover = id; render(); },
    flyTo(lng, lat, kMul = 2) { const p = proj([lng, lat]); centerOn(p[0], p[1], Math.max(T.k, home.k * kMul)); },
    zoomBy(f) { if (reducedMotion()) svg.call(zoom.scaleBy, f); else svg.transition().duration(250).ease(d3.easeCubicOut).call(zoom.scaleBy, f); },
    home() { setView(home); },
    focusChoke(name) {
      const cp = (ed?.data?.chokepoints || []).find((c) => c.name === name);
      if (!cp) return;
      const p = proj([cp.lng, cp.lat]);
      centerOn(p[0], p[1], Math.max(home.k * 2.2, T.k), 700);
      setTimeout(() => showCpTip(cp), reducedMotion() ? 0 : 760);
    },
    focusQuake(q) {
      if (!q) return;
      const p = proj([q.lng, q.lat]);
      centerOn(p[0], p[1], Math.max(home.k * 2.2, T.k), 700);
      setTimeout(() => (q.mag != null ? showQuakeTip(q) : showDisasterTip(q)), reducedMotion() ? 0 : 760);
    },
    hideTip,
    resize,
  };
}

function sparkD(vals) {
  const vs = vals.filter(Number.isFinite);
  const lo = Math.min(...vs);
  const hi = Math.max(...vs);
  return vs.map((v, i) => `${i ? "L" : "M"}${((i / (vs.length - 1)) * 200).toFixed(1)},${(33 - ((v - lo) / (hi - lo || 1)) * 30).toFixed(1)}`).join("");
}
function dayClock(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const f = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `北京时间 ${f.format(d)}`;
}
