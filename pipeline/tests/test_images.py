from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from jworld import images


def image_bytes(width=800, height=450, color=(120, 80, 40)) -> bytes:
    im = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def blocked_image_bytes(target="1649696896b03108") -> bytes:
    bits = int(target, 16)
    small = Image.new("L", (9, 8))
    pix = small.load()
    for row in range(8):
        vals = [0]
        for col in range(8):
            vals.append(vals[-1] - 1 if bits & (1 << (row * 8 + col)) else vals[-1] + 1)
        lo, hi = min(vals), max(vals)
        for col, val in enumerate(vals):
            pix[col, row] = round((val - lo) * 255 / (hi - lo or 1))
    im = small.resize((450, 400), Image.Resampling.NEAREST).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def story(url="https://a.test/story", name="Test Source") -> dict:
    return {"sources": [{"name": name, "url": url, "title": "Story", "zh": False}]}


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    path = tmp_path / "cache"
    monkeypatch.setattr(images, "CACHE_DIR", path)
    return path


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(images, "fetch_page", lambda url, timeout=8: (url, b"<html></html>"))


def fake_page_factory(pages, calls):
    def fetch_page(url, timeout=8):
        calls.append(url)
        return pages.get(url, (url, b"<html></html>"))
    return fetch_page


def fake_image_factory(payloads, calls):
    def fetch_image(url, timeout=8):
        calls.append(url)
        return payloads[url]
    return fetch_image


def test_rss_image_preferred_and_files_written(tmp_path, cache_dir, monkeypatch):
    page_calls, image_calls = [], []
    rss_url = "https://img.test/rss.png"
    monkeypatch.setattr(images, "fetch_page", fake_page_factory({}, page_calls))
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes()}, image_calls))
    row = story()
    out = tmp_path / "out"

    stats = images.attach([row], {"https://a.test/story": rss_url}, out)

    assert stats["img_ok"] == 1
    assert page_calls == []
    assert image_calls == [rss_url]
    img = row["img"]
    assert re.fullmatch(r"data/img/[0-9a-f]{12}\.webp", img["src"])
    assert img["sm"] == img["src"].replace(".webp", "-320.webp")
    assert img["lg"] == img["src"].replace(".webp", "-1280.webp")
    assert (img["w"], img["h"]) == (640, 360)
    assert img["credit"] == "Test Source"
    assert img["alt"] == ""
    large = out / "img" / Path(img["src"]).name
    small = out / "img" / Path(img["sm"]).name
    assert large.is_file() and small.is_file()
    assert Image.open(large).size == (640, 360)
    assert Image.open(small).size == (320, 180)
    assert Image.open(out / "img" / Path(img["lg"]).name).size == (800, 450)


def test_og_image_fallback_resolves_relative_url(tmp_path, cache_dir, monkeypatch):
    page_calls, image_calls = [], []
    article = "https://a.test/story"
    pages = {article: ("https://a.test/articles/story?x=1", b'<meta property="og:image" content="/og.png">')}
    monkeypatch.setattr(images, "fetch_page", fake_page_factory(pages, page_calls))
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({"https://a.test/og.png": image_bytes()}, image_calls))
    row = story()

    stats = images.attach([row], {}, tmp_path / "out")

    assert stats["img_ok"] == 1
    assert image_calls == ["https://a.test/og.png"]
    assert "img" in row


def test_image_narrower_than_400_is_rejected(tmp_path, cache_dir, monkeypatch):
    image_calls = []
    rss_url = "https://img.test/small.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes(320, 200)}, image_calls))
    row = story()

    stats = images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out")

    assert stats["img_ok"] == 0
    assert "img" not in row


def test_narrow_rss_image_falls_back_to_og_image(tmp_path, cache_dir, monkeypatch):
    image_calls = []
    rss_url, og_url = "https://img.test/240.jpg", "https://img.test/1024.jpg"
    pages = {"https://a.test/story": ("https://a.test/story", f'<meta property="og:image" content="{og_url}">'.encode())}
    monkeypatch.setattr(images, "fetch_page", fake_page_factory(pages, []))
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes(240, 135), og_url: image_bytes(1024, 576)}, image_calls))
    row = story()

    stats = images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out")

    assert stats["img_ok"] == 1
    assert image_calls == [rss_url, og_url]
    assert (row["img"]["w"], row["img"]["h"]) == (640, 360)


def test_flash_sources_do_not_use_up_source_slots(tmp_path, cache_dir, monkeypatch):
    rss_url = "https://img.test/rss.png"
    monkeypatch.setattr(images, "fetch_image", lambda url, timeout=8: image_bytes())
    flash = [{"name": "华尔街见闻·A股快讯", "url": f"https://wscn.test/{i}", "title": "t", "zh": True} for i in range(4)]
    row = {"sources": flash + [{"name": "BBC World", "url": "https://a.test/story", "title": "t", "zh": False}]}

    images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out")

    assert row["img"]["credit"] == "BBC World"


def test_blocklisted_dhash_is_rejected(tmp_path, cache_dir, monkeypatch):
    rss_url = "https://img.test/default.png"
    monkeypatch.setattr(images, "fetch_image", lambda url, timeout=8: blocked_image_bytes())
    row = story()

    stats = images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out")

    assert stats["img_ok"] == 0
    assert "img" not in row


def test_same_dhash_chosen_by_three_stories_is_dropped(tmp_path, cache_dir, monkeypatch):
    payload = image_bytes()
    urls = [f"https://a.test/{index}" for index in range(3)]
    rss_images = {url: f"https://img.test/{index}.png" for index, url in enumerate(urls)}
    monkeypatch.setattr(images, "fetch_image", lambda url, timeout=8: payload)
    rows = [story(url) for url in urls]

    stats = images.attach(rows, rss_images, tmp_path / "out")

    assert stats["img_ok"] == 0
    assert stats["img_dropped"] == 3
    assert all("img" not in row for row in rows)


def test_cached_image_is_reused_and_missing_file_refetches(tmp_path, cache_dir, monkeypatch):
    image_calls = []
    rss_url = "https://img.test/rss.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes()}, image_calls))
    out = tmp_path / "out"
    first = story()
    images.attach([first], {"https://a.test/story": rss_url}, out)
    assert image_calls == [rss_url]
    assert list(cache_dir.glob("*.json"))

    second = story()
    stats = images.attach([second], {"https://a.test/story": rss_url}, out)
    assert stats["img_ok"] == 1
    assert image_calls == [rss_url]
    assert second["img"] == first["img"]

    (out / "img" / Path(first["img"]["src"]).name).unlink()
    third = story()
    stats = images.attach([third], {"https://a.test/story": rss_url}, out)
    assert stats["img_ok"] == 1
    assert image_calls == [rss_url, rss_url]


def test_network_failure_is_retried_next_run(tmp_path, cache_dir, monkeypatch):
    rss_url = "https://img.test/rss.png"
    out = tmp_path / "out"

    def timeout(url, timeout=8):
        raise TimeoutError("slow host")

    monkeypatch.setattr(images, "fetch_image", timeout)
    first = story()
    assert images.attach([first], {"https://a.test/story": rss_url}, out)["img_ok"] == 0

    monkeypatch.setattr(images, "fetch_image", lambda url, timeout=8: image_bytes())
    second = story()
    assert images.attach([second], {"https://a.test/story": rss_url}, out)["img_ok"] == 1
    assert "img" in second


def test_cache_entry_without_hd_variant_is_refetched(tmp_path, cache_dir, monkeypatch):
    image_calls = []
    rss_url = "https://img.test/rss.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes()}, image_calls))
    out = tmp_path / "out"
    first = story()
    images.attach([first], {"https://a.test/story": rss_url}, out)
    (cache_file,) = cache_dir.glob("*.json")
    old = {k: v for k, v in first["img"].items() if k != "lg"}
    cache_file.write_text(json.dumps(old))

    second = story()
    images.attach([second], {"https://a.test/story": rss_url}, out)

    assert image_calls == [rss_url, rss_url]
    assert second["img"]["lg"].endswith("-1280.webp")


def test_prune_images_keeps_referenced_and_recent_deletes_old_orphans(tmp_path):
    import os
    import time

    out = tmp_path / "out"
    assert images.prune_images(out) == 0

    img_dir = out / "img"
    ed_dir = out / "editions"
    img_dir.mkdir(parents=True)
    ed_dir.mkdir(parents=True)

    old_ts = time.time() - 48 * 3600
    fresh_ts = time.time() - 2 * 3600

    def touch(name: str, mtime: float) -> Path:
        p = img_dir / name
        p.write_bytes(b"webp")
        os.utime(p, (mtime, mtime))
        return p

    keep_latest = [touch(f"aaaaaaaaaaaa{suf}.webp", old_ts) for suf in ("", "-320", "-1280")]
    keep_ed = [touch(f"bbbbbbbbbbbb{suf}.webp", old_ts) for suf in ("", "-320", "-1280")]
    keep_recent = touch("cccccccccccc.webp", fresh_ts)
    keep_non_webp = touch("readme.txt", old_ts)
    orphan_old = [touch(f"dddddddddddd{suf}.webp", old_ts) for suf in ("", "-320", "-1280")]

    (out / "latest.json").write_text(json.dumps({
        "stories": [{"img": {
            "src": "data/img/aaaaaaaaaaaa.webp",
            "sm": "data/img/aaaaaaaaaaaa-320.webp",
            "lg": "data/img/aaaaaaaaaaaa-1280.webp",
        }}]
    }))
    (ed_dir / "2026-12-01-08.json").write_text(json.dumps({
        "stories": [{"img": {
            "src": "data/img/bbbbbbbbbbbb.webp",
            "sm": "data/img/bbbbbbbbbbbb-320.webp",
            "lg": "data/img/bbbbbbbbbbbb-1280.webp",
        }}]
    }))

    assert images.prune_images(out, min_age_hours=24.0) == 3
    for p in keep_latest + keep_ed + [keep_recent, keep_non_webp]:
        assert p.exists(), f"{p.name} 不应被删"
    for p in orphan_old:
        assert not p.exists(), f"{p.name} 应被清理"


def test_prune_images_aborts_safely_on_corrupt_edition_json(tmp_path):
    import os
    import time

    out = tmp_path / "out"
    img_dir = out / "img"
    ed_dir = out / "editions"
    img_dir.mkdir(parents=True)
    ed_dir.mkdir(parents=True)

    old_ts = time.time() - 72 * 3600
    orphan = img_dir / "eeeeeeeeeeee.webp"
    orphan.write_bytes(b"webp")
    os.utime(orphan, (old_ts, old_ts))
    (ed_dir / "broken.json").write_text("{invalid")

    assert images.prune_images(out, min_age_hours=24.0) == 0
    assert orphan.exists()


class _FakeJev:
    def __init__(self, responses=None, *, available=True, error=None, use_decide=False):
        self.responses = list(responses or [])
        self._available = available
        self.error = error
        self.calls = []
        if use_decide:
            self.decide = self._decide
        else:
            self.screen_image = self._screen_image

    def available(self):
        return self._available

    def _next(self):
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)

    def _screen_image(self, jpeg_b64, caption=""):
        self.calls.append((jpeg_b64, caption))
        return self._next()

    def _decide(self, content, schema, task):
        self.calls.append((content, schema, task))
        return self._next()


def test_jpeg_b64_for_screening_normalizes_small_and_huge_images():
    import base64

    small_im = Image.new("RGBA", (400, 250), (10, 20, 30, 128))
    small_raw = base64.b64decode(images._jpeg_b64_for_screening(small_im))
    small_out = Image.open(io.BytesIO(small_raw))
    assert small_out.format == "JPEG"
    assert small_out.mode == "RGB"
    assert max(small_out.size) == 640
    assert small_out.size == (640, 400)
    assert small_im.size == (400, 250) and small_im.mode == "RGBA"

    huge_im = Image.new("RGB", (2400, 1600), (200, 150, 100))
    huge_raw = base64.b64decode(images._jpeg_b64_for_screening(huge_im))
    huge_out = Image.open(io.BytesIO(huge_raw))
    assert huge_out.format == "JPEG"
    assert max(huge_out.size) == 1024
    assert huge_out.size == (1024, 683)
    assert huge_im.size == (2400, 1600)


def test_jev_rejects_high_confidence_logo_caches_reason_and_falls_through(tmp_path, cache_dir, monkeypatch):
    url_a, url_b = "https://a.test/1", "https://b.test/2"
    img_a, img_b = "https://img.test/logo.png", "https://img.test/photo.png"
    payloads = {img_a: image_bytes(800, 450, (255, 0, 0)), img_b: image_bytes(800, 450, (0, 128, 255))}
    monkeypatch.setattr(images, "fetch_image", fake_image_factory(payloads, []))
    jev = _FakeJev([
        {"quality": "logo_or_banner", "probs": {"logo_or_banner": 0.95, "editorial_photo": 0.05}},
        {"quality": "editorial_photo", "probs": {"editorial_photo": 0.92, "logo_or_banner": 0.08}},
    ])
    row = {
        "title": "Market Rally",
        "sources": [
            {"name": "Logo Press", "url": url_a, "title": "Story A", "zh": False},
            {"name": "Photo Press", "url": url_b, "title": "Story B", "zh": False},
        ],
    }

    stats = images.attach([row], {url_a: img_a, url_b: img_b}, tmp_path / "out", jev=jev)

    assert stats["img_ok"] == 1
    assert stats["img_rejected"] == 1
    assert row["img"]["credit"] == "Photo Press"
    assert len(jev.calls) == 2
    assert jev.calls[0][1] == "Market Rally"
    assert images._read_cache(url_a) == {"none": True, "reason": "logo_or_banner"}


def test_jev_accepts_uncertain_logo_below_threshold_and_supports_decide_format(tmp_path, cache_dir, monkeypatch):
    rss_url = "https://img.test/maybe.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes()}, []))
    jev = _FakeJev(
        [{"photo_quality": {"choice": "logo_or_banner", "probabilities": {"logo_or_banner": 0.60, "editorial_photo": 0.40}}}],
        use_decide=True,
    )
    row = story()

    stats = images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out", jev=jev)

    assert stats["img_ok"] == 1
    assert "img_rejected" not in stats
    assert "img" in row
    assert len(jev.calls) == 1
    content, schema, task = jev.calls[0]
    assert task == "img-screen"
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "photo_quality" in schema


def test_jev_failure_fails_open(tmp_path, cache_dir, monkeypatch):
    rss_url = "https://img.test/ok.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({rss_url: image_bytes()}, []))
    jev = _FakeJev(error=RuntimeError("openrouter 503"))
    row = story()

    stats = images.attach([row], {"https://a.test/story": rss_url}, tmp_path / "out", jev=jev)

    assert stats["img_ok"] == 1
    assert "img_rejected" not in stats
    assert "img" in row
    assert len(jev.calls) == 1


def test_cached_accepted_and_rejected_urls_do_not_reinvoke_jev(tmp_path, cache_dir, monkeypatch):
    url_ok, url_rej = "https://a.test/ok", "https://a.test/rej"
    img_ok, img_rej = "https://img.test/ok.png", "https://img.test/rej.png"
    monkeypatch.setattr(images, "fetch_image", fake_image_factory({img_ok: image_bytes(), img_rej: image_bytes(900, 500)}, []))
    out = tmp_path / "out"
    jev = _FakeJev([
        {"quality": "editorial_photo", "probs": {"editorial_photo": 0.99}},
        {"quality": "broken_or_cluttered", "probs": {"broken_or_cluttered": 0.85}},
    ])

    first_ok, first_rej = story(url_ok), story(url_rej)
    stats1 = images.attach([first_ok, first_rej], {url_ok: img_ok, url_rej: img_rej}, out, jev=jev)
    assert stats1["img_ok"] == 1
    assert stats1["img_rejected"] == 1
    assert len(jev.calls) == 2

    second_ok, second_rej = story(url_ok), story(url_rej)
    stats2 = images.attach([second_ok, second_rej], {url_ok: img_ok, url_rej: img_rej}, out, jev=jev)
    assert stats2["img_ok"] == 1
    assert stats2["img_cache"] == 1
    assert "img_rejected" not in stats2
    assert "img" in second_ok and "img" not in second_rej
    assert len(jev.calls) == 2
