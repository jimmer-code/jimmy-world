// 航运专题：国家不另上色；航线、船流与海上咽喉菱形全部在光照层上绘制。
import { reducedMotion, cpShort, cpPct } from "../../util.js";
import { laneAt } from "../../lanes.js";
import { box } from "../layout.js";
import { TAU } from "../projection.js";

// 航运主干道（权重 ×3，恒标名字）；其余咽喉按 权重 × |偏离| 竞争标签位
export const CP_MAJOR = new Set(["Strait of Hormuz", "Suez Canal", "Bab el-Mandeb Strait", "Malacca Strait", "Panama Canal", "Taiwan Strait", "Bosporus Strait", "Cape of Good Hope"]);
/* ---------- 专题图层 ---------- */
// 航线：底线 + 沿线移动的船点（带短尾迹）；受阻航线画虚线、船更少更慢
const SHIP_SPEED = 0.00005; // 弧度 / 毫秒

export function createShippingTheme(rc) {
  function drawLanes(now) {
    const still = reducedMotion();
    const zk = Math.sqrt(rc.v.zoom);
    const { ctx, pal, path } = rc;
    ctx.save();
    ctx.lineCap = "round";
    for (const l of rc.lanes) {
      const col = l.blocked ? pal.shipWarn : pal.lane;
      ctx.beginPath();
      path({ type: "LineString", coordinates: l.line });
      ctx.setLineDash(l.blocked ? [5, 5] : []);
      ctx.globalAlpha = l.blocked ? 0.9 : 0.4;
      ctx.lineWidth = (l.blocked ? 2 : 1.2 + Math.min(l.week, 230) / 110) * zk;
      ctx.strokeStyle = col;
      ctx.stroke();
    }
    ctx.setLineDash([]);
    const tail = 0.022;
    for (const l of rc.lanes) {
      const col = l.blocked ? pal.shipWarn : pal.ship;
      const gap = l.total / l.ships;
      const speed = SHIP_SPEED * (l.blocked ? 0.45 : 1);
      for (let i = 0; i < l.ships; i++) {
        const dir = i % 2 ? -1 : 1;
        const off = (i * gap + l.seed * l.total + (still ? 0 : now * speed * dir)) % l.total;
        const s0 = off < 0 ? off + l.total : off;
        const head = laneAt(l, s0);
        const p = rc.projection.P(head[0], head[1], 10);
        if (!p) continue;
        let prev = p;
        for (let k = 1; k <= 4; k++) {
          const ll = laneAt(l, s0 - dir * tail * k);
          const q = rc.projection.P(ll[0], ll[1], 10);
          if (!q || Math.hypot(q.x - prev.x, q.y - prev.y) > 60) break;
          ctx.globalAlpha = p.a * (0.55 - k * 0.12);
          ctx.lineWidth = (3.2 - k * 0.5) * zk;
          ctx.strokeStyle = col;
          ctx.beginPath();
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(q.x, q.y);
          ctx.stroke();
          prev = q;
        }
        ctx.globalAlpha = p.a * 0.22;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 5 * zk, 0, TAU);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.globalAlpha = p.a;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2.5 * zk, 0, TAU);
        ctx.fill();
      }
    }
    ctx.restore();
    ctx.globalAlpha = 1;
  }

  function drawShips(obstacles, items, now) {
    const { ctx, pal } = rc;
    for (const cp of rc.ed.data?.chokepoints || []) {
      const p = rc.projection.P(cp.lng, cp.lat);
      if (!p) continue;
      const pct = cpPct(cp);
      const major = CP_MAJOR.has(cp.name);
      // 红涨绿跌：较前 4 周增加红、减少绿；偏离 ≥15% 加光圈放大、≥35% 加脉冲
      const warn = pct != null && Math.abs(pct) >= 15;
      const danger = pct != null && Math.abs(pct) >= 35;
      const col = pct == null || Math.abs(pct) < 0.5 ? pal.flatMk : pct > 0 ? pal.up : pal.down;
      const s = warn ? 7.5 : 5.5;
      const base = Number.isFinite(cp.base) && cp.base > 0 ? cp.base : 15;
      ctx.globalAlpha = p.a;
      if (warn) {
        ctx.globalAlpha = p.a * (danger ? 0.24 : 0.17);
        ctx.beginPath();
        ctx.arc(p.x, p.y, s + 7, 0, TAU);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.globalAlpha = p.a;
        // 锐减脉冲：base < 15 艘/天的小海峡不画脉冲光圈，免得基数小反而抢镜（主干道除外）
        if (danger && (base >= 15 || major) && !reducedMotion()) {
          const ph = (now % 2400) / 2400;
          ctx.globalAlpha = p.a * (1 - ph) * 0.5;
          ctx.beginPath();
          ctx.arc(p.x, p.y, s + 4 + ph * 15, 0, TAU);
          ctx.lineWidth = 1.6;
          ctx.strokeStyle = col;
          ctx.stroke();
          ctx.globalAlpha = p.a;
        }
      }
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - s);
      ctx.lineTo(p.x + s, p.y);
      ctx.lineTo(p.x, p.y + s);
      ctx.lineTo(p.x - s, p.y);
      ctx.closePath();
      ctx.fillStyle = col;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pal.ring;
      ctx.stroke();
      rc.hits.push({ x: p.x, y: p.y, r: 14, type: "cp", cp });
      obstacles.push(box(p.x, p.y, s + 2));
      // 标签：主干道（权重 3）恒标名字；其余只标受阻的，偏离按 base<15 → ×base/15 阻尼后竞争
      if ((major || warn) && p.a >= 0.45) {
        const damped = Math.abs(pct ?? 0) * (base < 15 ? base / 15 : 1);
        const ar = pct == null || Math.abs(pct) < 0.5 ? "" : pct > 0 ? "▲" : "▼";
        items.push({
          key: `cp-${cp.name}`, x: p.x, y: p.y, r: s + 3, a: p.a, fs: 12, wt: major ? 600 : 500,
          parts: [{ t: cpShort(cp) }, ...(ar ? [{ t: ` ${ar}${Math.abs(pct).toFixed(0)}%`, c: warn ? col : null }] : [])],
          prio: (major ? 3 : 1) * damped, forced: major,
        });
      }
    }
    ctx.globalAlpha = 1;
  }

  return {
    countryGroups: () => null,
    drawOverlay(_rc, now, obstacles, modeItems) {
      if (rc.morph === 0 || rc.morph === 1) drawLanes(now);
      drawShips(obstacles, modeItems, now);
    },
    hitTooltip: (hit) => rc.tt.cpTip(hit.cp),
    countryTooltip: () => "",
    hasAmbient: () => rc.lanes.length > 0 && (rc.morph === 0 || rc.morph === 1),
  };
}
