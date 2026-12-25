"""新闻配图：按来源取 RSS/og 图，下载转 WebP，自托管到 data/img/。"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import io
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image

from . import config
from .news import UA

MAX_IMAGE_BYTES = 8 * 1024 * 1024
BLOCKLIST = {"1649696896b03108", "0000006078120000"}
CACHE_DIR = config.PIPELINE_DIR / ".cache" / "img"
FLASH_SOURCES = ("7x24", "华尔街见闻")


def fetch_page(url: str, timeout: float = 8.0) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.geturl(), resp.read()


def fetch_image(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image over 8 MB")
    return data


class _MetaImageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        row = {str(k).lower(): v for k, v in attrs}
        key = (row.get("property") or row.get("name") or "").lower()
        if key in ("og:image", "twitter:image") and key not in self.values:
            self.values[key] = row.get("content") or ""


def page_image(page: bytes, final_url: str) -> str:
    parser = _MetaImageParser()
    parser.feed(page.decode("utf-8", "replace"))
    for key in ("og:image", "twitter:image"):
        raw = (parser.values.get(key) or "").strip()
        if not raw:
            continue
        url = urllib.parse.urljoin(final_url, raw)
        if urllib.parse.urlparse(url).scheme in ("http", "https"):
            return url
    return ""


def dhash(im: Image.Image) -> str:
    small = im.convert("L").resize((9, 8))
    px = small.tobytes()
    bits = 0
    for i in range(64):
        row, col = divmod(i, 8)
        if px[row * 9 + col] > px[row * 9 + col + 1]:
            bits |= 1 << i
    return f"{bits:016x}"


def _cache_path(url: str) -> Path:
    return CACHE_DIR / f"{hashlib.sha1(url.encode('utf-8')).hexdigest()}.json"


def _read_cache(url: str) -> dict | None:
    try:
        data = json.loads(_cache_path(url).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_cache(url: str, data: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = _cache_path(url)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _basename(url_path: str) -> str:
    return str(url_path or "").rsplit("/", 1)[-1]


def _files_exist(img: dict, out_dir: Path) -> bool:
    return all((out_dir / "img" / _basename(img.get(key))).is_file() for key in ("src", "sm", "lg"))


def _cached_img(data: dict, out_dir: Path, credit: str) -> dict | None:
    img = {key: data.get(key) for key in ("src", "sm", "lg", "w", "h", "credit", "alt")}
    if not all(isinstance(img[key], str) for key in ("src", "sm", "lg")):
        return None
    if not isinstance(img["w"], int) or not isinstance(img["h"], int) or img["w"] <= 0 or img["h"] <= 0:
        return None
    if not isinstance(img["credit"], str) or not isinstance(img["alt"], str) or not _files_exist(img, out_dir):
        return None
    img["credit"] = credit
    return img


def _write_once(path: Path, data: bytes) -> None:
    if path.exists():
        return
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _webp_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=72)
    return buf.getvalue()


def _write_variants(im: Image.Image, credit: str, out_dir: Path) -> dict:
    large = im.copy()
    large.thumbnail((640, 1280))
    large_bytes = _webp_bytes(large)
    digest = hashlib.sha1(large_bytes).hexdigest()[:12]
    small = im.copy()
    small.thumbnail((320, 640))
    img_dir = out_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    _write_once(img_dir / f"{digest}.webp", large_bytes)
    _write_once(img_dir / f"{digest}-320.webp", _webp_bytes(small))
    full = im.copy()
    full.thumbnail((1280, 2560))
    _write_once(img_dir / f"{digest}-1280.webp", _webp_bytes(full))
    return {
        "src": f"data/img/{digest}.webp", "sm": f"data/img/{digest}-320.webp", "lg": f"data/img/{digest}-1280.webp",
        "w": large.width, "h": large.height, "credit": credit, "alt": "",
    }


def _cached_dhash(img: dict, out_dir: Path) -> str:
    try:
        with Image.open(out_dir / "img" / _basename(img["src"])) as im:
            return dhash(im)
    except Exception:
        return ""


def _skip_source(source: dict) -> bool:
    name = str(source.get("name") or "")
    url = str(source.get("url") or "")
    return any(key in name for key in FLASH_SOURCES) or "news.google.com" in url


def _usable(data: bytes) -> tuple[Image.Image, str] | None:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if im.width < 400:
        return None
    digest = dhash(im)
    return None if digest in BLOCKLIST else (im, digest)


def _source_image(source: dict, rss_images: dict[str, str], out_dir: Path) -> tuple[dict | None, str, bool]:
    url = str(source.get("url") or "").strip()
    credit = str(source.get("name") or "").strip()
    if not url.startswith(("http://", "https://")) or not credit:
        return None, "", False
    cached = _read_cache(url)
    if cached is not None:
        if cached.get("none") is True:
            return None, "", False
        img = _cached_img(cached, out_dir, credit)
        if img:
            return img, _cached_dhash(img, out_dir), True
    rss_url = rss_images.get(url) or ""
    try:
        got = _usable(fetch_image(rss_url)) if rss_url else None
        if not got:
            final_url, page = fetch_page(url)
            og_url = page_image(page, final_url)
            got = _usable(fetch_image(og_url)) if og_url and og_url != rss_url else None
    except Exception:
        return None, "", False
    if not got:
        _write_cache(url, {"none": True})
        return None, "", False
    im, digest = got
    img = _write_variants(im, credit, out_dir)
    _write_cache(url, img)
    return img, digest, False


def _story_image(story: dict, rss_images: dict[str, str], out_dir: Path) -> tuple[dict | None, str, bool]:
    sources = [s for s in story.get("sources") or [] if isinstance(s, dict) and not _skip_source(s)]
    for source in sources[:4]:
        img, digest, cache_hit = _source_image(source, rss_images, out_dir)
        if img:
            return img, digest, cache_hit
    return None, "", False


def attach(stories: list[dict], rss_images: dict[str, str], out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    for story in stories:
        story.pop("img", None)
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda story: _story_image(story, rss_images, out_dir), stories))
    counts = Counter(digest for img, digest, _ in results if img and digest)
    repeated = {digest for digest, count in counts.items() if count >= 3}
    ok = dropped = cache_hits = 0
    for story, (img, digest, cache_hit) in zip(stories, results):
        cache_hits += int(cache_hit)
        if not img:
            continue
        if digest in repeated:
            dropped += 1
            continue
        if _files_exist(img, out_dir):
            story["img"] = img
            ok += 1
    return {"img_ok": ok, "img_cache": cache_hits, "img_dropped": dropped}


def _collect_img_refs(doc: object, refs: set[str]) -> None:
    if not isinstance(doc, dict):
        return
    for story in doc.get("stories") or []:
        img = story.get("img") if isinstance(story, dict) else None
        if not isinstance(img, dict):
            continue
        for key in ("src", "sm", "lg"):
            name = _basename(img.get(key))
            if name:
                refs.add(name)


def prune_images(out_dir: str | Path, min_age_hours: float = 24.0) -> int:
    """删除 out_dir/img/ 下未被 latest.json 或 editions/*.json 引用且超过 min_age_hours 的 .webp 文件。"""
    out_dir = Path(out_dir)
    img_dir = out_dir / "img"
    if not img_dir.is_dir():
        return 0
    refs: set[str] = set()
    latest = out_dir / "latest.json"
    ed_dir = out_dir / "editions"
    sources = ([latest] if latest.is_file() else []) + (sorted(ed_dir.glob("*.json")) if ed_dir.is_dir() else [])
    for path in sources:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        _collect_img_refs(doc, refs)
    cutoff = time.time() - max(0.0, float(min_age_hours)) * 3600.0
    removed = 0
    for path in img_dir.glob("*.webp"):
        if not path.is_file() or path.name in refs:
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed
