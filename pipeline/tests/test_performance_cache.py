from __future__ import annotations

import gzip
import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _load_build_web():
    spec = importlib.util.spec_from_file_location("build_web", ROOT / "deploy" / "build_web.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_node(script: str, *args: str) -> str:
    res = subprocess.run([NODE, "--input-type=module", "-e", script, *args], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout


def _strip_js_comments(src: str) -> str:
    return "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("//"))


def test_no_cache_no_store_in_web_js():
    for path in sorted((WEB / "js").rglob("*.js")):
        code = _strip_js_comments(path.read_text(encoding="utf-8"))
        assert "no-store" not in code, f"{path.relative_to(ROOT)} 不应使用 cache: 'no-store'"


UMAMI_SCRIPT = "https://analytics.kangupiao.cn/script.js"


def _js_import_specs(path: Path) -> set[str]:
    code = _strip_js_comments(path.read_text(encoding="utf-8"))
    return set(re.findall(r"""\b(?:from|import)\s*\(?\s*["']([^"']+)["']""", code))


def test_dev_modulepreload_matches_main_import_graph():
    """All local ES module imports from main.js resolve cleanly inside web/js/."""
    graph, todo = set(), ["js/main.js"]
    while todo:
        rel = todo.pop()
        if rel in graph:
            continue
        assert (WEB / rel).is_file(), f"main.js 引入了不存在的模块：{rel}"
        graph.add(rel)
        for spec in _js_import_specs(WEB / rel):
            if spec.startswith("."):
                todo.append(os.path.normpath(f"{Path(rel).parent}/{spec}"))
    all_modules = {p.relative_to(WEB).as_posix() for p in (WEB / "js").rglob("*.js")}
    assert graph == all_modules, f"未从 main.js 到达的孤儿模块：{sorted(all_modules - graph)}"
    assert len(graph) == 10


def test_web_loads_no_third_party_resources():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    loaded = re.findall(r"<script\b[^>]*\bsrc=\"([^\"]+)\"", html)
    loaded += [
        m.group(2) for m in re.finditer(r"<link\b([^>]*)\bhref=\"([^\"]+)\"", html)
        if re.search(r'rel="(?:stylesheet|preload|modulepreload|preconnect|dns-prefetch)"', m.group(1))
    ]
    external = [url for url in loaded if re.match(r"(?:https?:)?//", url) and url != UMAMI_SCRIPT]
    assert not external, f"index.html 加载了第三方资源 {external}：字体放 web/fonts/、库放 web/vendor/"

    for path in sorted((WEB / "css").rglob("*.css")):
        css = path.read_text(encoding="utf-8")
        bad = re.findall(r"""(?:url\(\s*["']?|@import\s+["'])((?:https?:)?//[^"')]+)""", css)
        assert not bad, f"{path.relative_to(ROOT)} 引用了外部资源 {bad}"

    for path in sorted((WEB / "js").rglob("*.js")):
        bad = [spec for spec in _js_import_specs(path) if re.match(r"(?:https?:)?//", spec)]
        assert not bad, f"{path.relative_to(ROOT)} 从外部 import {bad}：把库放进 web/vendor/"


@pytest.mark.skipif(NODE is None, reason="需要 node")
def test_slim_d3_geo_exports_all_used_symbols():
    vendor = WEB / "vendor" / "d3-geo.min.js"
    assert vendor.exists()
    assert vendor.stat().st_size < 45_000, f"d3-geo.min.js 过大: {vendor.stat().st_size} B"

    used = set()
    for path in (WEB / "js").rglob("*.js"):
        code = _strip_js_comments(path.read_text(encoding="utf-8"))
        used.update(re.findall(r"\bd3\.([A-Za-z0-9_]+)\b", code))
    assert used, "未扫描到 d3.* 调用"

    exported = set(json.loads(_run_node(
        """
        import { createRequire } from "node:module";
        const req = createRequire(import.meta.url);
        req(process.argv[1]);
        console.log(JSON.stringify(Object.keys(globalThis.d3)));
        """,
        str(vendor),
    )))
    missing = used - exported
    assert not missing, f"d3-geo.min.js 缺少符号: {sorted(missing)}"


@pytest.mark.skipif(NODE is None, reason="需要 node")
def test_data_cache_policies_and_swr_boot():
    mod_uri = (WEB / "js" / "data.js").as_uri()
    out = json.loads(_run_node(
        r"""
        const calls = [];
        let failOnce = true;
        globalThis.document = { hidden: false, addEventListener: () => {} };
        globalThis.fetch = async (url, init = {}) => {
          calls.push({ url, init });
          if (url === "data/fail-once.json" && failOnce) {
            failOnce = false;
            return { ok: false, status: 500 };
          }
          return { ok: true, json: async () => ({ url, ok: true }) };
        };

        const m = await import(process.argv[1]);

        const [a, b] = await Promise.all([
          m.getJSON("data/countries.json", { memo: true }),
          m.getJSON("data/countries.json", { memo: true }),
        ]);
        let failed = false;
        try { await m.getJSON("data/fail-once.json", { memo: true }); } catch { failed = true; }
        const retried = await m.getJSON("data/fail-once.json", { memo: true });

        await m.getJSON("data/market-live.json", { revalidate: true });
        await m.loadIndex();
        await m.loadLatest(false);
        await m.loadLatest(true);
        await m.loadEdition("2026-12-25-08");

        console.log(JSON.stringify({
          dedupCount: calls.filter((c) => c.url === "data/countries.json").length,
          sameRef: a === b,
          failed,
          retriedOk: retried.ok,
          pollInit: calls.find((c) => c.url === "data/market-live.json").init,
          indexInit: calls.find((c) => c.url === "data/index.json").init,
          latestFirst: calls.filter((c) => c.url === "data/latest.json")[0].init,
          latestReval: calls.filter((c) => c.url === "data/latest.json")[1].init,
          editionUrl: calls.find((c) => c.url.includes("editions/")).url,
        }));
        """,
        mod_uri,
    ))
    assert out["dedupCount"] == 1
    assert out["sameRef"] is True
    assert out["failed"] is True and out["retriedOk"] is True
    assert out["pollInit"] == {"cache": "no-cache"}
    assert out["indexInit"] == {"cache": "no-cache"}
    assert out["latestFirst"] == {}
    assert out["latestReval"] == {"cache": "no-cache"}
    assert out["editionUrl"] == "data/editions/2026-12-25-08.json"


def test_build_web_fingerprinting_and_precompression(tmp_path: Path):
    mod = _load_build_web()
    dist = tmp_path / "dist"
    info = mod.build_web(WEB, dist, bundle=True, precompress=True)

    html = (dist / "index.html").read_text(encoding="utf-8")
    assert 'data-countries-src="assets/countries.' in html
    assert 'data-bathy-src="assets/bathy.' in html
    assert 'data-cities-src="assets/cities.' in html
    assert "vendor/d3-geo.min.js" not in html
    assert "css/app.css" not in html
    assert (dist / "favicon.ico").is_file() and (dist / "favicon.ico").stat().st_size > 0
    for forbidden in ("xmas", "disasters", "gdacs"):
        assert forbidden not in html.lower()
    css_file = dist / info["manifest"]["css/app.css"]
    assert "xmas" not in css_file.read_text(encoding="utf-8").lower()
    if info["bundled"]:
        assert 'src="assets/app.' in html
        js_refs = [r for r in re.findall(r"assets/app\.[a-f0-9]+\.js", html)]
        assert len(js_refs) == 1
        app_js = (dist / js_refs[0]).read_text(encoding="utf-8").lower()
        for forbidden in ("xmas", "disasters", "gdacs"):
            assert forbidden not in app_js

    asset_refs = set(re.findall(r"assets/[A-Za-z0-9._-]+", html))
    assert asset_refs, "index.html 中未找到指纹资产"
    initial_gz_bytes = len(gzip.compress(html.encode("utf-8"), compresslevel=9))
    for ref in asset_refs:
        p = dist / ref
        assert p.exists(), f"index.html 引用了不存在的资产: {ref}"
        if p.suffix in {".js", ".css", ".json"}:
            gz = p.with_name(p.name + ".gz")
            assert gz.exists() and gzip.decompress(gz.read_bytes()) == p.read_bytes()
            if not ref.startswith(("assets/bathy.", "assets/cities.")):
                initial_gz_bytes += gz.stat().st_size
    assert initial_gz_bytes <= 180 * 1024, f"首屏核心 gzip 体积超预算: {initial_gz_bytes / 1024:.1f} KiB > 180 KiB"

    sw = (dist / "sw.js").read_text(encoding="utf-8")
    assert "__BUILD_VERSION__" not in sw
    assert "__PRECACHE_URLS__" not in sw
    for ref in info["precache"]:
        assert (dist / ref).exists(), f"sw.js 预缓存指向不存在的资产: {ref}"

    for name in ["og-cover.png", "apple-touch-icon.png", "qr-alipay.jpg"]:
        assert (dist / "img" / name).read_bytes() == (WEB / "img" / name).read_bytes()

    if NODE is not None:
        res = subprocess.run([NODE, "--check", str(dist / "sw.js")], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    ("file", "anchor"),
    [
        ("index.html", '<html lang="zh-CN">'),
        ("index.html", 'href="css/app.css"'),
        ("index.html", 'src="vendor/d3-geo.min.js"'),
        ("index.html", 'href="data/countries.json"'),
        ("index.html", 'src="js/main.js"'),
        ("sw.js", "__BUILD_VERSION__"),
        ("sw.js", "/*__PRECACHE_URLS__*/ []"),
    ],
)
def test_build_web_refuses_missing_anchor(tmp_path: Path, file: str, anchor: str):
    src = tmp_path / "web"
    shutil.copytree(WEB, src, ignore=shutil.ignore_patterns("editions", "img", "*.gz", "*.br", "*.zst"))
    target = src / file
    text = target.read_text(encoding="utf-8")
    assert anchor in text
    target.write_text(text.replace(anchor, ""), encoding="utf-8")
    with pytest.raises(SystemExit, match=re.escape(repr(anchor))):
        _load_build_web().build_web(src, tmp_path / "dist", bundle=True, precompress=False)


def test_world_caddy_cache_and_compression_rules():
    caddy = (ROOT / "deploy" / "world.caddy").read_text(encoding="utf-8")
    code = "\n".join(line for line in caddy.splitlines() if not line.lstrip().startswith("#"))
    assert "encode zstd gzip" in code
    assert "precompressed zstd br gzip" in code
    assert 'Cache-Control "public, max-age=31536000, immutable"' in code
    assert 'Cache-Control "no-cache"' in code
    assert "no-store" not in code
