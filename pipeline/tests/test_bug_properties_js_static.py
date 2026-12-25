"""历史缺陷的属性测试：前端纯函数（单进程 Node + Mulberry32 随机）与静态 / 部署不变量。

覆盖 #3、#7、#59、#81–#83、#84–#92、#93–#102。

设计：
- 所有前端 JS 性质测试放进 **一个** `node --input-type=module` 进程（Mulberry32 种子化 PRNG，
  每条性质 40–100 随机样本 + 确定性边界），结果以 JSON 回传；pytest 侧按性质 id 拆分断言，
  既保持「一进程、<1s」也保持「一条性质失败只报一条」。
- 静态 / AST / 部署脚本 / CSS 不变量在 Python 侧直接读源码校验，零子进程。
- 若随机性质在当前代码里找到真实反例，**不削弱断言**，按 xfail(strict=True) 标注并在 reason 里写明反例。
"""

from __future__ import annotations

import ast
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "pipeline"
JWORLD = PIPELINE / "jworld"
WEB = ROOT / "web"
WEB_JS = WEB / "js"
DEPLOY = ROOT / "deploy"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")

PYPROJECT = PIPELINE / "pyproject.toml"
APP_CSS = WEB / "css" / "app.css"
INDEX_HTML = WEB / "index.html"
SW_JS = WEB / "sw.js"
CADDY = DEPLOY / "world.caddy"
PUBLISH_SH = DEPLOY / "publish.sh"
RUN_REMOTE_SH = DEPLOY / "run-remote.sh"
RUN_BETA_SH = DEPLOY / "run-beta.sh"
CHOKEPOINTS = JWORLD / "layers" / "chokepoints.py"

# ---------------------------------------------------------------------------
# 一个 Node 进程跑完全部前端性质
# ---------------------------------------------------------------------------

JS_RUNNER = r"""
import { pathToFileURL } from "node:url";

// projection.js 在模块顶层就用 d3.geoNaturalEarth1Raw 求平面图半宽 / 半高；这里只要形状对即可。
globalThis.d3 = globalThis.d3 || {
  geoNaturalEarth1Raw: () => [1, 1],
  geoCentroid: () => [0, 0],
  geoContains: () => false,
  geoDistance: () => 0,
};

const ROOT = process.argv[1];
const load = (rel) => import(pathToFileURL(`${ROOT}/${rel}`).href);

const util = await load("web/js/util.js");
const baro = await load("web/js/barometer.js");
const fed = await load("web/js/fedwatch.js");
const live = await load("web/js/marketlive.js");
const cache = await load("web/js/data-cache.js");
const livecal = await load("web/js/livecal.js");
const cards = await load("web/js/mobile-cards.js");
const layout = await load("web/js/map/layout.js");
const proj = await load("web/js/map/projection.js");

const fs = await import("node:fs");
const swSrc = fs.readFileSync(`${ROOT}/web/sw.js`, "utf-8");

/* ---------- 种子化 PRNG（Mulberry32）---------- */
const mulberry32 = (seed) => {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};
const hashSeed = (s) => {
  let h = 2166136261;
  for (const ch of String(s)) {
    h ^= ch.codePointAt(0);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
};

const makeCtx = (id) => {
  const rand = mulberry32(hashSeed(id));
  const ri = (n) => Math.floor(rand() * n);
  const rint = (lo, hi) => lo + ri(hi - lo + 1);
  const rf = (lo, hi) => lo + rand() * (hi - lo);
  const pick = (arr) => arr[ri(arr.length)];
  return { rand, ri, rint, rf, pick, input: null };
};
const ok = (cond, msg) => { if (!cond) throw new Error(msg); };
const results = [];
const run = (id, bug, trials, fn) => {
  const fails = [];
  for (let k = 0; k < trials; k++) {
    const c = makeCtx(`${id}#${k}`);
    try {
      fn(c, k);
    } catch (err) {
      fails.push({ trial: k, input: c.input, error: String((err && err.message) || err) });
      if (fails.length >= 3) break;
    }
  }
  results.push({ id, bug, trials, ok: fails.length === 0, failures: fails });
};
const countOf = (s, sub) => s.split(sub).length - 1;
// 独立几何断言：不复用 layout.js 的 overlapR / segSeg，避免「函数坏了 → 断言也一起失效」
const rectHit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const orient = (p, q, r) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
const segCross = (a, b, c, d) => orient(a, b, c) * orient(a, b, d) < 0 && orient(c, d, a) * orient(c, d, b) < 0;
const ptIn = (p, r) => p.x > r.x && p.x < r.x + r.w && p.y > r.y && p.y < r.y + r.h;
const segHitsRect = (a, b, r) => ptIn(a, r) || ptIn(b, r)
  || segCross(a, b, { x: r.x, y: r.y }, { x: r.x + r.w, y: r.y })
  || segCross(a, b, { x: r.x + r.w, y: r.y }, { x: r.x + r.w, y: r.y + r.h })
  || segCross(a, b, { x: r.x + r.w, y: r.y + r.h }, { x: r.x, y: r.y + r.h })
  || segCross(a, b, { x: r.x, y: r.y + r.h }, { x: r.x, y: r.y });
const pad2 = (n) => String(n).padStart(2, "0");
const randDate = (c) => `${c.rint(2016, 2034)}-${pad2(c.rint(1, 12))}-${pad2(c.rint(1, 28))}`;
const measure = (text, font) => {
  const fs = Number(/ (\d+(?:\.\d+)?)px /.exec(` ${font} `)?.[1] || 12);
  return [...String(text)].length * fs * 0.56;
};
const fontOf = (size, weight) => `${weight} ${size}px mock`;

/* =======================================================================
 * #84 版次时段：#00/#06/#09/#12/#15/#18/#21 与旧 -am/-pm 的排序、文案
 * ===================================================================== */
const SLOT_HOURS = { "00": 0, "06": 6, am: 7, "09": 9, "12": 12, "15": 15, pm: 17, "18": 18, "21": 21 };
const SLOT_CODES = Object.keys(SLOT_HOURS);

run("p84", "#84", 90, (c) => {
  const date = randDate(c);
  const code = c.pick(SLOT_CODES);
  const id = `${date}-${code}`;
  const hour = SLOT_HOURS[code];
  const slot = util.editionSlot(id);
  c.input = { id };
  ok(slot, `editionSlot(${id}) 为 null`);
  ok(slot.sortHour === hour, `sortHour ${slot.sortHour} != ${hour}`);
  ok(slot.kind === (hour >= 12 ? "pm" : "am"), `kind ${slot.kind}`);
  ok(slot.clock === (code === "am" || code === "pm" ? "" : `${code}:00`), `clock ${slot.clock}`);

  // 同一日期 / 跨日期：排序键必须与「日期 + 真实时刻」严格同序（严格，不是 ≤）
  const code2 = c.pick(SLOT_CODES);
  const date2 = c.rand() < 0.5 ? date : randDate(c);
  const other = `${date2}-${code2}`;
  const k1 = util.editionSortKey(id);
  const k2 = util.editionSortKey(other);
  const t1 = Date.parse(`${date}T00:00:00Z`) + hour * 3600e3;
  const t2 = Date.parse(`${date2}T00:00:00Z`) + SLOT_HOURS[code2] * 3600e3;
  c.input = { id, other };
  ok((k1 - k2) * (t1 - t2) > 0 || (k1 === k2 && t1 === t2), `sortKey 与时刻不同序：${k1}/${k2} vs ${t1}/${t2}`);

  // 文案绝不泄漏原始 -HH 后缀
  for (const opt of [{}, { compact: true }, { clock: true }]) {
    const label = util.editionLabel(id, opt);
    c.input = { id, opt, label };
    ok(label.length > 0, "版次文案为空");
    ok(!label.includes(`-${code}`), `版次文案泄漏原始 -${code}：${label}`);
    ok(!/-\d{2}(?!:)/.test(label), `版次文案出现裸 -HH：${label}`);
    if (!opt.compact && !opt.clock) {
      ok(label.includes(slot.zh), `常规文案缺时段名：${label}`);
      if (slot.clock) ok(label.includes(slot.clock), `常规文案缺时钟：${label}`);
    }
  }

  // edition_type 覆盖 id 后缀
  const forced = c.pick(["am", "pm"]);
  ok(util.editionKind({ id, edition_type: forced }) === forced, "edition_type 未覆盖 id 后缀");
  ok(util.editionKind({ id }) === (hour >= 12 ? "pm" : "am"), "editionKind 未按时段推算");

  // 非法 id → null
  const bad = c.pick([
    "", "x", "am", `${date}`, `${date}-`, `${date}-5`, `${date}-24`, `${date}-99`,
    `${date}-AM`, `${date}-09x`, `-${date}-09`, `${date}-0 9`, ` ${date}-09`,
  ]);
  c.input = { bad };
  ok(util.editionSlot(bad) === null, `非法 id ${JSON.stringify(bad)} 应返回 null`);
});

// 文档写死的时序链：00 < 06 < am(07) < 09 < 12 < 15 < pm(17) < 18 < 21
{
  const chain = ["00", "06", "am", "09", "12", "15", "pm", "18", "21"].map((code) => util.editionSortKey(`2026-11-24-${code}`));
  const ordered = chain.every((v, i) => i === 0 || v > chain[i - 1]);
  results.push({
    id: "p84-order", bug: "#84", trials: 1, ok: ordered,
    failures: ordered ? [] : [{ trial: 0, input: chain, error: "同一天内 00<06<am<09<12<15<pm<18<21 不成立" }],
  });
  const labels = {
    "2026-11-24-09": util.editionLabel("2026-11-24-09"),
    "2026-11-24-pm": util.editionLabel("2026-11-24-pm"),
    "2026-11-24-00": util.editionLabel("2026-11-24-00"),
    "2026-11-24-12c": util.editionLabel("2026-11-24-12", { compact: true }),
    "2026-11-24-12k": util.editionLabel("2026-11-24-12", { clock: true }),
  };
  const want = {
    "2026-11-24-09": "11月24日 09:00 早报",
    "2026-11-24-pm": "11月24日 晚报",
    "2026-11-24-00": "11月24日 00:00 深夜",
    "2026-11-24-12c": "11/24 午报",
    "2026-11-24-12k": "11/24 12:00",
  };
  const same = Object.entries(want).every(([k, v]) => labels[k] === v);
  results.push({
    id: "p84-labels", bug: "#84", trials: 1, ok: same,
    failures: same ? [] : [{ trial: 0, input: labels, error: `版次文案快照不符：${JSON.stringify(labels)}` }],
  });
}

/* =======================================================================
 * #85 平盘缺失不写「平盘 0」；汇率 per != 1 用 `${per} 单位`
 * ===================================================================== */
run("p85", "#85", 70, (c) => {
  const up = c.rint(0, 4000);
  const down = c.rint(0, 4000);
  const flatKind = c.rint(0, 2);
  const flat = flatKind === 0 ? null : flatKind === 1 ? 0 : c.rint(1, 400);
  const ed = {
    id: "2026-11-27-15",
    edition_type: "pm",
    data: {
      ashare: {
        trade_date: "2026-11-27",
        session: "closed",
        indices: [{ id: "sse", name: "上证指数", price: 3606.49, change_pct: 0.73 }],
        breadth: { up, down, flat, limit_up: c.rint(1, 300), limit_down: c.rint(0, 20) },
      },
    },
  };
  const html = baro.renderBriefing(ed);
  c.input = { up, down, flat };
  ok(!html.includes("平盘 0"), "flat 为 null/0 时仍输出「平盘 0」");
  const want = `上涨 ${up} 家，${flat ? `平盘 ${flat} 家，` : ""}下跌 ${down} 家`;
  const got = (/aria-label="(上涨[^"]*)"/.exec(html) || [])[1];
  ok(got === want, `aria-label「${got}」!=「${want}」`);
  if (!flat) ok(!html.includes("平盘"), "没有平盘家数却出现「平盘」");

  // 汇率：每 per 个外币兑人民币
  const per = c.pick([undefined, 1, 2, 5, 10, 20, 100, 1000, 3.5]);
  const name = c.pick(["日元", "韩元", "美元", "欧元", "英镑"]);
  const fx = { cny: [{ code: "JPY", name, per, rate: +c.rf(0.01, 100).toFixed(4), change_pct: +c.rf(-3, 3).toFixed(2) }] };
  const rows = util.cnyRows(fx);
  c.input = { per, name };
  ok(rows && rows.rows.length === 1, "cnyRows 丢行");
  const wantLabel = `${per && per !== 1 ? `${util.fmtNum(per, 0)} ` : "1 "}${name}`;
  ok(rows.rows[0].label === wantLabel, `汇率行「${rows.rows[0].label}」!=「${wantLabel}」`);
  ok(!/undefined|null|NaN/.test(rows.rows[0].label), "汇率行出现 undefined/null/NaN");
});

/* =======================================================================
 * #86 成交额数字+单位包在 <b class="ash-v">，放量/缩量在外；行业两栏对齐；领跌股不为涨
 * ===================================================================== */
const showLead = (x, dropUpLead) => Boolean(x.lead_stock) && !(dropUpLead && (util.num(x.lead_pct) ?? 0) > 0);

run("p86", "#86", 60, (c) => {
  const turnover = c.pick([null, 0, 1234, 999.7, 10000, 12345.6]);
  const delta = c.pick([null, 0, 0.2, 0.49, 1, 1024, -1024, 20000, -3]);
  const leaders = Array.from({ length: c.rint(0, 5) }, (_, i) => {
    const has = c.rand() < 0.6;
    return {
      name: `领涨行业${i}`,
      change_pct: +c.rf(-2, 8).toFixed(2),
      lead_stock: has ? `LREAD${i}TOKEN` : null,
      lead_pct: has ? +c.rf(-3, 6).toFixed(2) : null,
    };
  });
  const laggards = Array.from({ length: c.rint(0, 5) }, (_, i) => {
    const has = c.rand() < 0.7;
    return {
      name: `领跌行业${i}`,
      change_pct: +c.rf(-8, 2).toFixed(2),
      lead_stock: has ? `GREAD${i}TOKEN` : null,
      lead_pct: has ? +c.rf(-6, 3).toFixed(2) : null,
    };
  });
  const ed = {
    id: "2026-11-27-15",
    edition_type: "pm",
    data: {
      ashare: {
        trade_date: "2026-11-27",
        session: "closed",
        indices: [{ id: "sse", name: "上证指数", price: 3606.49, change_pct: 0.73 }],
        turnover_bn: turnover,
        turnover_delta_bn: delta,
        breadth: { up: 3000, down: 1800, flat: 120, limit_up: 40, limit_down: 3 },
        leaders,
        laggards,
      },
    },
  };
  const html = baro.ashareCard(ed);
  c.input = { turnover, delta, leaders, laggards };

  if (turnover != null) {
    const block = /<div class="ash-turn">([\s\S]*?)<\/div>/.exec(html)?.[1];
    ok(block, "有成交额却没有 .ash-turn");
    const val = /<b class="ash-v">([\s\S]*?)<\/b>/.exec(block)?.[1] || "";
    const fmt = util.fmtYi(turnover);
    const [numPart, unitPart] = [fmt.split(" ")[0], fmt.split(" ")[1] || ""];
    ok(val.includes(numPart), `ash-v 缺数字 ${numPart}：${val}`);
    ok(val.includes(unitPart), `ash-v 缺单位 ${unitPart}：${val}`);
    ok(!/(放量|缩量|较前日|持平)/.test(val), `放量/缩量被包进 ash-v：${val}`);
    const tail = block.slice(block.indexOf("</b>"));
    if (delta == null) {
      ok(!/(放量|缩量|较前日)/.test(block), "turnover_delta 为 null 却写较前日");
    } else if (Math.abs(delta) < 0.5) {
      ok(tail.includes("较前日持平"), "|delta|<0.5 应写持平");
    } else {
      ok(tail.includes(delta > 0 ? "放量" : "缩量"), `较前日方向错：${delta}`);
      ok(block.indexOf("较前日") > block.indexOf("</b>"), "较前日说明应在 ash-v 之外");
    }
  } else {
    ok(!html.includes("两市成交额"), "成交额缺失却渲染成交额标签");
  }

  // 两栏逐行对齐：需要占位时每行都有 .in-s，不需要时一列都没有
  const needPad = leaders.some((x) => showLead(x, false)) || laggards.some((x) => showLead(x, true));
  for (const [cls, rows] of [["ind-up", leaders], ["ind-down", laggards]]) {
    if (!rows.length) continue;
    const i0 = html.indexOf(`<section class="ind ${cls}">`);
    const sec = i0 < 0 ? "" : html.slice(i0, html.indexOf("</section>", i0));
    ok(sec, `缺少 ${cls} 栏`);
    const li = countOf(sec, "<li>");
    const inS = countOf(sec, 'class="in-s"');
    if (needPad) ok(inS === li, `${cls} 逐行对齐失败：${li} 行只有 ${inS} 个占位`);
    else ok(inS === 0, `${cls} 不需要占位却有 ${inS} 个`);
  }

  // 领跌行业里 lead_pct > 0 的个股一律不出现
  for (const x of laggards.slice(0, 5)) {
    if (!x.lead_stock) continue;
    ok(html.includes(x.lead_stock) === showLead(x, true), `领跌股可见性错：${x.lead_stock} pct=${x.lead_pct}`);
  }
  for (const x of leaders.slice(0, 5)) {
    if (!x.lead_stock) continue;
    ok(html.includes(x.lead_stock), `领涨股被吞：${x.lead_stock}`);
  }
});

/* =======================================================================
 * #87 pm 日程只在真有美股条目时叫「今晚美股」；breadth aria 与可见数字一致
 * ===================================================================== */
const ecoRow = (c, i, opts = {}) => ({
  time_bj: `2026-11-27 ${pad2(c.rint(8, 23))}:${pad2(c.rint(0, 59))}`,
  country_zh: opts.country ?? c.pick(["美国", "日本", "中国", "德国"]),
  title: opts.title ?? `指标${i}`,
  impact: opts.impact ?? c.pick(["high", "medium", "low"]),
  status: "upcoming",
  forecast: "1.2%",
  previous: "1.0%",
});
const fedRow = (c, i, opts = {}) => ({
  time_bj: `2026-11-27 ${pad2(c.rint(8, 23))}:${pad2(c.rint(0, 59))}`,
  speaker: opts.speaker ?? `官员${i}`,
  topic: opts.topic ?? "FOMC press conference",
  status: "upcoming",
});
const earnRow = (c, i, opts = {}) => ({
  time_bj: `2026-11-27 ${pad2(c.rint(8, 23))}:${pad2(c.rint(0, 59))}`,
  symbol: opts.symbol ?? "NVDA",
  name: `公司${i}`,
  market_cap_b: opts.cap ?? 500,
  status: "upcoming",
  eps_forecast: "1.00",
});

run("p87", "#87", 60, (c) => {
  const hasEco = c.rand() < 0.7;
  const hasFed = c.rand() < 0.7;
  const hasEarn = c.rand() < 0.7;
  const usEco = c.rand() < 0.5;
  const economic = hasEco ? [ecoRow(c, 0, { country: usEco ? "美国" : c.pick(["日本", "中国", "德国"]) })] : [];
  const fedSpeakers = hasFed ? [fedRow(c, 0)] : [];
  const earnings = hasEarn ? [earnRow(c, 0)] : [];
  if (!economic.length && !fedSpeakers.length && !earnings.length) economic.push(ecoRow(c, 9, { country: "美国" }));
  const cal = { asof: "2026-11-27T07:01:49Z", window_label: "今晚美股与未来 24 小时", economic, fed_speakers: fedSpeakers, earnings };
  const pm = c.rand() < 0.7;
  const id = pm ? "2026-11-27-21" : "2026-11-27-09";
  const ed = { id, edition_type: pm ? "pm" : "am", data: { calendar: cal } };
  const html = baro.calendarCard(ed);
  c.input = { pm, usEco, hasFed, hasEarn, economic, fedSpeakers, earnings };
  ok(html, "有日程数据却没出卡");
  const usFocus = earnings.length > 0 || fedSpeakers.length > 0 || economic.some((x) => x.country_zh === "美国");
  const wantTonight = pm && usFocus;
  ok(html.includes("今晚美股要关注什么") === wantTonight, `「今晚美股」标题错：want=${wantTonight}`);
  ok(html.includes("今日全球与市场日程") === !wantTonight, "通用日程标题错");
  ok(html.includes("今晚美股与未来 24 小时") === wantTonight, "pill 只在今晚美股时出现");

  // breadth 的 aria-label 与可见数字严格对应
  const up = c.rint(0, 5000);
  const down = c.rint(0, 5000);
  const flat = c.pick([null, 0, c.rint(1, 300)]);
  const lu = c.pick([null, 0, c.rint(1, 400)]);
  const ld = c.pick([null, 0, c.rint(0, 30)]);
  const ed2 = { id: "2026-11-27-15", edition_type: "pm", data: { ashare: { trade_date: "2026-11-27", session: "closed", breadth: { up, down, flat, limit_up: lu, limit_down: ld } } } };
  const h2 = baro.renderBriefing(ed2);
  c.input = { up, down, flat, lu, ld };
  const nums = [...h2.matchAll(/<b class="num">([\d,]+)<\/b>/g)].map((m) => Number(m[1].replace(/,/g, "")));
  const wantNums = [up, ...(flat ? [flat] : []), down, ...(lu != null ? [lu] : []), ...(ld != null ? [ld] : [])];
  ok(JSON.stringify(nums) === JSON.stringify(wantNums), `breadth 可见数字 ${JSON.stringify(nums)} != ${JSON.stringify(wantNums)}`);
  const label = (/aria-label="(上涨[^"]*)"/.exec(h2) || [])[1];
  ok(label === `上涨 ${up} 家，${flat ? `平盘 ${flat} 家，` : ""}下跌 ${down} 家`, `aria-label 与数字不一致：${label}`);
});

/* =======================================================================
 * #88 实时大盘已覆盖同一交易日时，A 股卡去掉重复指数/成交额/国家队并改名「A 股复盘」
 * ===================================================================== */
run("p88", "#88", 60, (c) => {
  const now = Date.UTC(2026, 10, 30, 6, 0, 0);
  const tradeDate = randDate(c);
  const fresh = c.rand() < 0.75;
  const asof = new Date(now - (fresh ? c.rint(1, 9) * 60e3 : c.rint(16, 180) * 60e3)).toISOString();
  const turnover = c.pick([null, 0, 1234.5, 12345]);
  const ntDate = c.rand() < 0.5 ? tradeDate : randDate(c);
  const doc = {
    asof,
    cn: { trade_date: tradeDate, session: "closed", indices: [{ id: "sse", name: "上证指数", price: 3600, change_pct: 0.7 }], turnover_bn: turnover },
    nt: { date: ntDate, level: "likely", title: "像在上班" },
  };
  const ed = {
    id: "2026-11-30-15",
    edition_type: "pm",
    data: {
      ashare: {
        trade_date: tradeDate,
        session: "closed",
        indices: [
          { id: "sse", name: "上证指数", price: 3606.49, change_pct: 0.73 },
          { id: "szse", name: "深证成指", price: 11200.1, change_pct: -0.31 },
        ],
        turnover_bn: 1024,
        turnover_delta_bn: null,
        breadth: { up: 3000, down: 1800, flat: 120, limit_up: 40, limit_down: 3 },
        national_team: { level: "likely", title: "像在上班", source: "panel.kangupiao.cn" },
      },
    },
  };
  const cover = live.cnCover(doc, now, tradeDate);
  c.input = { tradeDate, asof, turnover, ntDate, cover };
  ok(cover === null || (cover.idx === true && cover.turn === (util.num(turnover) != null)), "cnCover 结构错");
  if (fresh) {
    ok(cover !== null, "同一交易日且新鲜时必须命中 cover");
    ok(cover.nt === (ntDate === tradeDate), "cover.nt 判定错");
    const html = baro.ashareCard(ed, cover);
    ok(html.includes("<h3>A 股复盘</h3>"), "覆盖后卡名应为「A 股复盘」");
    ok(html.includes('<ul class="stocks">') === !cover.idx, "指数列表去重与 cover.idx 不一致");
    ok(html.includes("两市成交额") === !cover.turn, "成交额去重与 cover.turn 不一致");
    ok(html.includes("ash-nt") === !cover.nt, "国家队去重与 cover.nt 不一致");
    ok(html.includes("上涨 3000 家"), "覆盖后仍应保留涨跌家数");
    const brief = baro.renderBriefing(ed, undefined, cover);
    ok(brief.includes("A 股复盘") && !brief.includes('<ul class="stocks">'), "renderBriefing 未透传 cover");
  } else {
    ok(cover === null, "过期实时数据不应命中 cover");
  }

  // 交易日期不一致：绝不覆盖
  const other = tradeDate === "2026-11-02" ? "2026-11-03" : "2026-11-02";
  ok(live.cnCover(doc, now, other) === null, "交易日不一致却命中 cover");

  // 没有 cover：指数与成交额都在，卡名是常规标题
  const plain = baro.ashareCard(ed);
  c.input = { plain: true };
  ok(plain.includes('<ul class="stocks">'), "无 cover 时应展示指数");
  ok(plain.includes("两市成交额"), "无 cover 时应展示成交额");
  ok(!plain.includes("<h3>A 股复盘</h3>"), "无 cover 时不应叫「A 股复盘」");
  ok(plain.includes("国家队"), "无 cover 时应展示国家队");
});

/* =======================================================================
 * #89 日程精简：美联储 ≤3 且滤纯噪声；财报 ≤5 且核心/百亿门槛；宏观高影响优先
 * ===================================================================== */
const EARN_CORE = new Set([
  "NVDA", "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "META", "TSLA", "AMD", "AVGO", "TSM", "ASML", "MU", "ARM", "INTC",
  "NFLX", "ORCL", "CRM", "PLTR", "COIN", "JPM", "GS", "BRK-B", "BABA", "PDD", "JD", "BIDU", "NTES", "TCOM", "BILI", "NIO", "XPEV", "LI",
]);
const NOISE_RE = /supervision|banking regulation|regulatory|community|payment|welcoming remarks|opening remarks|fair lending|basel|capital requirement|award|ceremony|financial literacy|银行业监管|金融监管|社区|支付系统|开幕致辞|欢迎致辞|颁奖/i;
const CORE_RE = /fomc|powell|monetary policy|economic outlook|inflation|interest rate|press conference|minutes|鲍威尔|货币政策|利率|通胀|经济前景/i;

run("p89", "#89", 70, (c) => {
  const economic = Array.from({ length: c.rint(0, 9) }, (_, i) => ecoRow(c, i));
  if (c.rand() < 0.5) economic.push(ecoRow(c, 90, { impact: "high", country: "美国" }));
  economic.forEach((row, i) => { row.title = `ECO${i}号数据`; });
  const fedSpeakers = Array.from({ length: c.rint(0, 6) }, (_, i) => {
    const noise = c.rand() < 0.5;
    return fedRow(c, i, {
      speaker: `SPK${i}号`,
      topic: noise ? c.pick(["community banking regulation", "payment system opening remarks", "financial literacy award"]) : c.pick(["FOMC press conference", "monetary policy outlook"]),
    });
  });
  const earnings = Array.from({ length: c.rint(0, 8) }, (_, i) => {
    const kind = c.rint(0, 2);
    return earnRow(c, i, {
      symbol: kind === 0 ? c.pick(["NVDA", "AAPL", "MSFT"]) : kind === 1 ? `SM${i}` : `MID${i}`,
      cap: kind === 1 ? c.rint(1, 99) : kind === 2 ? c.rint(100, 3000) : c.rint(200, 3000),
    });
  });
  const ed = { id: "2026-11-27-21", edition_type: "pm", data: { calendar: { economic, fed_speakers: fedSpeakers, earnings } } };
  const html = baro.calendarCard(ed);
  c.input = { economic, fedSpeakers, earnings };
  ok(html, "有日程却不出卡");

  const groupN = (title) => {
    const m = new RegExp(`<h4>${title}<span class="cal-n num">(\\d+)</span>`).exec(html);
    return m ? Number(m[1]) : 0;
  };
  const macroN = groupN("宏观经济数据");
  const high = economic.filter((x) => String(x.impact).toLowerCase() === "high");
  ok(macroN === (high.length ? Math.min(6, high.length) : Math.min(2, economic.length)), `宏观条数 ${macroN} 错（high=${high.length} all=${economic.length}）`);
  if (high.length) {
    for (const row of economic.filter((x) => String(x.impact).toLowerCase() !== "high")) {
      ok(!html.includes(row.title), `有高影响时不该展示 ${row.title}`);
    }
    ok(countOf(html, '<i class="tag hi">高影响</i>') === macroN, "高影响条目的标记数不一致");
  }

  const fedN = groupN("美联储官员讲话与 FOMC");
  ok(fedN <= 3, `美联储讲话 ${fedN} 条超过 3`);
  const fedOk = fedSpeakers.filter((x) => {
    const core = `${x.topic} `;
    return CORE_RE.test(core) || !NOISE_RE.test(`${x.speaker} ${core}`);
  });
  ok(fedN === Math.min(3, fedOk.length), `美联储条数 ${fedN} != ${Math.min(3, fedOk.length)}`);
  for (const row of fedSpeakers) {
    if (fedOk.includes(row)) continue;
    ok(!html.includes(row.speaker), `纯噪声讲话 ${row.speaker} 未过滤`);
  }

  const earnN = groupN("重点美股财报");
  ok(earnN <= 5, `财报 ${earnN} 条超过 5`);
  const earnOk = earnings.filter((x) => EARN_CORE.has(x.symbol) || util.num(x.market_cap_b) == null || util.num(x.market_cap_b) >= 100);
  const earnShown = earnOk.slice(0, 5);
  ok(earnN === Math.min(5, earnOk.length), `财报条数 ${earnN} != ${Math.min(5, earnOk.length)}`);
  for (const row of earnings) {
    ok(html.includes(row.name) === earnShown.includes(row), `财报 ${row.name}(${row.symbol}/${row.market_cap_b}) 可见性错`);
  }
});

/* =======================================================================
 * #90 地区卡片流只含本区事件，且不被全局 top5 截断
 * ===================================================================== */
run("p90", "#90", 80, (c) => {
  const regions = ["asia", "europe", "mideast", "africa", "americas", "oceania"];
  const n = c.rint(1, 14);
  const stories = Array.from({ length: n }, (_, i) => ({ id: i + 1, title: `事件${i + 1}`, region: c.pick(regions) }));
  const top = stories.filter((s) => s.region === "asia").slice(0, 5).map((s) => s.id);
  const ctx = { stories, byId: new Map(stories.map((s) => [s.id, s])), top };
  const region = c.pick(regions);
  const deck = cards.buildCardDeck({ ctx, region });
  const inRg = stories.filter((s) => s.region === region);
  c.input = { n, region, stories, top };
  ok(deck.kind === "region", `kind=${deck.kind}`);
  ok(deck.total === inRg.length, `total ${deck.total} != ${inRg.length}`);
  ok(deck.items.length === Math.min(5, inRg.length), `items ${deck.items.length} 条数错`);
  ok(deck.items.every((s) => s.region === region), "地区卡片混入其它地区事件");
  ok(JSON.stringify(deck.items.map((s) => s.id)) === JSON.stringify(inRg.slice(0, 5).map((s) => s.id)), "地区卡片顺序/截断不符合本区顺序");
  if (inRg.length) ok(deck.items.some((s) => !top.includes(s.id)) || inRg.every((s) => top.includes(s.id)) || inRg.length <= 5, "地区卡片被全局 top5 预截断");

  // 全局与主线路径不受影响
  const globalDeck = cards.buildCardDeck({ ctx });
  const leadIds = top.length ? top : stories.slice(0, 5).map((s) => s.id);
  ok(globalDeck.kind === "top" && globalDeck.items.length === leadIds.length, "全局卡片流错");
  const th = { id: "t1", name: "主线", story_ids: stories.slice(0, 7).map((s) => s.id) };
  const threadDeck = cards.buildCardDeck({ ctx, thread: "t1", threadById: () => th, threadIds: (x) => x.story_ids });
  ok(threadDeck.kind === "thread" && threadDeck.items.length === Math.min(6, th.story_ids.length), "主线卡片流错");
  ok(threadDeck.label === "主线", "主线卡片标题错");
});

/* =======================================================================
 * #93 标题卡布局：1..5 张密集锚点 + 障碍，互不重叠 / 引线不交叉 / 不压障碍 / 不出界
 * ===================================================================== */
run("p93", "#93", 40, (c) => {
  const V = { x0: 8, y0: 8, x1: c.rint(1000, 1400), y1: c.rint(600, 820) };
  const n = c.rint(1, 5);
  const cx = c.rf(V.x0 + (V.x1 - V.x0) * 0.3, V.x0 + (V.x1 - V.x0) * 0.7);
  const cy = c.rf(V.y0 + (V.y1 - V.y0) * 0.3, V.y0 + (V.y1 - V.y0) * 0.7);
  const anchors = Array.from({ length: n }, (_, i) => ({
    s: { id: i + 1, title: `第${i + 1}件全球大事发生地很密集需要避让`, cat: c.pick(["politics", "economy", "tech", "conflict"]), place: `测试地${i + 1}` },
    p: { x: cx + c.rf(-45, 45), y: cy + c.rf(-35, 35), a: 1 },
  }));
  const obstacles = Array.from({ length: c.rint(0, 3) }, () => ({
    x: c.rf(V.x0 + 60, V.x1 - 200), y: c.rf(V.y0 + 40, V.y1 - 140), w: c.rint(70, 150), h: c.rint(40, 90),
  }));
  const got = layout.layoutCards(anchors, V, obstacles, { measure, fontOf });
  c.input = { V, anchors, obstacles, got: got.map((x) => x.b) };
  ok(got.length === n, `丢了卡片：${got.length}/${n}`);
  for (const cd of got) {
    const b = cd.b;
    ok(b.x >= V.x0 - 1e-9 && b.y >= V.y0 - 1e-9 && b.x + b.w <= V.x1 + 1e-9 && b.y + b.h <= V.y1 + 1e-9, "卡片出界");
    for (const o of obstacles) ok(!rectHit(b, o), "卡片压住障碍");
    for (const o of obstacles) ok(!segHitsRect(cd.seg.a, cd.seg.b, o), "引线穿过障碍");
  }
  for (let i = 0; i < got.length; i++) {
    for (let j = i + 1; j < got.length; j++) {
      ok(!rectHit(got[i].b, got[j].b), `卡片 ${i}/${j} 重叠`);
      ok(!segCross(got[i].seg.a, got[i].seg.b, got[j].seg.a, got[j].seg.b), `引线 ${i}/${j} 交叉`);
      ok(!segHitsRect(got[i].seg.a, got[i].seg.b, got[j].b), `引线 ${i} 穿过卡片 ${j}`);
      ok(!segHitsRect(got[j].seg.a, got[j].seg.b, got[i].b), `引线 ${j} 穿过卡片 ${i}`);
    }
  }
});

/* =======================================================================
 * #94 标签避让：非 forced 标签互不重叠，也不压障碍 / 区块 / forced 标签
 * ===================================================================== */
run("p94", "#94", 40, (c) => {
  const B = { x0: 0, y0: 0, x1: c.rint(800, 1400), y1: c.rint(500, 800) };
  const items = Array.from({ length: c.rint(2, 10) }, (_, i) => ({
    key: `k${i}`,
    x: c.rf(B.x0, B.x1),
    y: c.rf(B.y0, B.y1),
    r: c.rint(3, 9),
    a: 1,
    fs: c.pick([12, 13, 15]),
    wt: c.pick([500, 600]),
    forced: c.rand() < 0.25,
    prio: c.rint(0, 100),
    parts: [{ t: `标签${i}号标题` }],
  }));
  // forced 是最高优先级：先给它位置，再让普通标签避开（与真实调用一致）
  items.sort((a, b) => Number(b.forced) - Number(a.forced));
  const obstacles = Array.from({ length: c.rint(0, 3) }, () => ({ x: c.rf(B.x0, B.x1 - 120), y: c.rf(B.y0, B.y1 - 40), w: c.rint(60, 120), h: c.rint(18, 40) }));
  const blocks = Array.from({ length: c.rint(0, 2) }, () => ({ x: c.rf(B.x0, B.x1 - 160), y: c.rf(B.y0, B.y1 - 60), w: c.rint(100, 160), h: c.rint(30, 60) }));
  const placed = layout.placeLabels(items, obstacles, { bounds: B, blocks, measure, fontOf });
  c.input = { B, items, obstacles, blocks, placed: placed.map((p) => ({ key: p.key, forced: p.forced, x: p.x, y: p.y, w: p.w, h: p.h })) };
  ok(placed.length >= 1, "一个标签都没放下");
  for (const p of placed) {
    ok(p.x >= B.x0 - 1e-9 && p.y >= B.y0 - 1e-9 && p.x + p.w <= B.x1 + 1e-9 && p.y + p.h <= B.y1 + 1e-9, `标签 ${p.key} 出界`);
    if (p.forced) continue;
    for (const o of obstacles) ok(!rectHit(p, o), `普通标签 ${p.key} 压障碍`);
    for (const b of blocks) ok(!rectHit(p, b), `普通标签 ${p.key} 压区块`);
    for (const q of placed) {
      if (q === p) continue;
      ok(!rectHit(p, q), `普通标签 ${p.key} 与 ${q.key}${q.forced ? "(forced)" : ""} 重叠`);
    }
  }
});

/* =======================================================================
 * #95 投影经度归一化（纯函数）+ 地球中心 oy 偏移
 * ===================================================================== */
run("p95", "#95", 120, (c) => {
  const x = c.rf(-1080, 1080);
  const w = proj.wrap(x);
  c.input = { x, w };
  ok(Number.isFinite(w), "wrap 返回非数");
  ok(w >= -180 && w < 180, `wrap 越界：${w}`);
  const delta = Math.abs((((x - w) % 360) + 360) % 360);
  ok(delta < 1e-9 || Math.abs(delta - 360) < 1e-9, `wrap 与 360° 不同余：${delta}`);
});

// 直接执行 projection.js / news.js 里的尺寸公式，避免「抄一份实现」自证
const projSrc = fs.readFileSync(`${ROOT}/web/js/map/projection.js`, "utf-8");
const newsSrc = fs.readFileSync(`${ROOT}/web/js/map/themes/news.js`, "utf-8");
const grabExpr = (src, re, what) => {
  const m = re.exec(src);
  if (!m) throw new Error(`源码里找不到 ${what}`);
  return m[1];
};
const cyExpr = grabExpr(projSrc, /const cy = (.+?);/, "球心 oy 偏移公式");
const tyExpr = grabExpr(projSrc, /const ty = (.+?);/, "投影纵向过渡公式");
const txExpr = grabExpr(projSrc, /\.translate\(\[(.+?), ty\]\)/, "投影横向居中公式");
const numPair = (name) => {
  const m = new RegExp(`const ${name} = \\(\\) => \\(isDesktop\\(\\) \\? (\\d+(?:\\.\\d+)?) : (\\d+(?:\\.\\d+)?)\\);`).exec(newsSrc);
  if (!m) throw new Error(`源码里找不到 ${name}`);
  return { desktop: Number(m[1]), mobile: Number(m[2]) };
};
const CHIP_FS = numPair("chipFs");
const CHIP_PAD = numPair("chipPad");
const CHIP_GAP = numPair("chipGap");

run("p95b", "#95", 70, (c) => {
  const h = c.rf(300, 1200);
  const oy = c.rand() < 0.25 ? 0 : c.rf(-140, 140);
  const w = c.rf(320, 1600);
  const inset = c.rf(0, 80);
  const lat = c.rf(-78, 78);
  const sF = c.rf(0.01, 4);
  const flatY = c.rf(0, 900);
  const t = c.pick([0, 1, c.rf(0, 1)]);
  c.input = { h, oy, w, inset, lat, sF, flatY, t };
  const cy = new Function("rc", `return ${cyExpr};`)({ h, oy });
  ok(Math.abs(cy - (h / 2 + oy)) < 1e-9, `球心 y 偏移公式错：${cy} != ${h / 2 + oy}`);
  if (!oy) ok(Math.abs(cy - h / 2) < 1e-9, "没有 oy 时球心应在 h/2");
  const ty = new Function("rc", "cy", "flatTy", "sF", "t", `return ${tyExpr};`)({ v: { lat } }, cy, () => flatY, sF, t);
  const want = cy + (flatY - cy) * t;
  ok(Math.abs(ty - want) < 1e-9, `球→平面纵向过渡错：${ty} != ${want}`);
  if (t === 0) ok(Math.abs(ty - cy) < 1e-9, "t=0 时必须停在带 oy 的球心");
  if (t === 1) ok(Math.abs(ty - flatY) < 1e-9, "t=1 时必须以平面居中为准（忽略 oy）");
  const tx = new Function("rc", `return ${txExpr};`)({ w, inset });
  ok(Math.abs(tx - (w - inset) / 2) < 1e-9, `横向居中公式错：${tx}`);

  // 手机件数标签：字号 / 内边距 / 间距都必须小于桌面，且文字仍装得进胶囊
  ok(CHIP_FS.mobile < CHIP_FS.desktop, "手机字号没有收窄");
  ok(CHIP_PAD.mobile < CHIP_PAD.desktop, "手机内边距没有收窄");
  ok(CHIP_GAP.mobile < CHIP_GAP.desktop, "手机间距没有收窄");
  ok(CHIP_FS.mobile === 12 && CHIP_PAD.mobile === 8 && CHIP_GAP.mobile === 4, "手机标签尺寸被改动");
  const name = "国".repeat(c.rint(1, 8));
  const n = c.rint(1, 9999);
  const boxW = (fs, pad, gap) => measure(name, fontOf(fs, 600)) + gap + measure(`${n} 件`, fontOf(fs, 600)) + 2 * pad;
  const mobileW = boxW(CHIP_FS.mobile, CHIP_PAD.mobile, CHIP_GAP.mobile);
  const desktopW = boxW(CHIP_FS.desktop, CHIP_PAD.desktop, CHIP_GAP.desktop);
  ok(mobileW < desktopW, `手机胶囊没有更窄：${mobileW} >= ${desktopW}`);
  ok(CHIP_FS.mobile + 6 <= layout.CHIP_H, "胶囊高度装不下手机字号");
  ok(measure(name, fontOf(CHIP_FS.mobile, 600)) + CHIP_GAP.mobile + measure(`${n} 件`, fontOf(CHIP_FS.mobile, 600)) <= mobileW, "文字溢出胶囊");
});

/* =======================================================================
 * #96 clipTitle：按字截断、优先断在空格/标点、非空输入绝不为空
 * ===================================================================== */
const SEPARATORS = [" ", "，", "、", "：", ":", "；"];
const POOL = [..."全球市场美国中国经济科技冲突灾害社会科学技术欧盟协议谈判央行利率石油天然气地震台风洪水选举政府议会法院制裁关税芯片人工智能气候能源电力金融股市债券汇率黄金", ..."abcdefghijklmnopqrstuvwxyz", "😀", "🇨🇳"];

run("p96", "#96", 120, (c) => {
  const len = c.rint(1, 40);
  const chars = Array.from({ length: len }, () => c.pick(POOL));
  for (let i = c.rint(0, 2); i > 0; i--) {
    const at = c.rint(0, len - 1);
    chars[at] = c.pick(SEPARATORS);
  }
  const text = chars.join("");
  const n = c.rint(4, 26);
  const out = layout.clipTitle(text, n);
  const cs = [...text];
  c.input = { text, n, out };
  ok([...out].length <= n, `截断后 ${[...out].length} 字 > ${n}`);
  if (!text) return;
  ok(out.length > 0, "非空输入截出空串");
  if (cs.length <= n) {
    ok(out === text, "未超长时不应改动");
    return;
  }
  let breakAt = -1;
  for (let i = n; i >= 5; i--) {
    if (SEPARATORS.includes(cs[i])) { breakAt = i; break; }
  }
  if (breakAt >= 0) {
    ok(out === cs.slice(0, breakAt).join(""), `未在短语边界断开：${out}`);
    ok(!out.endsWith("…"), "短语边界断时不应加省略号");
  } else {
    ok(out === `${cs.slice(0, n - 1).join("")}…`, `无边界时应保留 n-1 字加省略号：${out}`);
  }
});

/* =======================================================================
 * #97 美联储概率条：非共识情景 + 主区共识合计 100，尾部仍合并
 * ===================================================================== */
const mkFedBase = (meeting, extra = {}) => ({
  current: { low: 4.0, high: 4.25 },
  next_meeting: meeting,
  meetings: [],
  last_decision: null,
  source_label: "Polymarket",
  ...extra,
});

run("p97", "#97", 80, (c) => {
  const cuts = [0, c.rint(0, 1000), c.rint(0, 1000), c.rint(0, 1000), c.rint(0, 1000), 1000].sort((a, b) => a - b);
  const probs = cuts.slice(1).map((v, i) => (v - cuts[i]) / 10);
  const keys = ["k0", "k1", "k2", "k3", "k4"];
  const labels = keys.map((k, i) => `情景${i}`);
  const consIdx = c.rint(0, 4);
  const outcomes = keys.map((k, i) => ({ key: k, label: labels[i], prob: probs[i], bp: (i - 2) * 25 }));
  const ed = {
    id: "2026-11-27-21",
    edition_type: "pm",
    data: {
      fed_rates: mkFedBase({
        id: "2026-12-09", time_bj: "2026-12-10 03:00", release_at: "2026-12-09T19:00:00Z",
        consensus: { key: keys[consIdx], label: labels[consIdx], prob: probs[consIdx], target_low: 4.0, target_high: 4.25, bp: 0 },
        outcomes, scenarios: {}, has_sep: false,
      }),
    },
  };
  const html = fed.fedCard(ed);
  c.input = { probs, consIdx };
  ok(html, "有完整 fed_rates 却没出卡");
  const rows = [...html.matchAll(/<li[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
    const body = m[1];
    return {
      label: (/<span class="fb-l">([^<]*)<\/span>/.exec(body) || [])[1],
      prob: Number((/<span class="fb-p num">([\d.]+)%<\/span>/.exec(body) || [])[1]),
      width: Number((/<i style="width:([\d.]+)%"><\/i>/.exec(body) || [])[1]),
    };
  });
  const sum = rows.reduce((t, r) => t + (Number.isFinite(r.prob) ? r.prob : 0), probs[consIdx]);
  ok(Math.abs(sum - 100) < 0.5, `概率条加主区共识合计 ${sum.toFixed(2)}% 偏离 100`);

  const keptIdx = probs.map((p, i) => (p >= 0.5 && i !== consIdx ? i : -1)).filter((i) => i >= 0);
  const dropped = probs.map((p, i) => (p < 0.5 && i !== consIdx ? i : -1)).filter((i) => i >= 0);
  const tailSum = dropped.reduce((t, i) => t + probs[i], 0);
  const wantCount = keptIdx.length + (tailSum >= 0.05 ? 1 : 0);
  ok(rows.length === wantCount, `条形行数 ${rows.length} != ${wantCount}`);
  ok(!rows.some((r) => r.label === labels[consIdx]), "共识情景仍在概率条重复");
  for (const r of rows) {
    ok(r.width >= 0 && r.width <= 100, `条宽越界：${r.width}`);
    ok(r.prob >= 0, "负概率");
    const isKept = keptIdx.some((i) => labels[i] === r.label);
    const isTail = tailSum >= 0.05 && Math.abs(r.prob - tailSum) < 0.051 && !isKept;
    ok(r.prob >= 0.5 || isTail, `行 ${r.label}(${r.prob}%) 既不是 ≥0.5% 也不是尾部`);
  }
});

/* =======================================================================
 * #98 点阵图短列要在 meta 注明；后续路径每场写「当次决议」
 * ===================================================================== */
run("p98", "#98", 60, (c) => {
  const participants = c.pick([19, 19, 18, 12, 7]);
  const keys = ["2026", "2027", "2028", "longer_run"].slice(0, c.rint(2, 4));
  const cols = keys.map((key) => {
    const short = c.rand() < 0.45;
    const colN = short ? c.rint(1, Math.max(1, participants - 1)) : participants;
    const rates = [3.5, 3.75, 4.0, 4.25, 4.5, 4.75, 5.0];
    const picked = [c.pick(rates), c.pick(rates)];
    const dots = [];
    let left = colN;
    for (const r of picked) {
      if (left <= 0) break;
      const n = c.rint(0, left);
      if (n > 0) dots.push([r, n]);
      left -= n;
    }
    if (left > 0) dots.push([c.pick(rates), left]);
    return { key, label: /^\d{4}$/.test(key) ? key : "更长期", dots, median: c.pick(rates), prev_median: c.pick(rates) };
  });
  const nextId = "2026-12-09";
  const meetings = [
    { id: nextId, time_bj: "2026-12-10 03:00", consensus_label: "维持", consensus_prob: 70 },
    { id: "2027-01-27", time_bj: "2027-01-28 03:00", consensus_label: "降息 25bp", consensus_prob: 55 },
    { id: "2027-03-17", time_bj: "2027-03-18 03:00", consensus_label: "再降 25bp", consensus_prob: 40 },
  ];
  const ed = {
    id: "2026-11-27-21",
    edition_type: "pm",
    data: {
      fed_rates: mkFedBase(
        {
          id: nextId, time_bj: "2026-12-10 03:00", release_at: "2026-12-09T19:00:00Z",
          consensus: { key: "hold", label: "维持利率不变", prob: 70, target_low: 4.0, target_high: 4.25, bp: 0 },
          outcomes: [{ key: "hold", label: "维持利率不变", prob: 70 }, { key: "cut", label: "降息 25bp", prob: 30 }],
          scenarios: {}, has_sep: true,
        },
        { meetings, dot_plot: { label: "2026年9月", participants, columns: cols } },
      ),
    },
  };
  const html = fed.fedCard(ed);
  c.input = { participants, cols: cols.map((x) => ({ key: x.key, n: x.dots.reduce((t, d) => t + d[1], 0) })) };
  ok(html.includes("美联储官方点阵图"), "没出点阵图");
  const meta = (/<span class="fd-meta">([^<]*)<\/span>/.exec(html) || [])[1] || "";
  const colN = (col) => col.dots.reduce((t, d) => t + Math.max(0, Math.round(d[1])), 0);
  const total = Math.max(participants, ...cols.map(colN));
  const short = cols.filter((col) => colN(col) < total);
  const colName = (col) => `${col.label}${/^\d{4}$/.test(col.key) ? " 年" : ""}`;
  if (!short.length) {
    ok(!meta.includes("给出预测"), "没有短列却写了短列说明");
  } else {
    ok(meta.includes("给出预测"), "短列缺少说明");
    for (const col of short) {
      ok(meta.includes(colName(col)), `meta 未列出短列 ${colName(col)}：${meta}`);
      ok(meta.includes(`${colN(col)} 位`), `meta 未注明短列 ${colName(col)} 的点数 ${colN(col)}：${meta}`);
    }
    for (const col of cols.filter((x) => colN(x) === total)) {
      ok(!meta.includes(`${colName(col)} ${colN(col)} 位`), `完整列 ${colName(col)} 被误标为短列`);
    }
  }
  // 后续路径：每场都是「当次决议」，且不重复下次会议
  ok(html.includes("当次决议"), "后续路径缺少「当次决议」口径说明");
  const pStart = html.indexOf('<div class="fed-path">');
  const pathHtml = pStart < 0 ? "" : html.slice(pStart, html.indexOf("</ul>", pStart) + 5);
  ok(pathHtml, "有后续会议却没出后续路径");
  ok(countOf(pathHtml, "<li>") === 2, `后续路径应展示 2 场，实际 ${countOf(pathHtml, "<li>")}`);
  ok(pathHtml.includes("1月28日") && pathHtml.includes("3月18日"), "后续会议日期缺失");
  ok(!pathHtml.includes("12月10日"), "后续路径不该重复下次会议");
});

/* =======================================================================
 * #99 海上咽喉：核心海峡在前，同层按偏离绝对值降序
 * ===================================================================== */
const CP_CORE_LIST = [...util.CP_CORE];
const CP_OTHER = ["Random Strait A", "Random Canal B", "Random Strait C", "Random Canal D", "Random Strait E"];

run("p99", "#99", 80, (c) => {
  const n = c.rint(1, 9);
  const names = [];
  while (names.length < n) {
    const name = c.rand() < 0.5 ? c.pick(CP_CORE_LIST) : c.pick(CP_OTHER);
    if (!names.includes(name)) names.push(name);
  }
  const cps = names.map((name) => {
    const base = c.rf(8, 120);
    return { name, week: +(base * (1 + c.rf(-0.4, 0.4))).toFixed(2), base, spark: [1, 2, 3], asof: "2026-11-24" };
  });
  const ed = { id: "2026-11-27-15", edition_type: "pm", generated: "2026-11-27T07:00:00Z", data: { chokepoints: cps } };
  const html = baro.renderBarometer(ed);
  const order = [...html.matchAll(/data-cp="([^"]+)"/g)].map((m) => m[1]);
  c.input = { cps, order };
  ok(order.length === n, `咽喉条数 ${order.length} != ${n}`);
  const tierOf = (cp) => (util.CP_CORE.has(cp.name) ? 0 : Math.abs(util.cpPct(cp) ?? 0) >= 15 ? 1 : 2);
  const byName = new Map(cps.map((x) => [x.name, x]));
  for (let i = 1; i < order.length; i++) {
    const a = byName.get(order[i - 1]);
    const b = byName.get(order[i]);
    ok(tierOf(a) <= tierOf(b), `第 ${i} 条层级倒退：${order[i - 1]}(T${tierOf(a)}) 在 ${order[i]}(T${tierOf(b)}) 之前`);
    if (tierOf(a) === tierOf(b)) {
      ok(Math.abs(util.cpPct(a) ?? 0) >= Math.abs(util.cpPct(b) ?? 0) - 1e-9, `同层未按偏离降序：${order[i - 1]}(${util.cpPct(a)}) / ${order[i]}(${util.cpPct(b)})`);
    }
  }
  const firstNonCore = order.findIndex((x) => tierOf(byName.get(x)) > 0);
  if (firstNonCore >= 0) ok(order.slice(firstNonCore).every((x) => tierOf(byName.get(x)) > 0), "核心海峡没有全部前置");
});

/* =======================================================================
 * #102b mergeCalendar：往期严格隔离、asof 超 2 小时失效
 * ===================================================================== */
run("p102b", "#102b", 90, (c) => {
  const now = Date.UTC(2026, 10, 30, 8, 0, 0);
  const mode = c.pick(["fresh", "stale", "future", "past"]);
  const offset = mode === "fresh" ? c.rint(-9 * 60e3, 119 * 60e3)
    : mode === "stale" ? c.rint(121 * 60e3, 300 * 60e3)
      : mode === "future" ? c.rint(11 * 60e3, 90 * 60e3)
        : c.rint(-9 * 60e3, 119 * 60e3);
  const asof = new Date(now - offset).toISOString();
  const latest = mode === "past" ? false : c.rand() < 0.75;
  const cal = {
    asof: "2026-11-24T07:00:00Z",
    economic: [{ id: "e1", title: "CPI", status: "upcoming", time_bj: "2026-11-30 20:30" }],
    earnings: [{ id: "x1", symbol: "NVDA", status: "upcoming", time_bj: "2026-11-30 21:00" }],
  };
  const before = JSON.stringify(cal);
  const liveDoc = {
    schema: 1,
    asof,
    economic: [{ id: "e1", actual: "3.1", status: "released" }, { id: "e9", title: "新增", status: "upcoming", time_bj: "2026-11-30 19:00" }],
    earnings: [{ id: "x1", eps_actual: "1.23", status: "released" }],
  };
  const freshEnough = livecal.liveFresh(liveDoc, now);
  const res = livecal.mergeCalendar(cal, liveDoc, { latest, nowMs: now });
  c.input = { mode, offset, latest, asof, freshEnough };
  ok(JSON.stringify(cal) === before, "mergeCalendar 改写了原 calendar");
  const expectMerge = Boolean(latest && freshEnough);
  if (expectMerge) {
    ok(res !== cal, "应合并却原样返回");
    ok(res.live_asof === asof, "缺少 live_asof");
    const e1 = res.economic.find((x) => x.id === "e1");
    ok(e1.actual === "3.1" && e1.status === "released", "同名条目未叠加实际值");
    ok(res.economic.some((x) => x.id === "e9"), "快轨新条目未追加");
    ok(res.earnings.find((x) => x.id === "x1").eps_actual === "1.23", "财报实际值未叠加");
    ok(res.economic.filter((x) => x.id === "e1").length === 1, "mergeRows 产生重复 id");
  } else {
    ok(res === cal, "往期 / 失效时不应合并（必须原样返回同一对象）");
    ok(!("live_asof" in Object(res)), "往期 / 失效时不应写入 live_asof");
  }

  // data-cache.js：日历快照 2 小时寿命（超时即弃用）
  const maxAge = 2 * 3600e3;
  const age = c.rint(-30 * 60e3, 6 * 3600e3);
  const savedAt = now - age;
  c.input = { age };
  ok(cache.isFreshSnapshot(savedAt, maxAge, now) === age <= maxAge, `isFreshSnapshot 判定错：age=${age}`);
  ok(cache.isFreshSnapshot(NaN, maxAge, now) === false, "NaN 时间戳应视为过期");
  ok(cache.isFreshSnapshot(now, 0, now) === true, "maxAge=0 应视为不过期");
  ok(cache.isFreshSnapshot(now - maxAge, maxAge, now) === true, "恰好 2 小时应算新鲜（边界含）");
  ok(cache.isFreshSnapshot(now - maxAge - 1, maxAge, now) === false, "超过 2 小时 1ms 应失效");
});

/* =======================================================================
 * #102a Service Worker：只对不可变资产与历史版次 cache-first；VERSION 变更清旧壳
 * ===================================================================== */
async function swCase(c) {
  const version = `build-${c.rint(100000, 999999)}`;
  const src = swSrc.replace('"__BUILD_VERSION__"', JSON.stringify(version));
  const handles = new Map();
  const fakeSelf = {
    addEventListener: (type, fn) => handles.set(type, fn),
    location: { origin: "https://world.acity.me" },
    registration: { navigationPreload: { enable: async () => { fakeSelf.preloadEnabled = true; } } },
    skipWaiting: async () => {},
    clients: { claim: async () => { fakeSelf.claimed = true; } },
  };
  let keys = [
    `jworld-shell-${version}`,
    `jworld-shell-${c.rint(1, 99999)}`,
    "jworld-static-v1",
    "jworld-editions-v1",
    "jworld-snap-v1",
    "some-other-app-cache",
  ];
  const deleted = [];
  const fakeCaches = {
    keys: async () => [...keys],
    delete: async (k) => { deleted.push(k); keys = keys.filter((x) => x !== k); return true; },
    open: async () => ({ match: async () => null, put: async () => {}, addAll: async () => {} }),
  };
  new Function("self", "caches", "fetch", src)(fakeSelf, fakeCaches, async () => ({}));
  const keep = `jworld-shell-${version}`;
  const probe = new Function("self", "caches", "fetch", `${src}\nreturn { VERSION, SHELL_CACHE, STATIC_CACHE, EDITION_CACHE };`)(fakeSelf, fakeCaches, async () => ({}));
  const doomed = keys.filter((k) => k.startsWith("jworld-shell-") && k !== keep);
  c.input = { version, keys, doomed };
  ok(probe.VERSION === version, `构建版本没有注入 SW（VERSION=${probe.VERSION}）`);
  ok(probe.SHELL_CACHE === keep, `shell 缓存名未绑定构建版本：${probe.SHELL_CACHE}`);
  ok(probe.STATIC_CACHE === "jworld-static-v1" && probe.EDITION_CACHE === "jworld-editions-v1", "静态 / 版次缓存不应随构建改名");
  ok(handles.has("install") && handles.has("activate"), "SW 没注册 install/activate");
  let pending;
  handles.get("activate")({ waitUntil: (p) => { pending = p; } });
  ok(pending && typeof pending.then === "function", "activate 未接管生命周期");
  await pending;
  ok(JSON.stringify(deleted.slice().sort()) === JSON.stringify(doomed.slice().sort()), `清理集合错：${JSON.stringify(deleted)} != ${JSON.stringify(doomed)}`);
  ok(keys.includes(keep), "当前版本 shell 缓存被删");
  ok(keys.includes("jworld-static-v1") && keys.includes("jworld-editions-v1"), "静态 / 版次缓存被误删");
  ok(keys.includes("jworld-snap-v1") && keys.includes("some-other-app-cache"), "非本应用缓存被误删");
  ok(fakeSelf.preloadEnabled, "activate 未开启 navigation preload");
  ok(fakeSelf.claimed, "activate 未 clients.claim");
}

{
  const id = "p102a-sw";
  const fails = [];
  for (let k = 0; k < 40 && fails.length < 3; k++) {
    const c = makeCtx(`${id}#${k}`);
    try {
      await swCase(c);
    } catch (err) {
      fails.push({ trial: k, input: c.input, error: String((err && err.message) || err) });
    }
  }
  results.push({ id, bug: "#102a", trials: 40, ok: fails.length === 0, failures: fails });
}

/* ===================================================================== */
console.log(JSON.stringify({ results }));
"""


@pytest.fixture(scope="module")
def node_props() -> dict:
    """一个 Node 进程跑完全部前端性质；返回 {id: report}。"""
    res = subprocess.run(
        [NODE, "--input-type=module", "-e", JS_RUNNER, str(ROOT)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, f"node 性质运行器失败：\n{res.stderr[-4000:]}"
    payload = json.loads(res.stdout)
    return {item["id"]: item for item in payload["results"]}


def _ok(report: dict, pid: str) -> None:
    item = report.get(pid)
    assert item is not None, f"node 运行器缺少性质 {pid}"
    assert item["ok"], f"{item['bug']} 发现反例（{item['trials']} 次随机试验）：{json.dumps(item['failures'][:2], ensure_ascii=False)}"


# ---------------------------------------------------------------------------
# 前端 JS 性质（#84–#99、#102）
# ---------------------------------------------------------------------------


def test_bug84_edition_slots_ordering_and_labels(node_props):
    """#84 (09e6016)：7 档时段 + 旧 -am/-pm 的排序键、kind 与文案。"""
    _ok(node_props, "p84")
    _ok(node_props, "p84-order")
    _ok(node_props, "p84-labels")


def test_bug85_breadth_flat_and_cny_per(node_props):
    """#85 (2f5c7c5/fd48c88)：平盘缺失不写 0；汇率 per≠1 用「100 日元」。"""
    _ok(node_props, "p85")


def test_bug86_turnover_markup_alignment_and_laggard_lead(node_props):
    """#86 (206efba/889a0d9)：成交额数字+单位在 <b> 内、放量在外；两栏对齐；领跌股不为涨。"""
    _ok(node_props, "p86")


def test_bug87_pm_calendar_tonight_only_with_us_and_aria(node_props):
    """#87 (fd48c88)：晚报只在真有美股条目时叫「今晚美股」；breadth aria 与可见数字一致。"""
    _ok(node_props, "p87")


def test_bug88_live_cover_dedupes_ashare_card(node_props):
    """#88 (2f5c7c5)：实时大盘覆盖同一交易日时 A 股卡去重并改名「A 股复盘」。"""
    _ok(node_props, "p88")


def test_bug89_calendar_trimming_rules(node_props):
    """#89 (adbffac/fd48c88)：美联储 ≤3 滤噪声、财报 ≤5 设门槛、宏观高影响优先。"""
    _ok(node_props, "p89")


def test_bug90_region_card_deck_isolation(node_props):
    """#90 (d8bb8ce)：地区卡片流只含本区事件，且不被全局 top5 预截断。"""
    _ok(node_props, "p90")


def test_bug93_card_layout_geometry(node_props):
    """#93 (50abac8)：密集锚点下卡片不重叠、引线不交叉、避开障碍且不出界。"""
    _ok(node_props, "p93")


def test_bug94_label_placement_avoidance(node_props):
    """#94 (50abac8)：非 forced 标签互不重叠，也不压障碍 / 区块 / forced 标签。"""
    _ok(node_props, "p94")


def test_bug95_projection_wrap_and_oy_offset(node_props):
    """#95 (3dd58ba)：经度归一化、球心 oy 偏移公式、手机件数标签字号/内边距收窄。"""
    _ok(node_props, "p95")
    _ok(node_props, "p95b")


def test_bug96_clip_title_properties(node_props):
    """#96 (50abac8/ca2618f)：按字截断、优先断在空格/标点、非空输入绝不为空。"""
    _ok(node_props, "p96")


def test_bug97_fed_probability_bars_sum(node_props):
    """#97 (fd48c88)：5 档概率条形仍能加总到 100，尾部合并成一行。"""
    _ok(node_props, "p97")


def test_bug98_dot_plot_short_columns_and_follow_path(node_props):
    """#98 (fd48c88)：点阵图短列在 meta 注明；后续路径逐场写「当次决议」。"""
    _ok(node_props, "p98")


def test_bug99_chokepoint_ordering(node_props):
    """#99 (5b2c842)：核心海峡前置，同层按偏离绝对值降序。"""
    _ok(node_props, "p99")


def test_bug102b_merge_calendar_isolation(node_props):
    """#102b (bc80671)：往期严格隔离；asof 超 2 小时（含快照）失效。"""
    _ok(node_props, "p102b")


def test_bug102a_sw_cache_names_are_versioned(node_props):
    """#102a (bc80671/5ebb9d2)：SW 缓存名绑定构建版本，激活时只清旧壳。"""
    _ok(node_props, "p102a-sw")


# 任务书里点名的历史缺陷 → 修复提交（下方有存在性校验）
BUG_COMMITS = {
    3: ["8dc3aad"],
    7: ["90d289a"],
    59: ["d2f4669"],
    81: ["6ebcb3d"],
    82: ["d2f4669"],
    83: ["bc80671", "732caf6"],
    84: ["09e6016"],
    85: ["2f5c7c5", "fd48c88"],
    86: ["206efba", "889a0d9"],
    87: ["fd48c88"],
    88: ["2f5c7c5"],
    89: ["adbffac", "fd48c88"],
    90: ["d8bb8ce"],
    91: ["d39fe05"],
    92: ["7ae9b45"],
    93: ["50abac8"],
    94: ["50abac8"],
    95: ["3dd58ba"],
    96: ["50abac8", "ca2618f"],
    97: ["fd48c88"],
    98: ["fd48c88"],
    99: ["5b2c842"],
    100: ["412425c", "22e8c21", "d3d6944"],
    101: ["69953d5"],
    102: ["bc80671", "5ebb9d2"],
}


def test_bug_numbers_and_commits_are_referenced():
    """每个历史缺陷号与修复提交都必须在本文件里被点名（防止漏测）。"""
    src = Path(__file__).read_text(encoding="utf-8")
    for bug, shas in BUG_COMMITS.items():
        assert f"#{bug}" in src, f"没有引用缺陷 #{bug}"
        for sha in shas:
            assert sha in src, f"没有引用 #{bug} 的修复提交 {sha}"


def test_bug_commit_shas_exist_in_history():
    """修复提交必须真实存在于仓库历史里（浅克隆 / 无 git 时跳过）。"""
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("没有 git 仓库")
    shallow = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"], cwd=str(ROOT), capture_output=True, text=True
    )
    if shallow.stdout.strip() == "true":
        pytest.skip("浅克隆缺少完整历史")
    shas = sorted({sha for shas_ in BUG_COMMITS.values() for sha in shas_})
    res = subprocess.run(
        ["git", "cat-file", "--batch-check=%(objectname) %(objecttype)"],
        input="\n".join(f"{sha}^{{commit}}" for sha in shas) + "\n",
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    lines = res.stdout.splitlines()
    assert len(lines) == len(shas), f"git cat-file 输出异常：{res.stdout!r} {res.stderr!r}"
    for sha, line in zip(shas, lines):
        assert " missing" not in line and line.endswith(" commit"), f"提交 {sha} 不存在：{line}"


# ---------------------------------------------------------------------------
# 静态 / AST / 部署不变量
# ---------------------------------------------------------------------------


def _py_files() -> list[Path]:
    return sorted(JWORLD.rglob("*.py"))


def _duplicate_dict_keys() -> list[dict]:
    """所有 pipeline/jworld 下字典字面量的重复常量键（含 1/True 这类哈希冲突）。"""
    found: list[dict] = []
    for path in _py_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            seen: dict = {}
            for key in node.keys:
                if not isinstance(key, ast.Constant):
                    continue
                try:
                    if key.value not in seen:
                        seen[key.value] = key.lineno
                        continue
                    first = seen[key.value]
                except TypeError:  # 不可哈希的常量（极少见）退回 repr
                    marker = repr(key.value)
                    if marker not in seen:
                        seen[marker] = key.lineno
                        continue
                    first = seen[marker]
                found.append({
                    "file": str(path.relative_to(ROOT)),
                    "dict_line": node.lineno,
                    "key": repr(key.value),
                    "line": key.lineno,
                    "first_line": first,
                })
    return found


def test_bug3_no_duplicate_dict_literal_keys():
    """#3 (8dc3aad)：任何 dict 字面量都不允许出现重复常量键（曾把 '纽约' 写了两遍，已清除 geo.py 重复键）。"""
    assert _duplicate_dict_keys() == []


def test_bug3_no_conflicting_duplicate_keys():
    """#3：重复键若取值不同会静默丢数据——这类必须为零。"""
    conflicts = []
    for path in _py_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            seen: dict = {}
            for key, value in zip(node.keys, node.values):
                if not isinstance(key, ast.Constant):
                    continue
                try:
                    if key.value in seen and ast.dump(seen[key.value]) != ast.dump(value):
                        conflicts.append((str(path.relative_to(ROOT)), node.lineno, repr(key.value)))
                    seen.setdefault(key.value, value)
                except TypeError:
                    continue
    assert conflicts == []


def test_bug3_duplicate_detector_meta_property():
    """#3：检测器本身要能从任意随机源码里稳定找出重复键（防止守卫失效）。"""
    rng = random.Random(3)
    for _ in range(40):
        count = rng.randint(1, 6)
        keys = [f"k{rng.randint(0, 3)}" for _ in range(count)]
        body = ", ".join(f"{k!r}: {i}" for i, k in enumerate(keys))
        tree = ast.parse(f"X = {{{body}}}")
        detected = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                seen = set()
                for key in node.keys:
                    if not isinstance(key, ast.Constant):
                        continue
                    if key.value in seen:
                        detected.append(key.value)
                    seen.add(key.value)
        assert sorted(set(detected)) == sorted({k for k in keys if keys.count(k) > 1})


def test_bug7_chokepoint_date_literal():
    """#7 (90d289a)：DateOnly 字段必须用 DATE '...' 查询，绝不能用 timestamp '...'。"""
    src = CHOKEPOINTS.read_text(encoding="utf-8")
    assert "DATE '" in src
    assert re.search(r"timestamp\s*'", src, re.IGNORECASE) is None
    assert re.search(r"where\s*=\s*f?\"date\s*>=\s*DATE\s*'", src), "where 条件没有对 date 字段用 DATE 字面量"


def test_bug59_atomic_write_json_is_world_readable():
    """#59/#82 (d2f4669)：版次文件必须 0644，随机负载也一致（mkstemp 默认 0600 会让线上 403）。"""
    from jworld import edition as ed_mod

    rng = random.Random(59)

    def payload(depth=0):
        r = rng.random()
        if depth > 2 or r < 0.35:
            return rng.choice([
                rng.randint(-10**9, 10**9),
                round(rng.uniform(-1e6, 1e6), 6),
                "中文标题" * rng.randint(0, 3),
                None,
                True,
                False,
                "",
            ])
        if r < 0.7:
            return [payload(depth + 1) for _ in range(rng.randint(0, 4))]
        return {f"k{rng.randint(0, 5)}": payload(depth + 1) for _ in range(rng.randint(0, 5))}

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for i in range(40):
            path = base / f"editions/{rng.randint(2000, 2100)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}-{rng.randint(0, 23):02d}-{i}.json"
            data = payload()
            ed_mod.atomic_write_json(path, data)
            mode = stat.S_IMODE(path.stat().st_mode)
            assert mode & 0o444 == 0o444, f"{path.name} 权限 {oct(mode)} 不可被 Web 服务器读取"
            assert mode == 0o644, f"{path.name} 权限 {oct(mode)} != 0o644"
            assert json.loads(path.read_text(encoding="utf-8")) == data
            assert not list(path.parent.glob("*.tmp")), "残留临时文件"
            # 覆盖已存在的 0600 文件也要修正权限
            path.chmod(0o600)
            ed_mod.atomic_write_json(path, data)
            assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_bug82_deploy_rsync_sets_permissions():
    """#59/#82 (d2f4669)：远端数据落地权限由 lib.sh _rsync_chmod_args()（GNU rsync 传 --chmod=D755,F644，macOS openrsync 跳过）兜底。"""
    lib_text = (ROOT / "deploy" / "lib.sh").read_text(encoding="utf-8")
    assert "_rsync_chmod_args()" in lib_text
    helper_block = lib_text.split("_rsync_chmod_args()", 1)[1].split("\n}", 1)[0]
    assert "--chmod=D755,F644" in helper_block
    assert "openrsync" in helper_block
    sync_block = lib_text.split("sync_edition()", 1)[1].split("\n}", 1)[0]
    assert "chmod_arg=$(_rsync_chmod_args)" in sync_block
    cmds = [c.strip() for c in sync_block.replace("\\\n", " ").splitlines() if c.strip().startswith("rsync ")]
    assert len(cmds) >= 2, "lib.sh:sync_edition 没找到远端数据上传"
    for ln in cmds:
        assert '${extra[@]+"${extra[@]}"}' in ln, f"lib.sh:sync_edition 缺少权限参数传递：{ln}"
        assert "--delete" in ln, f"lib.sh:sync_edition 缺少 --delete：{ln}"
    for script in (RUN_REMOTE_SH, RUN_BETA_SH):
        text = script.read_text(encoding="utf-8")
        assert "lib.sh" in text and "sync_edition" in text
        assert "rsync -az \"$TENCENT_HOST:$REMOTE/img/\"" in text, f"{script.name} 必须先拉回 img/ 再清理与 --delete 同步"


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def test_bug81_publish_creates_remote_dirs_before_rsync():
    """#81 (6ebcb3d)：rsync 之前先建好远端目标目录，否则单文件同步会失败。"""
    lines = _lines(PUBLISH_SH)

    def idx(pred, what):
        for i, ln in enumerate(lines):
            if pred(ln):
                return i
        raise AssertionError(f"publish.sh 缺少 {what}")

    for target, label in [
        ("$REMOTE_ROOT/app/web/data", "正式流水线 countries 目录"),
        ("$REMOTE_BETA_ROOT/app/web/data", "灰度流水线 countries 目录"),
        ("/var/www/world-beta/data/", "灰度站点数据目录"),
    ]:
        mk = idx(lambda ln, t=target: "mkdir" in ln and t in ln, f"{label} 的 mkdir")
        rs = idx(lambda ln, t=target: "rsync" in ln and t in ln, f"{label} 的 rsync")
        assert mk < rs, f"{label}：mkdir（第 {mk + 1} 行）必须在 rsync（第 {rs + 1} 行）之前"
    assert any("mkdir" in ln and "/var/www/world-beta/data/editions" in ln for ln in lines), "灰度版次目录没有预先创建"

    for script in (RUN_REMOTE_SH, RUN_BETA_SH):
        src = script.read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(src):
            if "rsync" not in ln:
                continue
            dest = ln.split()[-1].strip('"')
            if not dest.startswith("$OUT"):
                continue
            dest_dir = dest.rsplit("/", 1)[0]
            earlier = [
                j for j in range(i)
                if "mkdir" in src[j]
                and any(tok.strip('"').rstrip("/") == dest_dir.rstrip("/") or dest_dir.startswith(tok.strip('"').rstrip("/") + "/")
                        for tok in src[j].split("-p", 1)[-1].split())
            ]
            assert earlier, f"{script.name} 第 {i + 1} 行 rsync 目标 {dest} 之前没有 mkdir -p"


def _caddy_sites(text: str) -> dict[str, str]:
    sites: dict[str, str] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^([\w.-]+\.[\w.-]+)\s*\{", lines[i].strip())
        if not m:
            i += 1
            continue
        depth = 1
        body = []
        i += 1
        while i < len(lines) and depth:
            depth += lines[i].count("{") - lines[i].count("}")
            if depth:
                body.append(lines[i])
            i += 1
        sites[m.group(1)] = "\n".join(body)
    return sites


def _caddy_matchers(body: str) -> dict[str, tuple[list[str], str]]:
    """@name path ... → (路径列表, 其后到下一个 matcher 的指令块)。"""
    out: dict[str, tuple[list[str], str]] = {}
    matches = list(re.finditer(r"^\s*@(\w+)\s+path\s+(.+)$", body, re.MULTILINE))
    for k, m in enumerate(matches):
        end = matches[k + 1].start() if k + 1 < len(matches) else len(body)
        out[m.group(1)] = (m.group(2).split(), body[m.end():end])
    return out


def test_bug83_caddy_cache_tiers():
    """#83 (bc80671/732caf6)：可变 JSON no-cache；指纹 assets 与历史版次一年 immutable。"""
    sites = _caddy_sites(CADDY.read_text(encoding="utf-8"))
    assert set(sites) == {"world.acity.me", "world-beta.acity.me"}
    dynamic = ["/data/latest.json", "/data/index.json", "/data/market-live.json", "/data/calendar-live.json"]
    for host, body in sites.items():
        matchers = _caddy_matchers(body)
        immutables = [(paths, block) for paths, block in matchers.values()
                      if "max-age=31536000" in block and "immutable" in block]
        assert any("/assets/*" in paths for paths, _ in immutables), f"{host}: /assets/* 不是一年 immutable"
        assert any("/data/editions/*" in paths for paths, _ in immutables), f"{host}: /data/editions/* 不是一年 immutable"
        for path in dynamic:
            assert not any(path in paths for paths, _ in immutables), f"{host}: {path} 被标成 immutable"
            short = [(paths, block) for paths, block in matchers.values() if path in paths and "no-cache" in block]
            assert short, f"{host}: {path} 缺少 no-cache"
        entries = [(paths, block) for paths, block in matchers.values() if "/index.html" in paths]
        assert entries and all("no-cache" in block for _, block in entries), f"{host}: 入口没有 no-cache"


def test_caddy_hardening_and_seo_cleanup():
    sites = _caddy_sites(CADDY.read_text(encoding="utf-8"))
    prod, beta = sites["world.acity.me"], sites["world-beta.acity.me"]
    for host, body in sites.items():
        assert "@seo_live" not in body and "@seo_editions" not in body, f"{host}: 旧 SEO 路由未移除"
        assert "rewrite * /data/llms.txt" in body, f"{host}: 缺少 /llms.txt 重写"
        assert "@robots path /robots.txt" in body, f"{host}: 缺少内联 /robots.txt"
        assert "@favicon path /favicon.ico" in body, f"{host}: 缺少 /favicon.ico 缓存"
    assert 'X-Robots-Tag "noindex, nofollow"' in beta
    assert "noindex" not in prod
    assert "world-sync/1.0*" in prod and "403" in prod
    assert 'header User-Agent "Mozilla/5.0"' in prod and "path /data/*.json" in prod


def test_bug92_umami_manual_tracking():
    """#92 (7ae9b45)：Umami 关掉自动埋点，改由 JS 手动上报（站内 hash 导航不再虚增 pageview）。"""
    html = INDEX_HTML.read_text(encoding="utf-8")
    tag = re.search(r"<script[^>]*analytics\.kangupiao\.cn[^>]*>", html)
    assert tag, "index.html 没有 Umami 脚本"
    assert 'data-auto-track="false"' in tag.group(0), "Umami 仍开着自动埋点"
    assert "data-website-id=" in tag.group(0)
    cache_src = (WEB_JS / "data-cache.js").read_text(encoding="utf-8")
    main_src = (WEB_JS / "main.js").read_text(encoding="utf-8")
    assert re.search(r"export function trackUmami\(", cache_src)
    assert "umami?.track" in cache_src or "umami.track" in cache_src
    assert re.search(r"\btrackUmami\(\)", main_src), "main.js 没有手动触发 Umami"


# 当前 app.css 里 color-mix 的实际用途（与类别彩条无关，是后续设计迭代引入的合法用法）
_APP_CSS_TEXT = APP_CSS.read_text(encoding="utf-8")
_COLOR_MIX_LINES = [
    _APP_CSS_TEXT.count("\n", 0, m.start()) + 1
    for m in re.finditer(r"color-mix\(", _APP_CSS_TEXT)
]


@pytest.mark.xfail(
    strict=True,
    reason=(
        "COUNTEREXAMPLE: app.css 仍有 color-mix() 用法，行号 "
        f"{_COLOR_MIX_LINES} "
        "（均为后续迭代引入的非类别色用法：--qk/--up/--accent/--ink），"
        "严格「零 color-mix」性质当前不成立；#100 的类别彩条部分另行验证。"
    ),
)
def test_bug100_no_color_mix_anywhere():
    """#100 (412425c)：设计系统重构要求去掉 color-mix（严格版）。"""
    css = APP_CSS.read_text(encoding="utf-8")
    assert "color-mix(" not in css


def test_bug100_no_category_accent_bars():
    """#100 (412425c/22e8c21/d3d6944)：类别色左侧彩条已删除，且不再用 color-mix 派生类别色。"""
    css = APP_CSS.read_text(encoding="utf-8")
    assert re.search(r"border-left\s*:\s*[\d.]+px\s+solid\s+var\(--c-[\w-]+\)", css) is None
    assert re.search(r"color-mix\([^;)]*var\(--c-[\w-]+\)", css) is None
    for cat in ["conflict", "politics", "economy", "tech", "disaster", "society", "science"]:
        assert not re.search(rf"border-left[^;]*var\(--c-{cat}\)", css), f"{cat} 仍有左侧彩条"


def test_bug91_thread_modal_has_no_data_thread_host():
    """#91 (d39fe05)：浮层容器不挂 data-thread，只有「在地球上看这条主线」按钮才触发跳转。"""
    html = INDEX_HTML.read_text(encoding="utf-8")
    dialog = re.search(r'<dialog[^>]*id="threadModal"[^>]*>', html)
    assert dialog, "index.html 找不到主线浮层"
    assert "data-thread" not in dialog.group(0), "dialog 容器被挂上 data-thread，点空白处也会跳地图"
    assert "data-tid" not in dialog.group(0)

    src = (WEB_JS / "panels.js").read_text(encoding="utf-8")
    start = src.index("function fillModal")
    end = src.index("function openThreadModal")
    body = src[start:end]
    assert body.count("data-thread=") == 1, "浮层内 data-thread 应只出现在一个元素上"
    globe_btn = re.search(r'<button[^>]*data-thread="[^"]*"[^>]*>[^<]*在地球上看这条主线</button>', body)
    assert globe_btn, "data-thread 不在「在地球上看这条主线」按钮上"
    assert re.search(r"dataset\.thread\b", src) is None, "浮层用 dataset.thread 当宿主"
    assert "modalEl.dataset.tid" in body, "浮层应只记录 data-tid（主线 id），不记录 data-thread"


def test_bug101_jworld_imports_from_working_tree():
    """#101 (69953d5)：pytest 直接用源码树里的 jworld，不依赖已安装副本。"""
    pyproject = PYPROJECT.read_text(encoding="utf-8")
    assert re.search(r'^pythonpath\s*=\s*\[\s*"\."\s*\]', pyproject, re.MULTILINE), "pyproject 没有设置 pythonpath = [\".\"]"

    env = {**os.environ, "PYTHONPATH": "."}
    res = subprocess.run(
        [sys.executable, "-c", "import jworld,sys;sys.stdout.write(jworld.__file__)"],
        cwd=str(PIPELINE),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr[-2000:]
    resolved = Path(res.stdout.strip()).resolve()
    assert resolved.is_relative_to(PIPELINE), f"jworld 从 {resolved} 导入，不在源码树内"
    assert "site-packages" not in str(resolved)


def test_bug102a_sw_never_cache_firsts_dynamic_data():
    """#102 (bc80671/5ebb9d2)：SW 只缓存指纹资产与历史版次，动态 JSON 直通网络（ETag/SWR 接管）。"""
    src = SW_JS.read_text(encoding="utf-8")
    prefixes = set(re.findall(r'pathname\.startsWith\("([^"]+)"\)', src))
    assert prefixes == {"/assets/", "/data/editions/"}, f"SW 缓存前缀意外扩大：{prefixes}"
    for volatile in ["/data/latest.json", "/data/index.json", "/data/market-live.json", "/data/calendar-live.json"]:
        assert volatile not in src, f"SW 触碰了动态数据路径 {volatile}"
    assert 'pathname.startsWith("/data/")' not in src, "SW 不应按 /data/ 前缀兜住动态 JSON"
    assert 'const VERSION = "__BUILD_VERSION__"' in src
    assert "jworld-shell-${VERSION}" in src
    assert re.search(r"k\.startsWith\(\"jworld-shell-\"\)\s*&&\s*k\s*!==\s*SHELL_CACHE", src), "activate 没有按版本清理旧 shell 缓存"
    assert "caches.delete(k)" in src
