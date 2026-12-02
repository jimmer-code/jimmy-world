# 数据契约（pipeline → web）

pipeline 产出静态版次 JSON 与分发文件，web 纯静态读取，无后端。改字段先同步本文件、`validation/schema.py` 与前端调用方。

## 产物目录（`site/data/`）

| 文件 | 含义与保留策略 |
|---|---|
| `editions/YYYY-MM-DD-HH.json` | 每天 7 档北京时间整点版次（`00/06/09/12/15/18/21`），同档重跑覆盖；保留 45 天。旧 `-am`/`-pm` 只读兼容（排序按 `am=07`、`pm=17`） |
| `latest.json` | 最新版完整拷贝 |
| `index.json` | 版次摘要数组（新在前，最多 210 项）：`[{id, generated, headline, stories}]` |
| `feed.xml` | UTF-8 RSS 2.0：近 24h 要闻（`top` + `deep`，单版 ≤15，合并去重 `guid=event_key`，总 ≤60 条，`pubDate=first_seen`） |
| `llms.txt` | 面向 Agent 的 Markdown 站点清单与本期摘要 |
| `seo/` | 慢轨产出的静态发现文件与零 JS HTML 专题页：`robots.txt`、`sitemap.xml`、`llms.txt`、`data/{shipping,fed,calendar,ashare}/index.html`、`topics/<id>/index.html`、`editions/<YYYY-MM-DD>/index.html`（由 Caddy 映射到根路径）；首页 `index.html` 由 `seo_pages.py` 基于构建产物 `index.tpl.html` 幂等注入首屏摘要与 JSON-LD |
| `calendar-live.json` / `market-live.json` | 首尔常驻双快轨侧挂文件（Caddy `no-cache`，`publish.sh` 不覆盖） |
| `countries.json` | 静态国家边界（台湾已并入 `CHN` MultiPolygon，`web/` 自带） |

全部文件原子写（同目录临时文件 + `chmod 0644` + `os.replace`）并同步 `.gz/.zst/.br` 预压缩副本。

## Edition JSON 契约

```jsonc
{
  "version": 1,
  "id": "2026-11-30-15",
  "edition_type": "pm",                       // "am" (HH<12) | "pm" (HH>=12)
  "generated": "2026-11-30T07:00:09Z",        // UTC ISO
  "model": "deepseek-v4.1-flash",
  "stats": { "headlines": 1778, "feeds": 72, "stories": 30, "links": 27, "clusters": 1274, "jev_calls": 454, "deep_stories": 10, "ok_feeds": ["Reuters", "..."], "gate_violations": 0, "gate_fixed": 5, "git_sha": "abc1234" },
  "headline": "40-80字「世界大事」总述",
  "headline_china": "40-80字「中国视角与市场」总述",  // 可选；与 top_china 前 5 对齐，过同一事实闸门
  "top": [0, 1, 2, 3, 4],                     // 世界大事前 5，恒等于 top_world[:5]（多源优先、非反转、每主线至多1席；无国内保底）
  "top_world": [0, 1, 2, 3, 4, 8, 9, 11, 13, 15], // 可选，最多10件，按 scores.importance 排序
  "top_china": [6, 0, 3, 1, 2, 7, 8, 10, 12, 14],  // 可选，最多10件，按 scores.importance_china 排序；前5保留涉华≥75保底1席
  "hot": [3, 0, 5, 1, 2],                     // 热议榜 story id，按 scores.heat 降序
  "stories": [{
    "id": 0, "title": "≤20字中文", "brief": "核心事实", "why": "逻辑与影响", "market_reaction": "具体市场反应或空串", "watch_next": "后续催化或空串",
    "tier": "deep",                           // deep(8-12) | brief(15-20)
    "cat": "economy",                         // conflict|politics|economy|tech|disaster|society|science
    "imp": 8,                                 // 1-10，由 scores.importance 单调不减映射
    "severity": "major",                      // urgent | major | normal（与 imp 解耦，见下文）
    "scores": { "importance": 84.3, "importance_china": 76.8, "china_investor": 3.8, "heat": 91.2, "impact": 4.4, "materiality": 4.5, "durability": 4.0, "market": 4.6, "heat_trend": "up", "heat_delta_pct": 23.5 },
    "sources_unique": 5, "n": 19, "pinned": false, "is_china": true,
    "place": "城市，国家", "country": "中国", "iso3": "CHN", "lat": 39.9, "lng": 116.4, "region": "asia",
    "thread": "a-share-surge",                // threads[].id 或 null（单归属，同一事件不跨多主线）
    "sources": [{ "name": "Reuters", "title": "原标题", "url": "https://...", "zh": false, "published_at": "UTC ISO | null" }],
    "first_published_at": "UTC ISO | null", "published_at": "UTC ISO | null",
    "first_seen": "UTC ISO", "event_key": "first_seen#id", "status": "new|developing|ongoing"
  }],
  "links": [{ "a": 0, "b": 2, "reason": "≤24字关联原因", "kind": "cause|same_thread|market|response" }],
  "threads": [{ "id": "ascii-slug", "name": "≤8字", "note": "今日进展", "story_ids": [0, 2], "history": [{ "edition": "id", "note": "..." }] }],
  "data": {
    "quakes":      [{ "lat": 0, "lng": 0, "mag": 5.1, "place": "...", "place_zh": "...", "time": "ISO", "depth": 10 }],
    "disasters":   [{ "lat": 0, "lng": 0, "type": "TC|FL|WF|VO|DR", "name": "...", "name_zh": "...", "level": "Green|Orange|Red", "level_zh": "...", "country": "...", "country_zh": "..." }],
    "chokepoints": [{ "name": "...", "name_zh": "...", "lat": 0, "lng": 0, "week": 2.3, "base": 3.8, "tanker": 1.1, "container": 0.2, "asof": "YYYY-MM-DD", "lag_days": 9, "spark": [] }],
    "yields":      { "US": { "date": "YYYY-MM-DD", "curve": [["2Y", 2, 4.63], ["10Y", 10, 4.92]], "source_label": "美国财政部收盘曲线" } }, // US/DE/JP/CN；source_label 可选：德国央行 / 日本财务省 / 中债登（兜底时为东方财富）
    "fx":          { "asof": "ISO", "usd": [], "cny": [{ "code": "USD", "name": "美元", "per": 1, "rate": 6.6621, "change_pct": -0.07 }], "pairs": [{ "pair": "EUR/USD", "name": "欧元兑美元", "rate": 1.0959, "change_pct": 0.53 }] },
    "markets":     { "asof": "ISO", "commodities": [{ "id": "brent", "name": "布伦特原油", "price": 91.737, "change_pct": 1.43, "unit": "美元/桶", "trade_date": "YYYY-MM-DD",
                       "bj_time": "YYYY-MM-DD HH:MM", "session": "intraday|close", "prev_close": 90.44, "instrument": "期货|现货", "venue": "ICE|NYMEX|COMEX|上金所 Au99.99|LME" }], // gold_cny 为上金所 Au99.99（新浪 gds_AU9999）现货，与国际 gold 并存
                     "indices": [{ "id": "ndx", "name": "纳斯达克", "price": 23603.2, "change_pct": -2.02, "region": "americas", "iso": "USA", "trade_date": "YYYY-MM-DD", "session": "intraday|close", "bj_time": "YYYY-MM-DD HH:MM" }],
                     "crypto": [], "dxy": { "name": "美元指数", "price": 104.24, "change_pct": -0.08, "bj_time": "YYYY-MM-DD HH:MM", "prev_close": 104.4323, "source": "新浪 DINIW" },
                     "world": [{ "iso": "KOR", "label": "韩", "name": "韩国KOSPI", "price": 5006.03, "change_pct": 6.32, "trade_date": "YYYY-MM-DD", "session": "close", "extra": [] }] },
    "ashare":      { "asof": "ISO", "trade_date": "YYYY-MM-DD", "session": "closed|intraday|prev_close", "indices": [], "turnover_bn": 16550.9, "prev_turnover_bn": 15527.0, "turnover_delta_bn": 1023.9, "turnover_source": "panel|realtime",
                     "breadth": { "up": 4306, "down": 780, "flat": null, "limit_up": 151, "limit_down": 7, "source": "panel|realtime" },
                     "national_team": { "date": "YYYY-MM-DD", "session": "pre|open|lunch|closed", "p": 0.11, "level": "on|likely|maybe|off", "title": "没看到", "confirm": { "d": "YYYY-MM-DD", "net": 161.0, "netN": 21 }, "source": "panel.kangupiao.cn" },
                     "leaders": [], "laggards": [], "policy_highlights": [{ "title": "...", "impact": "..." }] },
    "calendar":    { "asof": "ISO", "window_label": "...", "economic": [], "fed_speakers": [], "earnings": [] },
    "fed_rates":   { "asof": "ISO", "source": "polymarket|kalshi", "current": { "low": 3.75, "high": 4.0, "effr": 3.88 }, "next_meeting": { "id": "2026-12", "date": "2026-12-09", "release_at": "ISO", "time_bj": "YYYY-MM-DD HH:MM", "has_sep": true, "outcomes": [], "consensus": {}, "scenarios": {} }, "meetings": [], "last_decision": {}, "dot_plot": {} },
    "us_macro":    { "asof": "ISO", "source": "fred", "items": [{ "id": "cpi", "series": "CPIAUCSL", "name": "CPI 同比", "value": 3.7, "prev": 3.4, "change": 0.3, "unit": "%", "freq": "M|Q|W", "period": "YYYY-MM-DD", "spark": [], "url": "...",
                     "latest_raw_period": "YYYY-MM-DD", "note": "10月因2025年同期缺值无同比，暂示9月同比；10月环比+0.35%" }] }, // latest_raw_period / note 仅在原始序列比同比新时出现
    "fed_hawk_dove": { "asof": "ISO", "date": "YYYY-MM-DD", "index": 3.19, "stance": "hawkish|dovish|neutral", "flow": 2.69, "dispersion": 1.65, "last_meeting": { "date": "2026-10-28", "decision": "hold", "index": 2.61 }, "change_since_meeting": 0.58, "next_meeting": "2026-12-09", "history": [["YYYY-MM-DD", 3.19]], "decisions": [{ "date": "2026-09-16", "decision": "hike|cut|hold", "bp": 25 }], "source": "macromargin", "source_label": "宏观边际 MacroMargin", "url": "..." },
    "derived_facts": { "macro_releases": [], "ashare_volume_trend": {}, "ashare_national_team": {}, "us_yield_curve": {}, "fx_facts": [], "commodity_facts": [], "index_facts": [], "fed_rates": {} },
    "sources_used": ["公开新闻报道", "圣路易斯联储 FRED", "..."]  // 可选：本版真实生效的数据来源，页脚照此渲染
  },
  "data_notes": { "ashare": "", "calendar": "", "markets": "", "chokepoints": "", "yields": "", "fx": "", "quakes": "" }
}
```

## 核心口径与不变量

- **缺值原则**：任何字段拿不到输出 `null` 或空数组，不编造；某层抓取失败可回退上一版缓存（保留原 `asof`），否则 `null`，前端隐藏对应卡片。所有新增字段保持向后兼容。
- **`stats.git_sha` 可选**：生成该版次的 pipeline 短 SHA；优先取 `JW_GIT_SHA`，再取 `pipeline/.git_sha`，最后取本地 `git rev-parse --short HEAD`，都拿不到时省略。
- **全站北京时间**：`bj_time` 为 `YYYY-MM-DD HH:MM`（盘中＝抓取时刻，收盘＝当地收盘换算北京时间）；`close` 时刻永不晚于当前时刻。`published_at > generated + 10min` 视为脏时间丢弃；`first_seen <= generated`。
- **观测值口径（全部可选，旧版次缺字段照常渲染）**：
  - `markets.commodities[]` 带 `bj_time`（新浪报价自身的北京时刻）、`session`（报价距抓取 ≤30 分钟为 `intraday`，否则为休市前最后一笔 `close`）、`prev_close`（新浪 `[7]`，期货为昨结、现货为昨收）、`instrument` 与 `venue`（取自 `layers/markets.py:COMMODITY_SPECS`）；`markets.dxy` 带 `bj_time`、`prev_close`（新浪 DINIW `[3]`，4 位小数）、`source`。`derived_facts.commodity_facts[].text` 与 `data_notes.markets` 的美元指数句同步带上这些口径。
  - `yields.<CC>.source_label` 标明官方收盘曲线来源；`us_macro.items[]` 的同比缺去年同期基数时，`period` 停在最近可算月份，另给 `latest_raw_period` 与确定性中文 `note`（能算就附最新月环比）。
  - `data.sources_used` 由 `layers/runner.py:LAYER_SOURCES` 注册表按本版非空数据层确定性派生（`collect_sources_used`），恒以「公开新闻报道」开头、按注册表顺序去重；`web/js/main.js` 用它渲染 `#footSources`，缺字段时回退 `index.html` 静态清单。
- **单一真相**：同交易日 `ashare.indices[sse]`、`markets.indices[sse]`、`markets.world[CHN]` 强制同步（`layers/runner.py:_sync_sse_single_source`）；`markets.indices` 与 `markets.world` 共享单次行情抓取。
- **数值守恒**：
  - `fed_rates.next_meeting.outcomes` 5 档概率经 Hamilton 最大余数归一，十分位总和恒为 `100.0`（`hawkish + consensus + dovish == 100.0`）。
  - `ashare.turnover_delta_bn == round(turnover_bn - prev_turnover_bn, 2)`；`prev <= 0` 或 `intraday` 时 `ashare_volume_trend.state = "unknown"`。
  - `us_yield_curve.spread_3m10y_bp` 仅在曲线含 `3M (0.25)` 期限时输出，否则 `null`；`fx` 换算严防零/非有限分母。
  - `laggards[].lead_stock` 非空时必有 `lead_pct <= 0`。
  - `fed_hawk_dove` 来自宏观边际 MacroMargin 公开 JSON（`ocmacro.com/data/fed-hawk-dove.json`，免注册、注明出处可免费引用）：`index` ∈ [−10, +10]，正鹰负鸽、与加息降息基点无关；`stance` 按 `index` 正负确定性给出；`change_since_meeting == round(index - last_meeting.index, 2)`；`history` 为近 365 天读数升序，`decisions` 为同期议息结果（`hold` 的 `bp=0`）。
- **时间线、衰减与热度**：
  - `world-feed.json` 硬截断 `NEWS_HOURS + WORLD_FEED_GRACE_HOURS`；跨转折点反转簇对中较旧簇标 `superseded`，不进 `top`。
  - `scores.importance` 是世界大事主分；可选 `importance_china`（0-100）与 Jev 原子分 `china_investor`（1-5）构成中国视角。`top` 恒等于 `top_world[:5]`；`top_world` 不使用国内保底，`top_china` 前 5 保留 `DOMESTIC_SLOT_MIN` 国内保底。`pick_top(n=10)` 前 5 席每主线至多 1 席、第 6–10 席放宽至每主线至多 2 席，两段各自按对应视角分降序，前 5 严格等于 `pick_top(n=5)`。
  - 重要性按最新报道年龄衰减（>24h ×0.8，>36h ×0.6，基于不可变 `base_importance` / `base_importance_china` 防跨版二次舍入漂移），同一目标折扣幂等作用于双分。
  - `status`：未对上上一版为 `new`；对上且 `published_at > prev.generated` 为 `developing`，否则 `ongoing`。
  - `heat_trend` 仅在两版 `ok_feeds` Jaccard 重叠 ≥50%（或过渡期信源数差 ≤40%）时比较，±15% 内为 `flat`，不可比时 `unknown` 且 `heat_delta_pct=null`。
- **`severity` 分级**（`validation/normalizers.py`）：`urgent` 仅限 `cat ∈ {conflict,disaster,economy}` 且 `imp ≥ 8` 且命中本类高危信号（单字「核」不触发，每版 ≤3 件）；其余 `imp ≥ 7` 为 `major`，否则 `normal`。旧版缺 `severity` 时前端不推断 `urgent`。
- **`data_notes`**：7 个键全部由 `data_notes.py` 纯 Python 确定性生成，不经 LLM。

## 语义事实闸门（`pipeline/jworld/validation/`）

输出前经 `normalizers.py`（补口径、同步成交额/涨跌家数、剥时钟、清冲突历史分句）+ `rules.py` 14 条注册规则（`volume / team / inversion / fx / natgas / oil / index_basis / cap_basis / streak_basis / meta / english / wording / grounding / relative_time`）+ `gate.py`（局部重写 → 删句降级 → 兜底重校验收敛，目标 `gate_violations == 0`）。过时事件的 `title` 与 `brief` 豁免 `SAME_DAY_CHECKS`（`volume / team / oil`）；`title` 或 `brief` 带早于本版北京日期的显式日期、过去时间标记，或 `published_at` 早于本版北京交易日（无 A 股交易日时为本版北京日期）即视为过时事件；范围含 `ashare.policy_highlights`；`headline_china` 与 `headline` 走同一 grounding corpus。

## 日程快轨

`data/calendar-live.json`（`pipeline/jworld/calendar_live.py`，纯标准库，首尔常驻 systemd）：
- 结构：`{schema: 1, asof, mode: "idle|burst", next_release_at, window: {from, to}, sources: {economic, earnings}, economic: [...], earnings: [...]}`（不含 `fed_speakers`）。
- 数值比较 `surprise(actual, forecast)` 支持科学计数法与 `K/M/B` 量纲量子四舍五入，只表数值方向（`beat / miss / inline`），不表利好利空。
- 调度：常规 30min（或睡到下一发布时刻 +5s）；发布窗口内（宏观 +15min / 财报 +45min）未出数时 45s burst。
- 前端合并（`web/js/livecal.js`）：仅最新版次叠加；按 `id` 合并状态与实际值并保留版次中文名；`asof` 超 2h 失效；往期严格隔离。

## 实时大盘

`data/market-live.json`（`pipeline/jworld/market_live.py`，纯标准库，首尔常驻 systemd）：
- 结构：`{schema: 1, asof, asof_bj, cn: {session, trade_date, quote_time_bj, span, hours_bj, close_bj, turnover_bn, indices: [{id, name, price, prev_close, change, change_pct, high, low, time_bj, spark}]}, us: {...}, nt: {date, level, title, p, mkt, mkt_delta, series, source}}`。
- 调度：盘中 30s、盘前/午休 60s、休市 5min。
- 前端（`web/js/marketlive.js`）：仅最新版次展示，`asof` 超 15min 隐藏；国家队仅在 `nt.date == cn.trade_date` 时显示；同交易日时下方 A 股卡自动去重（隐去指数/成交额/国家队徽章）。

## 上游只读接口

| 上游 | 用途与关键字段 |
|---|---|
| `https://news.acity.me/world-feed.json` | 72h 中文译稿（`published_at / title_zh / lead_zh / source / canonical_url`）；接口正常但窗口为空时不回退无时间戳 `search.json` |
| `https://panel.kangupiao.cn/nt/live.json` | 交易日实时成交额与国家队判断（`date / session / mkt / prev_mkt / mkt_delta / p / level / title / confirm`）；首尔本机直读 `/var/www/panel/nt/live.json` |
| `https://panel.kangupiao.cn/panel.json` | 盘后 18:50 左右的定稿盘面（`asof / breadth.{up,dn,lu,ld,flat} / money.amt / industry.rows`）；仅 `panel.asof == ashare.trade_date` 时接管 |
