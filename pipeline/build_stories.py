"""原型第三步：用 Magpie 把几千条标题归并成「今天世界上的 N 件事」，配中文说明、地点和事件之间的关联。

用法: python build_stories.py data/news.json data/acity.json data/layers.json data/stories.json
"""
import json, sys, re, time, concurrent.futures as cf, urllib.request, urllib.error
from pathlib import Path

BASE = "http://100.75.5.101:3425/v1/chat/completions"
KEY = (Path.home() / ".config/magpie-client/opencode.key").read_text().strip()
MODELS = ["opencode-go/deepseek-v4.1-flash", "opencode-go/glm-5.3-flash"]  # 付费模型
NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
CACHE = Path("data/llm-cache")
CACHE.mkdir(parents=True, exist_ok=True)


def llm(system, user, tag, max_tokens=32000):
    cache = CACHE / f"{tag}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    last = None
    for model in MODELS:
        for attempt in range(4):
            try:
                body = json.dumps({"model": model, "temperature": 0.3, "max_tokens": max_tokens,
                                   "response_format": {"type": "json_object"},
                                   "messages": [{"role": "system", "content": system},
                                                {"role": "user", "content": user}]}).encode()
                req = urllib.request.Request(BASE, body, {"Authorization": f"Bearer {KEY}",
                                                          "Content-Type": "application/json"})
                txt = json.loads(NOPROXY.open(req, timeout=300).read())["choices"][0]["message"]["content"]
                if not txt:
                    raise ValueError("empty content (likely moderated)")
                txt = re.sub(r"^```(json)?|```$", "", txt.strip()).strip()
                data = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
                cache.write_text(json.dumps(data, ensure_ascii=False))
                return data
            except urllib.error.HTTPError as e:
                last = f"{model}: HTTP {e.code}"
                print("  retry", tag, last, flush=True)
                if e.code != 429:
                    break
                time.sleep(20 * (attempt + 1))
            except Exception as e:
                last = f"{model}: {type(e).__name__} {e}"
                print("  next model", tag, last[:160], flush=True)
                break
    raise RuntimeError(last)


# ---------- A. 每批标题 → 事件候选 ----------
SYS_A = """你是国际新闻编辑。给你一批编号的新闻标题（多语种），把讲同一件事的标题合并成「事件」。
只保留对普通人理解今天世界有意义的事：战争冲突、外交、选举与政局、重大经济与市场、科技与AI、灾害事故、重大社会事件、科学突破。
去掉：体育比分、娱乐八卦、地方小事、评论软文、广告、重复的直播贴。
输出 JSON：{"events":[{"e":"一句中文概括这件事(30字内)","ids":[标题编号],"imp":重要性1-10,"where":"最主要发生地 城市,国家（中文）"}]}"""

# ---------- B. 全局合并 + 挑选 ----------
SYS_B = """你是一家面向普通家庭的「今日世界」地图的总编辑。给你今天各地的候选事件（编号 + 概括 + 重要性 + 地点）。
任务：1) 把讲同一件事的候选合并；2) 选出今天最值得看的 45-55 件事，覆盖各大洲（亚洲、欧洲、中东、非洲、美洲、大洋洲都要有），
中国相关的、和普通中国家庭生活有关的（物价、汇率、出行、科技产品）适当优先；3) 每件给最终重要性 1-10。
输出 JSON：{"stories":[{"ids":[候选编号],"imp":重要性}]}，按重要性从高到低。"""

# ---------- C. 每件事 → 中文卡片 ----------
SYS_C = """你为一个家庭用的「今日世界」地图写事件卡片，读者是不看英文新闻的普通中国家人（父母、伴侣）。
每个事件给你相关的原始标题和摘要。写：
- title：中文标题，16字以内，像人说话，不要标题党
- brief：2-3句大白话讲清楚发生了什么、为什么重要，不用术语；必要的背景一句话带过
- why：一句话「跟我们有什么关系」，没有直接关系就写对世界格局的影响，不要硬扯
- cat：conflict(冲突战争) politics(政治外交) economy(经济市场) tech(科技AI) disaster(灾害事故) society(社会民生) science(科学健康) 之一
- place：中文地点「城市, 国家」；lat/lng：该地点经纬度（小数）；iso3：国家 ISO3 代码
- thread：如果属于一条持续很久的大新闻（如「俄乌战争」「中东冲突」「中美关系」「AI竞赛」），写这条主线的中文名，否则空字符串
只根据给的材料写，材料里没有的事实不要编。
输出 JSON：{"cards":[{"id":事件编号,"title":"","brief":"","why":"","cat":"","place":"","lat":0,"lng":0,"iso3":"","thread":""}]}"""

# ---------- D. 关联 + 今日一句话 ----------
SYS_D = """你是「今日世界」地图的总编辑。给你今天的事件卡片（编号、标题、简介、地点）和几项世界数据。
1) links：找出 20-35 对真正有因果或同一主线关系的事件（例如一国的制裁影响另一国的能源、同一场战争在两地的进展、一家公司的动作牵动两个市场）。
   只连真有关系的，不要因为都是「经济」就连。reason 是一句中文说明它们怎么连在一起（20字内）。
2) headline：用 40-60 字写「今天的世界」一句话总述，像跟家人说话。
3) threads：今天最主要的 3-5 条主线，每条：name（中文，8字内）、ids（相关事件编号）、note（一句话这条线今天走到哪了）。
4) data_notes：对给你的数据各写一句给普通人看的解读（key 用数据名），没什么特别就写平常。
输出 JSON：{"headline":"","links":[{"a":编号,"b":编号,"reason":""}],"threads":[{"name":"","ids":[],"note":""}],"data_notes":{"数据名":"一句话"}}"""


def main():
    news = json.load(open(sys.argv[1]))
    acity = [x for x in json.load(open(sys.argv[2])) if x["dt"].startswith(("今天", "昨天"))]
    layers = json.load(open(sys.argv[3]))
    items = [{"t": n["title"], "s": n["summary"][:300], "src": n["source"], "link": n["link"]} for n in news]
    items += [{"t": a["t"], "s": a["d"][:300], "src": a["s"] + "(中文全文)",
               "link": "https://news.acity.me" + a["u"], "zh": True} for a in acity]
    print("headlines", len(items))

    # A
    B = 110
    batches = [list(range(i, min(i + B, len(items)))) for i in range(0, len(items), B)]

    def run_a(bi, idx=None, tag=None):
        idx = idx or batches[bi]
        tag = tag or f"A-{bi}"
        lines = "\n".join(f"{i}. [{items[i]['src']}] {items[i]['t']}" for i in idx)
        try:
            return llm(SYS_A, lines, tag)["events"]
        except RuntimeError:
            if len(idx) <= 14:
                print("  skip", tag, len(idx), "headlines", flush=True)
                return []
            h = len(idx) // 2
            return run_a(bi, idx[:h], tag + "a") + run_a(bi, idx[h:], tag + "b")

    cands = []
    with cf.ThreadPoolExecutor(4) as ex:
        for evs in ex.map(run_a, range(len(batches))):
            for e in evs:
                e["ids"] = [i for i in e.get("ids", []) if isinstance(i, int) and 0 <= i < len(items)]
                if e["ids"]:
                    cands.append(e)
    print("candidates", len(cands))

    # B
    lines = "\n".join(f"{k}. ({c.get('imp', 5)}) {c['e']} @ {c.get('where', '')}" for k, c in enumerate(cands))
    picked = [{"ids": [k], "imp": c.get("imp", 5)} for k, c in sorted(enumerate(cands), key=lambda x: -x[1].get("imp", 5))[:55]]  # 原型：直接按重要性取前 55
    stories = []
    for s in picked:
        ids = sorted({i for k in s["ids"] if isinstance(k, int) and k < len(cands) for i in cands[k]["ids"]})
        if ids:
            stories.append({"imp": s.get("imp", 5), "items": ids, "cand": s["ids"]})
    print("stories", len(stories))

    # C
    def run_c(chunk_i):
        chunk = list(range(chunk_i, min(chunk_i + 8, len(stories))))
        parts = []
        for sid in chunk:
            srcs = "\n".join(f"  - [{items[i]['src']}] {items[i]['t']} :: {items[i]['s'][:220]}"
                             for i in stories[sid]["items"][:8])
            parts.append(f"事件 {sid}（参考概括：{cands[stories[sid]['cand'][0]]['e']}）\n{srcs}")
        return llm(SYS_C, "\n\n".join(parts), f"C-{chunk_i}")["cards"]

    cards = {}
    with cf.ThreadPoolExecutor(4) as ex:
        for cs in ex.map(run_c, range(0, len(stories), 8)):
            for c in cs:
                if isinstance(c.get("id"), int) and c["id"] < len(stories):
                    cards[c["id"]] = c
    out_stories = []
    for sid, s in enumerate(stories):
        c = cards.get(sid)
        if not c or not isinstance(c.get("lat"), (int, float)):
            continue
        srcs, seen = [], set()
        for i in s["items"]:
            it = items[i]
            if it["src"] in seen:
                continue
            seen.add(it["src"])
            srcs.append({"src": it["src"], "title": it["t"], "link": it["link"], "zh": it.get("zh", False)})
        out_stories.append({"id": sid, "imp": s["imp"], **{k: c.get(k, "") for k in
                            ("title", "brief", "why", "cat", "place", "lat", "lng", "iso3", "thread")},
                            "sources": srcs[:6], "n": len(s["items"])})
    print("cards", len(out_stories))

    # D
    lines = "\n".join(f"{s['id']}. {s['title']}｜{s['brief']}｜{s['place']}" for s in out_stories)
    cp = sorted(layers["chokepoints"] or [], key=lambda c: -abs(c["week"] - c["base"]) / max(c["base"], 1))[:5]
    data = {
        "航运咽喉": [f"{c['name']} 近7天日均{c['week']}艘，前4周{c['base']}艘" for c in cp],
        "国债收益率": {k: {t: y for t, _, y in v["curve"]} for k, v in (layers["yields"] or {}).items()},
        "汇率一周变化(本币兑美元,%)": layers["fx"]["change"] if layers["fx"] else {},
        "地震": [f"M{q['mag']} {q['place']}" for q in sorted(layers["quakes"] or [], key=lambda q: -q["mag"])[:5]],
    }
    meta = llm(SYS_D, lines + "\n\n数据：\n" + json.dumps(data, ensure_ascii=False), "D")
    ids = {s["id"] for s in out_stories}
    meta["links"] = [l for l in meta.get("links", []) if l.get("a") in ids and l.get("b") in ids and l["a"] != l["b"]]
    print("links", len(meta["links"]), "threads", len(meta.get("threads", [])))
    json.dump({"stories": out_stories, **meta}, open(sys.argv[4], "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
