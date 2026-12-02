# 界面规范（web）

纯静态原生 ES Modules（开发零构建，发布由 `deploy/build_web.py` 打包指纹化并生成 `.gz/.br/.zst`），只依赖本地 `web/vendor/d3-geo.min.js`（仅限其导出的 13 个 `d3.*` 符号）和 `web/fonts/`，零外部 CDN（Umami 统计除外）。

## 设计系统

- **风格**：Apple HIG（地图 / 天气 / 股市），浅色陶瓷白昼地球（`--bg #f5f5f7` / `--surface #ffffff`）与深色真实晨昏夜地球（`--bg #07090e` / `--surface #101319`），全色值定义在 `web/css/app.css` 顶部变量（Canvas 通过 `MutationObserver` 同步读取 `--g-*`）。
- **语义色**：**红涨绿跌**（`--up` / `--down` 配 `▲`/`▼`）用于行情与海上咽喉；宏观数据变化一律中性色；7 个新闻类别用 `.cc-<cat>`；正文与标签对比度 ≥ 4.5:1。
- **字号与图标**：金融数字统一本地 `JetBrains Mono` + `tabular-nums`（`.num`/`.chg`）；不用 emoji 与左侧类别彩条，图标全由 `util.icon()` 24×24 SVG 绘制。
- **线条与材质**：边框 `0.5px`、同心圆角、毛玻璃只给浮层控件；尊重 `prefers-reduced-motion`。
- **文案与时间**：新闻时间一律显示 `stories[].published_at`（北京时间：当日 `HH:MM`，跨日 `MM/DD HH:MM`），不展示内部 `first_seen`；缺数据整块隐藏不留空壳。

## 页面与响应式结构

- **顶栏（52px）**：品牌 + 版次徽章 + `‹ [日期 早/晚报] ›` 翻页与往期弹层 + 赞赏 + 更新日志 + 主题切换。面向观众只公开每日早报（09:00）、晚报（21:00）及当前最新一期（`util.publicEditions`）。
- **首屏**：一句话总述 → 匀速跑马灯脉搏条（带日期/口径，黄金优先显示 `gold_cny` 上海黄金元/克，可暂停）→ 全宽地球舞台（3D `geoOrthographic` ↔ 平面 `geoNaturalEarth1` 900ms 变形，初始朝东经 105° 北纬 24°；专题：`要闻 / 航运 / 股市`）。
  - **双视角 + 前 5 / 前 10**：首页榜单分「世界大事」（默认，每次打开都回到它）与「中国视角」两个视角，`前 5 / 前 10` 记在 `localStorage["jworld.topLimit"]`。规则只登记在 `util.js` 的 `LENS_SPEC` 表：`lensTopIds(ed, lens, limit)` 取 `top_world` / `top_china`，旧版次世界大事接 `ed.top` 再按 `impScore` 补齐、中国视角按 `importance_china`（再旧则「重要度 + 涉华 + 市场影响」确定性代理分）；`lensHeadline` 中国视角取 `headline_china`，缺省回退 `headline`；`lensScore` 中国视角取 `importance_china`，缺省回退 `impScore`。
  - **地球 ↔ 榜单双向枢纽**：全球视图下当前榜单的图钉带 1–N 编号，与右栏 / 手机卡片流编号一致；桌面标题卡最多 5 张（`layoutCards` 只排前 5），前 10 时 #6–#10 画成 7px 编号小图钉（前 5 图钉随重要度 8→10.5px，数字用 `--c-*-on`），同样可点、可悬停；地区与主线视图不编号。右栏悬停 → `map.hover(id)` 高亮地球；地球悬停 → `on.hover(id)` 给右栏同 `data-story` 卡加 `.is-hover`。榜单卡显示当前视角的「重要度 X.X」中性小胶囊（`lensScore/10`）与一句「影响」（`usefulWhy(s.why)`，空或套话不出），手机 `.gc-card` 同步；详情评分条有中国视角分时并列「世界重要度 / 中国视角重要度」。
  - **桌面（≥960px）**：地球铺满舞台，右栏（`--rail-w`）悬浮玻璃面板（三页签：`要闻[世界大事/中国视角 · 前 5/前 10] / 市场 / 主线`），地球通过 `#map[data-inset="#rail"]` 扣除右栏宽度；首屏以下点击事件滑出宽阅读抽屉 `#reader`（锁滚动不改 `scrollY`），首屏内点选在右栏原位切换。
  - **手机（<960px）**：`100dvh` 底部 4 格 Tab Bar（`地球 / 要闻 / 市场 / 数据`），地球屏底带横向 `scroll-snap` 要闻联动卡（卡片上方一行 `世界大事/中国视角 · 前 5/前 10`，前 10 时圆点收紧为 `.gc-dots.is-dense`），「要闻」页同一套切换，全屏 `100dvh` 详情抽屉 `#sheet`（支持返回栈与下拉关闭）；画布直通 `touch-action: none` 无手势冲突。
- **首屏以下三层时间轴**（顶部总述 + 脉搏条不变）：
  1. **现在与最近收盘** `#sec-briefing`：时间轴胶囊 `#nowPill`（A 股或美股开盘 / 午休时为强调色「现在 · 进行中」，否则中性「现在与最近收盘」）→ 实时大盘 `#mkt-live` → 五大资产速览 `#baro-assets` → A 股复盘 `#baro-ashare`（保留 `cnCover` 去重）。桌面 ≥1200px 且日程有效行数 ≥4 时，`briefingLayoutMode` 判为 `"paired"`，`main.js` 把 `#baro-calendar` 移到 `#baro-ashare` 后，两卡按 7+5 同排；否则保持 `"stacked"`，日程回到 `#sec-upcoming`。
  2. **未来 · 待公布** `#sec-upcoming`：日程卡 `#baro-calendar`；标题晚报且有美股条目时为「今晚和明天盯什么」（`hasPmUsCalendar`），否则「今日全球与市场日程」。卡上始终带 `data-cal-count`（实际渲染行数）与默认隐藏的 `.cal-tl-pill`；被配对进 `#sec-briefing` 时胶囊显示，留在本区时隐藏以避免与区头重复。
  3. **资料库** `#sec-library`：桌面收敛为细分隔线下的单行紧凑跳转条（960–1379px 三列、≥1380px 六列，`.sec-h` 仅桌面视觉隐藏），其后依次为主线进展 `#sec-threads`（桌面按 1/2/4/5 张零孤儿铺满）→ 美联储与美国经济 `#sec-fed`（`#baro-fed` 在点阵图与鹰鸽指数并存时 2×2 对齐网格、`#baro-usmacro` 桌面 5×2 顶对齐）→ 全球数据 `#sec-baro` → 全部要闻 `#sec-all`。
  - 快跳药丸：`回顶 / 要闻 / 市场 / 今晚盯什么 / 资料库 / 全部`（区块隐藏则不出；日程配对时「今晚盯什么」直达 `#baro-calendar`，堆叠时直达 `#sec-upcoming`）。手机 4-Tab 不变：「市场」显示 `#sec-briefing + #sec-upcoming + #sec-fed`，「数据」显示 `#sec-baro`，`#sec-library` 手机隐藏；`tabForTarget` 用 `TARGET_TAB` 表登记归属。
- **桌面下半页密度**：所有紧凑规则只作用于 ≥960px（配对与美联储 2×2 网格 ≥1200px、主线零孤儿 ≥1280px）：`.sec` 垂直节奏 30px、卡片 16–18px 内边距，A 股通栏下半区在容器够宽时拆成领涨 / 领跌 / 政策三列，堆叠日程双列成组，全球市场按「全球股市 / 能源与大宗 / 贵金属与加密」分组；`#baro-fx` 已展示美元指数时 `#baro-markets` 不重复，缺汇率卡时自动回落。
- **五大资产速览**（`core-assets.js`）：`CORE_ASSET_SPECS` 一张表登记 A 股 / 美股 / 港股 / 黄金 / 汇率的取数顺序；`buildCoreAssets(ed, liveDoc, nowMs)` 产出 `{id, label, name, value, delta, basis, summary, jump}`。A 股、美股优先新鲜快轨（盘中写「盘中」，否则「M/D 收盘」），黄金主行上金所现货（元/克）、要点写国际金 COMEX 期货（美元/盎司）且两者口径分开写明，汇率涨跌为 0 时口径注明「休市或持平」；要点只拼现成数字，零 LLM、零投资建议，五行都缺则整卡不出。桌面是五列 KPI 条（`.ca-head` 保留在 DOM、仅视觉隐藏），<640px 叠成两行。

## 日程三态与快轨

| 状态 | 展示 | 徽章 |
|---|---|---|
| `upcoming` | 预期 / 前值（财报：市值 / 预期 EPS） | 1h 内显示倒计时（仅最新版） |
| `pending` | 预期 / 前值 | 中性 `待公布`（财报超 45min 写 `待同步`） |
| `released` | **实际** / 预期 / 前值 | `高于预期 / 低于预期 / 符合预期`（中性强调色，不表好坏） |

仅最新版次（`!state.keepE`）轮询叠加 `calendar-live.json` 与 `market-live.json`；往期版次立即停轮询且严格隔离；`document.hidden` 暂停轮询。

## 跨模块与构建硬契约

- **视角 / 条数联动**：`main.js` 持有 `state.lens` / `state.topLimit`；`[data-lens]` / `[data-top-limit]` 经 `router.js` 调 `setLens` / `setTopLimit`，只重算 `state.ctx.top` / `topRank`，再同步 `#headline`、`map.setTop(ids)`（不动镜头）、右栏（`.tcards[data-seq=lens]`）、全部要闻编号、手机卡片与 `#mapLegend`；详情上一件 / 下一件跟随当前 5 或 10 件榜单。分享海报仍用版次 `ed.top`。
- **地区联动**：`main.js` 持有 `state.region`，双向通过 `document` 上 `jw:regionchange`（`{region, source}`）同步；`map.setRegion(id)` 幂等；「回到全球」统一走 `resetGlobal()`。
- **触屏与自转**：平板长页触屏锁维护 `#stage[data-touch="passive|active"]` 并派发 `jw:touchmode`；`map.holdAuto(bool)` 在右栏详情期暂停自转。
- **DOM / 状态约定**：`#stage[data-proj="globe|flat"]`、`#rail[data-pane="tabs|detail|list"]`、`body[data-reader="open"]`；`data-view` 专供视角切换按钮。
- **构建与缓存约束**：`index.html` 必须保留 `<html lang="zh-CN" data-theme="light">`、`css/app.css`、`css/xmas.css`、`vendor/d3-geo.min.js`、`js/main.js` 及 `<!-- dev-modulepreload:start/end -->`（增删 JS 模块须同步 preload）；`web/js/` 禁止出现 `no-store`；`sw.js` 保留 `__BUILD_VERSION__` 与 `/*__PRECACHE_URLS__*/ []` 且不对 `data/*.json` 做 cache-first。

## 模块表（`web/js/`）

| 模块 | 职责 |
|---|---|
| `main.js` / `router.js` | 启动 `boot()`、整版渲染 `renderAll()`、脉搏条、声明式动作路由与 Umami 手动埋点 |
| `drawer.js` / `detail.js` | 三容器详情控制（`rail / reader / sheet`、返回栈、断点交接）与四段式详情模板 |
| `archive.js` / `dialog.js` | 版次翻页与往期弹层；共享 `<dialog>` Safari light-dismiss 回退（供 `changelog / sponsor / share` 复用） |
| `changelog.js` / `sponsor.js` / `share.js` | 更新日志弹层、支付宝赞赏弹层（懒加载图片）、1080px Canvas 分享海报与分享链接 |
| `data-cache.js` / `live-sync.js` | 4 层缓存与 SWR 启动；双快轨轮询调度与往期隔离 |
| `mobile-tabs.js` / `mobile-cards.js` | 手机 4-Tab 分页、总述首句展开、横向联动要闻卡片流（`buildCardDeck({ ctx, lens, topLimit })`） |
| `map.js` / `map/{projection,camera,layout,surface,tooltip}.js` | 地球引擎门面、3D/平面投影插值、拖动惯性/飞行、零 DOM 纯几何布局（Liang–Barsky `segRect` + 束搜索）、地球表面质感、浮卡 |
| `map/themes/{index,news,shipping,stocks}.js` / `lanes.js` | 三专题两阶段绘制（`news.js` 含布局帧缓存）与 9 条主航道定义 |
| `panels.js` / `barometer.js` / `usmacro.js` / `fedwatch.js` | 右栏/主线/全部要闻、脉搏条与全球数据卡、日程标题口径（`hasPmUsCalendar`）与资料库胶囊（`libraryNav`）、美国经济速览、美联储利率预期与 SEP 点阵图 |
| `core-assets.js` | 五大资产速览：`CORE_ASSET_SPECS` 声明表 + 纯函数 `buildCoreAssets` / `coreAssetsCard` / `marketOpenNow`（零 DOM） |
| `hawkdove.js` | 官员鹰鸽指数（`data.fed_hawk_dove`）：嵌在利率预期卡右栏点阵图下方，读数 + 偏鹰/偏鸽徽章、−10~+10 刻度条、近一年走势（零轴上橙下蓝，▲加息 ▼降息）；鹰鸽配色固定橙/蓝不跟 `--accent`，底栏注明来源 |
| `livecal.js` / `marketlive.js` | 双快轨纯函数合并、轮询计划、分时走势与收盘形态概要 |
| `util.js`（含 `LENS_SPEC` / `lensTopIds` / `lensHeadline` / `lensScore` / `lensControls`） / `timefmt.js` / `theme.js` / `xmas/*` | 字典/图标/`makeGeo` BBox 索引/`publicEditions`、北京时间格式化、主题切换、圣诞皮肤（`XMAS_AUTO` 已开启） |
