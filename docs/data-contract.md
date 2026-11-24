# 数据约定（pipeline → web）

pipeline 每轮产出一份「版次」(edition) JSON，web 只读这些静态文件，没有后端。

## 文件

```
site/data/
  latest.json              # 最新一版的完整内容（= editions/<最新>.json 的拷贝）
  editions/2026-11-24-09.json
  editions/2026-11-24-21.json
  index.json               # 版次列表，新的在前：[{"id":"2026-11-24-21","generated":"…","headline":"…","stories":28}]
  countries.json           # 国家边界（静态，web 自带一份，pipeline 不生成）
```

版次 id = 北京时间日期 + 两位小时档（每天 7 档：`00/06/09/12/15/18/21`，如 `2026-11-24-21`）。旧版次的 `-am`/`-pm` 后缀仍然兼容：排序与展示时 `am` 按 7 点、`pm` 按 17 点对待。`index.json` 最多保留 210 版（30 天 × 7 版）；`editions/` 下的文件保留 45 天，每次运行前先与远端双向同步并按实际文件重建 `index.json`，避免历史丢失。

## edition JSON

```jsonc
{
  "version": 1,
  "id": "2026-11-24-21",
  "edition_type": "pm",                           // "am" | "pm"；缺失时可由 id 推导（-HH 档 HH<12 为 am）
  "generated": "2026-11-24T09:50:05Z",            // UTC ISO
  "stats": {
    "headlines": 780, "feeds": 52, "stories": 28, "links": 24,
    "clusters": 148, "jev_calls": 162, "deep_stories": 10   // 后三项可选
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
    "scores": {                                   // 可选：慢变量 importance（0-100）+ 快变量 heat（0-100）+ 4 维评分（1-5）
      "importance": 88.4, "heat": 92.1,
      "impact": 4.4, "materiality": 4.6, "durability": 4.1, "market": 4.8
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
    "sources": [{ "name": "Reuters", "title": "原标题", "url": "https://…", "zh": false }],   // 最多 8 条：每家独立媒体先取 1 条（中文源排前），不足 8 家再补同媒体第 2 条
    "first_seen": "2026-11-23T08:00:00Z",         // 这件事第一次出现在哪一版的时间（跨版次延续时保持不变）
    "status": "developing"                        // new|developing|ongoing，可选，事件演进状态
  }],

  "links": [{ "a": 0, "b": 2, "reason": "≤24 字：它们怎么连在一起", "kind": "cause|same_thread|market|response" }],

  "threads": [{
    "id": "us-iran",                              // 稳定的 ASCII id，跨版次保持不变
    "name": "美伊对峙",                            // ≤8 字
    "note": "一句话：这条线今天走到哪了",
    "story_ids": [0, 2],
    "history": [{ "edition": "2026-11-24-am", "note": "上一版这条线的 note" }]   // 最近 6 版，新的在前
  }],

  "data": {
    "quakes":      [{ "lat":0,"lng":0,"mag":5.1,"place":"…","place_zh":"…","time":"ISO","depth":10 }],
    "disasters":   [{ "lat":0,"lng":0,"type":"TC|FL|WF|VO|DR","name":"…","name_zh":"…","level":"Green|Orange|Red","level_zh":"红色预警","country":"…","country_zh":"…" }],
    "chokepoints": [{ "name":"Strait of Hormuz","name_zh":"霍尔木兹海峡","lat":0,"lng":0,"week":2.3,"base":3.8,"tanker":1.1,"container":0.2,"asof":"2026-11-15","lag_days":9,"spark":[…42 个日值] }],
    "yields":      { "US": { "date":"2026-11-20","curve":[["2Y",2,4.63],["10Y",10,4.92]] }, "DE": {…}, "JP": {…}, "CN": {…} },   // CN 优先取中债国债收益率曲线（3M/1Y/2Y/3Y/5Y/7Y/10Y/20Y/30Y），失败回退东方财富 2/5/10/30 年；单个国家失败就缺这个 key
    "fx":          { "from":"2026-11-13","to":"2026-11-23","change":{"CNY":0.11}, "rate":{"CNY":7.1}, "cny_rates":{"USD":7.1,"EUR":8.1,"JPY100":4.7,"HKD":0.91,"GBP":9.2},
                     // 网页汇率卡只用 usd：以美元为基准的主流汇率（新浪实时），rate = 1 美元换多少该货币，change_pct = 美元相对该货币当日涨跌（正 = 美元走强）
                     "asof":"2026-11-24T10:50:00Z",
                     "usd":[{"code":"CNY","name":"在岸人民币","unit":"元","rate":6.6621,"change_pct":-0.07,"date":"2026-11-24"}] },   // code ∈ CNY/CNH/JPY/EUR/GBP/HKD/KRW
    "markets":     { "asof":"2026-11-24T01:20:00Z", "commodities":[{"id":"brent","name":"布伦特原油","price":86.53,"change_pct":-0.17,"unit":"美元/桶"}], "indices":[{"id":"spx","name":"标普500","price":7237.17,"change_pct":4.73,"region":"americas"}], "crypto":[{"id":"btc","name":"比特币","price":61436,"change_pct":0.76,"unit":"美元"}], "dxy":{"name":"美元指数","price":104.24,"change_pct":-0.08},
                     // 地图「股市」专题：每个国家一只代表股指，按 ISO3 给国家上色；time 是 ISO 时间或 YYYY-MM-DD，可为 null
                     // world[].extra 可选：美国等多指数国家的其余指数 [{name,price,change_pct,time}]
                     "world":[{"iso":"KOR","name":"韩国KOSPI","price":5006.03,"change_pct":6.32,"time":"2026-11-24T06:30:00Z",
                               "extra":[{"name":"韩国KOSDAQ","price":890.1,"change_pct":1.2,"time":"2026-11-24T06:30:00Z"}]}] },

    "ashare": {                                   // 可选：A 股盘面复盘（抓不到为 null）
      "asof": "2026-11-24T07:05:00Z",
      "trade_date": "2026-11-24",                 // YYYY-MM-DD
      "session": "closed",                        // closed|intraday|prev_close
      "indices": [
        { "id": "sse", "name": "上证指数", "price": 3555.49, "change_pct": 0.47, "amount_bn": 5121.3 }
      ],
      "turnover_bn": 16850.5,                     // 沪深两市总成交额（亿元），拿不到为 null
      "turnover_delta_bn": 1240.2,                // 较上一交易日增减（亿元），拿不到为 null
      "breadth": { "up": 3420, "down": 1650, "flat": 120, "limit_up": 78, "limit_down": 12 }, // 可为 null
      "leaders": [                                // 领涨行业前 5
        { "name": "钴", "change_pct": 4.21, "lead_stock": "华友钴业", "lead_pct": 10.0 }
      ],
      "laggards": [                               // 领跌行业前 5
        { "name": "煤炭", "change_pct": -1.85, "lead_stock": "中国神华", "lead_pct": -2.1 }
      ],
      "policy_highlights": [                      // 当日 A 股政策/资金/监管要点（0-4 条）
        { "title": "央行净投放流动性", "impact": "短端利率下行，支撑成长与中小盘风险偏好" }
      ]
    },

    "calendar": {                                 // 可选：今晚美股 / 未来 24-48h 关注日程（抓不到为 null）
      "asof": "2026-11-24T09:45:00Z",
      "window_label": "今晚美股与未来 24 小时",
      "economic": [                               // 重点宏观数据（按北京时间排）
        { "time_bj": "2026-11-24 21:30", "country": "US", "country_zh": "美国", "title": "美国初请失业金人数", "title_en": "Unemployment Claims", "impact": "high", "forecast": "220K", "previous": "217K" }
      ],
      "fed_speakers": [                           // 美联储官员讲话 / FOMC 日程
        { "time_bj": "2026-11-25 02:00", "speaker": "沃勒（美联储理事）", "topic": "美国经济前景", "title_en": "Speech by Governor Waller", "url": "https://…" }
      ],
      "earnings": [                               // 重点美股财报（市值过滤或核心关注名单）
        { "date": "2026-11-24", "session": "bmo", "session_zh": "盘前", "symbol": "BABA", "name": "阿里巴巴", "market_cap_b": 215.4, "eps_forecast": "2.12" }
      ]
    }
  },
  "data_notes": {
    "ashare": "一句话复盘今日 A 股主线与资金风格",
    "calendar": "一句话点出今晚美股/未来 24h 最核心看点",
    "markets": "一句话解读",
    "chokepoints": "一句话解读",
    "yields": "…",
    "fx": "…",
    "quakes": "…"
  }
}
```

## 规则

- 生成模型默认直连 OpenCode Go：`deepseek-v4.1-flash`（key 取 `OPENCODE_API_KEY`）；key 缺失时回退 Magpie 网关 `opencode-go/deepseek-v4.1-flash`（`MAGPIE_API_KEY`）。`model` 字段如实记录实际所用，`JW_LLM_PROVIDER=magpie|opencode` 可强制指定。
- 所有给人看的文字都是简体中文。原标题（`sources[].title`、`calendar.*.title_en`）保留原文。
- 任何字段拿不到就给 `null` 或空数组，不要编。`data` 里某一项抓取失败时，pipeline 可回退使用上一版有效缓存（保留原 `asof` 日期），否则输出 `null`，web 要能隐藏对应图层和面板。
- 新增字段（`edition_type`、`stories[].tier` / `market_reaction` / `watch_next` / `scores` / `sources_unique` / `pinned`、顶层 `hot`、`data.markets.world[].extra`、`data.ashare`、`data.calendar`、`data_notes.ashare` / `calendar`）全部向后兼容：旧版次缺失时前端优雅降级。
- `stories` 目标数量为 24–36 件（其中深度要闻 `tier="deep"` 8–12 件），宁缺毋滥，不塞单源弱噪音。
- `links` 两端必须是本版存在的 id，且 `a≠b`，不重复。
- 坐标必须落在 `iso3` 对应国家附近（pipeline 校验，偏离超过范围就改用该国首都/质心坐标）。
