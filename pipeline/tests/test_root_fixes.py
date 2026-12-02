"""2026-11-25-06 版次暴露的 6 类缺陷的回归测试（全部自包含，不读线上产物）。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from jworld import cluster, config, layers, news, stories, validate
from jworld.data_notes import KEYS, build_data_notes
from jworld.geo import Geo

GEO = Geo()
NOW = datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc)   # 北京时间 11-25 06:00
GENERATED = "2026-11-24T22:00:00Z"


def _data() -> dict:
    """仿 2026-11-25-06 的数据层（数值取自当版口径，自造，非线上文件）。"""
    data = {
        "markets": {
            "asof": "2026-11-24T21:50:00Z",
            "indices": [
                {"id": "ndx", "name": "纳斯达克", "price": 23603.2, "change_pct": -2.02, "trade_date": "2026-11-24",
                 "session": "close", "bj_time": "2026-11-25 05:00"},
                {"id": "spx", "name": "标普500", "price": 6612.4, "change_pct": -1.1, "trade_date": "2026-11-24",
                 "session": "close", "bj_time": "2026-11-25 05:00"},
            ],
            "commodities": [
                {"id": "brent", "name": "布伦特原油", "price": 86.53, "change_pct": -0.17, "unit": "美元/桶"},
                {"id": "natgas", "name": "美国天然气 (Henry Hub)", "price": 3.603, "change_pct": 2.27, "unit": "美元/百万英热"},
            ],
            "crypto": [{"id": "btc", "name": "比特币", "price": 61436, "change_pct": 0.76, "unit": "美元"}],
            "dxy": {"name": "美元指数", "price": 104.24, "change_pct": -0.08},
        },
        "fx": {
            "from": "2026-11-17", "to": "2026-11-24", "change": {"GBP": 1.3, "EUR": -0.8},
            "asof": "2026-11-24T21:50:00Z",
            "usd": [{"code": "GBP", "name": "英镑", "rate": 0.7625, "change_pct": -0.48},
                    {"code": "EUR", "name": "欧元", "rate": 0.9121, "change_pct": -0.53},
                    {"code": "CNY", "name": "在岸人民币", "rate": 6.6621, "change_pct": -0.07}],
            "pairs": [{"pair": "EUR/USD", "name": "欧元兑美元", "rate": 1.0959, "change_pct": 0.53},
                      {"pair": "GBP/USD", "name": "英镑兑美元", "rate": 1.3094, "change_pct": 0.48},
                      {"pair": "USD/CNY", "name": "美元兑人民币", "rate": 6.6621, "change_pct": -0.07}],
            "cny": [{"code": "USD", "name": "美元", "per": 1, "rate": 6.6621, "change_pct": -0.07},
                    {"code": "JPY", "name": "日元", "per": 100, "rate": 4.19, "change_pct": 0.12}],
        },
        "yields": {
            "US": {"date": "2026-11-20", "curve": [["3M", 0.25, 4.4], ["2Y", 2, 4.63], ["10Y", 10, 4.92],
                                                   ["20Y", 20, 5.4], ["30Y", 30, 5.31]]},
            "CN": {"date": "2026-11-24", "curve": [["2Y", 2, 1.4], ["10Y", 10, 1.82], ["30Y", 30, 2.05]]},
        },
        "chokepoints": [
            {"name_zh": f"海峡{i}", "week": 10 + i, "base": 10, "asof": "2026-11-15", "lag_days": 9}
            for i in range(7)
        ],
        "quakes": [
            {"mag": 5.1, "place": "x", "place_zh": "斐济群岛附近", "time": "2026-11-24T10:00:00Z"},
            {"mag": 6.4, "place": "y", "place_zh": "瓦努阿图附近", "time": "2026-11-24T03:00:00Z"},
            {"mag": 4.6, "place": "south of the Fiji Islands", "place_zh": None, "time": "2026-11-24T01:00:00Z"},
        ],
        "ashare": {
            "trade_date": "2026-11-24", "session": "closed",
            "indices": [{"id": "sse", "name": "上证指数", "price": 3555.49, "change_pct": 0.47}],
            "turnover_bn": 16550.9, "prev_turnover_bn": 15527.0, "turnover_delta_bn": 1023.9,
            "breadth": {"up": 4306, "down": 780, "flat": None, "limit_up": 151, "limit_down": 7},
            "national_team": {"date": "2026-11-24", "level": "off", "title": "没看到", "p": 0.109,
                              "confirm": {"d": "2026-11-21", "net": 161.0}},
            "leaders": [{"name": n, "change_pct": c} for n, c in (("钴", 4.21), ("锂", 3.1), ("稀土", 2.5), ("煤", 1.0))],
            "laggards": [{"name": "煤炭", "change_pct": -1.85}, {"name": "银行", "change_pct": -0.9}],
        },
        "calendar": {
            "asof": "2026-11-24T21:45:00Z",
            "economic": [
                {"title": "10月核心PCE物价指数环比", "country_zh": "美国", "impact": "high", "status": "released",
                 "actual": "0.4%", "forecast": "0.3%", "surprise_zh": "高于预期", "time_bj": "2026-11-24 21:30"},
                {"title": "初请失业金人数", "country_zh": "美国", "impact": "high", "status": "upcoming",
                 "forecast": "22.1万", "time_bj": "2026-11-25 21:30"},
                {"title": "某低影响数据", "country_zh": "美国", "impact": "low", "status": "upcoming", "time_bj": "2026-11-25 22:00"},
            ],
            "fed_speakers": [{"time_bj": "2026-11-26 02:00", "speaker": "沃勒（美联储理事）", "topic": "美国经济前景"}],
            "earnings": [{"name": "戴尔", "symbol": "DELL", "time_bj": "2026-11-25 05:05", "session_zh": "盘后", "status": "upcoming"}],
        },
    }
    data["derived_facts"] = layers.compute_derived_facts(data)
    return data


# ---------------------------------------------------------------- 1. data_notes 确定性生成
def test_data_notes_deterministic_all_keys_and_no_gate_violations():
    data = _data()
    notes = build_data_notes(data, "am", now=NOW)
    assert set(notes) == set(KEYS)
    assert notes == build_data_notes(data, "am", now=NOW)   # 纯函数，同输入同输出
    facts = validate.fact_view(data)
    for key, text in notes.items():
        assert text, key
        assert validate.find_violations(text, facts) == [], (key, text)


def test_data_notes_fx_only_today_pairs_and_cny():
    notes = build_data_notes(_data(), "am", now=NOW)
    fx = notes["fx"]
    assert "英镑兑美元上涨 0.48% 至 1.3094" in fx and "欧元兑美元上涨 0.53% 至 1.0959" in fx
    assert "100日元合4.19元" in fx
    assert "0.7625" not in fx and "0.9121" not in fx   # 不读 fx.usd 原始倒数
    assert "1.3%" not in fx and "-0.8" not in fx          # 不混 ECB 一周涨跌


def test_data_notes_markets_yields_chokepoints_quakes():
    notes = build_data_notes(_data(), "am", now=NOW)
    assert "纳斯达克下跌 2.02% 至 23603.2 点（北京时间11月25日05:00收盘）" in notes["markets"]
    assert "美国 Henry Hub 天然气" in notes["markets"] and "比特币" in notes["markets"] and "美元指数" in notes["markets"]
    assert "近端未倒挂" in notes["yields"] and "截至11月20日，滞后5天" in notes["yields"]
    assert "中国国债2年1.40%、10年1.82%、30年2.05%（截至11月24日）" in notes["yields"]
    choke = notes["chokepoints"]
    assert "截至11月15日，滞后9天" in choke and choke.count("前4周日均") == 5   # 前 5 条
    assert "海峡6" in choke and "海峡0" not in choke                         # 按偏离幅度排序
    quakes = notes["quakes"]
    assert quakes.index("6.4级 瓦努阿图附近") < quakes.index("5.1级 斐济群岛附近")
    assert "Fiji" not in quakes


def test_data_notes_ashare_and_calendar():
    notes = build_data_notes(_data(), "pm", now=NOW)
    ashare = notes["ashare"]
    assert "A股11月24日收盘" in ashare and "上证指数上涨 0.47%" in ashare
    assert "较上一交易日放量 1024 亿元" in ashare
    assert "上涨4306家、下跌780家，涨停151家、跌停7家" in ashare and "平盘" not in ashare
    assert "钴（+4.21%）、锂（+3.10%）、稀土（+2.50%）" in ashare and "煤（" not in ashare
    assert "国家队今日未见明显进场" in ashare and "11月21日" in ashare and "161" in ashare
    cal = notes["calendar"]
    assert "已公布：美国10月核心PCE物价指数环比0.4%（预期0.3%，高于预期）" in cal
    assert "今晚待公布：11月25日21:30 美国初请失业金人数" in cal and "低影响" not in cal
    assert "沃勒（美联储理事）谈美国经济前景" in cal and "戴尔（11月25日05:05 盘后）" in cal


def test_data_notes_missing_layers_are_empty_strings():
    notes = build_data_notes({}, "am", now=NOW)
    assert notes == {key: "" for key in KEYS}
    partial = build_data_notes({"fx": None, "quakes": [], "yields": {}}, "am", now=NOW)
    assert all(value == "" for value in partial.values())


def test_data_summary_fx_has_no_inverse_or_week_change():
    summary = stories.data_summary(_data())
    assert set(summary["fx"]) == {"asof", "pairs", "cny"}
    dumped = json.dumps(summary["fx"], ensure_ascii=False)
    assert "0.7625" not in dumped and "usd_today" not in dumped and "change_vs_usd_week" not in dumped


def test_sys_d_no_longer_asks_for_data_notes():
    assert "data_notes" not in stories.SYS_D


def test_build_uses_deterministic_data_notes(monkeypatch):
    """LLM 即使在 D 步返回 data_notes，也被忽略；版面 data_notes 只来自确定性生成器。"""
    data = _data()
    captured = {}

    def fake_build_notes(layers_, edition_type="am", now=None):
        captured["edition_type"] = edition_type
        return build_data_notes(layers_, edition_type, now=now)

    monkeypatch.setattr(stories, "build_data_notes", fake_build_notes)
    out = _run_build(monkeypatch, data, d_extra={"data_notes": {"fx": "英镑0.7625，八连跌入熊"}})
    assert captured["edition_type"] == "pm"
    assert out["data_notes"] == build_data_notes(data, "pm", now=datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc))
    assert "0.7625" not in out["data_notes"]["fx"]


# ---------------------------------------------------------------- 2. 时间窗 / 反转旧闻 / D 步时间线
def test_parse_world_feed_cuts_45h_old_items():
    doc = {"items": [
        {"source_name": "彭博", "published_at": "2026-11-24T20:00:00Z", "title_zh": "新鲜事"},
        {"source_name": "彭博", "published_at": "2026-11-23T01:00:00Z", "title_zh": "45小时前的旧闻"},
        {"source_name": "彭博", "published_at": "2026-11-21T22:00:00Z", "title_zh": "72小时前的旧闻"},
    ]}
    assert len(news.parse_world_feed(doc, now=NOW)) == 3          # 不传 max_hours 不截断（兼容）
    kept = news.parse_world_feed(doc, now=NOW, max_hours=config.NEWS_HOURS + config.WORLD_FEED_GRACE_HOURS)
    assert [i["title"] for i in kept] == ["新鲜事"]


def test_fetch_acity_enforces_news_hours(monkeypatch):
    fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {"items": [
        {"source_name": "彭博", "published_at": fresh, "title_zh": "新鲜事"},
        {"source_name": "彭博", "published_at": "2020-01-01T00:00:00Z", "title_zh": "很久以前"},
    ]}

    class Resp:
        def read(self):
            return json.dumps(doc).encode()

    monkeypatch.setattr(news.urllib.request, "urlopen", lambda req, timeout=None: Resp())
    out = news.fetch_acity()
    assert out["feed"] == "world-feed" and [i["title"] for i in out["items"]] == ["新鲜事"]


def test_cluster_marks_reversed_older_cluster_superseded():
    items = [
        {"title": "Nvidia shares plunge, set for eighth straight daily loss", "summary": "Nvidia stock drops", "hours_ago": 40, "source": "A"},
        {"title": "Nvidia shares plunge, set for eighth straight loss on chip fears", "summary": "Nvidia stock drops", "hours_ago": 39, "source": "B"},
        {"title": "Nvidia shares rebound, snap eighth straight daily loss", "summary": "Nvidia stock rallies", "hours_ago": 6, "source": "C"},
        {"title": "Nvidia shares rebound sharply, snap eight-day losing streak", "summary": "Nvidia stock rallies", "hours_ago": 5, "source": "D"},
    ]
    class Vectors:   # 注入向量，不依赖本地 embedding 模型：两组同主题（余弦 0.8），组内近重复
        def embed(self, texts):
            return [[1, 0, 0], [0.99, 0.12, 0], [0.8, 0.6, 0], [0.79, 0.61, 0]]

    out = cluster.cluster_items(items, embedder=Vectors())
    by_member = {i: c for c in out["clusters"] for i in c["ids"]}
    assert by_member[0] is not by_member[2]                 # 方向相反、跨转折点不合簇
    assert by_member[0]["superseded"] is True                # 较旧的「八连跌」被反转
    assert by_member[2]["superseded"] is False               # 较新的「反弹终结八连跌」保留
    # 实体互不重叠的方向冲突簇对（不同主题）不打标记
    other = [{"title": "Oil prices plunge on supply glut", "hours_ago": 40, "source": "A"},
             {"title": "Bitcoin rallies to record high", "hours_ago": 2, "source": "B"}]

    class Two:
        def embed(self, texts):
            return [[1, 0], [0.8, 0.6]]

    assert not any(c["superseded"] for c in cluster.cluster_items(other, embedder=Two())["clusters"])


def test_pick_top_excludes_superseded():
    rows = [{"id": i, "scores": {"importance": 90 - i}, "sources_unique": 3, "thread": None} for i in range(7)]
    rows[0]["_superseded"] = True
    assert 0 not in stories.pick_top(rows)


def test_staleness_decay_uses_published_at_even_when_new():
    rows = [
        {"id": 0, "status": "new", "published_at": "2026-11-23T01:00:00Z", "scores": {"importance": 90.0}},   # 45h
        {"id": 1, "status": "new", "published_at": "2026-11-23T20:00:00Z", "scores": {"importance": 90.0}},   # 26h
        {"id": 2, "status": "new", "published_at": "2026-11-24T20:00:00Z", "scores": {"importance": 90.0}},   # 2h
    ]
    stories.apply_staleness_decay(rows, GENERATED)
    assert [r["scores"]["importance"] for r in rows] == [54.0, 72.0, 90.0]
    stories.apply_staleness_decay(rows, GENERATED)   # 幂等：D 步前后各调一次不重复打折
    assert [r["scores"]["importance"] for r in rows] == [54.0, 72.0, 90.0]
    rows[1]["status"] = "ongoing"
    rows[1]["first_seen"] = "2026-11-22T00:00:00Z"
    stories.apply_staleness_decay(rows, GENERATED)   # 两种衰减取较强一个（0.8 vs 0.8），不叠乘
    assert rows[1]["scores"]["importance"] == 72.0


def test_step_d_payload_carries_rank_bj_time_and_status():
    rows = [
        {"id": 0, "title": "新鲜大事", "brief": "简介", "place": "东京，日本", "published_at": "2026-11-24T20:30:00Z",
         "scores": {"importance": 90}},
        {"id": 1, "title": "两天前的旧走势", "brief": "简介", "place": "纽约，美国", "published_at": "2026-11-23T01:00:00Z",
         "scores": {"importance": 80}, "_superseded": True},
        {"id": 2, "title": "没有时间的事", "brief": "简介", "place": "巴黎，法国", "scores": {"importance": 70}},
    ]

    class DClient:
        payload = ""

        def chat_json(self, system, user, tag=""):
            DClient.payload = user
            return {}

    prev = {"stories": [{"id": 3, "title": "新鲜大事"}]}
    stories.step_d(DClient(), rows, {}, prev, edition="2026-11-25-am", generated=GENERATED)
    lines = {int(line.split(".", 1)[0]): line for line in DClient.payload.splitlines() if line[:1].isdigit()}
    assert lines[0].startswith("0. [世界大事候选] [中国视角候选] [北京时间 11-25 04:30] [24h内] [延续上版]")
    assert "[#" not in DClient.payload  # 不再并列排名数字，免得模型把排名当编号
    assert "[北京时间 11-23 09:00] [旧闻>24h]" in lines[1] and "[已被反转]" in lines[1]
    assert "五件大事候选" not in lines[1]
    assert "[时间未知]" in lines[2] and "[新]" in lines[2]
    assert "严禁把 [旧闻>24h]" in stories.SYS_D and "北京时间先后" in stories.SYS_D


# ---------------------------------------------------------------- 3. deep 生命周期
class DeepLLM:
    """首轮深度卡返回空壳；收到补写请求（SYS_FILL）时补齐。记录每次调用的 tag 与 user。"""

    concurrency = 1
    use_cache = True
    model = "test-model"

    def __init__(self, fill: bool = True):
        self.calls: list[tuple[str, str, str]] = []
        self.fill = fill

    def chat_json(self, system, user, tag=""):
        self.calls.append((tag, system, user))
        ids = [int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
               for line in user.splitlines() if line.startswith("事件 ")]
        if system == stories.SYS_FILL:
            if not self.fill:
                return {"cards": []}
            return {"cards": [{"id": i, "market_reaction": "布伦特原油盘中走高。", "watch_next": "下周维也纳核谈判复会。"} for i in ids]}
        return {"cards": [{"id": i, "title": f"伊朗事件{i}", "brief": "伊朗发生了一件大事。", "why": "影响油价。",
                           "market_reaction": "", "watch_next": "", "cat": "politics", "place": "德黑兰，伊朗",
                           "country": "伊朗", "iso3": "IRN", "lat": 35.7, "lng": 51.4} for i in ids]}


def _cards_args(n: int):
    items = [{"source": f"S{i}", "title": f"标题{i}", "url": f"https://x/{i}", "summary": "s"} for i in range(n)]
    cands = [{"e": f"伊朗大事{i}", "ids": [i], "imp": 8, "where": "德黑兰，伊朗"} for i in range(n)]
    groups = [{"cands": [i], "imp": 8} for i in range(n)]
    return items, cands, groups


def test_step_c_deep_and_brief_batched_separately_with_layers_everywhere():
    items, cands, groups = _cards_args(7)
    client = DeepLLM()
    client.use_cache = False
    stories.step_c(client, GEO, cands, items, groups, layers=_data(), deep_ids={0, 1, 2, 3, 4})
    main = [(tag, system, user) for tag, system, user in client.calls if system != stories.SYS_FILL]
    assert [tag for tag, _, _ in main] == ["C-deep-0", "C-deep-1", "C-0"]
    for tag, system, user in main:
        ids = [line for line in user.splitlines() if line.startswith("事件 ")]
        if tag.startswith("C-deep"):
            assert len(ids) <= config.BATCH_C_DEEP and all("[深度]" in line for line in ids)
            assert system.endswith(stories.SYS_C_DEEP)
        else:
            assert all("[快讯]" in line for line in ids)
    for tag, _, user in client.calls:   # 首次 / 补写调用都带数据摘要与确定性事实
        assert "确定性事实" in user and "当天市场和数据" in user, tag


def test_step_c_single_retry_keeps_layers():
    class OneMissing(DeepLLM):
        def chat_json(self, system, user, tag=""):
            doc = super().chat_json(system, user, tag)
            if tag == "C-0":
                doc["cards"] = doc["cards"][:1]
            return doc

    items, cands, groups = _cards_args(2)
    client = OneMissing()
    client.use_cache = False
    out = stories.step_c(client, GEO, cands, items, groups, layers=_data(), deep_ids=set())
    assert len(out) == 2
    retry = [user for tag, _, user in client.calls if tag == "C-0-retry"]
    assert retry and "确定性事实" in retry[0] and "当天市场和数据" in retry[0]


def test_step_c_hollow_deep_card_is_filled_and_cached(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _cards_args(1)
    client = DeepLLM()
    out = stories.step_c(client, GEO, cands, items, groups, layers=_data(), deep_ids={0})
    assert out[0]["tier"] == "deep" and out[0]["watch_next"] == "下周维也纳核谈判复会。"
    assert any(system == stories.SYS_FILL for _, system, _ in client.calls)
    assert len(list((tmp_path / "cards").glob("*.json"))) == 1   # 补齐后才落盘


def test_step_c_never_caches_hollow_deep_card(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _cards_args(1)
    client = DeepLLM(fill=False)
    stories.step_c(client, GEO, cands, items, groups, deep_ids={0})
    assert not list((tmp_path / "cards").glob("*.json"))
    # 磁盘上已有的残次深度卡（旧版本写入的）读到也视为 miss
    (tmp_path / "cards").mkdir(exist_ok=True)
    good = DeepLLM()
    stories.step_c(good, GEO, cands, items, groups, deep_ids={0})
    path = next((tmp_path / "cards").glob("*.json"))
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["card"]["market_reaction"] = doc["card"]["watch_next"] = ""
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    again = DeepLLM()
    stories.step_c(again, GEO, cands, items, groups, deep_ids={0})
    assert any(tag.startswith("C-deep") for tag, _, _ in again.calls)


def test_merge_story_keeps_deep_fields():
    a = {"title": "利比亚扣押俄船", "brief": "b", "n": 3, "scores": {"importance": 80}, "tier": "brief",
         "market_reaction": "", "watch_next": "", "why": "", "sources": []}
    b = {"title": "班加西港扣船", "brief": "bb", "n": 2, "scores": {"importance": 70}, "tier": "deep",
         "market_reaction": "布伦特原油盘中走高。", "watch_next": "俄方回应。", "why": "地中海航运。", "sources": []}
    merged = stories.merge_story(a, b)
    assert merged["title"] == "利比亚扣押俄船"
    assert merged["brief"] == "b"
    assert merged["tier"] == "deep"
    assert (merged["market_reaction"], merged["watch_next"], merged["why"]) == ("布伦特原油盘中走高。", "俄方回应。", "地中海航运。")


def test_merge_story_does_not_graft_other_brief_onto_kept_title():
    """语义合并保留高分卡的 title 与 brief 作为整体，不把被合并卡的更长 brief 嫁接过来造成主体割裂。"""
    a = {
        "title": "南航订购50架波音737 Max",
        "brief": "中国南方航空旗下厦门航空宣布向波音订购50架737 Max客机。",
        "n": 1, "scores": {"importance": 56}, "sources": [],
    }
    b = {
        "title": "厦航74亿美元订购50架波音",
        "brief": "厦门航空周二在交易所公告，向波音订购50架737-8 Max单通道客机，价值74亿美元，为中国多年来首次大规模采购。",
        "n": 1, "scores": {"importance": 54}, "sources": [],
    }
    merged = stories.merge_story(a, b)
    assert merged["title"] == a["title"]
    assert merged["brief"] == a["brief"]
    # 仅在保留卡 brief 为空时，才借用另一条的 brief 兜底
    a_empty = {**a, "brief": ""}
    assert stories.merge_story(a_empty, b)["brief"] == b["brief"]


def test_gate_syncs_deep_stories_stat():
    doc = _gate_doc()
    doc["stories"][0].update(tier="deep", market_reaction="", watch_next="")
    doc["stories"][1].update(tier="deep", market_reaction="x 市场反应。", watch_next="")
    doc["stats"]["deep_stories"] = 2
    validate.apply_fact_gate(doc)
    assert doc["stories"][0]["tier"] == "brief"
    assert doc["stats"]["deep_stories"] == 1


def test_build_backfills_deep_fields_for_promoted_story(monkeypatch):
    """重排后新晋 deep / top 的事件原本按 brief 写（两个深度字段都空）→ 定向补写，而不是空壳 deep。"""
    monkeypatch.setattr(config, "DEEP_STORIES", 1)
    out = _run_build(monkeypatch, _data(), fill=True)
    for story in out["stories"]:
        if story["tier"] == "deep":
            assert story["watch_next"], story["title"]
    assert out["deep_stories"] == sum(1 for s in out["stories"] if s["tier"] == "deep")


# ---------------------------------------------------------------- 4. severity 按类别
def test_urgent_tokyo_core_district_not_nuclear():
    for title, brief in (
        ("东京核心区二手公寓价格转跌", "东京核心区二手公寓价格同比-1.1%，为数年来首次转跌。"),
        ("美国核心PCE高于预期", "10月核心PCE环比0.4%。"),
        ("监管部门核实审核银行数据", "核实工作仍在进行。"),
    ):
        for cat in ("economy", "conflict", "disaster"):
            story = {"cat": cat, "imp": 9, "title": title, "brief": brief}
            assert validate.severity_of(story) != "urgent", (cat, title)


def test_urgent_per_category_vocab():
    assert validate.severity_of({"cat": "conflict", "imp": 9, "title": "朝鲜进行核试验", "brief": ""}) == "urgent"
    assert validate.severity_of({"cat": "conflict", "imp": 9, "title": "Russia launches missile strike", "brief": ""}) == "urgent"
    assert validate.severity_of({"cat": "disaster", "imp": 9, "title": "印尼海啸", "brief": ""}) == "urgent"
    # 词表不跨类：经济事件里出现「爆炸性增长」「导弹」不算，灾害事件出现「熔断」不算
    assert validate.severity_of({"cat": "economy", "imp": 9, "title": "AI订单爆炸式增长", "brief": "导弹防御股走强"}) != "urgent"
    assert validate.severity_of({"cat": "disaster", "imp": 9, "title": "电网熔断机制启动", "brief": ""}) != "urgent"
    assert validate.severity_of({"cat": "economy", "imp": 9, "title": "日本股市熔断", "brief": ""}) == "urgent"
    assert validate.severity_of({"cat": "economy", "imp": 9, "title": "韩国股指单日暴跌8%", "brief": ""}) == "urgent"
    assert validate.severity_of({"cat": "economy", "imp": 9, "title": "土耳其CPI同比上涨52%", "brief": ""}) != "urgent"
    assert validate.severity_of({"cat": "economy", "imp": 9, "title": "纳指下跌2.02%", "brief": ""}) != "urgent"


# ---------------------------------------------------------------- 5. 事实闸门
def _gate_doc() -> dict:
    data = _data()
    data["ashare"]["policy_highlights"] = [{"title": "央行净投放", "impact": "英镑0.7625显示美元走强"}]
    return {
        "generated": GENERATED,
        "headline": "",
        "stories": [
            {"id": 0, "title": "国家队上周五大举入场", "brief": "上周五（11月21日）宽基ETF净申购161亿元，国家队出手托底。",
             "published_at": "2026-11-21T10:00:00Z", "why": "", "market_reaction": "", "watch_next": "", "tier": "brief"},
            {"id": 1, "title": "国家队今日进场护盘", "brief": "两市午后拉升。", "published_at": "2026-11-24T06:00:00Z",
             "why": "", "market_reaction": "", "watch_next": "", "tier": "brief"},
        ],
        "threads": [], "links": [], "data_notes": {}, "data": data, "stats": {},
    }


def test_gate_title_of_past_story_not_rewritten_as_today():
    class Rewriter:
        def __init__(self):
            self.users = []

        def chat_json(self, system, user, tag=""):
            self.users.append(user)
            return {"text": "今日国家队未进场"}

    doc = _gate_doc()
    client = Rewriter()
    validate.apply_fact_gate(doc, client=client)
    assert doc["stories"][0]["title"] == "国家队上周五大举入场"     # 上周五报道：不套用当日规则
    assert doc["stories"][1]["title"] == "今日国家队未进场"         # 今日断言照常拦截
    title_call = next(u for u in client.users if "国家队今日进场护盘" in u)
    assert "两市午后拉升" in title_call and "严禁把与本事件无关" in title_call


def test_gate_catches_bare_inverse_fx_quote_and_policy_highlights():
    facts = validate.fact_view(_data())
    assert validate.find_violations("英镑0.7625，美元走强。", facts)
    assert validate.find_violations("欧元报0.9121。", facts)
    assert not validate.find_violations("1欧元合7.30元。", facts)
    assert not validate.find_violations("欧元区GDP增长0.2%，欧元涨0.53%。", facts)
    assert not validate.find_violations("英镑兑美元上涨 0.48% 至 1.3094。", facts)
    doc = _gate_doc()
    validate.apply_fact_gate(doc)
    assert "0.7625" not in doc["data"]["ashare"]["policy_highlights"][0]["impact"]


def test_sys_d_constrains_ashare_policies():
    assert "期货夜盘" in stories.SYS_D and "行业催化" in stories.SYS_D


# ---------------------------------------------------------------- 6. 同槽去重
def _libya(sid: int, title: str, brief: str, imp: float) -> dict:
    return {"id": sid, "title": title, "brief": brief, "cat": "conflict", "iso3": "LBY", "imp": int(imp // 10),
            "n": 2, "sources_unique": 2, "scores": {"importance": imp},
            "sources": [{"name": f"S{sid}", "title": "t", "url": f"https://x/{sid}", "zh": False}]}


def test_same_slot_benghazi_dedupe_without_jev():
    rows = [
        _libya(5, "利比亚班加西扣押俄罗斯货船", "利比亚东部当局在班加西港扣押一艘俄罗斯货船，指其违规运输武器。", 72),
        _libya(11, "班加西港扣押俄货船引发对峙", "俄罗斯货船在班加西港被利比亚东部当局扣押，俄方要求立即放行。", 64),
        _libya(12, "利比亚的黎波里爆发民兵冲突", "的黎波里南郊两支民兵武装交火，联合国呼吁停火。", 60),
    ]
    out = stories.dedupe_stories(rows, jev=None)
    titles = [s["title"] for s in out]
    assert titles.count("利比亚班加西扣押俄罗斯货船") == 1 and "班加西港扣押俄货船引发对峙" not in titles
    assert "利比亚的黎波里爆发民兵冲突" in titles   # 同槽不同事不并


def test_same_slot_benghazi_jev_threshold_relaxed_and_prioritized(monkeypatch):
    class Jev:
        def __init__(self):
            self.jobs = []

        def available(self):
            return True

        def adjudicate_merges(self, pairs):
            self.jobs = list(pairs)
            return {(a, b): 0.65 for a, b, _, _ in pairs}

    rows = [_libya(5, "利比亚班加西扣押俄罗斯货船", "利比亚东部当局在班加西港扣押一艘俄罗斯货船。", 72),
            _libya(11, "俄船在班加西遭扣", "俄罗斯货船在班加西港被扣押，俄方要求放行。", 64)]
    # 不同槽、字面相近的一大堆候选对排在后面，同槽对优先进仲裁队列
    rows += [{**_libya(20 + i, f"美国芯片关税新规第{i}条", "美国芯片关税。", 50), "iso3": "USA", "cat": "tech"} for i in range(4)]
    jev = Jev()
    monkeypatch.setattr(config, "JEV_DEDUP_CAP", 1)
    out = stories.dedupe_stories(rows, jev=jev)
    assert len(jev.jobs) == 1 and {jev.jobs[0][0], jev.jobs[0][1]} == {0, 1}
    assert sum(1 for s in out if "班加西" in s["title"]) == 1   # 0.65 ≥ 同槽高重合阈值 0.62


# ---------------------------------------------------------------- build 端到端辅助
def _run_build(monkeypatch, data: dict, d_extra: dict | None = None, fill: bool = True) -> dict:
    from jworld.jev import JevClient

    pad = "细节" * 130
    items = [{"title": f"标题{i}", "summary": pad, "source": f"S{i}", "url": f"u{i}", "hours_ago": 2 + i,
              "time": "2026-11-24T08:00:00Z"} for i in range(4)]
    clusters = [{"ids": [i], "rep_idx": i, "sources_n": 2, "min_hours_ago": 2.0 + i, "n": 1, "region_hint": "asia",
                 "is_china_hint": False, "has_zh": False, "tightness": 0.9} for i in range(4)]
    monkeypatch.setattr(stories.local_cluster, "cluster_items", lambda rows: {"clusters": clusters, "gray_pairs": [], "vectors": []})
    monkeypatch.setattr(stories, "JevClient", lambda: JevClient(api_key=""))
    iso = ["JPN", "KOR", "FRA", "BRA"]

    class FakeLLM:
        concurrency = 1

        def chat_json(self, system, user, tag=""):
            ids = [int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
                   for line in user.splitlines() if line.startswith("事件 ")]
            if system == stories.SYS_FILL:
                return {"cards": [{"id": i, "watch_next": "下周央行议息会议。", "market_reaction": ""} for i in ids]} if fill else {}
            if ids:
                return {"cards": [{"id": i, "title": f"大事{i}", "brief": "核心事实。", "why": "影响链条。", "cat": "politics",
                                   "place": "某城", "country": "某国", "iso3": iso[i % 4]} for i in ids]}
            return {"headline": "今天世界上的几件大事与市场和政策变化一起影响我们的生活，各国应对不同挑战，局势持续变化中。",
                    "links": [], "threads": [], "prev": [], "ashare_policies": [], **(d_extra or {})}

    return stories.build(FakeLLM(), GEO, items, data, None, "2026-11-24-pm", "2026-11-24T10:00:00Z")


# ---------------------------------------------------------------- 7. 09:00 盘前边界（2026-11-25-09 回归）
def test_exchange_session_preopen_never_emits_future_close():
    """北京时间 09:00（A 股 09:30 开盘前）即使源已把日期翻成今天，也不得算今日 15:00 收盘。"""
    at_0900 = datetime(2026, 11, 25, 1, 0, tzinfo=timezone.utc)   # 北京 2026-11-25 09:00
    sess, td = layers._exchange_session("Asia/Shanghai", at_0900, "2026-11-25")
    assert (sess, td) == ("close", "2026-11-24")
    assert layers._bj_basis("Asia/Shanghai", sess, td, at_0900) == "2026-11-24 15:00"
    # 周六即使源带周六日期，也回退到周五
    sat = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    assert layers._exchange_session("Asia/Shanghai", sat, "2026-11-28") == ("close", "2026-11-27")


def test_eastmoney_breadth_rejects_preopen_all_zeros():
    raw = json.dumps({"data": {"diff": [{"f3": 0.0}, {"f3": 0.0}, {"f3": None}]}})
    assert layers._breadth(raw) is None


def test_ashare_preopen_reuses_prev_close_snapshot(monkeypatch):
    """09:00 开盘前已有上一交易日完整收盘快照时，直接沿用，不被全 0 盘前数据污染。"""
    at_0900 = datetime(2026, 11, 25, 1, 0, tzinfo=timezone.utc)
    prev = {
        "trade_date": "2026-11-24", "session": "closed",
        "indices": [{"id": "sse", "name": "上证指数", "price": 3548.37, "change_pct": 0.27}],
        "turnover_bn": 16550.9, "prev_turnover_bn": 15528.8, "turnover_delta_bn": 1022.1,
        "breadth": {"up": 1838, "down": 3267, "flat": 119, "limit_up": 64, "limit_down": 4, "source": "panel"},
        "leaders": [{"name": "文娱用品", "change_pct": 3.55}],
        "laggards": [{"name": "贵金属", "change_pct": -4.0}],
        "policy_highlights": [{"title": "旧要点", "impact": "旧影响"}],
    }
    monkeypatch.setattr(layers, "_panel_json", lambda path: {"date": "2026-11-24", "level": "off", "title": "没看到", "p": 0.11} if "live" in path else None)
    monkeypatch.setattr(layers, "_market_get", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("盘前有完整昨收不应抓空盘前")))
    out = layers.ashare(now=at_0900, prev_ashare=prev)
    assert out["trade_date"] == "2026-11-24" and out["session"] == "prev_close"
    assert out["turnover_bn"] == 16550.9 and out["breadth"]["up"] == 1838
    assert out["policy_highlights"] == [] and out["national_team"]["level"] == "off"
    notes = build_data_notes({"ashare": {**out, "breadth": {"up": 0, "down": 0, "flat": 0}}}, "am", now=at_0900)
    assert "上涨0家" not in notes["ashare"]

