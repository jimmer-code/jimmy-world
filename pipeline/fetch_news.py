"""原型第一步：从 WorldMonitor 的新闻源清单里按地区挑源，抓最近 36 小时的标题。

用法: python fetch_news.py <news-catalog.json> <out.json>
"""
import json, sys, re, html, time, concurrent.futures as cf
import urllib.request, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta

PER_CATEGORY = {  # 每个类别挑前 N 个源（按 WorldMonitor 自己的排序）
    "politics": 11, "us": 8, "europe": 14, "asia": 14, "middleeast": 10, "africa": 10,
    "latam": 10, "intel": 6, "thinktanks": 4, "finance": 6, "markets": 4, "tech": 6,
    "ai": 4, "science": 5, "energy": 5, "crisis": 4, "supply-chain": 4, "centralbanks": 3,
}
CUTOFF = datetime.now(timezone.utc) - timedelta(hours=36)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131 Safari/537.36"


def pick(catalog):
    by_cat = {}
    for f in catalog["feeds"]:
        for p in f.get("placements", []):
            if p["edition"] == "full" and p["category"] in PER_CATEGORY:
                by_cat.setdefault(p["category"], []).append((p.get("serverOrder", 999), f))
    out, seen = [], set()
    for cat, items in by_cat.items():
        for _, f in sorted(items, key=lambda x: x[0])[: PER_CATEGORY[cat]]:
            if f["url"] not in seen and f["url"].startswith("http"):
                seen.add(f["url"])
                out.append({"name": f["name"], "url": f["url"], "cat": cat})
    return out


def clean(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def fetch(feed):
    try:
        req = urllib.request.Request(feed["url"], headers={"User-Agent": UA})
        raw = urllib.request.urlopen(req, timeout=20).read()
        root = ET.fromstring(raw)
    except Exception as e:
        return feed, [], type(e).__name__
    items = []
    strip = lambda t: t.split("}")[-1]
    for el in root.iter():
        if strip(el.tag) not in ("item", "entry"):
            continue
        d = {strip(c.tag): c for c in el}
        title = clean(d["title"].text if "title" in d else "")
        link = ""
        if "link" in d:
            link = d["link"].text or d["link"].get("href", "")
        summ = ""
        for k in ("description", "summary", "content"):
            if k in d and d[k].text:
                summ = clean(d[k].text)[:400]
                break
        date = None
        for k in ("pubDate", "published", "updated", "date"):
            if k in d:
                date = parse_date(d[k].text)
                if date:
                    break
        if not title or (date and date < CUTOFF):
            continue
        items.append({"title": title, "summary": summ, "link": (link or "").strip(),
                      "source": feed["name"], "cat": feed["cat"],
                      "time": date.isoformat() if date else None})
    return feed, items[:25], None


def main():
    catalog = json.load(open(sys.argv[1]))
    feeds = pick(catalog)
    t0, ok, bad, all_items = time.time(), 0, [], []
    with cf.ThreadPoolExecutor(24) as ex:
        for feed, items, err in ex.map(fetch, feeds):
            if err or not items:
                bad.append(f"{feed['name']}({err or 'empty'})")
            else:
                ok += 1
                all_items += items
    # 按标题去重
    seen, uniq = set(), []
    for it in all_items:
        k = it["title"].lower()[:80]
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    json.dump(uniq, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
    print(f"feeds {len(feeds)} ok {ok} items {len(uniq)} in {time.time()-t0:.0f}s")
    print("failed:", ", ".join(bad[:40]))


if __name__ == "__main__":
    main()
