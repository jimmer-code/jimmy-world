#!/usr/bin/env python3
"""发布期静态资源构建器（保持 web/ 本地零构建开发体验）：
- 为所有不可变静态资源生成 8 位 SHA-256 内容指纹，输出到 <out>/assets/（支持 Cache-Control: immutable 一年强缓存）
- 将 web/js/main.js 打包压缩为单文件 assets/app.<hash>.js（消除 23 个模块请求；esbuild 不可用时自动退回按文件压缩）
- 压缩 web/css/app.css 并重写内部字体路径为指纹路径 assets/<font>.<hash>.woff2
- 重写 index.html 引用与 data-countries-src / data-cities-src / data-bathy-src，并生成带构建版本号与预缓存清单的 sw.js
- 对所有文本/JSON/JS/CSS/HTML 资源生成最高压缩比 .br / .zst / .gz 预压缩文件，配合 Caddy file_server precompressed 零 CPU 响应
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

COMPRESS_EXTS = {".html", ".css", ".js", ".json", ".svg"}


def short_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:8]


def _find_esbuild() -> list[str] | None:
    exe = shutil.which("esbuild")
    if exe:
        return [exe]
    npx = shutil.which("npx")
    if npx:
        return [npx, "--yes", "esbuild"]
    return None


def _minify_css_fallback(css: str) -> str:
    css = re.sub(r"/\*[\s\S]*?\*/", "", css)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{}:;,>~])\s*", r"\1", css)
    css = css.replace(";}", "}")
    return css.strip()


def _bundle_js(src_entry: Path, esbuild_cmd: list[str] | None, allow_bundle: bool) -> bytes | None:
    if not allow_bundle or not esbuild_cmd:
        return None
    with tempfile.TemporaryDirectory(prefix="jw-esbuild-") as tmp:
        out = Path(tmp) / "app.js"
        cmd = [
            *esbuild_cmd,
            str(src_entry),
            "--bundle",
            "--minify",
            "--format=esm",
            "--target=es2020",
            f"--outfile={out}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            print(f"[build_web] esbuild JS 失败，退回零构建模式:\n{res.stderr}", file=sys.stderr)
            return None
        return out.read_bytes()


def _minify_css(css_bytes: bytes, esbuild_cmd: list[str] | None, allow_bundle: bool) -> bytes:
    if allow_bundle and esbuild_cmd:
        res = subprocess.run(
            [*esbuild_cmd, "--loader=css", "--minify", "--target=es2020"],
            input=css_bytes,
            capture_output=True,
            timeout=30,
        )
        if res.returncode == 0 and res.stdout:
            return res.stdout
    return _minify_css_fallback(css_bytes.decode("utf-8")).encode("utf-8")


def precompress_file(path: Path, *, has_br: bool, has_zst: bool) -> dict[str, int]:
    raw = path.read_bytes()
    stats = {"raw": len(raw)}
    if len(raw) < 256:
        return stats

    gz = gzip.compress(raw, compresslevel=9, mtime=0)
    if len(gz) < len(raw):
        path.with_name(path.name + ".gz").write_bytes(gz)
        stats["gz"] = len(gz)

    if has_br:
        res = subprocess.run(["brotli", "-q", "11", "-c"], input=raw, capture_output=True, timeout=30)
        if res.returncode == 0 and len(res.stdout) < len(raw):
            path.with_name(path.name + ".br").write_bytes(res.stdout)
            stats["br"] = len(res.stdout)

    if has_zst:
        res = subprocess.run(["zstd", "-19", "-q", "-c"], input=raw, capture_output=True, timeout=30)
        if res.returncode == 0 and len(res.stdout) < len(raw):
            path.with_name(path.name + ".zst").write_bytes(res.stdout)
            stats["zst"] = len(res.stdout)

    return stats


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
            raw = fp.read_bytes()
            hashed = f"{fp.stem}.{short_hash(raw)}{fp.suffix}"
            (assets / hashed).write_bytes(raw)
            font_map[fp.name] = hashed
            manifest[f"fonts/{fp.name}"] = f"assets/{hashed}"

    # 2. 精简 d3-geo 指纹化
    d3_src = src / "vendor" / "d3-geo.min.js"
    d3_raw = d3_src.read_bytes()
    d3_hashed = f"d3-geo.{short_hash(d3_raw)}.js"
    (assets / d3_hashed).write_bytes(d3_raw)
    manifest["vendor/d3-geo.min.js"] = f"assets/{d3_hashed}"

    # 3. countries.json 指纹化（同时在发布脚本保留 data/countries.json 兼容）
    countries_src = src / "data" / "countries.json"
    countries_raw = countries_src.read_bytes()
    countries_hashed = f"countries.{short_hash(countries_raw)}.json"
    (assets / countries_hashed).write_bytes(countries_raw)
    manifest["data/countries.json"] = f"assets/{countries_hashed}"

    # 3b. 地球表面数据（cities.json 夜面城市灯光 / bathy.json 海洋等深面）：前端低优先级懒加载，不进预缓存
    surface_attrs = ""
    for name in ("cities", "bathy"):
        data_src = src / "data" / f"{name}.json"
        if data_src.exists():
            data_raw = data_src.read_bytes()
            data_hashed = f"{name}.{short_hash(data_raw)}.json"
            (assets / data_hashed).write_bytes(data_raw)
            manifest[f"data/{name}.json"] = f"assets/{data_hashed}"
            surface_attrs += f' data-{name}-src="assets/{data_hashed}"'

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
    css_min = _minify_css(css_text.encode("utf-8"), esbuild_cmd, bundle)
    css_hashed = f"app.{short_hash(css_min)}.css"
    (assets / css_hashed).write_bytes(css_min)
    manifest["css/app.css"] = f"assets/{css_hashed}"

    # 6. JS 打包压缩 + 指纹化（不可用时退回原样复制 web/js/）
    js_bundled = _bundle_js(src / "js" / "main.js", esbuild_cmd, bundle)
    bundled_mode = js_bundled is not None
    js_hashed = None
    if bundled_mode:
        js_hashed = f"app.{short_hash(js_bundled)}.js"
        (assets / js_hashed).write_bytes(js_bundled)
        manifest["js/main.js"] = f"assets/{js_hashed}"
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

    # 8. 生成带构建版本与精确预缓存清单的 sw.js
    build_ver = short_hash(json.dumps(manifest, sort_keys=True).encode("utf-8"))
    precache = [
        f"assets/{css_hashed}",
        f"assets/{d3_hashed}",
        f"assets/{countries_hashed}",
    ]
    if js_hashed:
        precache.append(f"assets/{js_hashed}")
    if "jetbrains-mono-latin-600-normal.woff2" in font_map:
        precache.append(f"assets/{font_map['jetbrains-mono-latin-600-normal.woff2']}")
    sw_src = (src / "sw.js").read_text(encoding="utf-8")
    sw_out = sw_src.replace("__BUILD_VERSION__", build_ver).replace(
        "/*__PRECACHE_URLS__*/ []", json.dumps(precache, ensure_ascii=False)
    )
    (out / "sw.js").write_text(sw_out, encoding="utf-8")

    # 9. 预压缩（.br / .zst / .gz）
    has_br = shutil.which("brotli") is not None
    has_zst = shutil.which("zstd") is not None
    sizes: dict[str, dict[str, int]] = {}
    if precompress:
        for p in sorted(out.rglob("*")):
            if p.is_file() and p.suffix in COMPRESS_EXTS:
                rel = p.relative_to(out).as_posix()
                sizes[rel] = precompress_file(p, has_br=has_br, has_zst=has_zst)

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
        parts = [f"raw={st['raw']}"]
        for k in ("gz", "br", "zst"):
            if k in st:
                parts.append(f"{k}={st[k]}")
        print(f"  {rel:44s} " + " ".join(parts))


if __name__ == "__main__":
    main()
