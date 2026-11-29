"""历史 Bug #1–#27 的 Hypothesis 属性测试：geo 与 layers（零网络、零 LLM；#3 静态部署检查归 C2，#25 见 pipeline 文件）。

每个测试都标注了对应的 Bug 编号与修复提交 SHA。测试断言的是**对所有生成输入都成立的
不变量**，不是某一条硬编码样例。发现当前代码与文档不变量冲突时，测试标
``xfail(strict=True)`` 并在 reason 里写明反例，绝不削弱属性本身。

设置统一为 ``max_examples=40, deadline=None``（见 ``FAST``），整个文件应在数秒内跑完。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta, timezone
from itertools import count
from zoneinfo import ZoneInfo

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from jworld import layers
from jworld.geo import ALIASES, CHINA_ISO, CITY_COORDS, Geo, is_china
from jworld.layers import (
    INDEX_SPECS,
    _EXCHANGE_HOURS,
    _bj_basis,
    _breadth,
    _dedupe_sectors,
    _east_laggard_fill,
    _exchange_session,
    _fresh_day,
    _fx_cny,
    _index_quotes,
    _is_preopen_or_weekend,
    _panel_industry,
    _sina_quote,
    _sina_stamp,
    _world_from_quotes,
    _ashare_cache_fresh,
    _layer_cache_read,
    _layer_cache_write,
    basis_tag,
    index_rows_at,
)

FAST = settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)

UTC = timezone.utc
BJ = ZoneInfo("Asia/Shanghai")

GEO = Geo()
DATELINE_ISOS = tuple(sorted(iso for iso, c in GEO.countries.items() if c["dateline"]))
_CACHE_RUNS = count()

# 有确定性的 aware 时间与日期生成器
aware_dt = st.datetimes(
    min_value=datetime(2020, 1, 1), max_value=datetime(2035, 1, 1)
).map(lambda d: d.replace(tzinfo=UTC))
iso_day = st.dates(min_value=date(2019, 1, 1), max_value=date(2034, 12, 31)).map(str)
finite_float = st.floats(allow_nan=False, allow_infinity=False, width=32)
positive_price = st.floats(min_value=0.01, max_value=100000.0, allow_nan=False, allow_infinity=False).map(
    lambda x: round(x, 2) or 0.01
)
small_pct = st.floats(min_value=-20.0, max_value=20.0, allow_nan=False, allow_infinity=False).map(
    lambda x: round(x, 2)
)


# ---------------------------------------------------------------- #1 / #2 / #4 geo
@FAST
@given(
    st.sampled_from(DATELINE_ISOS),
    st.floats(min_value=-90, max_value=90, allow_nan=False),
    st.floats(min_value=-180, max_value=180, allow_nan=False),
)
def test_bug01_geo_dateline_bbox_is_360_periodic(iso, lat, lng):
    # Bug #1 (cc2d346) geo.py:_bbox_contains：跨 180° 国家的包围盒对经度 ±360 平移不敏感
    # （point_ok 只接受 ±180 内的点，所以这里在同域内检验）
    assert GEO.countries[iso]["dateline"] is True
    base = GEO._bbox_contains(iso, lat, lng, 0.0)
    assert base == GEO._bbox_contains(iso, lat, lng + 360, 0.0)
    assert base == GEO._bbox_contains(iso, lat, lng - 360, 0.0)


@FAST
@given(st.sampled_from(DATELINE_ISOS), st.floats(min_value=0.0, max_value=1.0, allow_nan=False))
def test_bug01_geo_dateline_handles_both_edges_symmetrically(iso, fraction):
    # Bug #1 (cc2d346)：跨日界线国家的最低经度侧与最高经度侧必须对称命中
    lat_min, lng_min, lat_max, lng_max = GEO.countries[iso]["bbox"]
    lat = lat_min + (lat_max - lat_min) * fraction
    assert GEO._bbox_contains(iso, lat, lng_min + 0.5, 0.0) is True
    assert GEO._bbox_contains(iso, lat, lng_max - 0.5, 0.0) is True


@FAST
@given(
    st.sampled_from(("台北", "台湾", "中国台湾", "香港", "澳门", "中国香港")),
)
def test_bug02_taiwan_and_hk_macos_aliases_resolve_to_china(name):
    # Bug #2 (4d77ca7) geo.py:ALIASES / is_china：这些写法一律归属 CHN，不落到 TWN
    assert GEO.iso_for_text(name) == "CHN"
    assert GEO.iso_for_text(name) != "TWN"
    assert is_china("TWN") is True and is_china("HKG") is True and is_china("MAC") is True
    assert CHINA_ISO == {"CHN", "TWN", "HKG", "MAC"}


@pytest.mark.xfail(
    strict=True,
    reason=(
        "COUNTEREXAMPLE: ALIASES['加沙']=='PSE' 与 ALIASES['新加坡']=='SGP'，"
        "但 Geo().countries 不含 PSE / SGP（countries.json 缺这两个 feature），"
        "expected ALIASES[alias] in countries，observed geo.has('PSE') is False、geo.has('SGP') is False"
    ),
)
@FAST
@given(st.sampled_from(sorted(ALIASES)))
def test_bug02_every_alias_target_exists_in_countries(alias):
    # Bug #2 (4d77ca7)：ALIASES 映射目标必须都是 Geo 已知国家（否则卡片国家解析直接丢事件）
    assert ALIASES[alias] in GEO.countries


@FAST
@given(st.sampled_from(sorted(CITY_COORDS)))
def test_bug04_known_city_point_is_valid_within_its_country(city):
    # Bug #4 (8dc3aad) geo.py:CITY_COORDS / known_point：已知城市坐标必须落在其国家包围盒里
    point = GEO.known_point(city)
    assert point == CITY_COORDS[city]
    iso = ALIASES.get(city)
    if iso:  # 缺 alias 的城市由下面的 strict xfail 测试单独暴露
        assert GEO.point_ok(iso, *point) is True


@pytest.mark.xfail(
    strict=True,
    reason=(
        "COUNTEREXAMPLE: CITY_COORDS 含「班加西」(32.1194, 20.0868)，但 ALIASES 没有该键；"
        "expected ALIASES['班加西'] 存在且 point_ok 为 True，observed KeyError（known_point 有坐标、iso_for_text 返回 None）"
    ),
)
@FAST
@given(st.sampled_from(sorted(CITY_COORDS)))
def test_bug04_every_known_city_has_an_alias_and_valid_point(city):
    # Bug #4 (8dc3aad)：每个 CITY_COORDS 城市都必须能映射到国家并通过坐标校验
    assert city in ALIASES
    assert GEO.point_ok(ALIASES[city], *CITY_COORDS[city]) is True


# ---------------------------------------------------------------- #5 / #6 网络工具
@FAST
@given(st.text(min_size=1, max_size=40), st.integers(min_value=-99, max_value=99))
def test_bug05_arcgis_error_body_raises_runtime_error_with_message(monkeypatch, message, code):
    # Bug #5 (e753b39) layers/base.py:arcgis：ArcGIS 返回 error 时按失败处理，绝不静默返回 []
    seen = []

    def fake_get(url, headers=None, timeout=None):
        seen.append(url)
        return json.dumps({"error": {"message": message, "code": code}}).encode()

    monkeypatch.setattr(layers, "get", fake_get)
    with pytest.raises(RuntimeError) as excinfo:
        layers.arcgis("PortWatch_test")
    assert message in str(excinfo.value)
    assert len(seen) == 1


@FAST
@given(st.integers(min_value=0, max_value=0))
def test_bug05_arcgis_returns_empty_list_only_for_zero_features(monkeypatch, _unused):
    # Bug #5 (e753b39)：真正的 0 条 feature 才返回 []
    monkeypatch.setattr(layers, "get", lambda *a, **k: json.dumps({"features": []}).encode())
    assert layers.arcgis("PortWatch_test") == []


@pytest.mark.xfail(
    strict=True,
    reason=(
        "COUNTEREXAMPLE: body={'error': 'boom'}（truthy 且非 mapping）时 "
        "observed AttributeError(\"'str' object has no attribute 'get'\")，expected RuntimeError 含 message"
    ),
)
@FAST
@given(st.one_of(st.text(min_size=1, max_size=20), st.lists(st.integers(), min_size=1, max_size=3)))
def test_bug05_truthy_non_mapping_error_still_raises_runtime_error(monkeypatch, error_value):
    # Bug #5 (e753b39)：只要 "error" 为真就应统一抛 RuntimeError（而不是 AttributeError）
    monkeypatch.setattr(
        layers, "get", lambda *a, **k: json.dumps({"error": error_value}).encode()
    )
    with pytest.raises(RuntimeError):
        layers.arcgis("PortWatch_test")


@FAST
@given(
    st.integers(min_value=0, max_value=3),
    st.text(alphabet="abcdefghijklmnop", min_size=1, max_size=8),
)
def test_bug06_market_get_first_successful_push2_mirror_wins(monkeypatch, fail_count, slug):
    # Bug #6 (f367f15) layers/base.py:_market_get + _PUSH2_MIRRORS：
    # 前 N 个镜像失败时按顺序换镜像，第一个成功立即返回；调用次数 == 1 + N
    urls = []
    payload = slug.encode()

    def fake_once(url, headers):
        urls.append(url)
        if len(urls) <= fail_count:
            raise OSError(f"mirror {len(urls)} down")
        return payload

    monkeypatch.setattr(layers, "_market_get_once", fake_once)
    result = layers._market_get(f"https://push2.eastmoney.com/api/qt/{slug}", {})
    assert result == payload
    assert len(urls) == fail_count + 1
    if fail_count:
        assert urls[0] == f"https://push2.eastmoney.com/api/qt/{slug}"
        assert urls[1].startswith(f"https://{layers._PUSH2_MIRRORS[0]}/")


@FAST
@given(st.text(alphabet="abcdefghijklmnop", min_size=1, max_size=8))
def test_bug06_market_get_raises_only_after_all_mirrors_exhausted(monkeypatch, slug):
    # Bug #6 (f367f15)：全部镜像都失败才抛错，且只尝试 1 + len(_PUSH2_MIRRORS) 次
    urls = []

    def fake_once(url, headers):
        urls.append(url)
        raise OSError(f"down {len(urls)}")

    monkeypatch.setattr(layers, "_market_get_once", fake_once)
    with pytest.raises(OSError):
        layers._market_get(f"https://push2.eastmoney.com/api/qt/{slug}", {})
    assert len(urls) == 1 + len(layers._PUSH2_MIRRORS)


@FAST
@given(st.text(alphabet="abcdefghijklmnop", min_size=1, max_size=8))
def test_bug06_non_push2_url_never_retries(monkeypatch, slug):
    # Bug #6 (f367f15)：非 push2 域名只请求一次，镜像逻辑不介入
    urls = []

    def fake_once(url, headers):
        urls.append(url)
        raise OSError("down")

    monkeypatch.setattr(layers, "_market_get_once", fake_once)
    with pytest.raises(OSError):
        layers._market_get(f"https://example.com/{slug}", {})
    assert urls == [f"https://example.com/{slug}"]


# ---------------------------------------------------------------- #7 / #8 咽喉与 runner
@FAST
@given(aware_dt)
def test_bug07_chokepoints_where_clause_uses_date_literal(monkeypatch, now):
    # Bug #7 (90d289a) layers/chokepoints.py：DateOnly 字段用 DATE 'YYYY-MM-DD'，绝不用 timestamp '
    calls = []

    def fake_arcgis(path, timeout=90, **params):
        calls.append((path, params.get("where")))
        if len(calls) == 1:
            return [{"portid": "p1", "portname": "Suez Canal", "lat": 30.0, "lon": 32.0}]
        raise RuntimeError("stop after recording")

    monkeypatch.setattr(layers, "arcgis", fake_arcgis)
    with pytest.raises(RuntimeError):
        layers.chokepoints(now)
    where = calls[1][1]
    assert re.fullmatch(r"date >= DATE '\d{4}-\d{2}-\d{2}'", where)
    assert "timestamp '" not in where
    assert where.split("'")[1] == (now - timedelta(days=42)).strftime("%Y-%m-%d")


@FAST
@given(aware_dt, st.integers(min_value=14, max_value=60), st.integers(min_value=0, max_value=999))
def test_bug08_chokepoints_rows_have_non_negative_metrics_and_lag(monkeypatch, now, n_rows, base_count):
    # Bug #8 (e753b39) layers/chokepoints.py：错误/空数据按失败处理；正常行 week/base/lag_days 非负
    ref = [{"portid": "p1", "portname": "Suez Canal", "lat": 30.0, "lon": 32.0}]
    daily = [
        {"portid": "p1", "portname": "Suez Canal", "date": f"2026-01-{i + 1:02d}",
         "n_total": base_count + i, "n_tanker": i, "n_container": i}
        for i in range(n_rows)
    ]

    def fake_arcgis(path, timeout=90, **params):
        return ref if "database" in path else daily

    monkeypatch.setattr(layers, "arcgis", fake_arcgis)
    rows = layers.chokepoints(now)
    assert len(rows) == 1
    row = rows[0]
    assert row["week"] >= 0 and row["base"] >= 0 and row["lag_days"] >= 0
    assert row["asof"] == "2026-01-%02d" % n_rows
    assert len(row["spark"]) <= 42


def test_bug08_fetch_layers_none_output_is_kept_as_none(monkeypatch):
    # Bug #8 (e753b39) layers/runner.py:fetch_layers：层返回 None 且无上一版时结果为 None
    original = layers.LAYERS
    monkeypatch.setattr(layers, "LAYERS", [layers.LayerSpec("probe_none", lambda: None, "list")])
    try:
        out = layers.fetch_layers(log=False, cache_dir=None)
        assert out["probe_none"] is None
    finally:
        monkeypatch.setattr(layers, "LAYERS", original)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "COUNTEREXAMPLE: LAYERS=[LayerSpec('probe_empty', lambda: [], 'list')]，"
        "expected out['probe_empty'] is None（契约：falsy 层输出归一为 None），observed []（空列表原样落盘）"
    ),
)
def test_bug08_fetch_layers_falsy_list_output_becomes_none(monkeypatch):
    # Bug #8 (e753b39)：falsy 层输出（[]）不应以空列表形式进入数据，避免前端拿到空卡片
    original = layers.LAYERS
    monkeypatch.setattr(layers, "LAYERS", [layers.LayerSpec("probe_empty", lambda: [], "list")])
    try:
        out = layers.fetch_layers(log=False, cache_dir=None)
        assert out["probe_empty"] is None
    finally:
        monkeypatch.setattr(layers, "LAYERS", original)


# ---------------------------------------------------------------- #9–#12 全球市场
def _sina_fields_for(spec, price, change, now, prev=None):
    """按 INDEX_SPECS 的版式造一组新浪字段；只在对应位置放值。"""
    fields = ["0"] * 40
    kind = spec[8]
    if kind == "gb":
        fields[1], fields[2] = str(price), str(change)
    elif kind == "b":
        fields[1], fields[3] = str(price), str(change)
        fields[20] = now.date().isoformat()
    elif kind == "sh":
        fields[3] = str(price)
        fields[2] = str(prev if prev is not None else round(price / (1 + change / 100), 4))
    elif kind == "hk":
        fields[6], fields[8] = str(price), str(change)
    return fields


@FAST
@given(positive_price, small_pct, aware_dt)
def test_bug09_sina_quote_reads_documented_indices_for_every_layout(price, change, now):
    # Bug #9 (8dc3aad) layers/markets.py:INDEX_SPECS + _sina_quote：
    # gb/b/hk 版式的现价、涨跌幅必须取自规格表声明的字段位置
    for spec in INDEX_SPECS:
        if not spec[6]:
            continue
        fields = _sina_fields_for(spec, price, change, now)
        quote = _sina_quote(spec, {spec[6]: fields}, now)
        assert quote is not None, spec[0]
        assert quote["price"] == round(price, 2)
        if spec[8] == "sh":
            assert quote["change_pct"] == round((price - float(fields[2])) / float(fields[2]) * 100, 2)
        else:
            assert quote["change_pct"] == round(change, 2)


@FAST
@given(st.sampled_from([s for s in INDEX_SPECS if s[6]]), aware_dt)
def test_bug09_sina_quote_drops_non_positive_prices(spec, now):
    # Bug #9 (8dc3aad)：price<=0 或缺失一律丢弃，不写成 0 点
    for bad in ("0", "-1", "", "n/a"):
        fields = _sina_fields_for(spec, 100.0, 1.0, now)
        for index in ("1", "3", "6"):
            fields[int(index)] = bad
        assert _sina_quote(spec, {spec[6]: fields}, now) is None


@FAST
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=12),
       st.integers(min_value=0, max_value=12), iso_day)
def test_bug10_sina_stamp_finds_iso_date_at_any_index(token, index, day):
    # Bug #10 (817780f) layers/markets.py:_sina_stamp：ISO 日期出现在任意字段位置都要能找到
    fields = [token for _ in range(20)]
    fields[index] = day
    found_day, stamp = _sina_stamp(fields)
    assert found_day == day
    assert stamp is None


@FAST
@given(iso_day, aware_dt)
def test_bug10_fresh_day_matches_four_day_window(day, now):
    # Bug #10 (817780f) layers/markets.py:_fresh_day：与 now 相差 <= 4 天为新鲜
    expected = now.date() - date.fromisoformat(day) <= timedelta(days=4)
    assert _fresh_day(day, now) is expected
    assert _fresh_day("", now) is False
    assert _fresh_day("not-a-date", now) is False


@FAST
@given(st.sampled_from(["纳斯达克100", "纳指100", "纳斯达克100指数", "纳指100指数"]))
def test_bug11_ndx_alias_never_claims_nasdaq100(text):
    # Bug #11 (817780f) validation/rules.py:_INDEX_ALIAS：纳斯达克100 不得算到 ndx 综合指数
    from jworld.validation.normalizers import _index_moves

    moves = list(_index_moves(f"{text}涨1.2%"))
    assert all(move["id"] != "ndx" for move in moves)


@FAST
@given(aware_dt, positive_price, positive_price, small_pct)
def test_bug12_markets_commodity_rows_unique_and_sina_primary(monkeypatch, now, gold, wti, change):
    # Bug #12 (f367f15/8dc3aad) layers/markets.py:markets：
    # 每个商品 id 至多一行；新浪有报价时东财兜底不得覆盖
    sina = {}
    for ident, symbol, _name, _unit in layers.COMMODITY_SPECS:
        if ident not in ("gold", "wti"):
            continue
        fields = ["0"] * 16
        fields[0] = str(gold if ident == "gold" else wti)
        fields[7] = str(round((gold if ident == "gold" else wti) / (1 + change / 100), 4))
        fields[12] = now.date().isoformat()
        sina[symbol] = fields
    east = {
        "GC00Y": {"f2": gold + 10, "f3": 9.9, "f124": int(now.timestamp())},
        "CL00Y": {"f2": wti + 10, "f3": 9.9, "f124": int(now.timestamp())},
    }
    monkeypatch.setattr(layers, "_sina_market_fields", lambda: sina)
    monkeypatch.setattr(layers, "_east_index_rows", lambda: east)
    monkeypatch.setattr(layers, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    out = layers.markets(now)
    ids = [row["id"] for row in out["commodities"]]
    assert len(ids) == len(set(ids))
    by_id = {row["id"]: row for row in out["commodities"]}
    assert by_id["gold"]["price"] == gold
    assert by_id["wti"]["price"] == wti


@FAST
@given(aware_dt, positive_price, small_pct)
def test_bug12_markets_east_fallback_only_fills_missing_commodity(monkeypatch, now, price, change):
    # Bug #12 (f367f15/8dc3aad)：新浪缺失时东财兜底补位（gold / wti）
    monkeypatch.setattr(layers, "_sina_market_fields", lambda: {})
    monkeypatch.setattr(
        layers,
        "_east_index_rows",
        lambda: {
            "GC00Y": {"f2": price, "f3": change, "f124": int(now.timestamp())},
            "CL00Y": {"f2": price, "f3": change, "f124": int(now.timestamp())},
        },
    )
    monkeypatch.setattr(layers, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    out = layers.markets(now)
    by_id = {row["id"]: row for row in out["commodities"]}
    assert by_id["gold"]["price"] == round(price, 2)
    assert by_id["wti"]["price"] == round(price, 2)


# ---------------------------------------------------------------- #13–#14 时段与单一真相
TZ_POOL = sorted(_EXCHANGE_HOURS) + ["Europe/Amsterdam", "Europe/Warsaw", "Asia/Jakarta"]


def _hours_for(tz):
    if tz in _EXCHANGE_HOURS:
        return _EXCHANGE_HOURS[tz]
    if tz.startswith("Europe/"):
        return layers._EU_HOURS
    return ((9, 30), (16, 0))


@FAST
@given(st.sampled_from(TZ_POOL), aware_dt, st.one_of(st.none(), iso_day))
def test_bug13_exchange_session_close_is_never_in_the_future(tz, now, trade_date):
    # Bug #13 (bdaba58) layers/basis.py:_exchange_session / _bj_basis：
    # close 的 trade_date 只能是当地今天（已过收盘）或上一个工作日，换算出的北京时间不得晚于 now
    session, day = _exchange_session(tz, now, trade_date)
    assert session in ("intraday", "close")
    local = now.astimezone(ZoneInfo(tz))
    (oh, om), _close = _hours_for(tz)
    hm = (local.hour, local.minute)
    if session == "intraday":
        assert day == local.date().isoformat()
        assert local.weekday() < 5
        assert (oh, om) <= hm < _close
    else:
        if trade_date and trade_date < local.date().isoformat():
            assert day == trade_date
        assert day is not None
        parsed = date.fromisoformat(day)
        assert parsed <= local.date()
        # 数据源显式给出的历史 trade_date 保持原样；只有推算出来的日子才必须是工作日
        if day != trade_date:
            assert parsed.weekday() < 5
    stamp = _bj_basis(tz, session, day, now)
    if stamp is not None:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", stamp)
        assert datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=BJ) <= now.astimezone(BJ)


@FAST
@given(st.sampled_from(TZ_POOL), aware_dt)
def test_bug13_preopen_or_weekend_matches_local_clock(tz, now):
    # Bug #13 (bdaba58) layers/markets.py:_is_preopen_or_weekend：盘前或周末才复用上一版收盘
    local = now.astimezone(ZoneInfo(tz))
    (oh, om), _close = _hours_for(tz)
    expected = local.weekday() >= 5 or (local.hour, local.minute) < (oh, om)
    assert _is_preopen_or_weekend(tz, now) is expected


@FAST
@given(aware_dt, positive_price, small_pct, positive_price, small_pct)
def test_bug14_index_quote_and_world_row_share_one_number(monkeypatch, now, price_a, chg_a, price_b, chg_b):
    # Bug #14 (3a2bc35) layers/markets.py:_index_quotes -> _world_from_quotes：
    # 同一指数在 indices 与 world 上必须是同一份 price / change_pct（不再出现 DAX 两个数）
    sina = {}
    for index, spec in enumerate(s for s in INDEX_SPECS if s[6]):
        price = price_a if index % 2 == 0 else price_b
        change = chg_a if index % 2 == 0 else chg_b
        sina[spec[6]] = _sina_fields_for(spec, price, change, now)
    quotes = _index_quotes(sina, {}, now)
    world = _world_from_quotes(quotes)
    representative = {}
    seen = set()
    for spec in INDEX_SPECS:
        if spec[10] and spec[3] not in seen:
            seen.add(spec[3])
            representative[spec[3]] = spec[0]
    assert world
    assert len({row["iso"] for row in world}) == len(world)
    for row in world:
        quote = quotes[representative[row["iso"]]]
        assert row["price"] == quote["price"]
        assert row["change_pct"] == quote["change_pct"]
        assert row["trade_date"] == quote.get("trade_date")


# ---------------------------------------------------------------- #15–#17 A 股
def _sina_body(trade_date, sh_amount, sz_amount, clock="10:00:00"):
    sh_full = ",".join(["上证指数", *(["0"] * 29), trade_date, clock])
    return (
        f'var hq_str_sh000001="{sh_full}";\n'
        f'var hq_str_s_sh000001="1,3500.00,0.50,1.00,0,{sh_amount * 10000:.2f}";\n'
        f'var hq_str_s_sz399001="1,11000.00,-0.50,-1.00,0,{sz_amount * 10000:.2f}";\n'
    ).encode("gbk")


def _patch_ashare(monkeypatch, *, trade_date, sh_amount=20000.0, sz_amount=10000.0, live=None, panel=None):
    body = _sina_body(trade_date, sh_amount, sz_amount)

    def fake_market_get(url, headers=None):
        if "sinajs" in url:
            return body
        raise OSError("offline")

    monkeypatch.setattr(layers, "_market_get", fake_market_get)
    monkeypatch.setattr(
        layers, "_panel_json", lambda path: live if path == "nt/live.json" else panel
    )


def _bj_moment(day: date, hm: time) -> datetime:
    return datetime.combine(day, hm, tzinfo=BJ).astimezone(UTC)


def _weekday_date(draw_day: date) -> date:
    while draw_day.weekday() >= 5:
        draw_day -= timedelta(days=1)
    return draw_day


@FAST
@given(iso_day.map(date.fromisoformat), st.integers(min_value=0, max_value=29))
def test_bug15_ashare_preopen_never_labels_today_as_closed(monkeypatch, raw_day, minute):
    # Bug #15 (0616701) layers/ashare.py:ashare：北京时间 < 09:30 时只能是 prev_close 且 trade_date < 今天
    today = _weekday_date(raw_day)
    now = _bj_moment(today, time(8, minute % 60))
    source_day = today.isoformat()
    _patch_ashare(monkeypatch, trade_date=source_day)
    out = layers.ashare(now, prev_ashare=None)
    assert out is not None
    assert out["session"] == "prev_close"
    assert out["trade_date"] < today.isoformat()


@FAST
@given(iso_day.map(date.fromisoformat), st.integers(min_value=100, max_value=20000))
def test_bug15_ashare_reuses_complete_prev_snapshot_preopen(monkeypatch, raw_day, turnover):
    # Bug #15 (0616701)：盘前已有完整上一交易日快照时直接沿用，不拿空盘前覆盖；政策要点清空
    today = _weekday_date(raw_day)
    now = _bj_moment(today, time(8, 30))
    prev = {
        "asof": "2026-01-01T00:00:00Z",
        "trade_date": (today - timedelta(days=1)).isoformat(),
        "session": "closed",
        "indices": [{"id": "sse", "name": "上证指数", "price": 3500.0, "change_pct": 0.5}],
        "turnover_bn": float(turnover),
        "breadth": {"up": 3000, "down": 2000, "flat": 100},
        "policy_highlights": [{"title": "旧政策", "impact": "旧影响"}],
    }
    monkeypatch.setattr(
        layers, "_market_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("preopen must not fetch"))
    )
    monkeypatch.setattr(layers, "_panel_json", lambda path: None)
    out = layers.ashare(now, prev_ashare=prev)
    assert out is not None
    assert out["session"] == "prev_close"
    assert out["trade_date"] == prev["trade_date"]
    assert out["turnover_bn"] == float(turnover)
    assert out["policy_highlights"] == []
    assert out["asof"] != prev["asof"]


@FAST
@given(st.lists(st.one_of(small_pct, st.none(), st.just(0.0)), min_size=0, max_size=30))
def test_bug16_breadth_zero_up_and_down_returns_none_and_limits_hold(pcts):
    # Bug #16 (0616701) layers/ashare.py:_breadth：全零涨跌家数返回 None；
    # 正常结果满足 up+down+flat>0、limit_up<=up+flat、limit_down<=down+flat
    raw = json.dumps({"data": {"diff": [{"f3": pct} for pct in pcts]}}).encode()
    result = _breadth(raw)
    up = sum(1 for p in pcts if p is not None and p > 0)
    down = sum(1 for p in pcts if p is not None and p < 0)
    if up == 0 and down == 0:
        assert result is None
        return
    assert result is not None
    assert result["up"] + result["down"] + result["flat"] > 0
    assert result["limit_up"] <= result["up"] + result["flat"]
    assert result["limit_down"] <= result["down"] + result["flat"]
    assert result["up"] == up and result["down"] == down


@FAST
@given(
    iso_day.map(date.fromisoformat),
    st.floats(min_value=100, max_value=30000, allow_nan=False).map(lambda x: round(x, 2)),
    st.floats(min_value=100, max_value=30000, allow_nan=False).map(lambda x: round(x, 2)),
    st.floats(min_value=100, max_value=60000, allow_nan=False).map(lambda x: round(x, 2)),
)
def test_bug17_ashare_postclose_turnover_takes_larger_source(monkeypatch, raw_day, sh_amount, sz_amount, panel_mkt):
    # Bug #17 (7781219) layers/ashare.py:ashare：收盘后两市成交额取 panel 与新浪两路的较大值
    today = _weekday_date(raw_day)
    now = _bj_moment(today, time(15, 30))
    live = {"date": today.isoformat(), "mkt": panel_mkt, "level": "off", "title": "无", "p": 0.1}
    _patch_ashare(monkeypatch, trade_date=today.isoformat(), sh_amount=sh_amount, sz_amount=sz_amount, live=live)
    out = layers.ashare(now, prev_ashare=None)
    assert out is not None
    assert out["session"] == "closed"
    assert out["turnover_bn"] == round(max(sh_amount + sz_amount, panel_mkt), 2)


# ---------------------------------------------------------------- #18–#19 板块
TIER_SUFFIXES = ("", "Ⅱ", "Ⅲ", "Ⅳ", "II", "III", "IV")


@FAST
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("银行", "证券", "半导体", "白酒", "煤炭", "汽车", "医药", "有色")),
            st.sampled_from(TIER_SUFFIXES),
            small_pct,
        ),
        min_size=0,
        max_size=25,
    ),
    st.integers(min_value=1, max_value=8),
)
def test_bug18_dedupe_sectors_unique_base_names_and_limit(rows, limit):
    # Bug #18 (206efba) layers/base.py:_dedupe_sectors：按基础行业名去重，绝不重复，条数受 limit 限制
    payload = [
        {"name": f"{base}{suffix}", "change_pct": pct} for base, suffix, pct in rows
    ]
    out = _dedupe_sectors(payload, limit)
    assert len(out) <= limit
    keys = [layers._SECTOR_TIER_RE.sub("", row["name"]) for row in out]
    assert len(keys) == len(set(keys))
    assert all(row.get("change_pct") is not None and row.get("name") for row in out)


@FAST
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("银行", "证券", "半导体", "白酒", "煤炭", "汽车")),
            st.sampled_from(TIER_SUFFIXES),
            small_pct,
        ),
        min_size=1,
        max_size=20,
    )
)
def test_bug18_laggards_stay_ascending_after_dedupe(rows):
    # Bug #18 (206efba) layers/ashare.py：领跌行业按涨幅升序，去重后仍单调不降
    sorted_rows = sorted(
        ({"name": f"{base}{suffix}", "change_pct": pct} for base, suffix, pct in rows),
        key=lambda row: row["change_pct"],
    )
    out = _dedupe_sectors(sorted_rows, 5)
    assert [row["change_pct"] for row in out] == sorted(row["change_pct"] for row in out)
    assert len(out) <= 5


@FAST
@given(
    st.lists(small_pct, min_size=1, max_size=12),
    st.lists(st.one_of(small_pct, st.none()), min_size=1, max_size=12),
)
def test_bug19_east_laggard_fill_only_marks_real_declines(monkeypatch, sector_pcts, stock_pcts):
    # Bug #19 (206efba/3a2bc35) layers/ashare.py:_east_laggard_fill：
    # 领跌股与领跌幅度要么都为 null，要么 lead_pct <= 0
    rows = [
        {"name": f"板块{i}", "change_pct": pct, "lead_stock": None, "lead_pct": None, "code": f"BK{i:04d}"}
        for i, pct in enumerate(sector_pcts)
    ]
    stocks = [{"f14": f"股票{i}", "f3": pct} for i, pct in enumerate(stock_pcts)]

    def fake_market_get(url, headers=None):
        return json.dumps({"data": {"diff": stocks}}).encode()

    monkeypatch.setattr(layers, "_market_get", fake_market_get)
    _east_laggard_fill(rows)
    for row in rows:
        if row["lead_stock"] is not None:
            assert row["lead_pct"] is not None and row["lead_pct"] <= 0
        else:
            assert row["lead_pct"] is None


@FAST
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("银行", "证券", "半导体", "白酒", "煤炭", "汽车")),
            st.floats(min_value=-0.3, max_value=0.3, allow_nan=False),
        ),
        min_size=1,
        max_size=20,
    )
)
def test_bug19_panel_industry_has_no_fake_lead_stock(rows):
    # Bug #19 (206efba/3a2bc35) layers/ashare.py:_panel_industry：panel 无个股字段，lead 一律 null
    panel = {"industry": {"rows": [{"name": name, "r1": r1} for name, r1 in rows]}}
    parsed = _panel_industry(panel)
    assert parsed is not None
    leaders, laggards = parsed
    for row in leaders + laggards:
        assert row["lead_stock"] is None and row["lead_pct"] is None
    assert [row["change_pct"] for row in laggards] == sorted(row["change_pct"] for row in laggards)
    assert len(leaders) <= 5 and len(laggards) <= 5


# ---------------------------------------------------------------- #20–#24 一致性
@FAST
@given(positive_price, small_pct, positive_price, small_pct)
def test_bug20_sse_has_one_single_source_of_truth(price_ashare, chg_ashare, price_markets, chg_markets):
    # Bug #20 (bdaba58) layers/runner.py:_sync_sse_single_source：
    # 同交易日时 ashare.sse / markets.indices[sse] / markets.world[CHN] 必须一致
    out = {
        "ashare": {
            "trade_date": "2026-11-27",
            "session": "closed",
            "indices": [{"id": "sse", "price": price_ashare, "change_pct": chg_ashare}],
        },
        "markets": {
            "indices": [{"id": "sse", "price": price_markets, "change_pct": chg_markets,
                         "trade_date": "2026-11-27", "session": "close"}],
            "world": [{"iso": "CHN", "price": price_markets, "change_pct": chg_markets}],
        },
    }
    layers._sync_sse_single_source(out)
    sse = out["markets"]["indices"][0]
    chn = out["markets"]["world"][0]
    assert sse["price"] == round(price_ashare, 2) == chn["price"]
    assert sse["change_pct"] == chg_ashare == chn["change_pct"]


@FAST
@given(positive_price, small_pct, positive_price, small_pct, iso_day)
def test_bug20_sse_hook_leaves_other_trade_dates_alone(price_ashare, chg_ashare, price_markets, chg_markets, other_day):
    # Bug #20 (bdaba58)：交易日不同且不是 prev_close/close 组合时不得改写
    if other_day == "2026-11-27":
        return
    out = {
        "ashare": {"trade_date": "2026-11-27", "session": "closed",
                   "indices": [{"id": "sse", "price": price_ashare, "change_pct": chg_ashare}]},
        "markets": {"indices": [{"id": "sse", "price": price_markets, "change_pct": chg_markets,
                                 "trade_date": other_day, "session": "close"}],
                    "world": [{"iso": "CHN", "price": price_markets, "change_pct": chg_markets}]},
    }
    layers._sync_sse_single_source(out)
    assert out["markets"]["indices"][0]["price"] == price_markets
    assert out["markets"]["world"][0]["price"] == price_markets


@FAST
@given(st.sampled_from(TZ_POOL), st.sampled_from(("intraday", "close", None)), aware_dt,
       st.one_of(st.none(), iso_day))
def test_bug21_bj_basis_is_shanghai_time_or_none(tz, session, now, trade_date):
    # Bug #21 (ca2618f) layers/basis.py:_bj_basis：有效输入必须产出「YYYY-MM-DD HH:MM」北京时间
    stamp = _bj_basis(tz, session, trade_date, now)
    if session == "intraday":
        assert stamp == now.astimezone(BJ).strftime("%Y-%m-%d %H:%M")
    elif session != "close" or not trade_date:
        assert stamp is None
    elif stamp is not None:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", stamp)
        # 收盘口径 = 该交易日当地收盘时刻换算到北京时间（跨时区可能落到北京次日）
        _, (ch, cm) = _hours_for(tz)
        y, m, d = (int(x) for x in trade_date.split("-"))
        expected = datetime(y, m, d, ch, cm, tzinfo=ZoneInfo(tz)).astimezone(BJ)
        assert stamp == expected.strftime("%Y-%m-%d %H:%M")


@FAST
@given(
    st.one_of(st.none(), st.text(min_size=1, max_size=25)),
    st.one_of(st.none(), st.sampled_from(("intraday", "close", "closed", ""))),
    st.booleans(),
)
def test_bug21_basis_tag_requires_valid_time_and_session(bj_time, session, present):
    # Bug #21 (ca2618f) layers/basis.py:basis_tag：缺 bj_time/session 或格式不符时返回空串
    row = {} if not present else {"bj_time": bj_time, "session": session}
    tag = basis_tag(row)
    valid_time = bool(bj_time and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", bj_time))
    if not valid_time or session not in ("intraday", "close"):
        assert tag == ""
    else:
        month, day = int(bj_time[5:7]), int(bj_time[8:10])
        assert tag == f"北京时间{month}月{day}日{bj_time[11:]}{'盘中' if session == 'intraday' else '收盘'}"
    assert basis_tag(None) == ""


@FAST
@given(
    st.lists(
        st.tuples(st.sampled_from([s[0] for s in INDEX_SPECS]), positive_price, small_pct),
        min_size=1,
        max_size=6,
    ),
    aware_dt,
)
def test_bug22_index_rows_at_backfills_session_and_never_future_stamp(rows, at):
    # Bug #22 (bdaba58) layers/basis.py:index_rows_at：补口径后的 bj_time <= at，session ∈ {intraday, close}
    markets = {
        "indices": [
            {"id": ident, "name": ident, "price": price, "change_pct": change}
            for ident, price, change in rows
        ]
    }
    out = index_rows_at(markets, at)
    assert out
    for row in out:
        assert row["session"] in ("intraday", "close")
        if row.get("bj_time"):
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", row["bj_time"])
            assert datetime.strptime(row["bj_time"], "%Y-%m-%d %H:%M").replace(tzinfo=BJ) <= at.astimezone(BJ)


@FAST
@given(
    st.floats(min_value=1000, max_value=50000, allow_nan=False),
    st.floats(min_value=1000, max_value=50000, allow_nan=False),
    st.sampled_from(("closed", "prev_close", "intraday", "pre")),
)
def test_bug23_volume_trend_state_matches_delta_sign(turnover, prev, session):
    # Bug #23 (20f749a) layers/facts.py:_fact_volume_trend：
    # 收盘/上一交易日收盘可比状态下 state 与 delta 符号一致；盘中一律 unknown
    delta = round(turnover - prev, 2)
    fact = layers._fact_volume_trend(
        {"session": session, "turnover_bn": turnover, "prev_turnover_bn": prev}
    )
    if session not in ("closed", "prev_close"):
        assert fact["state"] == "unknown"
        return
    assert fact["state"] in ("up", "down", "flat")
    if abs(delta / prev) < 0.01:
        assert fact["state"] == "flat"
    elif delta > 0:
        assert fact["state"] == "up"
    else:
        assert fact["state"] == "down"


@FAST
@given(
    st.floats(min_value=1, max_value=20, allow_nan=False),
    st.dictionaries(
        st.sampled_from(("EUR", "JPY", "GBP", "HKD", "KRW")),
        st.floats(min_value=0.01, max_value=2000, allow_nan=False),
        max_size=5,
    ),
    st.floats(min_value=-5, max_value=5, allow_nan=False),
)
def test_bug24_fx_cny_converts_every_pair_and_skips_bad_divisors(usdcny, others, cny_change):
    # Bug #24 (8dc3aad) layers/fx.py:_fx_cny：cny["USD"] 就是 USD/CNY；JPY100 = USD/JPY*100；
    # 缺失或 <=0 的除数安全跳过，绝不 ZeroDivisionError
    usd = [{"code": "CNY", "rate": usdcny, "change_pct": cny_change}]
    usd += [{"code": code, "rate": rate, "change_pct": 0.5} for code, rate in others.items()]
    out = _fx_cny(usd)
    by_code = {row["code"]: row for row in out}
    assert by_code["USD"]["rate"] == round(usdcny, 4)
    for code, rate in others.items():
        per = 100 if code in ("JPY", "KRW") else 1
        assert by_code[code]["rate"] == round(usdcny / rate * per, 4 if per == 1 else 2)
        assert by_code[code]["rate"] > 0
    if "JPY" in others:
        assert by_code["JPY"]["rate"] == round(usdcny / others["JPY"] * 100, 2)
    # 零 / 负数除数不能出现在结果里
    bad = _fx_cny([{"code": "CNY", "rate": usdcny}, {"code": "JPY", "rate": 0}])
    assert {row["code"] for row in bad} == {"USD"}
    assert _fx_cny([{"code": "JPY", "rate": 150}]) == []


# ---------------------------------------------------------------- #26–#27 缓存
@FAST
@given(st.lists(finite_float, min_size=1, max_size=12),
       st.text(alphabet="0123456789abcdef", min_size=4, max_size=12))
def test_bug26_embed_cache_roundtrip_and_corruption_is_safe(tmp_path, vector, key):
    # Bug #26 (242a5cf) cluster.py:_embed 磁盘缓存 + layers/cache.py：warm==cold，坏缓存安全返回 None
    from jworld import cluster

    run_dir = tmp_path / str(next(_CACHE_RUNS))
    expected = [float(x) for x in vector]
    cluster._embed_cache_write(run_dir, key, expected)
    assert cluster._embed_cache_read(run_dir, key) == expected

    corrupt = run_dir / "corrupt"
    path = corrupt / key[:2] / f"{key}.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert cluster._embed_cache_read(corrupt, key) is None

    expired = run_dir / "expired"
    path = expired / key[:2] / f"{key}.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"saved_at": 0.0, "vec": expected}), encoding="utf-8")
    assert cluster._embed_cache_read(expired, key) is None


@FAST
@given(st.dictionaries(st.text(min_size=1, max_size=6), st.integers(), min_size=1, max_size=4), aware_dt)
def test_bug26_layer_cache_roundtrip_only_for_cacheable_layers(tmp_path, data, now):
    # Bug #26 (242a5cf) layers/cache.py：cacheable 层 warm==cold；markets/fx 等非缓存层永不落盘
    _layer_cache_write(tmp_path, "yields", data, now)
    hit = _layer_cache_read(tmp_path, "yields", now)
    assert hit is not None and hit[0] == data and 0.0 <= hit[1] < 1e-3

    _layer_cache_write(tmp_path, "markets", data, now)
    assert not (tmp_path / "markets.json").exists()
    assert _layer_cache_read(tmp_path, "markets", now) is None


@FAST
@given(
    st.sampled_from(("closed", "intraday", "prev_close")),
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.integers(min_value=0, max_value=23),
    st.integers(min_value=0, max_value=59),
)
def test_bug27_ashare_cache_fresh_only_for_settled_panel_close(
    session, has_indices, same_day, panel_source, hour, minute
):
    # Bug #27 (7781219) layers/cache.py:_ashare_cache_fresh：
    # 只有「北京时间今天、closed、15:40 之后、breadth.source=panel」的快照才算新鲜
    now = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)  # 16:00 北京时间
    today = now.astimezone(BJ).date().isoformat()
    data = {
        "indices": [{"id": "sse"}] if has_indices else [],
        "session": session,
        "trade_date": today if same_day else "2026-11-28",
        "asof": f"2026-11-29T{hour:02d}:{minute:02d}:00+08:00",
        "breadth": {"source": "panel" if panel_source else "realtime"},
    }
    settled = (hour, minute) >= (15, 40)
    expected = bool(data["indices"]) and session == "closed" and same_day and settled and panel_source
    assert _ashare_cache_fresh(data, now) is expected
