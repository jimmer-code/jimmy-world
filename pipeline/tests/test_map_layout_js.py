"""前端地图纯布局引擎：Node 语法守卫、零 DOM 依赖、几何相交与 Beam-search 布局回归。"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB_JS = ROOT / "web" / "js"
LAYOUT = WEB_JS / "map" / "layout.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")


def run_node(script: str, *args: str) -> str:
    res = subprocess.run([NODE, "--input-type=module", "-e", script, *args], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout


def test_node_check_every_web_js_file():
    from concurrent.futures import ThreadPoolExecutor

    files = sorted(WEB_JS.rglob("*.js"))
    assert files

    def _check(path: Path):
        res = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True, timeout=30)
        return path, res.returncode, res.stderr

    with ThreadPoolExecutor(max_workers=min(8, len(files))) as pool:
        for path, rc, stderr in pool.map(_check, files):
            assert rc == 0, f"{path.relative_to(ROOT)}\n{stderr}"


def test_layout_module_is_pure_and_importable():
    src = LAYOUT.read_text(encoding="utf-8")
    assert not re.search(r"\b(?:document|window|d3)\b", src)
    out = json.loads(run_node(
        "const m=await import(process.argv[1]);console.log(JSON.stringify(Object.keys(m).sort()));",
        LAYOUT.as_uri(),
    ))
    for name in ["CTIERS", "clipTitle", "overlapR", "segSeg", "ptInR", "segRect", "overlap", "overlapArea", "cardSize", "genSlots", "slotRect", "nearSlots", "assignCards", "layoutCards", "placeLabels"]:
        assert name in out


JS_GEOMETRY = r"""
const m = await import(process.argv[1]);
const fontOf = (fs, wt) => `${wt} ${fs}px mock`;
const measure = (text, font) => {
  const fs = Number(/ (\d+(?:\.\d+)?)px /.exec(` ${font} `)?.[1] || 12);
  return [...String(text)].length * fs * 0.56;
};
const V = { x0: 8, y0: 8, x1: 1272, y1: 712 };
const anchors = [
  [610, 350], [626, 348], [612, 366], [628, 365], [620, 356],
].map(([x, y], i) => ({
  s: { id: i + 1, title: `第${i + 1}件全球大事 发生地很密集 需要避让`, cat: "politics", place: "测试地" },
  p: { x, y, a: 1 },
}));
const obstacles = [
  { x: 700, y: 300, w: 120, h: 96 },
  { x: 900, y: 120, w: 110, h: 64 },
];
const cards = m.layoutCards(anchors, V, obstacles, { measure, fontOf });
const cardOverlap = [];
for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
  if (m.overlapR(cards[i].b, cards[j].b)) cardOverlap.push([i, j]);
}
const leaderCross = [];
for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
  if (m.segSeg(cards[i].seg.a, cards[i].seg.b, cards[j].seg.a, cards[j].seg.b)) leaderCross.push([i, j]);
}
const obstacleOverlap = cards.flatMap((c, i) => obstacles.filter((r) => m.overlapR(c.b, r)).map(() => i));
const leaderObstacle = cards.flatMap((c, i) => obstacles.filter((r) => m.segRect(c.seg.a, c.seg.b, r)).map(() => i));
const labels = m.placeLabels([
  { key: "forced", x: 600, y: 330, r: 5, a: 1, fs: 12, wt: 600, forced: true, prio: 0, parts: [{ t: "强制标签" }] },
  { key: "high", x: 625, y: 335, r: 5, a: 1, fs: 12, wt: 500, prio: 90, parts: [{ t: "高优先级" }] },
  { key: "low", x: 640, y: 340, r: 5, a: 1, fs: 12, wt: 500, prio: 10, parts: [{ t: "低优先级" }] },
], obstacles, { bounds: V, blocks: [], measure, fontOf });
console.log(JSON.stringify({
  clipPhrase: m.clipTitle("COP31未达成协议 欧盟拒绝签字", 13),
  clipEllipsis: m.clipTitle("abcdefghijklmnopqrstuvwxyz", 10),
  cross: m.segSeg({ x: 0, y: 0 }, { x: 10, y: 10 }, { x: 0, y: 10 }, { x: 10, y: 0 }),
  parallel: m.segSeg({ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 0, y: 2 }, { x: 10, y: 2 }),
  rectHit: m.segRect({ x: 0, y: 0 }, { x: 10, y: 10 }, { x: 4.2, y: 3.8, w: 2, h: 2 }),
  rectMiss: m.segRect({ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 4, y: 4, w: 2, h: 2 }),
  nCards: cards.length, cardOverlap, leaderCross, obstacleOverlap, leaderObstacle,
  labelKeys: labels.map((x) => x.key),
  labelObstacleOverlap: labels.filter((x) => !x.forced).flatMap((x) => obstacles.filter((r) => m.overlap(x, r)).map(() => x.key)),
}));
"""


def test_layout_geometry_and_beam_search_invariants():
    out = json.loads(run_node(JS_GEOMETRY, LAYOUT.as_uri()))
    assert out["clipPhrase"] == "COP31未达成协议"
    assert out["clipEllipsis"] == "abcdefghi…"
    assert out["cross"] is True and out["parallel"] is False
    assert out["rectHit"] is True and out["rectMiss"] is False
    assert out["nCards"] == 5
    assert out["cardOverlap"] == []
    assert out["leaderCross"] == []
    assert out["obstacleOverlap"] == []
    assert out["leaderObstacle"] == []
    assert out["labelKeys"][0] == "forced"
    assert "high" in out["labelKeys"]
    assert out["labelObstacleOverlap"] == []


def test_mobile_tabs_target_routing():
    mod = WEB_JS / "mobile-tabs.js"
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        const cases = {
          stage: m.tabForTarget("stage"),
          map: m.tabForTarget("map"),
          rail: m.tabForTarget("rail"),
          secAll: m.tabForTarget("sec-all"),
          briefing: m.tabForTarget("sec-briefing"),
          mktLive: m.tabForTarget("mkt-live"),
          ashare: m.tabForTarget("baro-ashare"),
          calendar: m.tabForTarget("baro-calendar"),
          fed: m.tabForTarget("baro-fed"),
          threads: m.tabForTarget("sec-threads"),
          baro: m.tabForTarget("sec-baro"),
          fx: m.tabForTarget("baro-fx"),
          ships: m.tabForTarget("baro-ships"),
          quakes: m.tabForTarget("baro-quakes"),
          unknown: m.tabForTarget(""),
        };
        console.log(JSON.stringify({ ids: m.MOBILE_TABS.map((t) => t.id), cases }));
        """,
        mod.as_uri(),
    ))
    assert out["ids"] == ["globe", "news", "market", "data"]
    assert out["cases"] == {
        "stage": "globe", "map": "globe",
        "rail": "news", "secAll": "news", "threads": "news",
        "briefing": "market", "mktLive": "market", "ashare": "market", "calendar": "market", "fed": "market",
        "baro": "data", "fx": "data", "ships": "data", "quakes": "data",
        "unknown": "globe",
    }


def test_mobile_cards_deck_builder():
    """手机地球首屏卡片流：全局取当前视角前 N（ctx.top），地区取本区要闻，主线取主线事件。"""
    mod = WEB_JS / "mobile-cards.js"
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        const stories = Array.from({ length: 12 }, (_, i) => ({ id: i + 1, title: `S${i + 1}`, region: i % 2 ? "europe" : "asia" }));
        const byId = new Map(stories.map((s) => [s.id, s]));
        const ctx = (top) => ({ stories, byId, top });
        const top10 = [3, 1, 2, 4, 5, 6, 7, 8, 9, 10];
        const th = { id: "t1", name: "测试主线", story_ids: [3, 1] };
        const ids = (d) => d.items.map((x) => x.id);
        const world5 = m.buildCardDeck({ ctx: ctx(top10.slice(0, 5)), lens: "world", topLimit: 5 });
        const world10 = m.buildCardDeck({ ctx: ctx(top10), lens: "world", topLimit: 10 });
        const china10 = m.buildCardDeck({ ctx: ctx([12, 11, 1]), lens: "china", topLimit: 10 });
        const capped = m.buildCardDeck({ ctx: ctx(top10), lens: "china", topLimit: 5 });
        console.log(JSON.stringify({
          world5: [world5.kind, world5.label, ids(world5)],
          world10: [world10.label, ids(world10)],
          china10: [china10.label, ids(china10)],
          capped: [capped.label, ids(capped)],
          bad: m.buildCardDeck({ ctx: ctx(top10), lens: "nope", topLimit: 7 }).label,
          empty: m.buildCardDeck({ ctx: { stories: [], byId: new Map(), top: [] }, lens: "china" }),
          asia10: ids(m.buildCardDeck({ ctx: ctx(top10), region: "asia", topLimit: 10 })),
          asia5: ids(m.buildCardDeck({ ctx: ctx(top10), region: "asia", topLimit: 5 })),
          thread: m.buildCardDeck({ ctx: ctx(top10), thread: "t1", threadById: () => th, threadIds: (x) => x.story_ids }),
        }));
        """,
        mod.as_uri(),
    ))
    assert out["world5"] == ["top", "世界大事前 5", [3, 1, 2, 4, 5]]
    assert out["world10"] == ["世界大事前 10", [3, 1, 2, 4, 5, 6, 7, 8, 9, 10]]
    assert out["china10"] == ["中国视角前 3", [12, 11, 1]]
    assert out["capped"] == ["中国视角前 5", [3, 1, 2, 4, 5]]
    assert out["bad"] == "世界大事前 5"
    assert out["empty"] == {"label": "中国视角", "items": [], "total": 0, "kind": "top"}
    assert out["asia10"] == [1, 3, 5, 7, 9, 11] and out["asia5"] == [1, 3, 5, 7, 9]
    assert out["thread"]["kind"] == "thread" and out["thread"]["label"] == "测试主线"
    assert [x["id"] for x in out["thread"]["items"]] == [3, 1]


def test_lens_domain_helpers():
    """双视角领域模型：新版次直接用 top_world / top_china；旧版次世界大事接 ed.top 再按重要度补齐，中国视角按确定性代理分排。"""
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        const mk = (id, imp, extra = {}) => ({ id, title: `S${id}`, scores: { importance: imp, ...(extra.scores || {}) }, ...extra, scores: { importance: imp, ...(extra.scores || {}) } });
        const stories = Array.from({ length: 12 }, (_, i) => mk(i + 1, 90 - i * 3, { scores: { importance_china: 40 + i * 4 } }));
        const dual = {
          headline: "世界总述", headline_china: "中国总述", top: [1, 2, 3, 4, 5],
          top_world: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], top_china: [12, 11, 10, 99, 9, 8, 7, 6, 5, 4, 12],
          stories,
        };
        const legacyStories = [
          mk(1, 80), mk(2, 85), mk(3, 60, { is_china: true }), mk(4, 70), mk(5, 50, { is_china: true, scores: { market: 5 } }),
          mk(6, 75), mk(7, 40), { id: 8, title: "无分", imp: 9 },
        ];
        const legacy = { headline: "旧总述", top: [2, 1, 99, 6], stories: legacyStories };
        console.log(JSON.stringify({
          w5: m.lensTopIds(dual, "world", 5), w10: m.lensTopIds(dual, "world", 10),
          c5: m.lensTopIds(dual, "china", 5), c10: m.lensTopIds(dual, "china", 10),
          dflt: m.lensTopIds(dual), badLens: m.lensTopIds(dual, "mars", 10), badLimit: m.lensTopIds(dual, "world", 7),
          lw5: m.lensTopIds(legacy, "world", 5), lw10: m.lensTopIds(legacy, "world", 10),
          lc5: m.lensTopIds(legacy, "china", 5), lc10: m.lensTopIds(legacy, "china", 10),
          none: m.lensTopIds(null, "china", 10),
          hW: m.lensHeadline(dual, "world"), hC: m.lensHeadline(dual, "china"), hLegacyC: m.lensHeadline(legacy, "china"), hNull: m.lensHeadline(null, "china"),
          sW: m.lensScore(stories[0], "world"), sC: m.lensScore(stories[0], "china"), sDefault: m.lensScore(stories[0]),
          sLegacyC: m.lensScore(legacyStories[0], "china"), sImpOnly: m.lensScore(legacyStories[7], "china"), sNone: m.lensScore({ id: 9 }, "china"),
        }));
        """,
        (WEB_JS / "util.js").as_uri(),
    ))
    assert out["w5"] == [1, 2, 3, 4, 5] and out["w10"] == list(range(1, 11))
    assert out["c5"] == [12, 11, 10, 9, 8] and out["c10"] == [12, 11, 10, 9, 8, 7, 6, 5, 4]  # 去掉无效 id 与重复 id
    assert out["dflt"] == out["w5"] and out["badLens"] == out["w10"] and out["badLimit"] == out["w5"]
    assert out["lw5"] == [2, 1, 6, 8, 4]  # 旧 ed.top 在前（剔除 99），再按重要度补（8 号只有 imp=9 → 90）
    assert out["lw10"] == [2, 1, 6, 8, 4, 3, 5, 7]
    assert out["lc5"] == [8, 2, 1, 3, 5]  # 重要度 + 涉华 20 + 市场 ×2：涉华的 3、5 越过 6、4
    assert out["lc10"] == [8, 2, 1, 3, 5, 6, 4, 7]
    assert out["none"] == []
    assert [out["hW"], out["hC"], out["hLegacyC"], out["hNull"]] == ["世界总述", "中国总述", "旧总述", ""]
    assert [out["sW"], out["sC"], out["sDefault"]] == [90, 40, 90]
    assert out["sLegacyC"] == 80 and out["sImpOnly"] == 90 and out["sNone"] is None


def test_mobile_headline_split():
    """手机地球页总述只露完整首句：按第一个 ；/;/。 切开，切不开或标点在末尾时整句不切。"""
    mod = WEB_JS / "mobile-tabs.js"
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        console.log(JSON.stringify([
          m.splitHeadline("今天英伟达请回黄仁勋，AI股跟着反弹；美国封锁伊朗；气候大会谈崩。"),
          m.splitHeadline("只有一句话没有分号"),
          m.splitHeadline("一句话结尾带句号。"),
          m.splitHeadline(""),
        ]));
        """,
        mod.as_uri(),
    ))
    assert out[0] == ["今天英伟达请回黄仁勋，AI股跟着反弹", "；", "美国封锁伊朗；气候大会谈崩。"]
    assert "".join(out[0]) == "今天英伟达请回黄仁勋，AI股跟着反弹；美国封锁伊朗；气候大会谈崩。"
    assert out[1] == ["只有一句话没有分号", "", ""]
    assert out[2] == ["一句话结尾带句号。", "", ""]
    assert out[3] == ["", "", ""]


def test_share_card_pure_helpers():
    """分享卡片纯函数：中英文折行不断英文单词，分享链接带版次 / 事件 hash。"""
    mod = WEB_JS / "share.js"
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        const ed = {
          id: "2026-11-26-09", generated: "2026-11-26T01:00:00Z", headline: "第一件事发生；第二件事跟进。",
          top: [2, 1],
          stories: [
            { id: 1, title: "第一件事标题", brief: "第一件事摘要。", cat: "politics", place: "北京" },
            { id: 2, title: "第二件事标题", brief: "第二件事摘要。", cat: "economy", place: "上海" },
          ],
        };
        console.log(JSON.stringify({
          wrapEn: m.wrapShareLines("AI chip rally", 7, 2),
          wrapZh: m.wrapShareLines("今日世界与市场", 6, 2),
          wrapLong: m.wrapShareLines("supercalifragilistic", 8, 2),
          latest: m.buildSharePayload(ed, { storyId: 2, mode: "story", latestId: ed.id }),
          past: m.buildSharePayload(ed, { storyId: 2, mode: "story", latestId: "2026-11-26-21" }),
          edition: m.buildSharePayload(ed, { mode: "edition", latestId: ed.id }),
        }));
        """,
        mod.as_uri(),
    ))
    assert out["wrapEn"] == ["AI chip", "rally"]
    assert out["wrapZh"] == ["今日世", "界与…"]
    assert len(out["wrapLong"]) == 2 and out["wrapLong"][-1].endswith("…")
    assert out["latest"]["mode"] == "story"
    assert out["latest"]["editionLabel"] == "11月26日 早报"
    assert out["latest"]["url"] == "https://world.acity.me/#s=2"
    assert out["latest"]["filename"] == "今日世界-11月26日.png"
    assert [s["id"] for s in out["latest"]["topStories"]] == [2, 1]
    assert out["past"]["url"] == "https://world.acity.me/#e=2026-11-26-09&s=2"
    assert out["edition"]["mode"] == "edition" and out["edition"]["url"] == "https://world.acity.me/"


def test_china_feature_includes_taiwan_geometry():
    """countries.json 中台湾归入中国 CHN MultiPolygon，点击与着色均与中国联动。"""
    vendor = ROOT / "web" / "vendor" / "d3-geo.min.js"
    countries = ROOT / "web" / "data" / "countries.json"
    out = json.loads(run_node(
        """
        import fs from "node:fs";
        import { createRequire } from "node:module";
        const req = createRequire(import.meta.url);
        req(process.argv[1]);
        const doc = JSON.parse(fs.readFileSync(process.argv[2], "utf-8"));
        const chn = doc.features.find((f) => f.properties?.iso === "CHN");
        const twn = doc.features.find((f) => f.properties?.iso === "TWN");
        console.log(JSON.stringify({
          hasTwn: Boolean(twn),
          chnType: chn?.geometry?.type,
          polyCount: chn?.geometry?.coordinates?.length,
          hasBeijing: d3.geoContains(chn, [116.4, 39.9]),
          hasHainan: d3.geoContains(chn, [109.7, 19.2]),
          hasTaiwan: d3.geoContains(chn, [121.0, 23.7]),
        }));
        """,
        str(vendor),
        str(countries),
    ))
    assert out == {
        "hasTwn": False,
        "chnType": "MultiPolygon",
        "polyCount": 3,
        "hasBeijing": True,
        "hasHainan": True,
        "hasTaiwan": True,
    }


def test_xmas_schedule_beijing_boundaries_and_overrides():
    """圣诞季按北京时间 12/1 00:00 开始、12/27 00:00 结束；正式站自动开启总开关 XMAS_AUTO 已开启；world-beta 常开，?xmas= 可强制开关。"""
    mod = WEB_JS / "xmas" / "schedule.js"
    out = json.loads(run_node(
        """
        const m = await import(process.argv[1]);
        const d = (iso) => new Date(iso);
        console.log(JSON.stringify({
          auto: m.XMAS_AUTO,
          beforeStart: m.isChristmasSeason(d("2026-11-30T15:59:59Z")),
          atStart: m.isChristmasSeason(d("2026-11-30T16:00:00Z")),
          atEnd: m.isChristmasSeason(d("2026-12-26T15:59:59Z")),
          afterEnd: m.isChristmasSeason(d("2026-12-26T16:00:00Z")),
          prodBeforeStart: m.shouldEnableXmas({ hostname: "world.acity.me", now: d("2026-11-30T15:59:59Z") }),
          prodInSeason: m.shouldEnableXmas({ hostname: "world.acity.me", now: d("2026-12-10T03:00:00Z") }),
          prodAfterEnd: m.shouldEnableXmas({ hostname: "world.acity.me", now: d("2026-12-26T16:00:00Z") }),
          betaBeforeStart: m.shouldEnableXmas({ hostname: "world-beta.acity.me", now: d("2026-11-27T03:00:00Z") }),
          betaForceOff: m.shouldEnableXmas({ hostname: "world-beta.acity.me", search: "?xmas=0", now: d("2026-12-10T03:00:00Z") }),
          prodForceOn: m.shouldEnableXmas({ hostname: "world.acity.me", search: "?xmas=1", now: d("2026-06-01T03:00:00Z") }),
          daysDec1: m.daysUntilChristmas(d("2026-12-01T02:00:00Z")),
          daysEve: m.daysUntilChristmas(d("2026-12-24T02:00:00Z")),
          daysXmas: m.daysUntilChristmas(d("2026-12-25T02:00:00Z")),
          daysDec26: m.daysUntilChristmas(d("2026-12-26T02:00:00Z")),
        }));
        """,
        mod.as_uri(),
    ))
    assert out == {
        "auto": True,
        "beforeStart": False,
        "atStart": True,
        "atEnd": True,
        "afterEnd": False,
        "prodBeforeStart": False,
        "prodInSeason": True,
        "prodAfterEnd": False,
        "betaBeforeStart": True,
        "betaForceOff": False,
        "prodForceOn": True,
        "daysDec1": 24,
        "daysEve": 1,
        "daysXmas": 0,
        "daysDec26": None,
    }


def test_globe_surface_pure_helpers():
    """地球表面质感：辉光预合成进暗角渐变（端点与 alpha 单调）、夜面城市按晨昏线筛选。"""
    surface = WEB_JS / "map" / "surface.js"
    out = json.loads(run_node(
        "globalThis.d3={geoNaturalEarth1Raw:()=>[1,1]};const m=await import(process.argv[1]);"
        "const a=(c)=>Number(/,([\\d.]+)\\)$/.exec(c)[1]);"
        "const s=m.shadeStops('rgba(40, 65, 105, 0.17)','rgba(196, 218, 250, 0.6)');"
        "const plain=m.shadeStops('rgba(0, 0, 0, 0.42)','');"
        "const n=m.nightCities([120,0,4, -60,0,3, 30,0,1],[120,0]);"
        "console.log(JSON.stringify({ts:s.map(x=>x[0]),as:s.map(x=>a(x[1])),last:s.at(-1)[1],plain,n}));",
        surface.as_uri(),
    ))
    assert out["ts"] == sorted(out["ts"]) and out["ts"][0] == 0 and out["ts"][-1] == 1
    assert out["as"] == sorted(out["as"]) and out["as"][0] == 0
    assert out["as"][-1] == pytest.approx(0.6 + 0.17 * 0.4, abs=1e-3)  # 球缘：辉光 over 暗角
    assert out["plain"] == [[0, "rgba(0,0,0,0)"], [1, "rgba(0, 0, 0, 0.42)"]]  # 无辉光退回原两色标
    n = out["n"]  # 夜心城市全亮；恰在晨昏线上的淡淡亮一点；昼面（距夜心 180°）的滤掉
    assert n[:4] == [120, 0, 4, 1] and n[4:7] == [30, 0, 1] and 0.1 < n[7] < 0.2 and len(n) == 8


def test_refactored_frontend_file_size_guards():
    files = [
        WEB_JS / "map.js", WEB_JS / "main.js", WEB_JS / "drawer.js", WEB_JS / "live-sync.js",
        WEB_JS / "archive.js", WEB_JS / "changelog.js", WEB_JS / "sponsor.js", WEB_JS / "share.js",
        WEB_JS / "mobile-tabs.js", WEB_JS / "mobile-cards.js", WEB_JS / "fedwatch.js",
        *sorted((WEB_JS / "map").rglob("*.js")),
        *sorted((WEB_JS / "xmas").rglob("*.js")),
    ]
    for path in dict.fromkeys(files):
        limit = 250 if path.name == "map.js" and path.parent == WEB_JS else 300 if path.name in {"main.js", "share.js"} else 180 if path.name == "sponsor.js" else 450
        code_lines = 0
        in_block = False
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if in_block:
                if "*/" in stripped:
                    in_block = False
                continue
            if not stripped or stripped.startswith("//"):
                continue
            if stripped.startswith("/*"):
                if "*/" not in stripped[2:]:
                    in_block = True
                continue
            code_lines += 1
        assert code_lines <= limit, f"{path.relative_to(ROOT)}: {code_lines} 行代码（不计纯注释 / 空行），上限 {limit}"


def test_barometer_breadth_and_calendar_title_honesty():
    """平盘拿不到（null）时不写「平盘 0 家」；晚报日程没有美股相关条目时不冠「今晚美股」。"""
    script = r'''
const { renderBriefing } = await import(process.argv[1]);
const asia = { asof: "2026-11-27T07:01:49Z", window_label: "今晚美股与未来 24 小时", economic: [
  { time_bj: "2026-11-27 07:30", country_zh: "日本", title: "11月东京CPI同比", impact: "high", status: "released", actual: "2.8%" }],
  fed_speakers: [], earnings: [] };
const ed = { id: "2026-11-27-15", edition_type: "pm", data: { calendar: asia, ashare: { trade_date: "2026-11-27", session: "closed",
  indices: [{ id: "sse", name: "上证指数", price: 3606.49, change_pct: 3.73 }],
  breadth: { up: 5025, down: 181, flat: null, limit_up: 422, limit_down: 0 } } } };
const html = renderBriefing(ed);
const us = renderBriefing({ ...ed, data: { ...ed.data, calendar: { ...asia, economic: [...asia.economic,
  { time_bj: "2026-11-27 21:30", country_zh: "美国", title: "初请失业金人数", impact: "high" }] } } });
console.log(JSON.stringify({ flat0: html.includes("平盘 0"), label: (/aria-label="(上涨[^"]*)"/.exec(html) || [])[1],
  asiaTitle: html.includes("今晚美股要关注什么"), asiaPill: html.includes("今晚美股与未来 24 小时"), usTitle: us.includes("今晚美股要关注什么") }));'''
    out = json.loads(run_node(script, (WEB_JS / "barometer.js").as_uri()))
    assert out["flat0"] is False and out["label"] == "上涨 5025 家，下跌 181 家"
    assert out["asiaTitle"] is False and out["asiaPill"] is False and out["usTitle"] is True


def test_detail_score_note_preserves_legacy_methodology_and_drawer_sorts_by_lens():
    """旧版次无 importance_china 时保留 45/30/25 说明；新版次展示双视角说明；drawer.sortIds 跟随当前视角分。"""
    script = r'''
const { renderDetail } = await import(process.argv[1]);
const { sortIdsByRank, lensScore } = await import(process.argv[2]);
const ctx = { host: "rail", byId: new Map(), links: [], threads: [], status: new Map(), isLatest: true, lens: "china" };
const legacy = renderDetail({ id: 1, title: "旧版事件", brief: "旧版简述", cat: "economy", sources: [], scores: { importance: 82.0, heat: 50.0 } }, ctx);
const dual = renderDetail({ id: 2, title: "新版事件", brief: "新版简述", cat: "economy", sources: [], scores: { importance: 82.0, importance_china: 76.0, heat: 50.0 } }, ctx);
const byId = new Map([
  [1, { id: 1, imp: 9, scores: { importance: 88, importance_china: 50 } }],
  [2, { id: 2, imp: 6, scores: { importance: 60, importance_china: 85 } }],
]);
const cnOrder = sortIdsByRank([1, 2], byId, new Map(), (s) => lensScore(s, "china") ?? 0);
console.log(JSON.stringify({
  legacyOld: legacy.includes("核心影响占 45%") && !legacy.includes("不含涉华加成"),
  dualNew: dual.includes("世界重要度：事件影响 55%") && dual.includes("中国视角重要度"),
  cnOrder,
}));'''
    out = json.loads(run_node(script, (WEB_JS / "detail.js").as_uri(), (WEB_JS / "util.js").as_uri()))
    assert out["legacyOld"] is True and out["dualNew"] is True and out["cnOrder"] == [2, 1]

