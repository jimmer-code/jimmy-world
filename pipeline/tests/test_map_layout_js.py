"""v2 前端 ES 模块：Node 语法守卫、模块结构、中国含台湾几何与核心纯函数行为测试。"""

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
WEB_JS = WEB / "js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")


def run_node(script: str, *args: str) -> str:
    res = subprocess.run([NODE, "--input-type=module", "-e", script, *args], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout


def test_node_check_every_web_js_file():
    files = sorted(WEB_JS.rglob("*.js"))
    assert len(files) == 10

    def _check(path: Path):
        res = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True, timeout=30)
        return path, res.returncode, res.stderr

    with ThreadPoolExecutor(max_workers=min(8, len(files))) as pool:
        for path, rc, stderr in pool.map(_check, files):
            assert rc == 0, f"{path.relative_to(ROOT)}\n{stderr}"


def test_v2_module_set_and_file_size_guards():
    expected = {
        "charts.js", "data.js", "globe.js", "layers.js", "macro.js",
        "main.js", "markets.js", "panels.js", "stories.js", "util.js",
    }
    actual = {p.name for p in WEB_JS.glob("*.js")}
    assert actual == expected
    assert not list(WEB_JS.rglob("*.js")) or set(p.relative_to(WEB_JS).as_posix() for p in WEB_JS.rglob("*.js")) == expected
    for path in sorted(WEB_JS.glob("*.js")):
        code_lines = sum(
            1 for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("//")
        )
        assert code_lines <= 500, f"{path.relative_to(ROOT)}: {code_lines} lines > 500"


def test_no_xmas_or_disasters_in_web():
    for path in [WEB / "index.html", WEB / "sw.js", *sorted((WEB / "css").rglob("*.css")), *sorted(WEB_JS.rglob("*.js"))]:
        text = path.read_text(encoding="utf-8").lower()
        assert "xmas" not in text, f"{path.relative_to(ROOT)} still references xmas"
        assert "gdacs" not in text, f"{path.relative_to(ROOT)} still references gdacs"
        assert "disasters" not in text, f"{path.relative_to(ROOT)} still references disasters"


def test_util_formatting_slots_and_escaping():
    out = json.loads(run_node(
        r"""
        const u = await import(process.argv[1]);
        console.log(JSON.stringify({
          esc: u.esc(`<img src="x" onerror='y'>&`),
          fmtBig: u.fmt(1234.567, 2),
          fmtNull: u.fmt(null),
          pctUp: u.pct(1.234),
          pctDown: u.pct(-2.5),
          dirFlat: u.dir(0.001),
          dirUp: u.dir(0.5),
          dirDown: u.dir(-0.5),
          yiBig: u.yi(12345),
          yiSmall: u.yi(789.4),
          bjTime: u.bjTime("2026-12-25T00:30:00Z"),
          bjDate: u.bjDate("2026-12-25T00:30:00Z", { year: true }),
          agoNow: u.ago(1000, 1500),
          agoMin: u.ago(0, 5 * 60e3),
          agoHour: u.ago(0, 3 * 3600e3),
          agoDay: u.ago(0, 48 * 3600e3),
          slots: ["08", "12", "16", "21", "am", "pm"].map((s) => u.editionSlot({ id: `2026-12-25-${s}` }).name),
          label: u.editionLabel({ id: "2026-12-25-16", generated: "2026-12-25T08:00:00Z" }),
          sentenceShort: u.sentence("短句", 20),
          sentenceCut: u.sentence("第一句在这里结束。第二句非常非常非常长需要被截断", 16),
        }));
        """,
        (WEB_JS / "util.js").as_uri(),
    ))
    assert out["esc"] == "&lt;img src=&quot;x&quot; onerror=&#39;y&#39;&gt;&amp;"
    assert out["fmtBig"] == "1,234.57" and out["fmtNull"] == "—"
    assert out["pctUp"] == "+1.23%" and out["pctDown"] == "−2.50%"
    assert out["dirFlat"] == "flat" and out["dirUp"] == "up" and out["dirDown"] == "down"
    assert out["yiBig"] == "1.23 万亿" and out["yiSmall"] == "789 亿"
    assert out["bjTime"] == "08:30" and out["bjDate"] == "2026年12月25日"
    assert out["agoNow"] == "刚刚" and out["agoMin"] == "5 分钟前"
    assert out["agoHour"] == "3 小时前" and out["agoDay"] == "2 天前"
    assert out["slots"] == ["早间", "午间", "午后", "晚间", "早间", "晚间"]
    assert out["label"] == "12月25日 午后版"
    assert out["sentenceShort"] == "短句" and out["sentenceCut"].endswith("…")


def test_stories_layers_charts_and_panels_behavior():
    out = json.loads(run_node(
        r"""
        const st = await import(process.argv[1]);
        const lay = await import(process.argv[2]);
        const ch = await import(process.argv[3]);
        const pn = await import(process.argv[4]);
        const xss = `<script>alert(1)</script>`;
        const ed = {
          id: "2026-12-25-08", generated: "2026-12-25T00:00:00Z",
          headline: `世界${xss}`, headline_china: "中国总述",
          top_world: [1, 2, 999], top_china: [3, 1],
          stories: [
            { id: 1, title: `事件一${xss}`, brief: "简述一", cat: "economy", status: "new", tier: "deep", imp: 9, lat: 39.9, lng: 116.4, is_china: true, sources: [{ name: "S1", title: xss, url: "https://example.com" }] },
            { id: 2, title: "事件二", brief: "简述二", cat: "conflict", status: "developing", tier: "brief", severity: "urgent", imp: 8, lat: 35.7, lng: 51.4, thread: "t1" },
            { id: 3, title: "事件三", brief: "简述三", cat: "tech", status: "ongoing", tier: "brief", imp: 6, lat: 37.4, lng: -122.1 },
          ],
          threads: [{ id: "t1", name: `主线${xss}`, note: "说明", story_ids: [2], history: [{ edition: "2026-12-24-21", note: "上期进展" }] }],
          links: [{ a: 1, b: 2, kind: "cause", reason: "关联" }],
          data: {
            chokepoints: [
              { name: "Stable", name_zh: "平稳海峡", lng: 10, lat: 10, week: 10.2, base: 10.0, asof: "2026-12-18", lag_days: 7, spark: [10, 10.2] },
              { name: "Swing", name_zh: `波动${xss}`, lng: 20, lat: 20, week: 5.0, base: 10.0, asof: "2026-12-18", lag_days: 7, spark: [10, 5] },
            ],
            quakes: [
              { mag: 4.8, place: "A", place_zh: "小震", depth: 100, lng: 0, lat: 0, time: Date.now() },
              { mag: 6.4, place: "B", place_zh: `大震${xss}`, depth: 20, lng: 1, lat: 1, time: Date.now() },
            ],
          },
        };
        const col = { accent: "#f00", cat: { conflict: "#c00", economy: "#0a0", tech: "#06c", disaster: "#fa0", politics: "#60c", science: "#0aa" } };
        const chokeOrder = [...lay.chokeHTML(ed).matchAll(/data-choke="(\d+)"/g)].map((m) => Number(m[1]));
        const quakeOrder = [...lay.quakeHTML(ed).matchAll(/data-quake="(\d+)"/g)].map((m) => Number(m[1]));
        console.log(JSON.stringify({
          heroWorld: st.heroHTML(ed, "world"),
          heroChina: st.heroHTML(ed, "china"),
          delta: st.delta(ed),
          grid: st.gridHTML(ed, "all"),
          detail: st.detailHTML(ed, ed.stories[0], [1, 2, 3]),
          threads: st.threadsHTML(ed),
          chokeOrder, quakeOrder,
          chokeHtml: lay.chokeHTML(ed),
          quakeHtml: lay.quakeHTML(ed),
          shipLayer: lay.layerFor("ships", ed, "world", col).items.length,
          sparkEmpty: ch.spark([1]),
          sparkUp: ch.spark([1, 2, 3], { baseline: 1.5 }),
          archive: pn.archiveHTML([{ id: "2026-12-25-08", generated: "2026-12-25T00:00:00Z", headline: xss }], "2026-12-25-08", "2026-12-25-08"),
          changelog: pn.changelogHTML(),
        }));
        """,
        (WEB_JS / "stories.js").as_uri(),
        (WEB_JS / "layers.js").as_uri(),
        (WEB_JS / "charts.js").as_uri(),
        (WEB_JS / "panels.js").as_uri(),
    ))
    assert "<script>" not in out["heroWorld"]["headline"]
    assert "中国总述" in out["heroChina"]["headline"]
    assert out["delta"] == {"new": 1, "developing": 1, "ongoing": 1}
    assert out["chokeOrder"] == [1, 0]  # 50% swing precedes 2% stable
    assert out["quakeOrder"] == [1, 0]  # M6.4 precedes M4.8
    assert out["shipLayer"] == 2
    assert out["sparkEmpty"] == "" and "spark up" in out["sparkUp"]
    assert 'aria-current="true"' in out["archive"] and "最新" in out["archive"]
    assert "v2.0" in out["changelog"]
    for key in ("grid", "detail", "threads", "chokeHtml", "quakeHtml", "archive"):
        assert "<script>" not in out[key], key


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
