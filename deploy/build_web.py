#!/usr/bin/env python3
"""发布期静态资源构建器（保持 web/ 本地零构建开发体验）：
- 为所有不可变静态资源生成 8 位 SHA-256 内容指纹，输出到 <out>/assets/（支持 Cache-Control: immutable 一年强缓存）
- 将 web/js/main.js 打包压缩为单文件 assets/app.<hash>.js（消除 23 个模块请求；esbuild 不可用时自动退回按文件压缩）
- 压缩 web/css/app.css 并重写内部字体路径为指纹路径 assets/<font>.<hash>.woff2
- 重写 index.html 引用与 data-countries-src / data-cities-src / data-bathy-src，并生成带构建版本号与预缓存清单的 sw.js
- 对所有文本/JSON/JS/CSS/HTML 资源生成最高压缩比 .br / .zst / .gz 预压缩文件，配合 Caddy file_server precompressed 零 CPU 响应
- 预压缩结果按内容哈希缓存（JW_BUILD_CACHE_DIR，JW_BUILD_CACHE=0 关闭），文件没变就不再跑 brotli -q 11 / zstd -19
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

COMPRESS_EXTS = {".html", ".css", ".js", ".json", ".svg"}
CODECS = ("gz", "br", "zst")


def short_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:8]


def _find_esbuild() -> list[str] | None:
    """优先用本机/缓存里的真身 esbuild，避免每次构建都付 npx --yes 的启动开销。"""
    exe = shutil.which("esbuild")
    if exe:
        return [exe]
    candidates: list[Path] = []
    for base in (Path.cwd(), Path(__file__).resolve().parent.parent):
        candidates.append(base / "node_modules" / ".bin" / "esbuild")
    npm_cache = Path.home() / ".npm" / "_npx"
    if npm_cache.is_dir():
        candidates.extend(sorted(npm_cache.glob("*/node_modules/.bin/esbuild"), reverse=True))
    for path in candidates:
        try:
            if path.is_file() and os.access(path, os.X_OK):
                return [str(path)]
        except OSError:
            continue
    npx = shutil.which("npx")
    return [npx, "--yes", "esbuild"] if npx else None


def _minify_css_fallback(css: str) -> str:
    css = re.sub(r"/\*[\s\S]*?\*/", "", css)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{}:;,>~])\s*", r"\1", css)
    return css.replace(";}", "}").strip()


def _bundle_js(src_entry: Path, esbuild_cmd: list[str] | None, allow_bundle: bool) -> bytes | None:
    if not allow_bundle or not esbuild_cmd:
        return None
    with tempfile.TemporaryDirectory(prefix="jw-esbuild-") as tmp:
        out = Path(tmp) / "app.js"
        res = subprocess.run(
            [*esbuild_cmd, str(src_entry), "--bundle", "--minify", "--format=esm",
             "--target=es2020", f"--outfile={out}"],
            capture_output=True, text=True, timeout=60,
        )
        if res.returncode != 0:
            print(f"[build_web] esbuild JS 失败，退回零构建模式:\n{res.stderr}", file=sys.stderr)
            return None
        return out.read_bytes()


def _minify_css(css_bytes: bytes, esbuild_cmd: list[str] | None, allow_bundle: bool) -> bytes:
    if allow_bundle and esbuild_cmd:
        res = subprocess.run(
            [*esbuild_cmd, "--loader=css", "--minify", "--target=es2020"],
            input=css_bytes, capture_output=True, timeout=30,
        )
        if res.returncode == 0 and res.stdout:
            return res.stdout
    return _minify_css_fallback(css_bytes.decode("utf-8")).encode("utf-8")


def _cache_dir() -> Path | None:
    """预压缩缓存目录；JW_BUILD_CACHE=0/off 时关闭。"""
    if os.environ.get("JW_BUILD_CACHE", "1").strip().lower() in ("0", "off", "false", "no"):
        return None
    return Path(os.environ.get("JW_BUILD_CACHE_DIR") or Path.home() / ".cache" / "jworld-build")


def _compress(raw: bytes, codec: str) -> bytes | None:
    if codec == "gz":
        return gzip.compress(raw, compresslevel=9, mtime=0)
    cmd = ["brotli", "-q", "11", "-c"] if codec == "br" else ["zstd", "-19", "-q", "-c"]
    try:
        res = subprocess.run(cmd, input=raw, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout if res.returncode == 0 and res.stdout else None


def _compressed(raw: bytes, codec: str, ext: str, cache: Path | None) -> bytes | None:
    """内容寻址缓存：同一个文件 + 同一档压缩参数只算一次，重复构建直接复用字节。"""
    if cache is None:
        return _compress(raw, codec)
    digest = hashlib.sha256(b"\0".join((raw, ext.encode(), codec.encode()))).hexdigest()
    path = cache / digest[:2] / f"{digest}.{codec}"
    try:
        return path.read_bytes()
    except OSError:
        pass
    data = _compress(raw, codec)
    if data is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError:
            pass
    return data


def precompress_file(path: Path, *, has_br: bool, has_zst: bool, cache: Path | None = None) -> dict[str, int]:
    raw = path.read_bytes()
    stats = {"raw": len(raw)}
    if len(raw) < 256:
        return stats
    for codec, enabled in (("gz", True), ("br", has_br), ("zst", has_zst)):
        if not enabled:
            continue
        data = _compressed(raw, codec, path.suffix, cache)
        if data is not None and len(data) < len(raw):
            path.with_name(path.name + "." + codec).write_bytes(data)
            stats[codec] = len(data)
    return stats


def _emit(assets: Path, manifest: dict[str, str], rel: str, data: bytes, name: str | None = None) -> str:
    """写一份内容指纹资产，登记 manifest，返回 <hash 文件名>。"""
    source = Path(rel)
    hashed = f"{name or source.stem}.{short_hash(data)}{source.suffix}"
    (assets / hashed).write_bytes(data)
    manifest[rel] = f"assets/{hashed}"
    return hashed


def build_web(src: Path, out: Path, *, bundle: bool = True, precompress: bool = True) -> dict:
    src = src.resolve()
    out = out.resolve()
    if out.exists():
        shutil.rmtree(out)
    assets = out / "assets"
    assets.mkdir(parents=True)

    esbuild_cmd = _find_esbuild() if bundle else None
    manifest: dict[str, str] = {}

    # 1. 字体指纹化
    font_map: dict[str, str] = {}
    fonts_dir = src / "fonts"
    if fonts_dir.exists():
        for fp in sorted(fonts_dir.glob("*.woff2")):
            font_map[fp.name] = _emit(assets, manifest, f"fonts/{fp.name}", fp.read_bytes())

    # 2. 精简 d3-geo 指纹化
    d3_hashed = _emit(assets, manifest, "vendor/d3-geo.min.js", (src / "vendor" / "d3-geo.min.js").read_bytes(), "d3-geo")

    # 3. countries.json 指纹化（同时在发布脚本保留 data/countries.json 兼容）
    countries_hashed = _emit(assets, manifest, "data/countries.json", (src / "data" / "countries.json").read_bytes())

    # 3b. 地球表面数据（cities.json 夜面城市灯光 / bathy.json 海洋等深面）：前端低优先级懒加载，不进预缓存
    surface_attrs = ""
    for name in ("cities", "bathy"):
        data_src = src / "data" / f"{name}.json"
        if data_src.exists():
            hashed = _emit(assets, manifest, f"data/{name}.json", data_src.read_bytes())
            surface_attrs += f' data-{name}-src="assets/{hashed}"'

    # 4. 静态图片素材原样复制（OG 封面、应用图标、赞赏收款码）；路径保持 img/ 便于社交爬虫与长按保存
    img_src = src / "img"
    if img_src.exists():
        shutil.copytree(img_src, out / "img")

    # 5. CSS 字体路径重写 + 季节样式并入 + 压缩 + 指纹化（生产保持单文件 CSS 零额外请求）
    css_text = (src / "css" / "app.css").read_text(encoding="utf-8")
    xmas_css = src / "css" / "xmas.css"
    if xmas_css.exists():
        css_text += "\n" + xmas_css.read_text(encoding="utf-8")
    for orig_name, hashed_name in font_map.items():
        css_text = css_text.replace(f"../fonts/{orig_name}", hashed_name)
    css_hashed = _emit(assets, manifest, "css/app.css", _minify_css(css_text.encode("utf-8"), esbuild_cmd, bundle), "app")

    # 6. JS 打包压缩 + 指纹化（不可用时退回原样复制 web/js/）
    js_bundled = _bundle_js(src / "js" / "main.js", esbuild_cmd, bundle)
    bundled_mode = js_bundled is not None
    js_hashed = None
    if bundled_mode:
        js_hashed = _emit(assets, manifest, "js/main.js", js_bundled, "app")
    else:
        shutil.copytree(src / "js", out / "js")

    # 7. 重写 index.html
    html = (src / "index.html").read_text(encoding="utf-8")
    html = html.replace(
        '<html lang="zh-CN" data-theme="light">',
        f'<html lang="zh-CN" data-theme="light" data-countries-src="assets/{countries_hashed}"{surface_attrs}>',
        1,
    )
    for orig_name, hashed_name in font_map.items():
        html = html.replace(f'href="fonts/{orig_name}"', f'href="assets/{hashed_name}"')
    html = html.replace('href="data/countries.json"', f'href="assets/{countries_hashed}"')
    html = html.replace('href="css/app.css"', f'href="assets/{css_hashed}"')
    html = re.sub(r'\n?<link rel="stylesheet" href="css/xmas\.css">', "", html)
    html = html.replace('src="vendor/d3-geo.min.js"', f'src="assets/{d3_hashed}"')
    if bundled_mode and js_hashed:
        html = re.sub(
            r"<!-- dev-modulepreload:start -->[\s\S]*?<!-- dev-modulepreload:end -->",
            f'<link rel="modulepreload" href="assets/{js_hashed}">',
            html,
        )
        html = html.replace('src="js/main.js"', f'src="assets/{js_hashed}"')
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "index.tpl.html").write_text(html, encoding="utf-8")

    # 8. 生成带构建版本与精确预缓存清单的 sw.js
    build_ver = short_hash(json.dumps(manifest, sort_keys=True).encode("utf-8"))
    precache = [f"assets/{css_hashed}", f"assets/{d3_hashed}", f"assets/{countries_hashed}"]
    if js_hashed:
        precache.append(f"assets/{js_hashed}")
    if "jetbrains-mono-latin-600-normal.woff2" in font_map:
        precache.append(f"assets/{font_map['jetbrains-mono-latin-600-normal.woff2']}")
    sw_out = (src / "sw.js").read_text(encoding="utf-8").replace("__BUILD_VERSION__", build_ver).replace(
        "/*__PRECACHE_URLS__*/ []", json.dumps(precache, ensure_ascii=False)
    )
    (out / "sw.js").write_text(sw_out, encoding="utf-8")

    # 9. 预压缩（.br / .zst / .gz）：多线程 + 内容缓存，重复构建跳过最贵的 brotli/zstd
    has_br = shutil.which("brotli") is not None
    has_zst = shutil.which("zstd") is not None
    sizes: dict[str, dict[str, int]] = {}
    if precompress:
        cache = _cache_dir()
        files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.suffix in COMPRESS_EXTS]

        def one(path: Path):
            return precompress_file(path, has_br=has_br, has_zst=has_zst, cache=cache)

        if files:
            with ThreadPoolExecutor(max_workers=min(8, len(files))) as pool:
                for path, stats in zip(files, pool.map(one, files)):
                    sizes[path.relative_to(out).as_posix()] = stats

    return {
        "version": build_ver,
        "bundled": bundled_mode,
        "manifest": manifest,
        "precache": precache,
        "sizes": sizes,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="构建今日世界生产静态资源包（内容指纹 + 压缩 + 预压缩）")
    ap.add_argument("--src", type=Path, default=Path("web"), help="源码目录（默认 web）")
    ap.add_argument("--out", type=Path, required=True, help="输出目录")
    ap.add_argument("--no-bundle", action="store_true", help="跳过 esbuild JS 打包（用于测试或离线回退）")
    ap.add_argument("--no-precompress", action="store_true", help="跳过 .br/.zst/.gz 预压缩")
    args = ap.parse_args()

    info = build_web(args.src, args.out, bundle=not args.no_bundle, precompress=not args.no_precompress)
    print(f"build_web done: version={info['version']} bundled={info['bundled']}")
    for rel, st in sorted(info["sizes"].items()):
        parts = [f"raw={st['raw']}"] + [f"{k}={st[k]}" for k in CODECS if k in st]
        print(f"  {rel:44s} " + " ".join(parts))


if __name__ == "__main__":
    main()
