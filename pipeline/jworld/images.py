"""新闻配图：按来源取 RSS/og 图，下载转 WebP，自托管到 data/img/。"""
from __future__ import annotations

import base64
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
IMG_SCREEN_MIN_DIM = 640
IMG_SCREEN_MAX_DIM = 1024
IMG_SCREEN_REJECT_THRESHOLD = 0.75
_IMG_SCREEN_SCHEMA = {
    "photo_quality": {
        "type": "choice",
        "instructions": "Classify whether this image is a clean editorial news photograph suitable for a story card, vs a media brand logo / text banner / placeholder.",
        "criteria": {
            "editorial_photo": "Real news photograph of people, places, buildings, scenes, or clean data chart",
            "logo_or_banner": "Publisher logo, branded text card, solid-color social card, or placeholder",
            "broken_or_cluttered": "Heavily watermarked, distorted, or unreadable text wall",
        },
    }
}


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


def _jpeg_b64_for_screening(im: Image.Image) -> str:
    work = im.copy().convert("RGB")
    w, h = work.size
    longest = max(w, h)
    target = 0
    if 0 < longest < IMG_SCREEN_MIN_DIM:
        target = IMG_SCREEN_MIN_DIM
    elif longest > IMG_SCREEN_MAX_DIM:
        target = IMG_SCREEN_MAX_DIM
    if target:
        if w >= h:
            size = (target, max(1, round(h * target / w)))
        else:
            size = (max(1, round(w * target / h)), target)
        work = work.resize(size, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    work.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _screen_with_jev(im: Image.Image, jev, caption: str = "") -> str | None:
    if jev is None:
        return None
    try:
        if not jev.available():
            return None
        jpeg_b64 = _jpeg_b64_for_screening(im)
        if hasattr(jev, "screen_image"):
            result = jev.screen_image(jpeg_b64, caption=caption)
        else:
            result = jev.decide(
                [
                    {"type": "text", "text": f"Candidate news thumbnail. {caption}"[:240]},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
                ],
                _IMG_SCREEN_SCHEMA,
                "img-screen",
            )
        if not isinstance(result, dict):
            return None
        if "quality" in result:
            quality = result.get("quality")
            probs = result.get("probs") or {}
        else:
            pq = result.get("photo_quality")
            if not isinstance(pq, dict):
                return None
            quality = pq.get("choice")
            probs = pq.get("probabilities") or {}
        if not isinstance(probs, dict):
            probs = {}
        if quality in ("logo_or_banner", "broken_or_cluttered") and float(probs.get(quality, 0.0) or 0.0) >= IMG_SCREEN_REJECT_THRESHOLD:
            return quality
        return None
    except Exception:
        return None


def _source_image(source: dict, rss_images: dict[str, str], out_dir: Path, jev=None, caption: str = "") -> tuple[dict | None, str, bool, bool]:
    url = str(source.get("url") or "").strip()
    credit = str(source.get("name") or "").strip()
    if not url.startswith(("http://", "https://")) or not credit:
        return None, "", False, False
    cached = _read_cache(url)
    if cached is not None:
        if cached.get("none") is True:
            return None, "", False, False
        img = _cached_img(cached, out_dir, credit)
        if img:
            return img, _cached_dhash(img, out_dir), True, False
    rss_url = rss_images.get(url) or ""
    try:
        got = _usable(fetch_image(rss_url)) if rss_url else None
        if not got:
            final_url, page = fetch_page(url)
            og_url = page_image(page, final_url)
            got = _usable(fetch_image(og_url)) if og_url and og_url != rss_url else None
    except Exception:
        return None, "", False, False
    if not got:
        _write_cache(url, {"none": True})
        return None, "", False, False
    im, digest = got
    rejected_reason = _screen_with_jev(im, jev, caption=caption)
    if rejected_reason:
        _write_cache(url, {"none": True, "reason": rejected_reason})
        return None, "", False, True
    img = _write_variants(im, credit, out_dir)
    _write_cache(url, img)
    return img, digest, False, False


def _story_image(story: dict, rss_images: dict[str, str], out_dir: Path, jev=None) -> tuple[dict | None, str, bool, int]:
    sources = [s for s in story.get("sources") or [] if isinstance(s, dict) and not _skip_source(s)]
    story_title = str(story.get("title") or "").strip()
    rejected = 0
    for source in sources[:4]:
        caption = story_title or str(source.get("title") or "").strip()
        img, digest, cache_hit, was_rejected = _source_image(source, rss_images, out_dir, jev=jev, caption=caption)
        if was_rejected:
            rejected += 1
        if img:
            return img, digest, cache_hit, rejected
    return None, "", False, rejected


def attach(stories: list[dict], rss_images: dict[str, str], out_dir: Path, jev=None) -> dict:
    out_dir = Path(out_dir)
    for story in stories:
        story.pop("img", None)
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda story: _story_image(story, rss_images, out_dir, jev=jev), stories))
    counts = Counter(digest for img, digest, _, _ in results if img and digest)
    repeated = {digest for digest, count in counts.items() if count >= 3}
    ok = dropped = cache_hits = rejected = 0
    for story, (img, digest, cache_hit, rej) in zip(stories, results):
        cache_hits += int(cache_hit)
        rejected += int(rej)
        if not img:
            continue
        if digest in repeated:
            dropped += 1
            continue
        if _files_exist(img, out_dir):
            story["img"] = img
            ok += 1
    stats = {"img_ok": ok, "img_cache": cache_hits, "img_dropped": dropped}
    if rejected:
        stats["img_rejected"] = rejected
    return stats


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
