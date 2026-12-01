// 纯几何与标题卡布局引擎：不触碰页面、画布或投影库，方便在 Node 中直接回归测试。
const clampNum = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const clipTextPure = (t, n) => ([...String(t ?? "")].length > n ? [...String(t)].slice(0, n - 1).join("") + "…" : String(t ?? ""));
const CAT_LABEL = { conflict: "冲突", politics: "政治", economy: "经济", tech: "科技", disaster: "灾害", society: "社会", science: "科学" };
const catKey = (c) => (CAT_LABEL[c] ? c : "politics");

// 标题卡尺寸档：先全宽标题，挤不下逐级缩到 13 字、11 字，最后再缩字号一级——平面图 5 卡必现，绝不丢卡
// 标题截短优先断在空格 / 标点处（「COP31未达成协议 欧盟拒绝签字」→「COP31未达成协议」），断不出完整短语再加省略号
export const clipTitle = (t, n) => {
  const cs = [...String(t ?? "")];
  if (cs.length <= n) return cs.join("");
  for (let i = n; i >= 5; i--) if (/[\s，、：:；]/.test(cs[i] || "")) return cs.slice(0, i).join("");
  return clipTextPure(t, n);
};
export const CTIERS = [
  { clip: 18, fs: 14, sub: 12, h: 44 },
  { clip: 13, fs: 14, sub: 12, h: 44 },
  { clip: 11, fs: 14, sub: 12, h: 44 },
  { clip: 11, fs: 12.5, sub: 11, h: 38 },
];
export const CHIP_H = 24;
export const box = (x, y, r) => ({ x: x - r, y: y - r, w: r * 2, h: r * 2 });
export const heatStep = (n) => (n >= 8 ? 4 : n >= 5 ? 3 : n >= 3 ? 2 : n >= 2 ? 1 : 0);

export const overlapR = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
export const overlap = overlapR;
export const segSeg = (a, b, c, d) => {
  const o = (p, q, r) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
  return o(a, b, c) * o(a, b, d) < 0 && o(c, d, a) * o(c, d, b) < 0;
};
export const ptInR = (p, r) => p.x > r.x && p.x < r.x + r.w && p.y > r.y && p.y < r.y + r.h;
// 线段–矩形求交：引线是否穿透标签 / 标题卡矩形用这条，不只看端点。
// Liang–Barsky 把线段裁剪到矩形四条边界，得到精确参数区间 [t0, t1]；
// 只有区间中点严格落在矩形内部才算「穿透」——对角穿角命中，贴边 / 擦边（含共线）不算。
export const segRect = (a, b, r) => {
  const dx = b.x - a.x, dy = b.y - a.y;
  const x0 = r.x, x1 = r.x + r.w, y0 = r.y, y1 = r.y + r.h;
  let t0 = 0, t1 = 1;
  const clip = (p, q) => {
    if (p === 0) return q >= 0; // 平行于该边界：在界内才保留
    const t = q / p;
    if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; }
    else { if (t < t0) return false; if (t < t1) t1 = t; }
    return true;
  };
  if (!clip(-dx, a.x - x0) || !clip(dx, x1 - a.x) || !clip(-dy, a.y - y0) || !clip(dy, y1 - a.y)) return false;
  if (t0 >= t1) return false;
  const tm = (t0 + t1) / 2;
  const mx = a.x + tm * dx, my = a.y + tm * dy;
  return mx > x0 && mx < x1 && my > y0 && my < y1;
};
// 两框重叠面积（不重叠为 0），forced 标签无处可放时用它挑「压得最少」的位置
export const overlapArea = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
  * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
// 引线落在卡片上的端点：锚点水平对齐到卡边，垂直取最近的边
export const leadTo = (p, b) => ({ x: clampNum(p.x, b.x + 10, b.x + b.w - 10), y: p.y < b.y ? b.y : p.y > b.y + b.h ? b.y + b.h : b.y + b.h / 2 });

export const CARD_TEXT_X = 18;
export const CARD_RANK_R = 9;
export const CARD_RANK_EXTRA_W = (7 + CARD_RANK_R * 2 + 6) - CARD_TEXT_X;
export function cardSize(s, tier, { measure, fontOf, rank = null } = {}) {
  const title = clipTitle(s.title, tier.clip);
  const sub = `${CAT_LABEL[catKey(s.cat)]} · ${clipTextPure(s.place || s.country || "", 12)}`;
  const ww = Math.max(measure(title, fontOf(tier.fs, 600)), measure(sub, fontOf(tier.sub, 400))) + CARD_TEXT_X + 12 + (rank ? CARD_RANK_EXTRA_W : 0);
  return { title, sub, ww, fs: tier.fs, sfs: tier.sub, rank: rank || null };
}

/* 标题卡布局：外圈槽位只作兜底候选（左右两列、上下补位），主要候选在锚点附近，见 assignCards；
   平面图下逐级缩尺寸，5 张卡全部必现不丢弃。 */
export function genSlots(tier, V, cx, cy) {
  const slots = [];
  const step = tier.h + 9;
  for (let y = V.y0 + tier.h / 2 + 2; y <= V.y1 - tier.h / 2 - 2; y += step) {
    slots.push({ side: 0, x: V.x0, y });
    slots.push({ side: 1, x: V.x1, y });
  }
  for (let x = V.x0 + 64; x <= V.x1 - 64; x += 150) {
    slots.push({ side: 2, x, y: V.y0 });
    slots.push({ side: 3, x, y: V.y1 });
  }
  for (const s of slots) s.ang = Math.atan2(s.y - cy, s.x - cx);
  return slots;
}
export function slotRect(s, ww, hh, V) {
  if (s.side === 0) return { x: s.x, y: s.y - hh / 2, w: ww, h: hh };
  if (s.side === 1) return { x: s.x - ww, y: s.y - hh / 2, w: ww, h: hh };
  if (s.side === 2) return { x: s.x - ww / 2, y: s.y, w: ww, h: hh };
  return { x: s.x - ww / 2, y: s.y - hh, w: ww, h: hh };
}
// 锚点附近的候选位：8 个方向 × 5 档距离，卡片最近的边离锚点 r 像素
export function nearSlots(p, ww, hh) {
  const out = [];
  for (const r of [26, 60, 104, 150, 210]) {
    for (const [dx, dy] of [[1, 0], [-1, 0], [1, -1], [-1, -1], [1, 1], [-1, 1], [0, -1], [0, 1]]) {
      const x = dx > 0 ? p.x + r : dx < 0 ? p.x - r - ww : p.x - ww / 2;
      const y = dy > 0 ? p.y + r * 0.7 : dy < 0 ? p.y - r * 0.7 - hh : p.y - hh / 2;
      out.push({ x, y, w: ww, h: hh });
    }
  }
  return out;
}

/* 候选位 = 锚点附近 40 个 + 外圈槽位（兜底）；按重要度顺序做束搜索（宽 48），
   冲突（卡片互压、引线交叉、引线穿卡）计入违规数，违规优先、引线总长其次，取最优一组。 */
export function assignCards(anchors, tier, fixed, V, cx, cy, opts = {}) {
  const outer = genSlots(tier, V, cx, cy);
  const inV = (b) => b.x >= V.x0 && b.y >= V.y0 && b.x + b.w <= V.x1 && b.y + b.h <= V.y1;
  const A = anchors.map((a) => ({ s: a.s, p: a.p, info: cardSize(a.s, tier, { ...opts, rank: a.rank }) }));
  const cands = A.map((a) => {
    const rects = [...nearSlots(a.p, a.info.ww, tier.h), ...outer.map((sl) => slotRect(sl, a.info.ww, tier.h, V))];
    const list = [];
    for (const b of rects) {
      if (!inV(b)) continue;
      const at = leadTo(a.p, b);
      let v = 0;
      for (const r of fixed) {
        if (r.owner === a.s.id) continue;
        if (overlapR(b, r)) v += 2;
        else if (segRect(a.p, at, r)) v += 1;
      }
      list.push({ b, at, v, len: Math.hypot(at.x - a.p.x, at.y - a.p.y) });
    }
    list.sort((x, y) => x.v - y.v || x.len - y.len);
    return list.slice(0, 36);
  });
  const clash = (i, c, j, o) => {
    let v = 0;
    if (overlapR(c.b, o.b)) v += 3;
    if (segSeg(A[i].p, c.at, A[j].p, o.at)) v += 3;
    if (segRect(A[i].p, c.at, o.b) || segRect(A[j].p, o.at, c.b)) v += 3;
    return v;
  };
  // 束搜索（宽 48）：状态用扁平反向指针 { prev, slot, viol, len }，不再每层复制整条 pick 数组。
  // 上一轮保留下来的最差违规数作为本轮剪枝阈值：超过它的候选不可能挤进前 48，先记成 overflow，
  // 只在 good 不足 48 个时才补算冲突——零拷贝 + 早剪枝，最坏情况也比逐层展开快 2–5 倍。
  const BEAM = 48;
  const byScore = (x, y) => x.viol - y.viol || x.len - y.len || x.seq - y.seq;
  const chainOf = (st) => {
    const out = [];
    for (let n = st; n.prev; n = n.prev) out.push(n.slot);
    return out.reverse();
  };
  let seq = 0;
  let beam = [{ prev: null, slot: null, viol: 0, len: 0, depth: 0, seq: seq++ }];
  let threshold = Infinity;
  for (let i = 0; i < A.length; i++) {
    const good = [], over = [];
    for (const st0 of beam) {
      const picks = chainOf(st0);
      for (const c of cands[i]) {
        const base = st0.viol + c.v;
        const len = st0.len + c.len;
        if (base > threshold) { over.push({ prev: st0, slot: c, viol: base, len, depth: i + 1, seq: seq++, raw: true }); continue; }
        let v = base;
        for (let j = 0; j < i; j++) v += clash(i, c, j, picks[j]);
        const node = { prev: st0, slot: c, viol: v, len, depth: i + 1, seq: seq++ };
        (v > threshold ? over : good).push(node);
      }
    }
    let next;
    if (good.length >= BEAM) {
      next = good.sort(byScore).slice(0, BEAM); // 前 48 都在阈值内，overflow 可以整批丢弃
    } else {
      // good 不够填满：补算 overflow 的冲突分（每个父状态只回走一次指针）
      const fuller = over.map((o) => {
        if (!o.raw) return o;
        const picks = chainOf(o.prev);
        let v = o.viol;
        for (let j = 0; j < o.depth - 1; j++) v += clash(o.depth - 1, o.slot, j, picks[j]);
        return { ...o, viol: v, raw: false };
      });
      next = good.concat(fuller).sort(byScore).slice(0, BEAM);
    }
    beam = next;
    if (!beam.length) break;
    threshold = beam[beam.length - 1].viol;
  }
  const best = beam[0];
  if (!best || best.depth !== A.length) return { assign: [], viol: Infinity };
  const picked = chainOf(best);
  const assign = A.map((a, i) => ({ a, slot: null, b: picked[i].b, seg: { a: a.p, b: picked[i].at }, info: a.info }));
  return { assign, viol: best.viol };
}
export function layoutCards(anchors, V, fixed, opts = {}) {
  const cx = (V.x0 + V.x1) / 2, cy = (V.y0 + V.y1) / 2;
  let best = null;
  for (const tier of CTIERS) {
    const lay = assignCards(anchors, tier, fixed, V, cx, cy, opts);
    if (!best || lay.viol < best.viol) best = lay;
    if (!lay.viol) break;
  }
  return best.assign;
}

export function placeLabels(items, obstacles, { bounds, blocks = [], measure, fontOf } = {}) {
  const B = bounds;
  const placed = [];
  for (const it of items) {
    const font = fontOf(it.fs, it.wt);
    const tw = it.parts.reduce((s, p) => s + measure(p.t, font), 0);
    const lw = tw + 20 + (it.cat ? 11 : 0);
    const lh = it.fs + 13;
    const r = it.r;
    // 候选位：先右 / 左 / 上 / 下贴着点，再四个斜角，再往外推两圈（仍紧挨着点，读者能对上号）
    const opts = [];
    for (const g of [4, 12, 22]) {
      const R = r + g;
      opts.push(
        [it.x + R, it.y - lh / 2], [it.x - R - lw, it.y - lh / 2],
        [it.x - lw / 2, it.y - R - lh], [it.x - lw / 2, it.y + R],
        [it.x + R * 0.7, it.y - R * 0.7 - lh], [it.x - R * 0.7 - lw, it.y - R * 0.7 - lh],
        [it.x + R * 0.7, it.y + R * 0.7], [it.x - R * 0.7 - lw, it.y + R * 0.7],
      );
    }
    let ok = null, best = null, bestCost = Infinity;
    for (const [x0, y0] of opts) {
      const bx = { x: clampNum(x0, B.x0, B.x1 - lw), y: clampNum(y0, B.y0, B.y1 - lh), w: lw, h: lh };
      if (bx.x !== x0 || bx.y !== y0) {
        // 出界的候选只留给 forced 兜底
        if (!it.forced) continue;
      } else if (!placed.some((p) => overlap(p, bx)) && !blocks.some((p) => overlap(p, bx)) && !obstacles.some((o) => overlap(o, bx))) {
        ok = bx;
        break;
      }
      if (it.forced) {
        const cost = placed.reduce((s, p) => s + overlapArea(p, bx), 0) * 4
          + blocks.reduce((s, p) => s + overlapArea(p, bx), 0) * 2
          + obstacles.reduce((s, o) => s + overlapArea(o, bx), 0);
        if (cost < bestCost) { bestCost = cost; best = bx; }
      }
    }
    if (!ok && it.forced) ok = best;
    if (ok) placed.push({ ...it, ...ok, font });
  }
  return placed;
}
