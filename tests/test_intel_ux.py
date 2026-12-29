"""Playwright against web/. JWORLD_DATA may point to a second, real multi-edition data directory."""
import json
import os
from base64 import b64decode
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SCREENSHOTS = ROOT / "docs/screenshots/intel-ux-v1"
BRIEF_SHOTS = ROOT / "docs/screenshots/r2-brief-poster"
EXTRA = os.environ.get("JWORLD_DATA")
SIZES = [(1440, 900), (768, 1024), (390, 844)]


@pytest.fixture(scope="module", params=[WEB / "data"] + ([Path(EXTRA)] if EXTRA else []),
                ids=lambda path: "repo" if path == WEB / "data" else "snapshot")
def site(request):
    data = request.param.resolve()

    class Server(ThreadingHTTPServer):
        request_queue_size = 64

    class Static(SimpleHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def translate_path(self, path):
            relative = Path(super().translate_path(path)).relative_to(WEB)
            if relative.parts[:1] == ("data",):
                source = data.joinpath(*relative.parts[1:])
                if source.is_file():
                    return str(source)
            return str(WEB / relative)

        def log_message(self, *args):
            pass

    def handler(*args):
        return Static(*args, directory=str(WEB))

    with Server(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/", data
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        yield chromium
        chromium.close()


def layout(page):
    widths = page.evaluate("""() => [document.documentElement.scrollWidth, document.body.scrollWidth,
                              document.documentElement.clientWidth]""")
    assert max(widths) == widths[-1], widths


@pytest.fixture(params=SIZES, ids=lambda size: "%dx%d" % size)
def page(browser, site, request):
    url, data = site
    width, height = request.param
    tab = browser.new_page(viewport={"width": width, "height": height}, color_scheme="light",
                           has_touch=width < 1000, is_mobile=width < 1000, device_scale_factor=1)
    errors = []
    tab.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    tab.on("pageerror", lambda error: errors.append(str(error)))
    tab.on("response", lambda response: errors.append(response.url) if response.status >= 400 else None)
    tab.on("requestfailed", lambda req: errors.append((req.url, req.failure)))
    tab.route("https://analytics.kangupiao.cn/**", lambda route: route.fulfill(status=204))
    tab.set_default_timeout(5000)
    try:
        with tab.expect_response(url + "data/latest.json") as response:
            tab.goto(url)
        assert response.value.body() == (data / "latest.json").read_bytes()
        tab.wait_for_selector("html.ready #globe canvas")
        tab.wait_for_load_state("networkidle")
        layout(tab)
        yield tab
        layout(tab)
    finally:
        tab.close()
        assert not errors, errors


def capture(page, name):
    layout(page)
    if os.environ.get("JWORLD_SHOTS"):
        page.mouse.move(0, 0)
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(400)
        SCREENSHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=SCREENSHOTS / f"{name}.png")


def settle(page):
    page.evaluate("""() => new Promise(resolve => {
        let last, stable = 0;
        function frame() {
            stable = last === scrollY ? stable + 1 : 0;
            last = scrollY;
            if (stable >= 5) resolve();
            else requestAnimationFrame(frame);
        }
        requestAnimationFrame(frame);
    })""")
    layout(page)


def search(page, term, shortcut="Control+k"):
    page.keyboard.press(shortcut)
    entry = page.locator("#searchInput")
    expect(entry).to_be_focused()
    entry.fill(term)
    layout(page)
    return page.locator('#searchResults [aria-selected="true"]')


def test_search_and_story(page, site):
    data = json.loads((site[1] / "latest.json").read_text())
    width = page.viewport_size["width"]
    if site[1] == WEB / "data":
        capture(page, {1440: "desktop-light", 768: "tablet", 390: "mobile"}[width])
    page.locator("#themeBtn").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    selected = search(page, "美国", "Meta+k")
    expect(selected).to_have_id("searchHit-0")
    if site[1] != WEB / "data" and width == 1440:
        capture(page, "desktop-search-dark")
    page.keyboard.press("ArrowDown")
    expect(selected).to_have_id("searchHit-1")
    page.keyboard.press("ArrowUp")
    expect(selected).to_have_id("searchHit-0")
    page.locator("#searchInput").fill("无匹配-zzzzzz")
    expect(page.locator("[data-hit]")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#searchDlg")).to_be_hidden()
    page.locator("#themeBtn").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    story = data["stories"][0]
    page.locator("#searchBtn").click()
    for term, count in [("要闻", len(data["stories"])), ("主线", len(data["threads"])),
                        ("航运", len(data["data"]["chokepoints"])), ("地震", len(data["data"]["quakes"]))]:
        page.locator("#searchInput").fill(term)
        expect(page.locator("#searchResults [role=option] > span").get_by_text(term, exact=True)).to_have_count(count)
    page.locator("#searchInput").fill(story["title"])
    expect(selected.locator("b")).to_have_text(story["title"])
    page.keyboard.press("Enter")
    row = page.locator('#grid .flash').filter(has=page.locator(f'[data-story="{story["id"]}"]'))
    expect(row).to_be_visible()
    expect(page.locator("#mapFocus")).to_contain_text(story["title"])
    settle(page)
    expect(page.locator(f'#grid [data-story="{story["id"]}"]')).to_be_in_viewport()
    page.locator("#toast button").click()
    settle(page)
    expect(page.locator("#mapFocus")).to_be_in_viewport()
    page.locator("#mapFocus [data-show-story]").click()
    expect(row).to_be_visible()
    settle(page)
    page.locator(f'#grid [data-story="{story["id"]}"]').click()
    expect(page.locator("#detailTitle")).to_have_text(story["title"])
    page.keyboard.press("Control+k")
    expect(page.locator("#searchInput")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#detailTitle")).to_have_text(story["title"])
    page.locator("#detail [data-locate]").click()
    expect(page.locator("#detail")).to_be_hidden()
    settle(page)
    expect(page.locator("#mapFocus")).to_be_in_viewport()


def test_threads(page, site):
    edition = json.loads((site[1] / "latest.json").read_text())
    thread = edition["threads"][1]
    panel = page.locator("#th-" + thread["id"])
    expect(page.locator(".thread[open]")).to_have_count(0)
    panel.locator("summary").click()
    expect(panel.locator(".th-node")).to_have_count(1 + len(thread["history"]))
    expect(panel.locator(".th-current")).to_contain_text(thread["note"])
    if thread["history"]:
        expect(panel.locator(".th-node").nth(1)).to_contain_text(thread["history"][0]["note"])
    else:
        expect(panel.locator(".th-missing")).to_be_visible()
    page.locator("#threads").evaluate("el => el.scrollIntoView()")
    settle(page)
    width = page.viewport_size["width"]
    if site[1] != WEB / "data" and width != 768:
        capture(page, "desktop-timeline" if width == 1440 else "mobile-timeline")
    pin = panel.locator("[data-locate]").first
    story_id = int(pin.get_attribute("data-locate"))
    title = next(s["title"] for s in edition["stories"] if s["id"] == story_id)
    pin.click()
    settle(page)
    expect(page.locator("#mapFocus")).to_be_in_viewport()
    expect(page.locator("#mapFocus")).to_contain_text(title)
    page.locator("#mapFocus [data-related]").click()
    settle(page)
    expect(page.locator("#grid [data-story]")).to_have_count(len(thread["story_ids"]))
    expect(page.locator("#filters .chip-clear")).to_contain_text(thread["name"])
    page.locator("#filters .chip-clear").click()
    expect(page.locator("#grid [data-story]")).to_have_count(len(edition["stories"]))
    panel.locator("summary").click()
    expect(page.locator(".thread[open]")).to_have_count(0)
    hit = search(page, thread["name"])
    expect(hit.locator("b")).to_have_text(thread["name"])
    page.keyboard.press("Enter")
    expect(page.locator(".thread[open].flash")).to_have_count(1)
    settle(page)
    expect(panel.locator("summary")).to_be_in_viewport()
    panel.locator("[data-related]").click()
    expect(page.locator("#grid [data-story]")).to_have_count(len(thread["story_ids"]))


def pick_center(page, expected):
    canvas = page.locator("#globe canvas")
    bounds = canvas.bounding_box()
    point = {"x": bounds["width"] / 2, "y": bounds["height"] / 2}
    old = page.locator("#mapFocus strong").element_handle()
    if page.viewport_size["width"] < 1000:
        canvas.tap(position=point)
    else:
        canvas.click(position=point)
    page.wait_for_function("el => !el.isConnected", arg=old)
    expect(page.locator("#mapFocus")).to_contain_text(expected)


def test_globe_roundtrip(page, site):
    page.locator("#topList [data-locate]").first.click()
    settle(page)
    page.wait_for_timeout(1100)
    title = page.locator("#topList .top-t").first.inner_text()
    expect(page.locator("#mapFocus")).to_contain_text(title)
    expect(page.locator("#topList [data-locate]").first).to_have_attribute("aria-current", "location")
    width = page.viewport_size["width"]
    if site[1] == WEB / "data" and width != 768:
        capture(page, "desktop-focus" if width == 1440 else "mobile-focus")
    pick_center(page, title)
    page.emulate_media(reduced_motion="reduce")
    for flat in [False, True]:
        if flat:
            page.locator("#viewBtn").click()
            expect(page.locator("#viewBtn")).to_have_attribute("aria-label", "切换 3D 地球")
            settle(page)
            pick_center(page, title)
        for kind, mode, query in [("choke", "ships", "苏伊士运河"), ("quake", "quakes", "地震")]:
            hit = search(page, query)
            if kind == "quake":
                hit = page.locator("#searchResults [role=option]").filter(
                    has=page.locator("span", has_text="地震")).first
            hit.click()
            expect(page.locator(f'#modes [data-mode="{mode}"]')).to_have_attribute("aria-selected", "true")
            settle(page)
            name = page.locator("#mapFocus strong").inner_text()
            pick_center(page, name)
            page.locator("#mapFocus [data-jump]").click()
            row = page.locator(f"[data-{kind}].flash")
            expect(row).to_contain_text(name)
            settle(page)
            expect(row).to_be_in_viewport()
            row.click()
            settle(page)
            expect(page.locator("#mapFocus")).to_be_in_viewport()
            expect(page.locator("#mapFocus strong")).to_have_text(name)
            page.locator("#mapFocus [data-zoom=reset]").click()
            expect(page.locator("#mapFocus")).to_be_hidden()
            expect(page.locator("#legend")).to_be_visible()
            expect(page.locator('#planet [aria-current="location"]')).to_have_count(0)
        if not flat:
            page.locator("#topList [data-locate]").first.click()
            settle(page)

    # Pick a point in the contiguous US on a reset Natural Earth map, clear of news labels.
    if site[1] != WEB / "data":
        page.locator('#modes [data-mode="stocks"]').click()
    settle(page)
    canvas = page.locator("#globe canvas")
    point = canvas.evaluate("""el => {
      const {width, height} = el.getBoundingClientRect();
      const project = d3.geoProjectionMutator(() => d3.geoNaturalEarth1Raw)()
        .scale(Math.min(width / 5.6, height / 2.9)).translate([width / 2, height / 2]).rotate([-105, 0]);
      const [x,y] = project([-100, 39]);
      return {x, y};
    }""")
    canvas.click(position=point)
    expect(page.locator("#mapFocus strong")).to_have_text("美国")
    if site[1] != WEB / "data":
        page.locator("#mapFocus [data-jump]").click()
        expect(page.locator("#paneUS.flash")).to_be_in_viewport()
    page.locator("#mapFocus [data-filter]").click()
    settle(page)
    expect(page.locator("#filters .chip-clear")).to_contain_text("美国")
    edition = json.loads((site[1] / "latest.json").read_text())
    expected = sum(s["iso3"] == "USA" for s in edition["stories"])
    expect(page.locator("#grid [data-story]")).to_have_count(expected)
    page.locator(".g-ctrl [data-zoom=reset]").click()
    expect(page.locator("#mapFocus")).to_be_hidden()
    expect(page.locator("#grid [data-story]")).to_have_count(len(edition["stories"]))


def test_market_macro_and_editions(page, site):
    data = site[1]
    edition = json.loads((data / "latest.json").read_text())
    index = json.loads((data / "index.json").read_text())
    page.emulate_media(reduced_motion="reduce")
    page.locator('[data-lens="china"]').click()
    expect(page.locator('[data-lens="china"]')).to_have_attribute("aria-selected", "true")
    expect(page.locator("#headline")).to_have_text(edition.get("headline_china") or edition["headline"])
    page.locator('[data-lens="world"]').click()
    expect(page.locator("#headline")).to_have_text(edition["headline"])
    page.locator('#filters [data-filter="tech"]').click()
    expect(page.locator("#grid [data-story]")).to_have_count(sum(s["cat"] == "tech" for s in edition["stories"]))
    page.locator('#filters [data-filter="all"]').click()
    checks = [("USDCNY", '#paneFX [data-code="CNY"][data-base="USD"]'), ("美债", "#paneYC .c-us")]
    if "markets" in edition["data"]:
        fuzzy = search(page, "纳达克")
        expect(fuzzy).to_contain_text("纳斯达克")
        page.keyboard.press("Escape")
        checks.extend([("上证指数", "#paneA .ix"), ("标普500", "#paneUS .ix"),
                       ("黄金", "#paneCom li"), ("恒生指数", "#paneG li"),
                       ("CPI", "#paneMac .mac"), ("美联储利率", "#paneFed .fed-now")])
        if page.locator("#paneCal .cal-i").count():
            checks.append((page.locator("#paneCal .cal-i").first.get_attribute("data-label"), "#paneCal .cal-i"))
    for query, selector in checks:
        result = search(page, query)
        expect(result).to_be_visible()
        page.keyboard.press("Enter")
        target = page.locator(selector + ".flash")
        expect(target).to_have_count(1)
        settle(page)
        expect(target).to_be_in_viewport()
    if data != WEB / "data":
        expect(page.locator("#tickerBox")).to_have_class("ticker loop")
        page.locator('[data-tk="play"]').click()
        expect(page.locator('[data-tk="play"]')).to_have_attribute("aria-pressed", "false")
        if page.viewport_size["width"] == 1440:
            before = page.locator(".tk-vp").evaluate("el => el.scrollLeft")
            page.locator('[data-tk="next"]').click()
            page.wait_for_function("before => document.querySelector('.tk-vp').scrollLeft !== before", arg=before)
    page.locator("#ticker .tk").first.click()
    expect(page.locator("#markets .flash").first).to_be_visible()
    page.locator("#edPick").click()
    expect(page.locator("#archiveDlg")).to_be_visible()
    if len(index) > 1:
        previous_id = index[1]["id"]
        previous = json.loads((data / "editions" / (previous_id + ".json")).read_text())
        page.locator(f'[data-edition="{previous_id}"]').click()
        expect(page.locator("#archivedBar")).to_be_visible()
        expect(page.locator("#headline")).to_have_text(previous["headline"])
        expect(page.locator("#livePill")).to_be_hidden()
        expect(page.locator("#mapFocus")).to_be_hidden()
        result = search(page, previous["stories"][0]["title"])
        expect(result.locator("b")).to_have_text(previous["stories"][0]["title"])
        page.keyboard.press("Escape")
        page.locator("#edNext").click()
        expect(page.locator("#headline")).to_have_text(edition["headline"])
        page.locator("#edPrev").click()
        expect(page.locator("#archivedBar")).to_be_visible()
        page.locator("#toLatest").click()
        expect(page.locator("#archivedBar")).to_be_hidden()
    else:
        expect(page.locator("#edPrev")).to_be_disabled()
        expect(page.locator("#edNext")).to_be_disabled()
        page.locator("[data-edition]").click()
    page.locator("#shareBtn").click()
    expect(page.locator("#posterImg")).to_be_visible()
    page.keyboard.press("Escape")
    page.locator("#changelogBtn" if page.viewport_size["width"] > 720 else "#changelogBtn2").click()
    expect(page.locator("#changelogDlg")).to_be_visible()
    page.keyboard.press("Escape")
    if data != WEB / "data":
        page.locator("#grid .card-img [data-story]").first.click()
        page.locator("#detail .d-img").click()
        expect(page.locator("#lightDlg img")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#detail")).to_be_visible()
        page.keyboard.press("Escape")
    page.locator("#topList [data-story]").first.click()
    expect(page.locator("#detail")).to_be_visible()
    page.keyboard.press("j")
    expect(page.locator("#detail .d-pos")).to_contain_text("2 /")
    page.keyboard.press("k")
    expect(page.locator("#detail .d-pos")).to_contain_text("1 /")
    page.keyboard.press("Escape")
    expect(page.locator("#detail")).to_be_hidden()


def test_share_poster(page, site):
    from PIL import Image, ImageStat

    edition = json.loads((site[1] / "latest.json").read_text())
    width = page.viewport_size["width"]
    shots = os.environ.get("JWORLD_R2_SHOTS") == "1" and site[1] != WEB / "data"
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    for theme, lens in [("light", "world"), ("dark", "china")]:
        headline = edition["headline"]
        if lens == "china":
            page.locator("#themeBtn").click()
            page.locator('[data-lens="china"]').click()
            headline = edition.get("headline_china") or headline
        expect(page.locator(f'[data-lens="{lens}"]')).to_have_attribute("aria-selected", "true")
        expect(page.locator("#headline")).to_have_text(headline)
        page.locator("#shareBtn").click()
        preview = page.locator("#posterImg")
        expect(preview).to_be_visible()
        expect(preview).to_have_js_property("naturalWidth", 1080)
        description = preview.get_attribute("alt")
        assert headline in description
        for title in page.locator("#topList .top-t").all_text_contents():
            assert title in description
        if "markets" in edition["data"]:
            for name in ("上证指数", "标普500", "美元/人民币", "黄金", "布伦特原油"):
                assert name in description
        assert page.locator("#shareDlg, .share-b").evaluate_all("els => els.every(el => el.scrollWidth <= el.clientWidth)")
        layout(page)
        if shots and width == 390 and theme == "light":
            page.screenshot(path=BRIEF_SHOTS / "mobile-share.png", animations="disabled")
        page.locator("#copyLink").click()
        expect(page.locator("#shareNote")).to_have_text("链接已复制")
        assert page.evaluate("navigator.clipboard.readText()") == site[0]
        with page.expect_download() as download:
            page.locator("#posterDl").click()
        path = download.value.path()
        assert path.read_bytes() == b64decode(preview.get_attribute("src").split(",", 1)[1])
        with Image.open(path) as poster:
            assert poster.format == "PNG" and poster.width == 1080
            stats = ImageStat.Stat(poster.convert("L"))
            assert stats.stddev[0] > 5
            assert (stats.mean[0] > 128) == (theme == "light")
        if shots and width == 1440:
            download.value.save_as(BRIEF_SHOTS / f"poster-{theme}-{lens}.png")
        page.keyboard.press("Escape")
        expect(page.locator("#shareDlg")).to_be_hidden()


def test_edition_diff(page, site):
    data = site[1]
    index = json.loads((data / "index.json").read_text())
    trigger = page.locator("#diffBtn")
    if len(index) == 1:
        expect(trigger).to_be_hidden()
        return

    latest = json.loads((data / "latest.json").read_text())
    previous = json.loads((data / "editions" / (index[1]["id"] + ".json")).read_text())
    current = {s["event_key"] for s in latest["stories"]}
    prior = {s["event_key"] for s in previous["stories"]}
    groups = {
        "new": [s for s in latest["stories"] if s["event_key"] not in prior],
        "up": [s for s in latest["stories"] if s["event_key"] in prior and s["scores"]["heat_trend"] == "up"],
        "out": [s for s in previous["stories"] if s["event_key"] not in current],
    }
    width = page.viewport_size["width"]
    if width == 768:
        page.emulate_media(reduced_motion="reduce")
    with page.expect_response(site[0] + "data/editions/" + previous["id"] + ".json") as response:
        trigger.click()
    assert response.value.json() == previous
    dialog = page.locator("#diffDlg")
    expect(dialog).to_be_visible()
    for kind, stories in groups.items():
        rows = dialog.locator(f'[data-diff="{kind}"] li')
        expect(rows).to_have_count(len(stories))
        assert sorted(rows.locator("b").all_text_contents()) == sorted(s["title"] for s in stories)
        if kind == "out":
            expect(rows.locator("button, a")).to_have_count(0)
        else:
            for story in stories:
                row = rows.filter(has=page.locator(f'button[data-diff-story="{story["id"]}"]'))
                expect(row.locator("b")).to_have_text(story["title"])
    layout(page)
    assert page.locator("#diffDlg, #diffBody").evaluate_all("els => els.every(el => el.scrollWidth <= el.clientWidth)")
    if os.environ.get("JWORLD_R2_SHOTS") == "1" and data != WEB / "data" and width != 768:
        name = "desktop-diff.png" if width == 1440 else "mobile-diff.png"
        page.screenshot(path=BRIEF_SHOTS / name, animations="disabled")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    page.locator('#filters [data-filter="tech"]').click()
    for kind in ("new", "up"):
        if not groups[kind]:
            continue
        trigger.click()
        story_id = min(s["id"] for s in groups[kind])
        dialog.locator(f'[data-diff="{kind}"] button[data-diff-story="{story_id}"]').click()
        expect(dialog).to_be_hidden()
        target = page.locator(f'#grid .flash [data-story="{story_id}"]')
        expect(target).to_be_focused()
        settle(page)
        expect(target).to_be_in_viewport()
