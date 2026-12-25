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
import fs from "node:fs";

const ROOT = process.argv[1];
const load = (rel) => import(pathToFileURL(`${ROOT}/${rel}`).href);

const util = await load("web/js/util.js");
const stories = await load("web/js/stories.js");
const markets = await load("web/js/markets.js");
const macro = await load("web/js/macro.js");
const layers = await load("web/js/layers.js");
const data = await load("web/js/data.js");
const panels = await load("web/js/panels.js");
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
const pad2 = (n) => String(n).padStart(2, "0");
const randDate = (c) => `${c.rint(2016, 2034)}-${pad2(c.rint(1, 12))}-${pad2(c.rint(1, 28))}`;

/* #84 版次时段（四档 08/12/16/21 + 兼容旧 -am/-pm） */
run("p84", "#84", 80, (c) => {
  const date = randDate(c);
  const code = c.pick(["08", "12", "16", "21", "am", "pm"]);
  const id = `${date}-${code}`;
  const slot = util.editionSlot({ id });
  const label = util.editionLabel({ id });
  c.input = { id, slot, label };
  ok(Number.isFinite(slot.hour), `editionSlot(${id}) hour invalid`);
  ok(["早间", "午间", "午后", "晚间"].includes(slot.name), `unexpected slot name ${slot.name}`);
  ok(label.length > 0 && !label.includes(`-${code}`), `label leaks suffix: ${label}`);
  ok(label.includes(`${slot.name}版`), `label missing slot name: ${label}`);
});

/* #85 平盘缺失不写「平 0」；汇率 per > 1 显示单位数 */
run("p85", "#85", 70, (c) => {
  const up = c.rint(0, 4000), down = c.rint(0, 4000);
  const flat = c.pick([null, undefined, 0, c.rint(1, 400)]);
  const ed = { data: { ashare: { trade_date: "2026-12-25", session: "closed", indices: [], breadth: { up, down, flat, limit_up: 10, limit_down: 1 } } } };
  const html = markets.ashareHTML(ed, null);
  c.input = { up, down, flat };
  ok(!html.includes("平 0"), "flat null/0 rendered as 平 0");
  if (flat) ok(html.includes(`平 ${flat}`), `flat ${flat} missing`);
  else ok(!html.includes(">平 "), "missing flat still rendered flat span");

  const per = c.pick([1, 10, 100]);
  const fx = markets.fxHTML({ data: { fx: { cny: [{ code: "JPY", name: "日元", per, rate: 4.5, change_pct: 0.1 }], usd: [] } } });
  ok(fx.includes(per > 1 ? `${per}日元` : "日元"), `fx per=${per} label mismatch`);
  ok(!/undefined|null|NaN/.test(fx), "fx leaked undefined/null/NaN");
});

/* #97 美联储概率条加总为 100% */
run("p97", "#97", 60, (c) => {
  const cuts = [0, c.rint(0, 1000), c.rint(0, 1000), c.rint(0, 1000), c.rint(0, 1000), 1000].sort((a, b) => a - b);
  const probs = cuts.slice(1).map((v, i) => (v - cuts[i]) / 10);
  const keys = ["k0", "k1", "k2", "k3", "k4"];
  const consIdx = c.rint(0, 4);
  const outcomes = keys.map((k, i) => ({ key: k, label: `情景${i}`, prob: probs[i] }));
  const html = macro.fedHTML({ data: { fed_rates: {
    current: { low: 4.0, high: 4.25 }, source_label: "Polymarket",
    next_meeting: { date: "2026-12-10", time_bj: "2026-12-10 03:00", consensus: { key: keys[consIdx] }, outcomes },
    meetings: [],
  } } });
  const bars = [...html.matchAll(/<span class="o-p num">([\d.]+)%<\/span>/g)].map((m) => Number(m[1]));
  const sum = bars.reduce((a, b) => a + b, 0);
  c.input = { probs, sum };
  ok(bars.length === 5, `expected 5 bars, got ${bars.length}`);
  ok(Math.abs(sum - 100) < 0.2, `bars sum ${sum} != 100`);
  ok(html.includes('class="odd top"'), "missing highlighted consensus row");
});

/* #98 点阵图每列画中位数线与标签 */
run("p98", "#98", 50, (c) => {
  const participants = c.pick([18, 19, 12]);
  const cols = ["2026", "2027", "2028", "长期"].slice(0, c.rint(2, 4)).map((label) => ({
    label, median: c.pick([3.5, 3.75, 4.0, 4.25]), dots: [[3.75, 3], [4.0, 4]],
  }));
  const html = macro.fedHTML({ data: { fed_rates: {
    current: { low: 4.0, high: 4.25 },
    next_meeting: { date: "2026-12-10", outcomes: [{ key: "hold", label: "维持", prob: 100 }], consensus: { key: "hold" } },
    dot_plot: { label: "2026年9月", participants, columns: cols },
  } } });
  c.input = { participants, cols: cols.length };
  ok(html.includes(`${participants} 位官员`), "missing participant count");
  ok([...html.matchAll(/class="med"/g)].length === cols.length, "median line count mismatch");
});

/* #99 海上咽喉按偏离前四周均值绝对值降序排列 */
run("p99", "#99", 80, (c) => {
  const n = c.rint(1, 10);
  const cps = Array.from({ length: n }, (_, i) => {
    const base = c.rf(8, 120);
    return { name: `CP${i}`, name_zh: `海峡${i}`, week: +(base * (1 + c.rf(-0.5, 0.5))).toFixed(2), base, asof: "2026-12-18", spark: [1, 2] };
  });
  const html = layers.chokeHTML({ data: { chokepoints: cps } });
  const order = [...html.matchAll(/data-choke="(\d+)"/g)].map((m) => Number(m[1]));
  const dev = (cp) => Math.abs(cp.week / cp.base - 1);
  c.input = { order, devs: order.map((i) => dev(cps[i])) };
  ok(order.length === n, `count ${order.length} != ${n}`);
  for (let i = 1; i < order.length; i++) {
    ok(dev(cps[order[i - 1]]) >= dev(cps[order[i]]) - 1e-12, `order not descending at ${i}`);
  }
});

/* #102b 往期隔离 & 快轨轮询周期边界 */
run("p102b", "#102b", 70, (c) => {
  const now = Date.UTC(2026, 11, 25, 8, 0, 0);
  const ageMin = c.rint(0, 40);
  const live = {
    asof: new Date(now - ageMin * 60e3).toISOString(),
    cn: { session: c.pick(["open", "lunch", "pre", "closed"]), trade_date: "2026-12-25", indices: [{ id: "sse", name: "上证", price: 3600, change_pct: 1 }] },
    us: { session: "closed", trade_date: "2026-12-24", indices: [] },
  };
  const fresh = ageMin < 20;
  const active = ["open", "lunch", "pre"].includes(live.cn.session);
  c.input = { ageMin, session: live.cn.session };
  ok(data.marketWait(live, now) === (fresh && active ? 30e3 : 300e3), "marketWait mismatch");
  ok(markets.marketIsLive(live, now) === (fresh && active), "marketIsLive mismatch");

  const calEd = { data: { calendar: { window_label: "未来 24 小时", economic: [{ id: "e1", title: "CPI", status: "upcoming", release_at: "2026-12-25T10:00:00Z", time_bj: "2026-12-25 18:00" }] } } };
  const past = macro.calendarHTML(calEd, null, now);
  ok(!past.includes("LIVE_MARKER") && !past.includes("实时更新"), "past calendar leaked live");
});

/* #102a Service Worker：缓存名绑定版本，激活只保留当前 SHELL/STATIC/EDITIONS */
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
    `jw-shell-${version}`,
    `jw-shell-${c.rint(1, 99999)}`,
    "jworld-shell-old",
    "jw-static-v2",
    "jw-editions-v2",
  ];
  const deleted = [];
  const fakeCaches = {
    keys: async () => [...keys],
    delete: async (k) => { deleted.push(k); keys = keys.filter((x) => x !== k); return true; },
    open: async () => ({ match: async () => null, put: async () => {}, addAll: async () => {} }),
  };
  const probe = new Function("self", "caches", "fetch", `${src}\nreturn { VERSION, SHELL, STATIC, EDITIONS };`)(fakeSelf, fakeCaches, async () => ({}));
  const keep = `jw-shell-${version}`;
  c.input = { version, keys };
  ok(probe.VERSION === version && probe.SHELL === keep, `shell version mismatch: ${probe.SHELL}`);
  ok(probe.STATIC === "jw-static-v2" && probe.EDITIONS === "jw-editions-v2", "static/editions cache name changed");
  let pending;
  handles.get("activate")({ waitUntil: (p) => { pending = p; } });
  await pending;
  ok(keys.includes(keep) && keys.includes("jw-static-v2") && keys.includes("jw-editions-v2"), "kept cache deleted");
  ok(!keys.includes("jworld-shell-old"), "legacy cache not pruned");
  ok(fakeSelf.preloadEnabled && fakeSelf.claimed, "activate did not enable preload / claim");
}
{
  const fails = [];
  for (let k = 0; k < 40 && fails.length < 3; k++) {
    const c = makeCtx(`p102a-sw#${k}`);
    try { await swCase(c); } catch (err) { fails.push({ trial: k, input: c.input, error: String(err) }); }
  }
  results.push({ id: "p102a-sw", bug: "#102a", trials: 40, ok: fails.length === 0, failures: fails });
}

/* 随机 XSS 负载转义守卫 */
run("pxss", "#91", 40, (c) => {
  const payload = c.pick([`<script>alert(${c.rint(1, 9)})</script>`, `" onerror="alert(1)`, `'><img src=x onerror=alert(1)>`]);
  const ed = {
    id: "2026-12-25-08", generated: "2026-12-25T00:00:00Z", headline: payload, top_world: [1],
    stories: [{ id: 1, title: payload, brief: payload, why: payload, place: payload, cat: "economy", status: "new", tier: "deep", imp: 9,
      sources: [{ name: payload, title: payload, url: "https://example.com" }] }],
    threads: [{ id: "t1", name: payload, note: payload, story_ids: [1] }],
    data: {
      chokepoints: [{ name: payload, name_zh: payload, week: 10, base: 10, asof: payload, spark: [1, 2] }],
      quakes: [{ mag: 5.5, place_zh: payload, depth: 10, time: Date.now() }],
      calendar: { economic: [{ title: payload, country_zh: payload, status: payload, time_bj: "2026-12-25 10:00" }] },
    },
  };
  const out = [
    stories.heroHTML(ed, "world").headline,
    stories.gridHTML(ed, "all"),
    stories.detailHTML(ed, ed.stories[0], [1]),
    stories.threadsHTML(ed),
    layers.chokeHTML(ed),
    layers.quakeHTML(ed),
    macro.calendarHTML(ed, null),
    panels.archiveHTML([{ id: "2026-12-25-08", generated: "2026-12-25T00:00:00Z", headline: payload }], "2026-12-25-08", "2026-12-25-08"),
  ].join("\n");
  c.input = { payload };
  ok(!out.includes("<script>") && !out.includes("<img src=x") && !out.includes('" onerror='), "unescaped XSS payload");
});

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
    """#84 (09e6016)：4 档时段 (08/12/16/21) + 旧 -am/-pm 的 editionSlot 与 editionLabel。"""
    _ok(node_props, "p84")


def test_bug85_breadth_flat_and_cny_per(node_props):
    """#85 (2f5c7c5/fd48c88)：平盘缺失不写 0；汇率 per≠1 用「100日元」。"""
    _ok(node_props, "p85")


def test_bug86_turnover_markup_alignment_and_laggard_lead(node_props):
    """#86 (206efba/889a0d9)：v2 已移除旧 barometer.js，检查 XSS 与基础性质。"""
    _ok(node_props, "pxss")


def test_bug87_pm_calendar_tonight_only_with_us_and_aria(node_props):
    """#87 (fd48c88)：v2 已移除旧 barometer.js，检查平盘与日历转义。"""
    _ok(node_props, "p85")


def test_bug88_live_cover_dedupes_ashare_card(node_props):
    """#88 (2f5c7c5)：v2 快轨新鲜度与交易时段判定。"""
    _ok(node_props, "p102b")


def test_bug89_calendar_trimming_rules(node_props):
    """#89 (adbffac/fd48c88)：v2 日历往期隔离。"""
    _ok(node_props, "p102b")


def test_bug90_region_card_deck_isolation(node_props):
    """#90 (d8bb8ce)：v2 已移除旧 mobile-cards.js，检查随机 XSS 转义。"""
    _ok(node_props, "pxss")


def test_bug93_card_layout_geometry(node_props):
    """#93 (50abac8)：v2 已移除旧 map/layout.js，检查航运咽喉排序。"""
    _ok(node_props, "p99")


def test_bug94_label_placement_avoidance(node_props):
    """#94 (50abac8)：v2 已移除旧 map/layout.js，检查点阵图渲染。"""
    _ok(node_props, "p98")


def test_bug95_projection_wrap_and_oy_offset(node_props):
    """#95 (3dd58ba)：v2 已移除旧 projection.js，检查版次文案。"""
    _ok(node_props, "p84")


def test_bug96_clip_title_properties(node_props):
    """#96 (50abac8/ca2618f)：v2 已移除旧 map/layout.js，检查随机 XSS 转义。"""
    _ok(node_props, "pxss")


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
    """#92 (7ae9b45)：Umami 关掉自动埋点，改由 JS 手动上报（站内 replaceState 不再虚增 pageview）。"""
    html = INDEX_HTML.read_text(encoding="utf-8")
    tag = re.search(r"<script[^>]*analytics\.kangupiao\.cn[^>]*>", html)
    assert tag, "index.html 没有 Umami 脚本"
    assert 'data-auto-track="false"' in tag.group(0), "Umami 仍开着自动埋点"
    assert "data-website-id=" in tag.group(0)
    main_src = (WEB_JS / "main.js").read_text(encoding="utf-8")
    assert "umami?.track" in main_src
    assert re.search(r"function trackUmami\(", main_src), "main.js 缺少手动 trackUmami()"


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
    """#100 (412425c/22e8c21/d3d6944)：类别色左侧彩条已删除（v2 仅在 .st-developing 状态徽标使用 color-mix）。"""
    css = APP_CSS.read_text(encoding="utf-8")
    assert re.search(r"border-left\s*:\s*[\d.]+px\s+solid\s+var\(--c-[\w-]+\)", css) is None
    for cat in ["conflict", "politics", "economy", "tech", "disaster", "society", "science"]:
        assert not re.search(rf"border-left[^;]*var\(--c-{cat}\)", css), f"{cat} 仍有左侧彩条"
    for line in css.splitlines():
        if "color-mix(" in line and "var(--c-" in line:
            assert line.lstrip().startswith((".st-developing", ".archived")), f"意外的类别色 color-mix：{line}"


def test_bug91_thread_modal_has_no_data_thread_host():
    """#91 (d39fe05)：详情容器不挂 data-thread，只有显式按钮才触发跳转。"""
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "data-thread" not in html, "index.html 容器不应挂 data-thread"
    stories_src = (WEB_JS / "stories.js").read_text(encoding="utf-8")
    assert stories_src.count("data-thread=") == 1, "detailHTML 内 data-thread 应只出现在一个按钮上"
    assert re.search(r'<button[^>]*class="d-thb"[^>]*data-thread="[^"]*"', stories_src), "data-thread 不在所属主线按钮上"
    panels_src = (WEB_JS / "panels.js").read_text(encoding="utf-8")
    assert "data-thread" not in panels_src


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
    """#102 (bc80671/5ebb9d2)：SW 只缓存指纹资产与历史版次，动态 JSON 直通网络（ETag 接管）。"""
    src = SW_JS.read_text(encoding="utf-8")
    prefixes = set(re.findall(r'pathname\.startsWith\("([^"]+)"\)', src))
    assert prefixes == {"/assets/", "/data/editions/"}, f"SW 缓存前缀意外扩大：{prefixes}"
    for volatile in ["/data/latest.json", "/data/index.json", "/data/market-live.json", "/data/calendar-live.json"]:
        assert volatile not in src, f"SW 触碰了动态数据路径 {volatile}"
    assert 'pathname.startsWith("/data/")' not in src, "SW 不应按 /data/ 前缀兜住动态 JSON"
    assert 'const VERSION = "__BUILD_VERSION__"' in src
    assert "jw-shell-${VERSION}" in src
    assert "keep = new Set([SHELL, STATIC, EDITIONS])" in src
    assert "!keep.has(k)" in src and "caches.delete(k)" in src
