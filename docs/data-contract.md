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
    "severity": "major",                          // urgent|major|normal：语义化紧急程度，与 imp 解耦（规则见下文「severity」）
    "published_at": "2026-11-24T06:12:00Z",       // 可选：归并素材里最新一篇的发布时间（UTC ISO），没有就 null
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
                     "indices":[{"id":"spx","name":"标普500","price":7237.17,"change_pct":4.73,"region":"americas","iso":"USA","trade_date":"2026-11-23"}],
                     "crypto":[{"id":"btc","name":"比特币","price":61436,"change_pct":0.76,"unit":"美元"}],
                     "dxy":{"name":"美元指数","price":104.24,"change_pct":-0.08},   // price 统一 2 位小数
                     // 地图「股市」专题：每个国家一只代表股指，按 ISO3 给国家上色；time 是 ISO 时间或 YYYY-MM-DD，可为 null
                     // world[].extra 可选：美国等多指数国家的其余指数 [{name,price,change_pct,time}]
                     // indices 与 world 来自同一次抓取：同一指数在两处 price / change_pct 完全一致（不再出现 DAX 两个数）
                     // world 必含（抓得到时）：USA CHN HKG TWN JPN KOR IND DEU GBR FRA AUS BRA CAN SGP；label 是地图上的短国名（「美」「中」「港」「台」…）
                     // TWN 与欧洲、巴西等指数目前只有东方财富一个可用源（新浪 b_* 已陈旧，超 4 天的报价一律丢弃）；东财不可达时这些国家缺席，不用旧数据凑
                     "world":[{"iso":"KOR","label":"韩","name":"韩国KOSPI","price":5006.03,"change_pct":6.32,"time":"2026-11-24T06:30:00Z","trade_date":"2026-11-24",
                               "extra":[{"name":"韩国KOSDAQ","price":890.1,"change_pct":1.2,"time":"2026-11-24T06:30:00Z"}]}] },

    "ashare": {                                   // 可选：A 股盘面复盘（抓不到为 null）
      "asof": "2026-11-24T07:05:00Z",
      "trade_date": "2026-11-24",                 // YYYY-MM-DD
      "session": "closed",                        // closed|intraday|prev_close
      "indices": [
        { "id": "sse", "name": "上证指数", "price": 3555.49, "change_pct": 0.47, "amount_bn": 5121.3 }
      ],
      "turnover_bn": 16550.9,                     // 沪深两市总成交额（亿元），优先 panel live.json 的 mkt；拿不到为 null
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

    "calendar": {                                 // 可选：今晚美股 / 未来 24-48h 关注日程（抓不到为 null）
      "asof": "2026-11-24T09:45:00Z",
      "window_label": "今晚美股与未来 24 小时",
      "economic": [                               // 重点宏观数据（按北京时间排）
        { "time_bj": "2026-11-24 21:30", "country": "US", "country_zh": "美国", "title": "美国初请失业金人数", "title_en": "Unemployment Claims", "impact": "high", "forecast": "220K", "previous": "217K" }
      ],
      "fed_speakers": [                           // 美联储官员讲话 / FOMC 日程
        // speaker / topic / title 为简体中文；英文原文保留在 speaker_en / topic_en / title_en
        { "time_bj": "2026-11-25 02:00", "speaker": "沃勒（美联储理事）", "speaker_en": "Governor Christopher J. Waller", "topic": "美国经济前景", "topic_en": "Economic Outlook", "title_en": "Speech by Governor Waller", "url": "https://…" }
      ],
      "earnings": [                               // 重点美股财报（市值过滤或核心关注名单），按 time_bj 排序
        // name 一律简体中文（内置映射表 + LLM 补译，补译失败时退回 symbol，绝不输出英文全称）；name_en 保留原名
        // time_bj：北京时间近似发布时刻（盘前 bmo = 美东 08:00、盘后 amc = 美东 16:05，按当日夏令时换算）；date 是美东日期，仅留作兼容
        // 已过 time_bj 的盘前财报剔除；session 为 待定 且无 eps_forecast 的剔除
        { "date": "2026-11-24", "time_bj": "2026-11-24 21:00", "session": "bmo", "session_zh": "盘前", "symbol": "BABA", "name": "阿里巴巴", "name_en": "Alibaba Group Holding Ltd", "market_cap_b": 215.4, "eps_forecast": "2.12" }
      ]
    },

    // 新：确定性事实层。全部由 layers.compute_derived_facts(data) 用纯 Python 从上面的数据算出，LLM 只能引用、不许自己推。
    // 每项都有 text：可以直接写进正文的中文陈述；数据缺失时 state="unknown"，text 写明「缺失：禁止判断…」，web 不展示 derived_facts
    "derived_facts": {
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
                             "text": "美国 Henry Hub 天然气上涨 2.27% 至 3.603 美元/百万英热" } ]       // markets.commodities 每项一条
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
- `data.derived_facts`、`stories[].severity` / `published_at`、`data.fx.cny` / `pairs`、`markets.*.trade_date` / `world[].label`、`ashare.prev_turnover_bn` / `turnover_source` / `national_team`、`calendar.earnings[].time_bj` / `name_en` 都是 2026-11-24 新增，向后兼容：旧版次没有时前端按下文兜底。

## severity（语义化紧急程度）

`imp` 只表示重要度排序，不再决定「紧急」红标。`severity` 由 pipeline 确定：

| 值 | 条件 | 网页徽章 |
|---|---|---|
| `urgent` | 只给真正的突发高危：冲突显著升级（新开战线、大规模袭击、核/导弹威胁）、重大灾害（死伤众多或红色预警）、极端金融冲击（主要市场单日 ±5% 以上、熔断、主权违约）；`cat ∈ conflict/disaster/economy` 且 `imp ≥ 8` 才有资格，每版一般 0–3 件 | 红色 `紧急` |
| `major` | `imp ≥ 7` 的其它事件 | 中性 `重点` |
| `normal` | 其余 | 不显示 |

旧版次没有 `severity`：前端一律按 `imp ≥ 7 → major`，否则 `normal`，**不推断 `urgent`**。

## 时间线

- 每条新闻素材都要有真实发布时间（`news.acity.me` 用 `world-feed.json` 的 `published_at`）。拿不到发布时间的素材不得作为当日行情的解释依据。
- 写作时每条素材以北京时间标注；早于本版次所属交易日收盘前 24 小时的旧闻只能当背景，不能拿来解释当日行情。
- 聚类不把同一主题里方向相反、发布时间跨越转折点的报道（如「反弹前暴跌」与「反弹后大涨」）合成一件。

## 往期回顾去重

`threads[].history` 写入一条上一版 note 之前要过两道闸：两版 `generated` 相隔 < 2 小时不写；上一版 note 与本期 note 的字符二元组 Jaccard ≥ 0.6 不写。同一 `edition` 不重复出现。

## 语义事实闸门（pipeline 内部）

`validate.py` 在输出前对所有给人看的文字做确定性检查，命中就局部重写，重写后仍命中则删掉该句（降级），并计数到 `stats.gate_violations`（可选整数，最终应为 0）、`stats.gate_fixed`（可选整数）。检查项以 `data.derived_facts` 为准：

1. 放量 / 缩量断言与 `ashare_volume_trend.state` 一致；`unknown` 时禁止出现「放量 / 缩量」。
2. 「国家队进场 / 托底 / 护盘」等当日断言与 `ashare_national_team.state` 一致（`off` / `unknown` 时禁止当日进场断言）。
3. 「（近端）倒挂」断言与 `us_yield_curve.near_inverted` 一致。
4. 「欧元兑美元 / 英镑兑美元」方向与 `fx_facts` 一致，报价数值必须落在该货币对合理区间（EUR/USD、GBP/USD > 1 时不得配 0.9xxx 这类倒数报价）。
5. 「欧洲天然气」不得配 Henry Hub 的价格或涨跌。
6. 穿帮词正则：`材料未提供|行情快照|暂无可用|不在当日.*范围内|根据(提供的)?材料`；正文里非专有名词的残留英文单词（如 `plurilateral`）。
7. `tier == "deep"` 但 `market_reaction` 与 `watch_next` 都为空 → 降为 `brief`。
8. 「油价 / 原油 / 布油 / 布伦特 / WTI」在同一分句里的涨跌断言，方向与 `commodity_facts` 中布伦特（缺则 WTI）的 `change_pct` 一致；涨跌幅不足 0.3% 不判方向；明确指向过去（上周 / 昨日 / 此前）、假设预测（若 / 或将 / 预计）、否定句不算当期断言。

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

按 `published_at` 倒序。`/search.json` 与原有 Astro 页面不变。jimmy-world 优先读 `world-feed.json`，失败回退 `search.json`（此时 `time` 为 null，按上文「时间线」规则不得作为当日行情依据）。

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
