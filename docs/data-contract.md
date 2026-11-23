# 数据约定（pipeline → web）

pipeline 每轮产出一份「版次」(edition) JSON，web 只读这些静态文件，没有后端。

## 文件

```
site/data/
  latest.json              # 最新一版的完整内容（= editions/<最新>.json 的拷贝）
  editions/2026-11-24-am.json
  editions/2026-11-24-pm.json
  index.json               # 版次列表，新的在前：[{"id":"2026-11-24-pm","generated":"…","headline":"…","stories":48}]
  countries.json           # 国家边界（静态，web 自带一份，pipeline 不生成）
```

版次 id = 北京时间日期 + `am`（早 7 点那轮）或 `pm`（晚 7 点那轮）。index.json 最多保留 30 版；editions/ 下的文件保留 30 天。

## edition JSON

```jsonc
{
  "version": 1,
  "id": "2026-11-24-am",
  "generated": "2026-11-23T23:12:05Z",          // UTC ISO
  "stats": { "headlines": 1467, "feeds": 90, "stories": 48, "links": 33 },
  "model": "opencode-go/deepseek-v4.1-flash",

  "headline": "40-70 字，今天世界的一句话总述，像跟家人说话",
  "top": [12, 3, 7, 21, 5],                       // 「今日五件大事」的 story id，按重要性排

  "stories": [{
    "id": 12,                                     // 本版内唯一的整数
    "title": "伊朗扬言反击美国海上封锁",            // ≤18 字中文
    "brief": "2-3 句大白话：发生了什么、为什么重要",
    "why": "一句话：跟我们有什么关系（没直接关系就写对世界的影响）",
    "cat": "conflict",                            // conflict|politics|economy|tech|disaster|society|science
    "imp": 9,                                     // 1-10
    "place": "德黑兰，伊朗",                       // 中文「城市，国家」
    "country": "伊朗",                            // 中文国名
    "iso3": "IRN",                                // 与 countries.json 的 properties.iso 一致
    "lat": 35.69, "lng": 51.39,
    "region": "mideast",                          // asia|europe|mideast|africa|americas|oceania|global
    "thread": "us-iran",                          // threads[].id 或 null
    "is_china": false,                            // 涉华
    "n": 19,                                      // 归并进来的报道篇数
    "sources": [{ "name": "Reuters", "title": "原标题", "url": "https://…", "zh": false }],
    "first_seen": "2026-11-23T08:00:00Z"          // 这件事第一次出现在哪一版的时间（跨版次延续时保持不变）
  }],

  "links": [{ "a": 12, "b": 7, "reason": "≤20 字：它们怎么连在一起", "kind": "cause|same_thread|market|response" }],

  "threads": [{
    "id": "us-iran",                              // 稳定的 ASCII id，跨版次保持不变
    "name": "美伊对峙",                            // ≤8 字
    "note": "一句话：这条线今天走到哪了",
    "story_ids": [12, 7],
    "history": [{ "edition": "2026-11-23-pm", "note": "上一版这条线的 note" }]   // 最近 6 版，新的在前
  }],

  "data": {
    "quakes":      [{ "lat":0,"lng":0,"mag":5.1,"place":"…","place_zh":"…","time":"ISO","depth":10 }],
    "disasters":   [{ "lat":0,"lng":0,"type":"TC|FL|WF|VO|DR","name":"…","level":"Green|Orange|Red","country":"…" }],
    "chokepoints": [{ "name":"Strait of Hormuz","name_zh":"霍尔木兹海峡","lat":0,"lng":0,"week":2.3,"base":3.8,"tanker":1.1,"container":0.2,"asof":"2026-11-15","spark":[…42 个日值] }],
    "yields":      { "US": { "date":"2026-11-20","curve":[["2Y",2,4.63],["10Y",10,4.92]] }, "DE": {…}, "JP": {…} },
    "fx":          { "from":"2026-11-13","to":"2026-11-23","change":{"CNY":0.11}, "rate":{"CNY":7.1} }   // change: 本币兑美元 %，正=升值
  },
  "data_notes": { "chokepoints": "一句话解读", "yields": "…", "fx": "…", "quakes": "…" }
}
```

规则：
- 所有给人看的文字都是简体中文。原标题（sources[].title）保留原文。
- 任何字段拿不到就给 `null` 或空数组，不要编。`data` 里某一项抓取失败就是 `null`，web 要能隐藏对应图层和面板。
- `links` 两端必须是本版存在的 id，且 a≠b，不重复。
- 坐标必须落在 `iso3` 对应国家附近（pipeline 校验，偏离超过 1500 公里就改用该国首都坐标）。
