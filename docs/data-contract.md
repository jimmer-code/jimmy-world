# 数据约定（pipeline → web）

pipeline 每轮产出一份「版次」(edition) JSON，web 只读这些静态文件，没有后端。

## 文件

```
site/data/
  latest.json              # 最新一版的完整内容（= editions/<最新>.json 的拷贝）
  editions/2026-11-24-09.json
  editions/2026-11-24-21.json
  index.json               # 版次列表，新的在前：[{"id":"2026-11-24-21","generated":"…","headline":"…","stories":28}]
  feed.xml                 # 近 24 小时要闻 RSS 2.0（一件事一条，guid = event_key）
  llms.txt                 # 面向 Agent 的 Markdown 站点清单（数据入口 + 本期摘要）
  countries.json           # 国家边界（静态，web 自带一份，pipeline 不生成）
```

版次 id = 北京时间日期 + 两位小时档（每天 7 档：`00/06/09/12/15/18/21`，如 `2026-11-24-21`）。pipeline **只产出** `-HH` 形式，不再生成 `-am`/`-pm`；同一档重跑覆盖同一个 id。旧版次的 `-am`/`-pm` 后缀只做读取兼容：排序与展示时 `am` 按 7 点、`pm` 按 17 点对待。`index.json` 最多保留 210 版（30 天 × 7 版）；`editions/` 下的文件保留 45 天，每次运行前先与远端双向同步并按实际文件重建 `index.json`，避免历史丢失。

## edition JSON

```jsonc
{
  "version": 1,
  "id": "2026-11-24-21",
  "edition_type": "pm",                           // "am" | "pm"；缺失时可由 id 推导（-HH 档 HH<12 为 am）
  "generated": "2026-11-24T09:50:05Z",            // UTC ISO
  "stats": {
    "headlines": 780, "feeds": 52, "stories": 28, "links": 24,
    "clusters": 148, "jev_calls": 162, "deep_stories": 10,  // 可选
    "ok_feeds": ["Reuters", "彭博（中文）"]                  // 可选：本轮成功产出条目的规范化来源名（排序数组）
  },
  "model": "deepseek-v4.1-flash",                 // 实际生成模型：直连 OpenCode Go 为 deepseek-v4.1-flash；回退 Magpie 网关时为 opencode-go/deepseek-v4.1-flash

  "headline": "40-80 字，本期世界与市场的一句话总述，具体、直白、信息密度高",
  "top": [0, 1, 2, 3, 4],                         // 「今日五件大事」的 story id，按 scores.importance 严格降序
  "hot": [3, 0, 5, 1, 2],                         // 可选：「热议榜」story id，按 scores.heat 严格降序（可能与 top 重叠）

  "stories": [{
    "id": 0,                                      // 本版内唯一的整数
    "title": "伊朗扬言反击美国海上封锁",            // ≤20 字中文
    "brief": "2-3 句讲清核心事实、时间点与关键主体",
    "why": "为什么重要：背后的博弈逻辑、产业链或宏观影响（禁止空话）",
    "market_reaction": "市场怎么反应：结合当日行情或报道写出具体股/债/汇/油金表现；无明显市场反应给空串",
    "watch_next": "后续看点：接下来盯什么时间点或催化；没有给空串",
    "tier": "deep",                               // "deep"（核心深度要闻 8-12 件）| "brief"（地图快讯 15-20 件）
    "cat": "conflict",                            // conflict|politics|economy|tech|disaster|society|science
    "imp": 9,                                     // 1-10，由 scores.importance 严格单调推导（向后兼容字段）
    "severity": "major",                          // urgent|major|normal：语义化紧急程度，与 imp 解耦（规则见下文「severity」）
    "first_published_at": "2026-11-23T08:00:00Z", // 可选：归并素材里最早一篇的发布时间（UTC ISO），没有就 null
    "published_at": "2026-11-24T06:12:00Z",       // 可选：归并素材里最新一篇的发布时间（UTC ISO），没有就 null
    "scores": {                                   // 可选：慢变量 importance（0-100）+ 快变量 heat（0-100）+ 4 维评分（1-5）
      "importance": 88.4, "heat": 92.1,      // importance 算法：核心影响45%（impact 与 market 取高者，双高略加分）+ durability30% + materiality25%，
                                             // 加权分按 1.2–4.35 映射 0–100；materiality<2.6 打折，涉华实质事件最高 +4，头部再成对校准
      "impact": 4.4, "materiality": 4.6, "durability": 4.1, "market": 4.8,
      "heat_trend": "up",                          // 可选：new|up|down|flat|unknown；跨版次同事件 heat 可比口径趋势
      "heat_delta_pct": 23.5                       // 可选：相对上一版 heat 的百分比变化；new/unknown 为 null
    },
    "sources_unique": 7,                          // 可选：归并进来的独立媒体家数
    "pinned": false,                              // 可选：人工置顶（true 时 pick_top 优先）
    "place": "德黑兰，伊朗",                       // 中文「城市，国家」
    "country": "伊朗",                            // 中文国名
    "iso3": "IRN",                                // 与 countries.json 的 properties.iso 一致
    "lat": 35.69, "lng": 51.39,
    "region": "mideast",                          // asia|europe|mideast|africa|americas|oceania|global
    "thread": "us-iran",                          // threads[].id 或 null
    "is_china": false,                            // 涉华
    "n": 19,                                      // 归并进来的报道篇数
    "sources": [{ "name": "Reuters", "title": "原标题", "url": "https://…", "zh": false, "published_at": "2026-11-24T06:12:00Z" }],
                                                 // 最多 8 条：每家独立媒体先取 1 条（中文源排前），不足 8 家再补同媒体第 2 条；published_at 没有就 null
    "first_seen": "2026-11-23T08:00:00Z",         // 这件事第一次出现在哪一版的时间（跨版次延续时保持不变）
    "event_key": "2026-11-23T08:00:00Z#4",        // 可选，跨版次稳定的事件标识（随 first_seen 沿用）；RSS guid 用它。上一版没有时沿用旧 guid「版次:序号」
    "status": "developing"                        // new|developing|ongoing，可选：无对应上一版为 new；有对应事件且 published_at 晚于上一版 generated 为 developing，否则 ongoing
  }],

  "links": [{ "a": 0, "b": 2, "reason": "≤24 字：它们怎么连在一起", "kind": "cause|same_thread|market|response" }],

  "threads": [{
    "id": "us-iran",                              // 稳定的 ASCII id，跨版次保持不变
    "name": "美伊对峙",                            // ≤8 字
    "note": "一句话：这条线今天走到哪了",
    "story_ids": [0, 2],
    "history": [{ "edition": "2026-11-24-am", "note": "上一版这条线的 note" }]   // 最近 6 版，新的在前；去重规则见下文「往期回顾去重」
  }],

  "data": {
    "quakes":      [{ "lat":0,"lng":0,"mag":5.1,"place":"…","place_zh":"…","time":"ISO","depth":10 }],
    "disasters":   [{ "lat":0,"lng":0,"type":"TC|FL|WF|VO|DR","name":"…","name_zh":"…","level":"Green|Orange|Red","level_zh":"红色预警","country":"…","country_zh":"…" }],
    "chokepoints": [{ "name":"Strait of Hormuz","name_zh":"霍尔木兹海峡","lat":0,"lng":0,"week":2.3,"base":3.8,"tanker":1.1,"container":0.2,"asof":"2026-11-15","lag_days":9,"spark":[…42 个日值] }],
    "yields":      { "US": { "date":"2026-11-20","curve":[["2Y",2,4.63],["10Y",10,4.92]] }, "DE": {…}, "JP": {…}, "CN": {…} },   // CN 优先取中债国债收益率曲线（3M/1Y/2Y/3Y/5Y/7Y/10Y/20Y/30Y），失败回退东方财富 2/5/10/30 年；单个国家失败就缺这个 key
    "fx":          { "from":"2026-11-13","to":"2026-11-23","change":{"CNY":0.11}, "rate":{"CNY":7.1}, "cny_rates":{"USD":7.1,"EUR":8.1,"JPY100":4.7,"HKD":0.91,"GBP":9.2},
                     // from/to/change/rate 是一周窗口（ECB 参考价）；网页卡片只用下面三组「当日」数据，导语与表格同一时间维度（当日）
                     "asof":"2026-11-24T10:50:00Z",
                     // usd：美元基准原始报价（新浪实时），rate = 1 美元换多少该货币，change_pct = 美元相对该货币当日涨跌（正 = 美元走强）
                     "usd":[{"code":"CNY","name":"在岸人民币","unit":"元","rate":6.6621,"change_pct":-0.07,"date":"2026-11-24"}],   // code ∈ CNY/CNH/JPY/EUR/GBP/HKD/KRW
                     // cny（新，人民币视角，网页默认）：per 个该外币 = rate 元；change_pct = 该外币相对人民币当日涨跌（正 = 外币升值 / 人民币贬值）
                     // 全部由 usd 确定性换算：X/CNY = USDCNY / USDX；涨跌 = (1+USDCNY%)/(1+USDX%) − 1
                     "cny":[{"code":"USD","name":"美元","per":1,"rate":6.6621,"change_pct":-0.07},
                            {"code":"EUR","name":"欧元","per":1,"rate":7.3009,"change_pct":0.46},
                            {"code":"JPY","name":"日元","per":100,"rate":4.19,"change_pct":0.12}],   // code ∈ USD/EUR/JPY/GBP/HKD/KRW；JPY、KRW per=100
                     // pairs（新，国际惯例报价）：EUR/USD、GBP/USD 为 1 欧元/英镑换多少美元，USD/JPY、USD/CNY 为 1 美元换多少；change_pct 为该报价的当日涨跌
                     "pairs":[{"pair":"EUR/USD","name":"欧元兑美元","rate":1.0959,"change_pct":0.53},
                              {"pair":"GBP/USD","name":"英镑兑美元","rate":1.3094,"change_pct":0.48},
                              {"pair":"USD/JPY","name":"美元兑日元","rate":150.2,"change_pct":-0.12},
                              {"pair":"USD/CNY","name":"美元兑人民币","rate":6.6621,"change_pct":-0.07}] },
    "markets":     { "asof":"2026-11-24T01:20:00Z",
                     // 每个标的都带 trade_date（YYYY-MM-DD，该行情所属的当地交易日），拿不到为 null
                     // 天然气固定 id "natgas"，name 必须是「美国天然气 (Henry Hub)」，unit「美元/百万英热」；不得称作欧洲天然气
                     "commodities":[{"id":"brent","name":"布伦特原油","price":86.53,"change_pct":-0.17,"unit":"美元/桶","trade_date":"2026-11-24"}],
                     // 股指（indices / world / world[].extra）另带 session："intraday"（当地常规交易时段内、行情是当地今天的）或 "close"。
                     // 由 layers._exchange_session 按交易所当地时区与开收盘时间确定性判定（不建节假日表：trade_date 早于当地今天即 close）；
                     // 当地尚未开盘或周末时，即使数据源提前翻到今天日期也回退到上一个工作日（绝不产生未来收盘时间）；trade_date 缺失时同上补齐，股指 trade_date 不再为 null
                     // 盘前 / 周末源返回当天重置价且上一版 markets 有对应交易日收盘快照时，复用上一版真实 price/change_pct，盘前价不得冒充昨收；
                     // fetch_layers 在派生事实前把 ashare.indices[sse] 作为上证单一真相，同交易日强制同步覆盖 indices[sse] 与 world[CHN] 的 price/change_pct
                     // bj_time：口径对应的北京时间「YYYY-MM-DD HH:MM」——盘中＝抓取时刻，收盘＝该交易日当地收盘时刻（美股 11/24 收盘＝"2026-11-25 05:00"）。
                     // 全站给人看的时间以北京时间为准：前端与文案写口径一律用 bj_time，trade_date 只作当地交易日内部判断
                     "indices":[{"id":"ndx","name":"纳斯达克","price":23603.2,"change_pct":-2.02,"region":"americas","iso":"USA","trade_date":"2026-11-24","session":"intraday","bj_time":"2026-11-25 01:06"}],
                     "crypto":[{"id":"btc","name":"比特币","price":61436,"change_pct":0.76,"unit":"美元"}],
                     "dxy":{"name":"美元指数","price":104.24,"change_pct":-0.08},   // price 统一 2 位小数
                     // 地图「股市」专题：每个国家一只代表股指，按 ISO3 给国家上色；time 是 ISO 时间或 YYYY-MM-DD，可为 null
                     // world[].extra 可选：美国等多指数国家的其余指数 [{name,price,change_pct,time,trade_date,session,bj_time}]
                     // indices 与 world 来自同一次抓取：同一指数在两处 price / change_pct 完全一致（不再出现 DAX 两个数）
                     // world 必含（抓得到时）：USA CHN HKG TWN JPN KOR IND DEU GBR FRA AUS BRA CAN SGP；label 是地图上的短国名（「美」「中」「港」「台」…）
                     // TWN 与欧洲、巴西等指数目前只有东方财富一个可用源（新浪 b_* 已陈旧，超 4 天的报价一律丢弃）；东财不可达时这些国家缺席，不用旧数据凑
                     "world":[{"iso":"KOR","label":"韩","name":"韩国KOSPI","price":5006.03,"change_pct":6.32,"time":"2026-11-24T06:30:00Z","trade_date":"2026-11-24","session":"close",
                               "extra":[{"name":"韩国KOSDAQ","price":890.1,"change_pct":1.2,"time":"2026-11-24T06:30:00Z"}]}] },

    "ashare": {                                   // 可选：A 股盘面复盘（抓不到为 null）
      "asof": "2026-11-24T07:05:00Z",
      "trade_date": "2026-11-24",                 // YYYY-MM-DD（09:30 开盘前优先沿用上一交易日完整收盘快照，不拿全零盘前数据覆盖昨收）
      "session": "closed",                        // closed|intraday|prev_close
      "indices": [
        { "id": "sse", "name": "上证指数", "price": 3555.49, "change_pct": 0.47, "amount_bn": 5121.3 }
      ],
      "turnover_bn": 16550.9,                     // 沪深两市总成交额（亿元），优先 panel live.json 的 mkt；收盘后若新浪沪深指数额之和更大（panel 收盘首个快照未定稿）取新浪；拿不到为 null
      "prev_turnover_bn": 15527.0,                // 上一交易日两市成交额（亿元），优先 live.json 的 prev_mkt；拿不到为 null
      "turnover_delta_bn": 1023.9,                // = turnover_bn − prev_turnover_bn（亿元），两者任一缺失就是 null，绝不填 0
      "turnover_source": "panel",                 // panel | realtime：成交额来自哪里
      "breadth": { "up": 4306, "down": 780, "flat": null, "limit_up": 151, "limit_down": 7, "source": "panel" }, // 可为 null；flat 拿不到给 null 而不是 0；source = panel | realtime
      "national_team": {                          // 新：国家队（ETF 护盘）当日判断，来自 panel.kangupiao.cn/nt/live.json；拿不到整体为 null
        "date": "2026-11-24",                     // 判断所属交易日
        "session": "closed",                      // pre|open|lunch|closed（live.json 原样）
        "p": 0.109,                               // 进场概率 0-1，可为 null
        "level": "off",                           // on|likely|maybe|off（live.json 原样）
        "title": "没看到",                         // panel 原文：上班了 / 像在上班 / 有点动静 / 没看到
        "confirm": { "d": "2026-11-23", "net": 161.0, "netN": 21 },   // 最近一个份额已确认日的净申购（亿元），可为 null
        "source": "panel.kangupiao.cn"
      },
      "leaders": [                                // 领涨行业前 5；lead_stock 是板块内涨幅第一的股
        { "name": "钴", "change_pct": 4.21, "lead_stock": "华友钴业", "lead_pct": 10.0 }
      ],
      "laggards": [                               // 领跌行业前 5；lead_stock 必须是板块内真实领跌股（lead_pct ≤ 0），接口不给就 lead_stock / lead_pct 都是 null
        { "name": "煤炭", "change_pct": -1.85, "lead_stock": "中国神华", "lead_pct": -2.1 }
      ],
      "policy_highlights": [                      // 当日 A 股政策/资金/监管要点（0-4 条）
        { "title": "央行净投放流动性", "impact": "短端利率下行，支撑成长与中小盘风险偏好" }
      ]
    },

    "calendar": {                                 // 可选：今晚美股 / 前 12h 到后 36h 的关注日程（抓不到为 null）。慢轨：随版次写死；最新版次在网页上叠加快轨 calendar-live.json（见下文「日程快轨」）
      "asof": "2026-11-24T09:45:00Z",
      "window_label": "今晚美股与未来 24 小时",
      "economic": [                               // 重点宏观数据，窗口 [asof-12h, asof+36h]，按 release_at 排
        // 主源华尔街见闻 macrodatas（中文标题，title_en 为 null）；失败或为空时回退 ForexFactory（英文 title_en，stories.translate_calendar 补中文 title）
        // status 三态：upcoming（未到 release_at）/ pending（已到时刻、还没有 actual）/ released（actual 已出）
        // surprise：只按数值比大小，不代表利好利空——beat = actual 高于 forecast，miss = 低于，inline = 按 forecast 的小数位四舍五入后相等；缺 forecast 或 actual 为 null
        { "id": "wscn-15840", "release_at": "2026-11-24T15:00:00Z", "time_bj": "2026-11-24 23:00",
          "country": "US", "country_zh": "美国", "title": "11月谘商会消费者信心指数", "title_en": null,
          "impact": "medium", "forecast": "92.1", "previous": "91.7", "actual": "103.3", "revised": null,
          "status": "released", "surprise": "beat", "surprise_zh": "高于预期", "source": "wscn" }
      ],
      "fed_speakers": [                           // 美联储官员讲话 / FOMC 日程（只走慢轨，快轨不覆盖）
        // speaker / topic / title 为简体中文；英文原文保留在 speaker_en / topic_en / title_en
        { "time_bj": "2026-11-25 02:00", "speaker": "沃勒（美联储理事）", "speaker_en": "Governor Christopher J. Waller", "topic": "美国经济前景", "topic_en": "Economic Outlook", "title_en": "Speech by Governor Waller", "url": "https://…" }
      ],
      "earnings": [                               // 重点美股财报（市值 ≥ 200 亿美元或核心关注名单），按 release_at 排序
        // name 一律简体中文（内置映射表 + LLM 补译，补译失败时退回 symbol，绝不输出英文全称）；name_en 保留原名
        // time_bj：北京时间近似发布时刻（盘前 bmo = 美东 08:00、盘后 amc = 美东 16:05，按当日夏令时换算）；date 是美东日期，仅留作兼容
        // 时段待定：time_bj 为 null，release_at 内部按美东 16:05 估算（只用于状态与调度）；session 待定且无 eps_forecast 的剔除
        // 已过 release_at 的财报保留，进入 pending / released；status 同上
        // eps_actual / surprise_pct 来自 Nasdaq earnings-surprise（主）/ quote eps（备），必须 fiscal_quarter 一致且公布日在财报日 ±3 天内，否则视为没出
        // 注意：Nasdaq 的实际 EPS 常滞后 1 天左右，所以 pending 可能维持到次日；不编数
        { "id": "earn-DELL-2026-11-24", "date": "2026-11-24", "release_at": "2026-11-24T21:05:00Z", "time_bj": "2026-11-25 05:05",
          "session": "amc", "session_zh": "盘后", "symbol": "DELL", "name": "戴尔", "name_en": "Dell Technologies Inc.",
          "market_cap_b": 176.77, "fiscal_quarter": "Oct/2026", "eps_forecast": "$6.55",
          "eps_actual": null, "surprise_pct": null, "status": "upcoming", "surprise": null, "surprise_zh": null }
      ]
    },

    "fed_rates": {                              // 可选：美联储利率预期与 FOMC（抓不到为 null）。概率主源 Polymarket，故障自动回退 Kalshi；全部概率与鹰鸽拆解由 pipeline 确定性算好
      "asof": "2026-11-26T00:40:00Z",
      "source": "polymarket",                   // polymarket | kalshi
      "source_label": "Polymarket",
      "dashboard_url": "https://polymarket.com/zh/dashboards/fed-rates",
      "current": {                              // 纽约联储 EFFR 与现行目标区间；拿不到为 null
        "low": 3.75, "high": 4.00, "effr": 3.88, "asof": "2026-11-24", "source": "nyfed"
      },
      "next_meeting": {
        "id": "2026-12", "date": "2026-12-09",   // 美东决议日
        "release_at": "2026-12-09T19:00:00Z",   // 决议公布时刻 UTC（美东 14:00，ZoneInfo 自动处理夏令时）
        "time_bj": "2026-12-10 03:00",          // 北京时间 YYYY-MM-DD HH:MM
        "has_sep": true,                        // 是否含点阵图 / 经济预测 SEP（美联储官网日期带 *）
        "volume_usd": 60787385,                 // Polymarket 美元成交额；Kalshi 回退或拿不到为 null
        "url": "https://polymarket.com/event/fed-decision-in-december",  // 可为 null
        "outcomes": [                           // 固定 5 档顺序；prob 为归一化后的 0-100（1 位小数），delta_1d 为 24h 概率变动（百分点）
                          // range = 现行区间 + bp/100，current 缺失为 null；±50bp 档语义为「以上 / 以下」
          { "key": "cut_50p", "bp": -50, "label": "降息 ≥50bp", "prob": 0.2, "delta_1d": 0.0, "range": [3.25, 3.50] },
          { "key": "cut_25", "bp": -25, "label": "降息 25bp", "prob": 0.3, "delta_1d": 0.0, "range": [3.50, 3.75] },
          { "key": "hold", "bp": 0, "label": "维持不变", "prob": 5.7, "delta_1d": 1.5, "range": [3.75, 4.00] },
          { "key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 91.5, "delta_1d": -2.0, "range": [4.00, 4.25] },
          { "key": "hike_50p", "bp": 50, "label": "加息 ≥50bp", "prob": 2.4, "delta_1d": -0.1, "range": [4.25, 4.50] }
        ],
        "consensus": {                          // 概率最高档；target_low/high 取自该档 range，current 缺失为 null
          "key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 91.5, "delta_1d": -2.0,
          "target_low": 4.00, "target_high": 4.25
        },
        "scenarios": {                          // 相对 consensus.bp 的确定性拆解：hawkish=更高档概率和，dovish=更低档概率和
                                                // 文案随主流档位变化；主流已在 ±50bp 极值时对应外侧为 prob=0,label=null,target_note=null
          "hawkish": { "prob": 2.4, "label": "加息 ≥50bp", "target_note": "升至 4.25% 以上" },
          "dovish": { "prob": 6.2, "label": "维持不变或降息", "target_note": "维持 3.75%–4.00% 或更低" }
        },
        "kalshi_consensus": {                   // 仅主源为 Polymarket 且 Kalshi 也匹配到同一会议时给出；否则 null
          "key": "hike_25", "label": "加息 25bp", "prob": 91.5
        }
      },
      "meetings": [                             // 未来最多 4 场有市场定价的会议（含 next_meeting，按日期升序）
        { "id": "2026-12", "date": "2026-12-09", "release_at": "2026-12-09T19:00:00Z", "time_bj": "2026-12-10 03:00",
          "has_sep": true, "consensus_key": "hike_25", "consensus_label": "加息 25bp", "consensus_prob": 91.5,
          "hike_prob": 93.9, "hold_prob": 5.7, "cut_prob": 0.5, "delta_1d": -2.0 }
      ],
      "last_decision": {                        // 最近已落地决议（Kalshi settled），拿不到为 null
        "id": "2026-10", "date": "2026-10-28", "time_bj": "2026-10-29 02:00",
        "actual_key": "hold", "actual_bp": 0, "actual_label": "维持不变",
        "expected_key": "hold", "expected_bp": 0, "expected_label": "维持不变", "expected_prob": 97.0,
        "surprise": "inline", "surprise_zh": "符合预期", "source": "kalshi"
                                                // surprise 确定性比较 actual_bp 与 expected_bp：高=hawkish（偏鹰），低=dovish（偏鸽），等=inline
      },
      "dot_plot": {                             // 美联储最新官方 SEP 点阵图（federalreserve.gov fomcprojtabl*.htm），拿不到为 null
        "meeting_date": "2026-09-16", "label": "2026年9月", "prev_label": "6月",
        "url": "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260916.htm",
        "participants": 18,
        "columns": [                            // 横轴各年 + 长期（key="longer_run"）；median 由真实点阵精确算得，prev_median 取自上期 SEP 对照
          { "key": "2026", "label": "2026", "median": 4.125, "prev_median": 3.8, "dots": [[3.875, 2], [4.125, 12], [4.375, 4]] }
        ]
      }
    },

    "us_macro": {                               // 可选：美国经济基本面（2026-11-27 新增，抓不到为 null）。来源圣路易斯联储 FRED 公开 CSV，免注册；
      "asof": "2026-11-27T10:00:00Z",           // 同比 / 环比 / 月度增量 / 单位换算全部由 pipeline 确定性算好，web 只展示；单项抓不到就不出那一项
      "source": "fred", "source_label": "圣路易斯联储 FRED",
      "items": [                                // 顺序与 id：cpi / core_cpi / core_pce（同比 %）、unemployment（%）、payrolls（较上月增量，万人）、
                                                // jobless_claims（周度，万人）、gdp（实际 GDP 季环比折年率 %）、retail_sales（环比 %）、mortgage30（%）、sentiment（指数）
        { "id": "cpi", "series": "CPIAUCSL", "name": "CPI 同比", "value": 3.7, "prev": 3.4, "change": 0.3,
          "unit": "%",                          // % | 万人 | ""（指数）
          "freq": "M",                          // M 月 | Q 季 | W 周
          "period": "2026-09-01",               // 该值所属期：月度 = 当月 1 日、季度 = 季初、周度 = 截止日；缺同比基期的月份（如 FRED 缺 2025-10 CPI）自动往前退一期
          "spark": [2.9, 3.0],                  // 最近 24 月 / 26 周 / 12 季，和 value 同口径
          "url": "https://fred.stlouisfed.org/series/CPIAUCSL" }
      ]
    },

    // 新：确定性事实层。全部由 layers.compute_derived_facts(data) 用纯 Python 从上面的数据算出，LLM 只能引用、不许自己推。
    // 每项都有 text：可以直接写进正文的中文陈述；数据缺失时 state="unknown"，text 写明「缺失：禁止判断…」，web 不展示 derived_facts
    "derived_facts": {
      "macro_releases": [                        // 前 12h 内已公布（status=released）的高影响宏观数据，最多 6 条；没有就是空数组
        { "id": "wscn-15901", "release_at": "2026-11-25T13:30:00Z", "country_zh": "美国", "title": "10月核心PCE物价指数环比",
          "actual": "0.4%", "forecast": "0.3%", "previous": "0.3%", "surprise": "beat",
          "text": "美国10月核心PCE物价指数环比公布 0.4%，高于预期 0.3%（前值 0.3%）" }
      ],
      "ashare_volume_trend": { "state": "up", "turnover_bn": 16550.9, "prev_turnover_bn": 15527.0, "delta_bn": 1023.9,
                               "text": "两市成交 1.66 万亿元，较上一交易日放量 1024 亿元" },          // state: up|down|flat(|Δ|<1%)|unknown
      "ashare_national_team": { "state": "off", "date": "2026-11-24", "p": 0.109, "title": "没看到",
                                "text": "今日未见国家队明显进场（panel 判断：没看到，概率 0.11）" },      // state: on|likely|maybe|off|unknown（同 level）
      "us_yield_curve": { "shape": "far_inverted", "near_inverted": false, "far_inverted": true,
                          "spread_2s10s_bp": 29, "spread_3m10y_bp": 55, "cn_us_10y_bp": -310,
                          "text": "美债曲线近端未倒挂（2年–10年 +29bp），超长端 20 年高于 30 年" },
                          // near_inverted：3M（或最短的 ≤1Y 期限）> 2Y，或 2Y > 10Y
                          // far_inverted：20Y > 30Y，或 10Y > 30Y
                          // shape：near_inverted 优先；否则 far_inverted；都没有为 normal；数据不足为 unknown
      "fx_facts": [ { "pair": "EUR/USD", "rate": 1.0959, "change_pct": 0.53, "text": "欧元兑美元上涨 0.53% 至 1.0959" } ],   // 与 fx.pairs 一一对应
      "commodity_facts": [ { "id": "natgas", "name": "美国天然气 (Henry Hub)", "price": 3.603, "change_pct": 2.27,
                             "text": "美国 Henry Hub 天然气上涨 2.27% 至 3.603 美元/百万英热" } ],      // markets.commodities 每项一条
      "index_facts": [ { "id": "ndx", "name": "纳斯达克", "price": 23603.2, "change_pct": -2.02, "trade_date": "2026-11-24", "session": "intraday",
                         "bj_time": "2026-11-25 01:06", "basis": "北京时间11月25日01:06盘中",
                         "text": "纳斯达克下跌 2.02% 至 23603.2 点（北京时间11月25日01:06盘中）" } ],     // markets.indices 每项一条；写稿引用涨跌必须照带括号里的北京时间口径
      "fed_rates": { "state": "ready", "consensus_key": "hike_25", "consensus_prob": 91.5, "hawkish_prob": 2.4, "dovish_prob": 6.2,
                     "text": "现行联邦基金目标区间为 3.75%–4.00%；下次 FOMC 决议将于北京时间 12月10日 03:00 公布；…" }
                                                // fed_rates 数据缺失时 state="unknown", text=""（不输出禁止判断噪声）
    }
  },
  // 七个数据卡导语，全部由 data_notes.build_data_notes(data, edition_type) 用纯 Python 从 data 与 derived_facts 确定性拼出，不经 LLM（见下文「data_notes」）
  "data_notes": {
    "ashare": "A股11月24日收盘：上证指数上涨 0.47% 至 3555.49 点；两市成交 1.66 万亿元，较上一交易日放量 1024 亿元；…",
    "calendar": "日程（北京时间）：已公布：…；今晚待公布：…；美联储讲话：…；重点财报：…。",
    "markets": "纳斯达克下跌 2.02% 至 23603.2 点（北京时间11月25日05:00收盘）；…",
    "chokepoints": "船舶通行数据截至11月15日，滞后9天：…",
    "yields": "美债曲线近端未倒挂（2年–10年 +29bp）…；美国国债2年4.63%、10年4.92%（截至11月20日，滞后5天）；…",
    "fx": "当日行情（北京时间11月25日05:50）：欧元兑美元上涨 0.53% 至 1.0959；…",
    "quakes": "本期收录全球4.5级以上地震21次，最强6.5级：…"
  }
}
```

## 热度趋势与静态分发

- `stats.ok_feeds` 是可选的排序字符串数组：本轮成功产出新闻条目的规范化来源名。它只用于跨版次热度口径判断，缺失时旧前端与旧校验器必须忽略。
- `stories[].scores.heat_trend` 是可选的 `new|up|down|flat|unknown`，`heat_delta_pct` 是可选数字或 `null`。同一事件跨版次延续时，只有两版健康信源集合重叠占比 ≥50% 才比较；旧版次还没有 `ok_feeds` 的过渡期，只允许在本版成功信源数相对上一版相差不超过 40% 时比较。`heat` 缺失、为 0 或口径不可比时写 `unknown` 且 `heat_delta_pct=null`，不得把信源抓挂 / 恢复伪造成热度暴涨或暴跌。可比较时 `>15%` 为 `up`、`<-15%` 为 `down`，其余为 `flat`；新事件为 `new`。
- `data/feed.xml` 是 UTF-8 RSS 2.0：channel 为「今日世界」（带 `atom:link rel="self"`），`lastBuildDate` 取本版 `generated`；每一版以 `top` 优先、其余 `tier="deep"` 补足取最多 15 条，本版在前、再并入近 24 小时内带 `event_key` 的往期版次，同一 `event_key` 只留最新一版的写法，整个 feed 最多 60 条。每条含标题、`#e=<edition>&s=<story>` 站内链接（指向该事件所在的版次）、guid = `event_key`（缺失回退 `edition:story`）、pubDate = `first_seen`（首次入站时间，缺失回退 `generated`）、中文类别与 HTML description（`brief` 段落 + 为什么重要 / 市场反应 / 后续看点 + 地点）。首页 `<head>` 用 `<link rel="alternate" type="application/rss+xml">` 声明，页脚有订阅链接。
- `data/llms.txt` 是面向 Agent 的 Markdown 清单：站点简介、`latest.json` / `index.json` / `market-live.json` / `calendar-live.json` / `feed.xml` 数据入口表、本期版次 ID 与北京时间更新时间、总述、今日五件大事和核心主线。
- `feed.xml` 与 `llms.txt` 随每次 `edition.save()` 用同目录临时文件 + `os.replace` 原子重写，并像 JSON 一样同步 `.gz/.zst/.br` 预压缩副本（压缩器存在时）。

## 规则

- 生成模型默认直连 OpenCode Go：`deepseek-v4.1-flash`（key 取 `OPENCODE_API_KEY`）；key 缺失时回退 Magpie 网关 `opencode-go/deepseek-v4.1-flash`（`MAGPIE_API_KEY`）。`model` 字段如实记录实际所用，`JW_LLM_PROVIDER=magpie|opencode` 可强制指定。
- 所有给人看的文字都是简体中文。原标题（`sources[].title`、`calendar.*.title_en`）保留原文。
- 任何字段拿不到就给 `null` 或空数组，不要编。`data` 里某一项抓取失败时，pipeline 可回退使用上一版有效缓存（保留原 `asof` 日期），否则输出 `null`，web 要能隐藏对应图层和面板。
- 新增字段（`edition_type`、`stories[].tier` / `market_reaction` / `watch_next` / `scores` / `sources_unique` / `pinned`、`stories[].scores.heat_trend` / `heat_delta_pct`、`stats.ok_feeds`、顶层 `hot`、`data.markets.world[].extra`、`data.ashare`、`data.calendar`、`data.fed_rates`、`data_notes.ashare` / `calendar`）全部向后兼容：旧版次缺失时前端优雅降级。
- `stories` 目标数量为 24–36 件（其中深度要闻 `tier="deep"` 8–12 件），宁缺毋滥，不塞单源弱噪音。
- `links` 两端必须是本版存在的 id，且 `a≠b`，不重复。
- 坐标必须落在 `iso3` 对应国家附近（pipeline 校验，偏离超过范围就改用该国首都/质心坐标）。
- `data.derived_facts`、`stories[].severity` / `published_at`、`data.fx.cny` / `pairs`、`markets.*.trade_date` / `world[].label`、`ashare.prev_turnover_bn` / `turnover_source` / `national_team`、`calendar.earnings[].time_bj` / `name_en` 都是 2026-11-24 新增；`calendar.*[].id` / `release_at` / `status` / `actual` / `surprise*`、`earnings[].fiscal_quarter` / `eps_actual` / `surprise_pct`、`derived_facts.macro_releases`、股指 `session` / `bj_time`、`data.fed_rates` / `derived_facts.fed_rates`、`derived_facts.index_facts`（含 `basis`）是 2026-11-25 新增；`stories[].first_published_at` / `stories[].sources[].published_at` 是 2026-11-29 新增。全部向后兼容：旧版次没有时前端按下文兜底（没有 `status` 就按老样子只显示预期 / 前值）。

## data_notes（确定性生成）

`data_notes` 七个键全部由 `pipeline/jworld/data_notes.py` 的 `build_data_notes(data, edition_type)` 生成，LLM（D 步）不再输出 `data_notes`。某一层缺失或为空时对应键为空串 `""`。

| 键 | 来源与口径 |
|---|---|
| `markets` | `derived_facts.index_facts`（每只股指自带北京时间盘中 / 收盘口径）+ `commodity_facts`（天然气写「美国 Henry Hub」）+ `crypto` 第一项 + `dxy`；不写任何未核实的夜盘 / 期货数字 |
| `ashare` | `ashare.trade_date` + `session` + 主要指数 + `ashare_volume_trend`（`unknown` 不写放缩量）+ `breadth` + 领涨 / 领跌前 3 行业 + `ashare_national_team` + `national_team.confirm`（最近份额确认日净申购） |
| `calendar` | `economic` 已公布（实际 / 预期 / 惊喜）与待公布高影响项、`fed_speakers`、`earnings`；有 `fed_rates` 时末尾追加一句美联储利率预期（现行区间、下次决议北京时间、主流预期与概率），时间一律北京时间 |
| `fx` | 只用当日 `fx.pairs` 与 `fx.cny`，与前端表格同维度；不读 `fx.usd` 原始倒数（如 `GBP 0.7625`），不混 ECB 一周涨跌 |
| `yields` | `us_yield_curve` 的形态 / 利差 + 各国 2Y/10Y/30Y，每国写截至日期，滞后 >2 天注明滞后天数 |
| `chokepoints` | 按「近 7 天日均 vs 前 4 周日均」偏离幅度取前 5，必写截至日期与滞后天数 |
| `quakes` | 按震级降序取前 5 条有 `place_zh` 的地震（不输出英文地名） |

D 步喂给 LLM 的数据摘要（`stories.data_summary`）里 `fx` 也只含 `asof` / `pairs` / `cny`；有 `fed_rates` 时另给精简版 `fed_rates`（来源、现行区间、下次会议主流预期 / 鹰鸽情景、未来路径与上次决议）。

## severity（语义化紧急程度）

`imp` 只表示重要度排序，不再决定「紧急」红标。`severity` 由 pipeline 确定：

| 值 | 条件 | 网页徽章 |
|---|---|---|
| `urgent` | 只给真正的突发高危：冲突显著升级（新开战线、大规模袭击、核/导弹威胁）、重大灾害（死伤众多或红色预警）、极端金融冲击（主要市场单日 ±5% 以上、熔断、主权违约）；`cat ∈ conflict/disaster/economy` 且 `imp ≥ 8` 才有资格，每版一般 0–3 件 | 红色 `紧急` |
| `major` | `imp ≥ 7` 的其它事件 | 中性 `重点` |
| `normal` | 其余 | 不显示 |

判定按 `cat` 分流，各用各的词表，不跨类共享：

- `conflict`：完整的核威胁短语（核武器 / 核弹 / 核打击 / 核威胁 / 核试验 / 核泄漏 / 核设施 / 核危机 / 核威慑 / 拥核，**不认单字「核」**）与空袭、轰炸、导弹、大规模袭击 / 冲突、入侵、开战、宣战、遇袭、恐袭、爆炸、人质、屠杀、政变、戒严、宵禁及对应英文。
- `disaster`：红色预警、紧急状态、死亡、遇难、身亡、丧生、死伤、失联、地震、强震、海啸、台风、飓风、特大洪水、洪水、洪灾、火山喷发、火山、野火、山火、坠机、坠毁、沉船、坍塌及对应英文。
- `economy`：熔断、崩盘、闪崩、主权 / 债务违约、金融 / 货币 / 流动性危机、银行挤兑，或市场语境下单日涨跌幅 ≥ 5%（CPI / GDP / 同比等宏观增速不算）。

「东京核心区」「核心 PCE」「核实 / 审核」都不会命中。

旧版次没有 `severity`：前端一律按 `imp ≥ 7 → major`，否则 `normal`，**不推断 `urgent`**。

## 日程快轨 `data/calendar-live.json`

慢轨是版次里的 `data.calendar`（随每档版次写死不变，流水线每天 7 档，前端公开早晚两期）。快轨是 tencent 上常驻的采集器（`deploy/calendar-live/`，`jworld/calendar_live.py`，只用标准库）独立刷新的侧挂文件，只管「这条数据出没出、出了多少」：

```jsonc
{
  "schema": 1,
  "asof": "2026-11-25T13:31:12Z",              // 本次抓取时刻
  "mode": "burst",                              // idle | burst：当前调度档位
  "next_release_at": "2026-11-25T15:00:00Z",    // 下一条未公布条目的时刻；没有为 null
  "window": { "from": "2026-11-25T01:31:12Z", "to": "2026-11-27T01:31:12Z" },
  "sources": { "economic": "wscn", "earnings": "nasdaq" },   // economic 回退时为 "ff"；抓失败为 null
  "economic": [ /* 同 data.calendar.economic 的条目结构 */ ],
  "earnings": [ /* 同 data.calendar.earnings 的条目结构；name 为内置映射或 symbol，不调 LLM */ ]
}
```

- **不含 `fed_speakers`**：讲话日程和中文译名只走慢轨。
- **写入**：先写同目录临时文件再 `os.replace`，读者永远看不到半截 JSON。Caddy 对它 `Cache-Control: no-cache`；`publish.sh` 和 `run-remote.sh` 都不覆盖它。
- **调度**：没有临近条目时 30 分钟一抓（若下一条更近，就睡到它的 `release_at` + 5 秒）。有条目处在发布窗口内（宏观 `[t, t+15min]`、财报 `[t, t+45min]`）且还没 released 时进入 burst，每 45 秒一抓，直到窗口里全部 released 或窗口过去。
- **合并规则（前端）**：只在看最新版次时叠加；往期版次严格不读快轨。按 `id` 合并：快轨提供 `status` / `actual` / `revised` / `forecast` / `previous` / `surprise*` / `eps_actual` / `surprise_pct`，标题与公司名优先保留版次里的中文；快轨里有而版次里没有的条目（版次之后才进窗口的）追加显示。快轨 `asof` 超过 2 小时视为失效，不叠加。

## 实时大盘 `data/market-live.json`

tencent 上常驻的采集器（`deploy/market-live/`，`jworld/market_live.py`，只用标准库，不调 LLM）写的侧挂文件。行情来自腾讯行情接口（`qt.gtimg.cn` 报价、`web.ifzq.gtimg.cn` 分时），国家队直接读同机 `/var/www/panel/nt/live.json`（读不到时走 `https://panel.kangupiao.cn/nt/live.json`）。

```jsonc
{
  "schema": 1,
  "asof": "2026-11-25T00:01:00Z", "asof_bj": "2026-11-25 08:01",
  "cn": {
    "session": "closed",                 // pre | open | lunch | closed（行情日 ≠ 今天且已过 09:35 视为休市 → closed）
    "trade_date": "2026-11-24", "quote_time_bj": "2026-11-24 16:14",
    "span": 240,                         // 一个交易日的分钟数（美股 390）
    "hours_bj": ["09:30", "15:00"],      // 北京时间开收盘；美股随夏令时 ["21:30","04:00"] / ["22:30","05:00"]
    "close_bj": "2026-11-24 15:00",      // 本交易日收盘的北京时间
    "turnover_bn": 16550.9,              // 两市成交额（亿元），取自国家队 mkt，同一交易日才有
    "indices": [{ "id": "sse", "name": "上证指数", "price": 3548.37, "prev_close": 3538.95, "change": 9.42, "change_pct": 0.27,
                  "high": 3585.22, "low": 3539.01, "time_bj": "2026-11-24 16:14",
                  "spark": [[0, 3540.1], [5, 3551.2]] }]   // [第几分钟, 价格]，5 分钟抽点 + 最后一点
  },
  "us": { /* 同结构：spx / ndx / dji */ },
  "nt": { "date": "2026-11-24", "level": "off", "title": "没看到", "p": 0.109, "mkt": 16550.9, "mkt_delta": 1022.1,
          "series": [{ "t": "09:35", "amt": 109.4, "br": 2.49, "rel": 2.5, "idx": 3578.7, "spike": false }], "source": "panel.kangupiao.cn" }
}
```

- **调度**：任一市场盘中 30 秒一抓，盘前或午间休市 60 秒，其余 5 分钟；分时盘中 55 秒缓存、收盘后 10 分钟。写入同样是临时文件 + `os.replace`，Caddy `no-cache`，`publish.sh` 不覆盖。
- **前端**：只在看最新版次时读；`asof` 超过 15 分钟不出卡。概要句由前端按分时形态（高开 / 低开 / 平开 ±0.2%，冲高回落、探底回升、高走、低走、窄幅震荡）和三大指数方向确定性生成。国家队只在 `nt.date == cn.trade_date` 时显示。

## 时间线

- 每条新闻素材都要有真实发布时间（`news.acity.me` 用 `world-feed.json` 的 `published_at`）。拿不到发布时间的素材不得作为当日行情的解释依据。
- 归并事件写出 `first_published_at`（最早一篇）和 `published_at`（最新一篇），每条 `sources[]` 同步保留该篇的 `published_at`；全部使用 UTC ISO，缺失为 `null`。若发布时间晚于本轮 `generated` 超过 10 分钟，视为脏时间并按缺失处理。
- 写作时每条素材以北京时间标注；早于本版次所属交易日收盘前 24 小时的旧闻只能当背景，不能拿来解释当日行情。
- `world-feed.json` 窗口是 72 小时，pipeline 抓取时硬截断：`published_at` 早于 `NEWS_HOURS`（默认 24）+ `WORLD_FEED_GRACE_HOURS`（默认 2）小时的条目不进流水线。
- 聚类不把同一主题里方向相反、发布时间跨越转折点的报道（如「反弹前暴跌」与「反弹后大涨」）合成一件；这样的簇对里较旧的一簇标为「已被反转」，大幅降权、不进 `top`、不进 headline。
- 重要性按真实发布年龄衰减：事件最新一篇报道（`published_at`）距本版超 24 小时打 0.8 折、超 36 小时打 0.6 折，与 `status` 无关（和 ongoing 隔日衰减取较强一个，不叠乘）。
- `status` 只按事件是否对应上一版与真实报道时间判定：没有对应事件为 `new`；有对应事件且本事件 `published_at` 晚于上一版 `generated` 为 `developing`；不晚于上一版 `generated` 为 `ongoing`。当前或上一版缺少可用时间时，退回标题加正文相似度规则。
- D 步每条事件都带 `[#排名]`、`[北京时间 MM-DD HH:MM]`（缺为 `[时间未知]`）、是否 24 小时内与临时状态；headline 只围绕近期核心大事与确定性行情，threads.note 按北京时间先后叙述。

## 深度要闻（tier）

- C 步深度与快讯分批生成（深度每批 `BATCH_C_DEEP`，默认 4），深度批的 `watch_next` 必填；`market_reaction` 只在确实无直接市场反应时留空。
- 深度卡 `market_reaction` 与 `watch_next` 都为空时：不写入卡片缓存（读到这样的旧缓存视为 miss），并立即单条定向补写一次。
- 重排后新晋 `deep` / `top`、但按快讯写成的事件，同样定向补写深度字段；合并重复事件时保留非空的深度字段。
- 闸门检查 7 降级后，`stats.deep_stories` 按实际 `stories` 重算。

## 往期回顾去重

`threads[].history` 写入一条上一版 note 之前要过两道闸：两版 `generated` 相隔 < 2 小时不写；上一版 note 与本期 note 的字符二元组 Jaccard ≥ 0.6 不写。同一 `edition` 不重复出现。

每条历史 note 每次都按**它所属那一版**的股指数据补北京时间口径（`纳指涨6.51%` → `纳指（北京时间11月24日05:00收盘）涨6.51%`；旧版次没有 `bj_time` 时按该版 `generated` 推算盘中 / 收盘）；补完仍过不了闸门检查 9–11 的旧 note 整条不进往期回顾；同一条里同时写「终结 / 结束 / 止住 + N 连跌 / 连涨」和「重演 / 再现 + N 连跌 / 连涨」这类自相矛盾时间线的，也直接丢弃。

## 语义事实闸门（pipeline 内部）

`validate.py` 在输出前对所有给人看的文字做确定性检查，命中就局部重写，重写后仍命中则删掉该句（降级），并计数到 `stats.gate_violations`（可选整数，最终应为 0）、`stats.gate_fixed`（可选整数）。检查项以 `data.derived_facts` 为准：

1. 放量 / 缩量断言与 `ashare_volume_trend.state` 一致；`unknown` 时禁止出现「放量 / 缩量」。
2. 「国家队进场 / 托底 / 护盘」等当日断言与 `ashare_national_team.state` 一致（`off` / `unknown` 时禁止当日进场断言）。
3. 「（近端）倒挂」断言与 `us_yield_curve.near_inverted` 一致。
4. 「欧元兑美元 / 英镑兑美元」方向与 `fx_facts` 一致，报价数值必须落在该货币对合理区间（EUR/USD、GBP/USD > 1 时不得配 0.9xxx 这类倒数报价）；省略「兑美元」的倒数报价（「英镑0.7625」「欧元报0.9121」）同样拦截，人民币计价（「1欧元合7.30元」）不算。
5. 「欧洲天然气」不得配 Henry Hub 的价格或涨跌。
6. 穿帮词正则：`材料未提供|行情快照|暂无可用|不在当日.*范围内|根据(提供的)?材料`；正文里非专有名词的残留英文单词（如 `plurilateral`）。
7. `tier == "deep"` 但 `market_reaction` 与 `watch_next` 都为空 → 降为 `brief`。
8. 「油价 / 原油 / 布油 / 布伦特 / WTI」在同一分句里的涨跌断言，方向与 `commodity_facts` 中布伦特（缺则 WTI）的 `change_pct` 一致；涨跌幅不足 0.3% 不判方向；明确指向过去（上周 / 昨日 / 此前）、假设预测（若 / 或将 / 预计）、否定句不算当期断言。

9. 股指涨跌口径（全站以北京时间为准）：「纳指 / 标普 / 道指 / 上证 / 恒指 / 日经 / DAX + 涨跌（+幅度）」幅度与本版 `index_facts` 一致且同分句没写时间时，确定性补上 `（北京时间M月D日HH:MM盘中|收盘）`（同一句同一口径只补第一处；标题不补）；幅度对不上本版、又没写时间（多是沿用旧版次数字）→ 违规重写；没写幅度但方向与本版相反（|涨跌| ≥ 1%）→ 违规。
10. 「市值 + 增加 / 增长 / 暴增 / 大增 / 飙升 / 蒸发 / 缩水 / 跌去 + 万亿 / 千亿 / 百亿级金额」（即使没写「单日」）同一分句里没写盘中 / 一度 / 峰值 / 收盘，整句也没有明确历史日期 → 违规（分不清就删掉这一说法）。
11. 「N 连跌 / 连涨」「入熊 / 转熊 / 入牛」同一分句里没有时间限定（盘中、一度、收盘、早盘、尾盘、此前、终结、势将等）→ 违规。

`fact_view` 给提示词的事实行（`lines`）同时带上 `derived_facts.macro_releases[].text`，LLM 写到刚公布的宏观数据时只能引用这些数值。

检查范围包括 `data.ashare.policy_highlights[].title` / `impact`。

事件标题按所属事件的上下文检查：正文（`brief`）带明确过去时间标记（上周 / 此前 / 昨日…），或 `published_at` 早于当期 A 股交易日（北京时间）/ 距本版超 24 小时，则标题不套用「当日盘面」类检查（1 量能、2 国家队、8 当期油价）。改写标题时把 `brief` 作为参考原文一并给模型，改写不得把与本事件无关的今日事实塞进标题。标题不得只是北京时间口径、不得以逗号 / 顿号 / 冒号 / 分号结尾；标题闸门失败兜底用 `_fallback_title(brief)`，先剥句首时间 / 口径前缀，再取第一个有实质事件语义的分句（≤20 字、无尾部标点），不得硬截 brief 前 18 字。

## 上游接口（只读）

### `https://news.acity.me/world-feed.json`（lemonation-news 提供，Astro 构建输出）

```jsonc
{
  "generated": "2026-11-24T11:05:00Z",   // UTC ISO
  "window_hours": 72,                    // 覆盖最近 72 小时已翻译的文章
  "items": [{
    "slug": "armenia-begins-trump-backed-project",
    "source": "bloomberg",               // bloomberg|guardian|verge|aljazeera…（与站内来源 id 一致）
    "source_name": "彭博",                // 中文来源名
    "url": "https://news.acity.me/a/…/", // 站内中文页
    "canonical_url": "https://www.bloomberg.com/…",   // 原文链接，可为 null
    "published_at": "2026-11-24T03:12:00Z",          // 原文发布时间，UTC ISO，必有
    "title_zh": "亚美尼亚启动美国支持的过境走廊项目",
    "title_en": "Armenia Begins Trump-Backed Project …",
    "summary_zh": "一句话摘要，可为空串",
    "lead_zh": "正文前 2–3 段译文，段间用 \n\n 分隔，≤ 900 字",
    "is_china": false,
    "topics": ["Armenia", "Infrastructure"]
  }]
}
```

按 `published_at` 倒序。`/search.json` 与原有 Astro 页面不变。jimmy-world 优先读 `world-feed.json`（接口正常但时间窗内无新条目时返回空列表，不回退无时间戳的 `search.json`），仅接口失败或为空时回退 `search.json`（此时 `time` 为 null，按上文「时间线」规则不得作为当日行情依据）。

### `https://panel.kangupiao.cn/nt/live.json`（panel 提供，交易日实时、收盘后定格）

jimmy-world 只依赖这些字段（其余字段 panel 自用，可能变化）：

| 字段 | 含义 |
|---|---|
| `date` | 行情所属交易日 `YYYY-MM-DD` |
| `time` / `updated` | 最后一笔行情时间 `HH:MM` / 生成时间（北京时间） |
| `session` | `pre` / `open` / `lunch` / `closed` |
| `mkt` | 当日两市成交额（亿元，截至 `time`） |
| `prev_mkt` | **新**：上一交易日两市成交额（亿元），取自 `history.json` 中 `d < date` 的最后一天的 `mkt`；没有为 null |
| `prev_date` | **新**：`prev_mkt` 对应日期 |
| `mkt_delta` | **新**：`round(mkt − prev_mkt, 1)`，任一缺失为 null。盘中是「截至此刻 vs 昨日全天」，只有 `session == "closed"` 时才可写成放量 / 缩量 |
| `p` / `level` / `title` | 当日国家队进场概率 / 档位（on/likely/maybe/off）/ 中文判断 |
| `confirm` | 最近一个份额已确认日 `{d, net, netN, rel, p}`，可为 null |

### `https://panel.kangupiao.cn/panel.json`（panel 收盘后 18:50 左右生成）

jimmy-world 只依赖：`asof`（数据所属交易日）、`days[]`（与下列数组按下标对齐的日期）、`breadth.up[] / dn[] / lu[] / ld[]`（上涨 / 下跌 / 涨停 / 跌停家数，取最后一个元素）、可选 `breadth.flat[]`（平盘家数，没有时 flat 为 null）、`money.amt[]`（两市成交额，亿元）、`industry.{asof, level, rows[]}`（申万二级，`rows[].name / parent / r1`（当日涨跌，小数）/ `share` / `share_dev1`（拥挤度偏离））。只有 `panel.asof == ashare.trade_date` 时才接管 breadth 与行业；否则沿用实时源。
