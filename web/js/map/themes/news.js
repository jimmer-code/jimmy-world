// 要闻专题：国家热度 / 件数标签 / 大事标题卡在光照层下上色，标记、连线与标题卡在光照层上绘制。
import { clamp, isDesktop, reducedMotion, catOf, clipText, mapIso, prioByRank, lensScore } from "../../util.js"; import { box, heatStep, overlapR, segRect, leadTo, layoutCards, CHIP_H, CARD_TEXT_X, CARD_RANK_R, CARD_RANK_EXTRA_W } from "../layout.js";
import { TAU, DEG } from "../projection.js";

export function createNewsTheme(rc) {
  /* ---------- 要闻：国家热度 + 国家件数标签 + 当前视角前 5 标题卡（前 10 时 #6–#10 为编号小图钉） ---------- */
  const countryDim = (c) => (rc.st.region !== "global" && c.region !== rc.st.region) || (rc.st.thread && ![...c.ids].some((id) => rc.st.thread.has(id))); const layoutOpts = () => ({ measure: rc.measure, fontOf: rc.fontOf });

  /* ---------- 标题卡布局缓存（静态帧 / 呼吸动画复用，帧耗时从毫秒级降到微秒级） ----------
     键 = 版次 + 专题/地区/主线 + DPR/字体 + 视口 + 锚点量化坐标 + 障碍物哈希；
     命中时只把引线起点换成实时锚点，卡片框与槽位原样复用。版次 / 主题 / 模式 / 尺寸变化都会换键。 */
  const quantAnchor = (p) => `${Math.round(p.x / 2)}:${Math.round(p.y / 2)}`;
  const rectKey = (r) => `${Math.round(r.x)},${Math.round(r.y)},${Math.round(r.w)},${Math.round(r.h)}:${r.owner ?? ""}`; const layoutKey = (anchors, V, fixed) => [
    rc.ed?.id || "", rc.st.mode, rc.st.region || "", rc.st.thread ? [...rc.st.thread].join(",") : "",
    rc.dpr, rc.pal?.font || "",
    Math.round(V.x0), Math.round(V.y0), Math.round(V.x1), Math.round(V.y1),
    anchors.map((a) => `${a.s.id}@${quantAnchor(a.p)}`).join("|"),
    fixed.map(rectKey).join(";"),
  ].join("#");
  function cachedCards(anchors, V, fixed) { const key = layoutKey(anchors, V, fixed);
    const cache = rc.cardLayoutCache || (rc.cardLayoutCache = { key: "", cards: [] });
    if (cache.key === key && cache.cards.length === anchors.length) { return cache.cards.map((c, i) => ({ a: anchors[i], slot: c.slot, b: c.b, seg: { a: anchors[i].p, b: c.segB }, info: c.info }));
    }
    const cards = layoutCards(anchors, V, fixed, layoutOpts()); cache.key = key;
    cache.cards = cards.map((c) => ({ slot: c.slot, b: c.b, segB: c.seg.b, info: c.info })); return cards;
  }


  function buildCountryMarks() { const featBy = new Map(rc.feats.map((f) => [f.properties.iso, f]));
    // [{iso, zh, n, lng, lat, region}]
    rc.countryMarks = [...rc.storyIso].map(([iso, ids]) => { const list = ids.map((id) => rc.byId.get(id)).filter((s) => s && Number.isFinite(s.lng) && Number.isFinite(s.lat));
      const f = featBy.get(iso); if (!f) return null;  // 只给真实国家画件数标签（UNK / 全球这类没有国土的不画）
      // 件数少的国家标在国土中心；件数多的标在新闻发生地的平均位置（美国、俄罗斯的几何中心离新闻太远）
      let ll = list.length >= 3 || !f ? [d3.mean(list, (s) => s.lng), d3.mean(list, (s) => s.lat)] : d3.geoCentroid(f); if (!ll.every(Number.isFinite)) ll = [list[0]?.lng, list[0]?.lat];
      const ss = ids.map((id) => rc.byId.get(id)).filter(Boolean); return { iso, zh: f?.properties.zh || ss[0]?.country || iso, n: ids.length, lng: ll[0], lat: ll[1], region: f?.properties.region, ids: new Set(ids) };
    }).filter((c) => c && Number.isFinite(c.lng) && Number.isFinite(c.lat)).sort((a, b) => b.n - a.n);
  }

  function countryGroups(_rc, add) { const selIso = rc.st.sel != null ? mapIso(rc.byId.get(rc.st.sel)?.iso3) : null;
    for (const f of rc.feats) { const iso = f.properties.iso;
      const n = rc.storyIso.get(iso)?.length || 0;
      if (n) add(`h${heatStep(n)}`, rc.pal.heat[heatStep(n)], null, f); if (rc.st.region !== "global" && f.properties.region !== rc.st.region) add("dim", rc.pal.landDim, null, f);
      if (rc.threadIso.has(iso)) add("thread", rc.pal.thread, rc.pal.selLine, f); if (iso === selIso || iso === rc.st.country) add("sel", rc.pal.sel, rc.pal.selLine, f);
    }
  }

  // 国家件数标签：手机小屏字号 12、左右内边距 8，免得几个标签就糊住半个地球
  const chipFs = () => (isDesktop() ? 13 : 12); const chipPad = () => (isDesktop() ? 10 : 8);
  const chipGap = () => (isDesktop() ? 5 : 4);
  function chipBox(c, p) { const fn = rc.fontOf(chipFs(), 600);
    const tw = rc.measure(c.zh, fn) + chipGap() + rc.measure(`${c.n} 件`, fn); const ww = tw + 2 * chipPad();
    return { x: p.x - ww / 2, y: p.y - CHIP_H / 2, w: ww, h: CHIP_H };
  }
  function drawChip(c, b, a) { const { ctx, pal, st } = rc;
    const on = st.country === c.iso || st.hoverIso === c.iso; ctx.globalAlpha = a;
    ctx.save(); ctx.shadowColor = pal.labelShadow;
    ctx.shadowBlur = 8; ctx.shadowOffsetY = 2;
    rc.rr(b.x, b.y, b.w, b.h, b.h / 2); ctx.fillStyle = on ? pal.labelInk : pal.labelBg;
    ctx.fill(); ctx.restore();
    if (!on) { ctx.lineWidth = 0.5; ctx.strokeStyle = pal.labelLine; rc.rr(b.x + 0.25, b.y + 0.25, b.w - 0.5, b.h - 0.5, b.h / 2); ctx.stroke(); }
    const font = rc.fontOf(chipFs(), 600); const x0 = b.x + chipPad();
    ctx.font = font; ctx.textAlign = "left";
    ctx.textBaseline = "middle"; ctx.fillStyle = on ? pal.labelBg : pal.labelInk;
    ctx.fillText(c.zh, x0, b.y + b.h / 2 + 0.5); ctx.fillStyle = on ? pal.labelBg : pal.count;
    ctx.fillText(`${c.n} 件`, x0 + rc.measure(c.zh, font) + chipGap(), b.y + b.h / 2 + 0.5);
  }

  const rankOf = (s) => (rc.st.region === "global" && !rc.st.thread && rc.topRank.has(s.id) ? rc.topRank.get(s.id) + 1 : null);
  // 前 5 图钉随重要度 8→10.5px；前 10 模式的 #6–#10 固定 7px，层级一眼可辨
  const pinR = (s) => (rc.topRank.get(s.id) >= 5 ? 7 : 8 + 2.5 * clamp(((lensScore(s, rc.lens) ?? 60) - 60) / 35, 0, 1));
  function drawRankDot(x, y, r, rank, c) { const { ctx } = rc;
    ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fillStyle = c.c; ctx.fill();
    ctx.font = rc.fontOf(Math.round(r * 1.25), 700); ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillStyle = c.on; ctx.fillText(String(rank), x, y + 0.5);
  }
  function drawCard(s, b, anchor, a, info) { const { ctx, pal } = rc;
    const c = pal.cat[catOf(s.cat)]; const hl = rc.st.hover === s.id || rc.st.sel === s.id;
    const at = leadTo(anchor, b); ctx.globalAlpha = a * 0.7;
    ctx.beginPath(); ctx.moveTo(anchor.x, anchor.y);
    ctx.lineTo(at.x, at.y); ctx.lineWidth = 1;
    ctx.strokeStyle = pal.labelInk; ctx.stroke();
    ctx.globalAlpha = a; ctx.save();
    ctx.shadowColor = pal.labelShadow; ctx.shadowBlur = 14;
    ctx.shadowOffsetY = 3; rc.rr(b.x, b.y, b.w, b.h, 11);
    ctx.fillStyle = pal.labelBg; ctx.fill();
    ctx.restore(); ctx.lineWidth = hl ? 1.5 : 0.5;
    ctx.strokeStyle = hl ? c.c : pal.labelLine; rc.rr(b.x + 0.25, b.y + 0.25, b.w - 0.5, b.h - 0.5, 11);
    ctx.stroke(); const tx = b.x + CARD_TEXT_X + (info.rank ? CARD_RANK_EXTRA_W : 0);
    if (info.rank) drawRankDot(b.x + 7 + CARD_RANK_R, b.y + b.h / 2, CARD_RANK_R, info.rank, c);
    else { rc.rr(b.x + 7, b.y + 9, 4, b.h - 18, 2); ctx.fillStyle = c.c; ctx.fill(); }
    ctx.textAlign = "left"; ctx.textBaseline = "middle";
    ctx.font = rc.fontOf(info.fs, 600); ctx.fillStyle = pal.labelInk;
    ctx.fillText(info.title, tx, b.y + 16); ctx.font = rc.fontOf(info.sfs, 400);
    ctx.fillStyle = pal.labelSub; ctx.fillText(info.sub, tx, b.y + b.h - 11);
  }
  function drawAnchor(x, y, s, rank) { const { ctx, pal } = rc;
    const c = pal.cat[catOf(s.cat)]; const r = rank ? pinR(s) : 4.5; ctx.save();
    ctx.shadowColor = pal.pinShadow; ctx.shadowBlur = 4;
    ctx.beginPath(); ctx.arc(x, y, r + 2, 0, TAU);
    ctx.fillStyle = pal.ring; ctx.fill();
    ctx.restore();
    if (rank) drawRankDot(x, y, r, rank, c);
    else { ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fillStyle = c.c; ctx.fill(); }
  }

  function drawNews(obstacles, interactive) {
    // 本帧画了标题卡的事件
    rc.cardIds = new Set(); rc.dbgLayout = null;
    const V = { x0: 8, y0: 8, x1: rc.w - rc.inset - 8, y1: rc.h - 8 }; const free = (b) => b.x >= V.x0 && b.y >= V.y0 && b.x + b.w <= V.x1 && b.y + b.h <= V.y1 && !rc.blocks.some((q) => overlapR(q, b));
    const live = (p) => p && p.a > 0.55 && p.x > V.x0 && p.x < V.x1;    // 主线视图展示本主线自己的事件卡片，地区视图只展示本地区大事，避免半透明无关标签糊在海面上
    const focusList = rc.st.thread
      ? [...rc.st.thread].map((id) => rc.byId.get(id)).filter(Boolean).sort((a, b) => prioByRank(b, rc.topRank) - prioByRank(a, rc.topRank))
      : [...rc.topRank.keys()].map((id) => rc.byId.get(id)).filter((s) => s && (rc.st.region === "global" || s.region === rc.st.region)); const tops = focusList.slice(0, 5);
    // 标题卡最多 5 张；前 10 模式的 #6–#10 画成编号小图钉（地区视图不编号时退成小点）
    const extraFocus = focusList.slice(5); const anchors = []; const minorPins = []; const countryDots = [];
    for (const s of tops) { const p = rc.projection.P(s.lng, s.lat, 0);
      if (!live(p)) continue; anchors.push({ s, p, rank: rankOf(s) });
      rc.pinPos.set(s.id, [p.x, p.y]);
    }
    for (const s of rc.st.thread ? [] : extraFocus) { const p = rc.projection.P(s.lng, s.lat, 0); const rank = rankOf(s);
      if (!live(p)) continue; (rank ? minorPins : countryDots).push({ s, p, rank }); rc.pinPos.set(s.id, [p.x, p.y]);
    }
    const anchorIds = new Set([...anchors, ...minorPins, ...countryDots].map((a) => a.s.id));
    const dotSources = rc.st.thread ? extraFocus : (rc.st.country ? (rc.storyIso.get(rc.st.country) || []).map((id) => rc.byId.get(id)) : []);
    for (const s of dotSources) { const p = s && !anchorIds.has(s.id) ? rc.projection.P(s.lng, s.lat, 0) : null;
      if (live(p)) { countryDots.push({ s, p }); rc.pinPos.set(s.id, [p.x, p.y]); }
    }
    // 去重：已有标题卡的国家不再画「XX 1 件」；n ≥ 2 的件数标签保留但避开标题卡
    const topIso = new Set(anchors.map((a) => mapIso(a.s.iso3)).filter(Boolean)); const dots = [...anchors, ...minorPins, ...countryDots].map((o) => ({ ...box(o.p.x, o.p.y, o.rank ? pinR(o.s) + 2 : 7), owner: o.s.id }));
    const taken = [];
    // 标签放在国家位置；压到发生地的点就往下 / 往上挪半格
    // 欧洲在 1× 全球视图里国家挤成一团：碰撞留白放宽一倍，宁可少标一个也不贴在一起
    const placeChip = (ch, extraRects = [], extraSegs = []) => { const g = ch.c.region === "europe" && rc.v.zoom < 1.5 ? 6 : 3;
      // 两轮候选合成一次搜索：常规带留白绕开卡片 / 引线；must 标签再多搜一圈更远的落点
      const passes = [
        { dy: [0, 18, -18, 30, -30, 44, -44, 58], dx: [0, 16, -16], g, extra: true },
        ...(ch.must ? [{ dy: [0, 26, -26, 52, -52], dx: [0, 40, -40], g: 2, extra: false }] : []),
      ];
      for (const pass of passes) {
        for (const dy of pass.dy) {
          for (const dx of pass.dx) { const b = { ...ch.b, x: ch.b.x + dx, y: ch.b.y + dy };
            const pad = { x: b.x - pass.g, y: b.y - pass.g, w: b.w + 2 * pass.g, h: b.h + 2 * pass.g }; if (!free(b) || taken.some((q) => overlapR(q, pad)) || dots.some((q) => overlapR(q, b))) continue;
            if (pass.extra && (extraRects.some((q) => overlapR(q, pad)) || extraSegs.some((sg) => segRect(sg.a, sg.b, pad)))) continue; ch.b = b;
            taken.push(b); ch.ok = true;
            return;
          }
        }
      }
    };
    // 1) 2 件以上的国家标签先占位：新闻多的国家一定看得见，卡片布局时绕开
    const chips = [];
    for (const c of rc.countryMarks) { if (countryDim(c)) continue;  // 主线 / 地区筛选下只标相关国家，不画半透明灰糊鬼影
      const p = rc.projection.P(c.lng, c.lat, 0); if (!live(p)) continue;
      if (topIso.has(c.iso) && (rc.st.thread || c.n < 2)) continue; const ch = { c, p, b: chipBox(c, p), must: c.n >= 2 || c.iso === rc.st.country, ok: false };
      chips.push(ch); if (ch.must) placeChip(ch);
    }
    // 2) 前 5 标题卡：槽位法分配（手机屏只留点，标题看右栏）
    const cards = isDesktop() && anchors.length ? cachedCards(anchors, V, [...taken, ...dots, ...rc.blocks]) : []; const cardRects = cards.map((cd) => cd.b);
    const leaderSegs = cards.map((cd) => cd.seg);
    // 3) 剩下 1 件的国家：有空位才标，也不能压卡片和引线
    for (const ch of chips) if (!ch.ok && !ch.must) placeChip(ch, cardRects, leaderSegs);
    // 绘制顺序：国家标签 → 连线与卡片 → 发生地的点（全部保持高对比不发灰）
    for (const ch of chips) { if (!ch.ok) continue;
      drawChip(ch.c, ch.b, Math.max(ch.p.a, 0.92)); obstacles.push(ch.b);
      if (interactive) rc.hits.push({ rect: ch.b, type: "country", iso: ch.c.iso, ll: [ch.c.lng, ch.c.lat] });
    }
    for (const cd of cards) { drawCard(cd.a.s, cd.b, cd.a.p, Math.max(cd.a.p.a, 0.95), cd.info);
      obstacles.push(cd.b); rc.cardIds.add(cd.a.s.id);
      if (interactive) rc.hits.push({ rect: cd.b, type: "story", id: cd.a.s.id });
    }
    rc.dbgLayout = { cards: cards.map((cd) => ({ id: cd.a.s.id, rect: { ...cd.b }, leader: { x1: cd.seg.a.x, y1: cd.seg.a.y, x2: cd.seg.b.x, y2: cd.seg.b.y } })),
      chips: chips.filter((ch) => ch.ok).map((ch) => ({ iso: ch.c.iso, rect: { ...ch.b } })),
    };
    // 点开某个国家或主线多于 5 件时，把其余事件画成类别色小点（悬停看标题）
    for (const { s, p } of countryDots) { rc.ctx.globalAlpha = Math.max(p.a, 0.9);
      rc.ctx.beginPath(); rc.ctx.arc(p.x, p.y, 4.5, 0, TAU);
      rc.ctx.fillStyle = rc.pal.cat[catOf(s.cat)].c; rc.ctx.fill();
      rc.ctx.lineWidth = 1.5; rc.ctx.strokeStyle = rc.pal.ring;
      rc.ctx.stroke(); if (interactive) rc.hits.push({ x: p.x, y: p.y, r: 10, type: "story", id: s.id });
    }
    for (const { s, p, rank } of [...minorPins, ...anchors]) { rc.ctx.globalAlpha = Math.max(p.a, 0.9);
      drawAnchor(p.x, p.y, s, rank); const rr = rank ? pinR(s) + 2 : 8; obstacles.push(box(p.x, p.y, rr));
      if (interactive) rc.hits.push({ x: p.x, y: p.y, r: Math.max(12, rr + 3), type: "story", id: s.id });
    }
    rc.ctx.globalAlpha = 1;
  }

  // 选中 / 悬停：在真实位置叠醒目标记，选中的带呼吸光环
  function drawMarks(now) { const ids = [rc.st.sel, rc.st.hover].filter((id, i, a) => id != null && a.indexOf(id) === i);
    const marks = [];
    for (const id of ids) { const s = rc.byId.get(id);
      if (!s) continue; const p = rc.projection.P(s.lng, s.lat);
      if (!p) continue; const pos = rc.pinPos.get(s.id) || [p.x, p.y];
      const rank = rankOf(s); const r = rank ? pinR(s) : rc.topRank.has(s.id) ? 6 : 7;
      const c = rc.pal.cat[catOf(s.cat)]; rc.ctx.globalAlpha = p.a;
      if (s.id === rc.st.sel && !reducedMotion()) { const ph = (now % 2000) / 2000;
        rc.ctx.globalAlpha = p.a * (1 - ph) * 0.55; rc.ctx.beginPath();
        rc.ctx.arc(pos[0], pos[1], r + 5 + ph * 16, 0, TAU); rc.ctx.lineWidth = 2;
        rc.ctx.strokeStyle = c.c; rc.ctx.stroke();
        rc.ctx.globalAlpha = p.a;
      }
      rc.ctx.beginPath(); rc.ctx.arc(pos[0], pos[1], r + 5.5, 0, TAU);
      rc.ctx.lineWidth = 1.5; rc.ctx.strokeStyle = c.c;
      rc.ctx.globalAlpha = p.a * 0.6; rc.ctx.stroke();
      rc.ctx.globalAlpha = p.a;
      { rc.ctx.save();
        rc.ctx.shadowColor = rc.pal.pinShadow; rc.ctx.shadowBlur = 6;
        rc.ctx.shadowOffsetY = 1; rc.ctx.beginPath();
        rc.ctx.arc(pos[0], pos[1], r + 2, 0, TAU); rc.ctx.fillStyle = rc.pal.ring;
        rc.ctx.fill(); rc.ctx.restore();
        if (rank) drawRankDot(pos[0], pos[1], r, rank, c);
        else { rc.ctx.beginPath(); rc.ctx.arc(pos[0], pos[1], r, 0, TAU); rc.ctx.fillStyle = c.pin; rc.ctx.fill(); }
      }
      rc.hits.push({ x: pos[0], y: pos[1], r: r + 7, type: "story", id: s.id }); marks.push({ s, x: pos[0], y: pos[1], r: r + 6, a: p.a });
    }
    rc.ctx.globalAlpha = 1; return marks;
  }

  /* ---------- 关联弧线：沿大圆拱起，带光流 ---------- */
  function arcPoints(a, b) { const A = [a.lng, a.lat];
    const B = [b.lng, b.lat]; if (![...A, ...B].every(Number.isFinite)) return null;
    const dist = d3.geoDistance(A, B); if (dist < 0.003) return null;
    const ip = d3.geoInterpolate(A, B); const n = clamp(Math.ceil((dist * DEG) / 2.5), 14, 72);
    const pts = [];
    if (rc.morph === 0) { const R = rc.proj.scale();
      const [cx, cy] = rc.proj.translate(); const C = rc.projection.viewCenter();
      const H = Math.min(0.3, 0.05 + dist * 0.2);
      for (let i = 0; i <= n; i++) { const t = i / n;
        const ll = ip(t); const p = rc.proj(ll);
        const alt = 1 + H * Math.sin(Math.PI * t); const dx = (p[0] - cx) * alt;
        const dy = (p[1] - cy) * alt; const back = d3.geoDistance(ll, C) > Math.PI / 2;
        pts.push({ x: cx + dx, y: cy + dy, t, hidden: back && dx * dx + dy * dy < R * R });
      }
    } else { const s = rc.proj.scale();
      const lift = Math.min(90, dist * s * 0.3); let prev = null;
      for (let i = 0; i <= n; i++) { const t = i / n;
        const p = rc.proj(ip(t)); const pt = { x: p[0], y: p[1] - lift * Math.sin(Math.PI * t), t, hidden: false, brk: !!prev && Math.abs(p[0] - prev) > rc.w * 0.45 };
        prev = p[0]; pts.push(pt);
      }
    }
    return pts;
  }
  function strokeRun(pts, t0, t1, col, lw, alpha) { rc.ctx.globalAlpha = alpha;
    rc.ctx.lineWidth = lw; rc.ctx.strokeStyle = col;
    rc.ctx.beginPath(); let pen = false;
    for (const p of pts) { const inside = p.t >= t0 && p.t <= t1 && !p.hidden;
      if (!inside || p.brk) pen = false; if (!inside) continue;
      if (!pen) { rc.ctx.moveTo(p.x, p.y); pen = true; } else rc.ctx.lineTo(p.x, p.y);
    }
    rc.ctx.stroke();
  }
  function drawArcs(now) { const C = rc.projection.viewCenter();
    for (const [ia, ib] of rc.st.arcs) { const a = rc.byId.get(ia);
      const b = rc.byId.get(ib); if (!a || !b) continue;
      const pts = arcPoints(a, b); if (!pts) continue;
      const col = rc.pal.cat[catOf(a.cat)].c;
      if (rc.morph === 0) { rc.ctx.save();
        rc.ctx.globalAlpha = 0.4; rc.ctx.setLineDash([1.5, 4]);
        rc.ctx.lineWidth = 1; rc.ctx.strokeStyle = col;
        rc.ctx.beginPath(); rc.path({ type: "LineString", coordinates: [[a.lng, a.lat], [b.lng, b.lat]] });
        rc.ctx.stroke(); rc.ctx.restore();
      }
      strokeRun(pts, 0, 1, col, 1.8, 0.62);
      if (!reducedMotion()) { const ph = ((now / 2400) + ((ia * 0.137 + ib * 0.071) % 1)) % 1;
        for (let k = 0; k < 4; k++) strokeRun(pts, ph - 0.2 + k * 0.05, ph - 0.15 + k * 0.05 + 0.01, col, 2.6, 0.22 + k * 0.24);
      }
      // 起点空心环、终点实心点
      const ends = [[pts[0], false], [pts[pts.length - 1], true]];
      for (const [p, solid] of ends) { if (p.hidden) continue;
        const ll = solid ? [b.lng, b.lat] : [a.lng, a.lat]; const vis = rc.morph === 0 ? clamp((Math.cos(d3.geoDistance(ll, C)) - 0.03) / 0.22, 0, 1) : 1;
        if (vis <= 0) continue; rc.ctx.globalAlpha = vis;
        rc.ctx.beginPath(); rc.ctx.arc(p.x, p.y, solid ? 3.5 : 5, 0, TAU);
        if (solid) { rc.ctx.fillStyle = col; rc.ctx.fill(); rc.ctx.lineWidth = 1.25; rc.ctx.strokeStyle = rc.pal.ring; rc.ctx.stroke(); } else { rc.ctx.lineWidth = 1.75; rc.ctx.strokeStyle = col; rc.ctx.stroke(); }
      }
    }
    rc.ctx.globalAlpha = 1;
  }

  /* ---------- 标签：防碰撞 ---------- */
  function labelItems(marks) {
    // 选中 / 悬停事件的标题；已经有标题卡的大事不再重复
    return marks.filter((m) => !rc.cardIds.has(m.s.id)).map(({ s, x, y, r, a }) => ({
      key: `s-${s.id}`, id: s.id, x, y, r, a, fs: 15, wt: 600, cat: s.cat, forced: true,
      parts: [{ t: clipText(s.title, 18) }], prio: 1000,
    }));
  }
  function drawOverlay(_rc, now, obstacles, modeItems) { const settled = rc.morph === 0 || rc.morph === 1;
    if (settled) drawArcs(now); if (settled) drawNews(obstacles, true);
    modeItems.length = 0; modeItems.push(...labelItems(drawMarks(now)));
  }

  return { buildCountryMarks,
    countryGroups,
    drawOverlay,
    hitTooltip(hit) { if (hit.type === "country") return rc.tt.countryTip(rc.feats.find((x) => x.properties.iso === hit.iso));
      if (hit.type === "qk") return rc.tt.quakeTip(hit.q); if (hit.type === "dz") return rc.tt.disasterTip(hit.d);
      return rc.tt.storyTip(rc.byId.get(hit.id));
    },
    countryTooltip: (feat) => rc.tt.countryTip(feat),
    hasAmbient: () => rc.st.sel != null || (rc.st.arcs.length && (rc.morph === 0 || rc.morph === 1)),
  };
}
