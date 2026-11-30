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
  - **桌面（≥960px）**：地球铺满舞台，右栏（`--rail-w`）悬浮玻璃面板（三页签：`要闻[五件大事/最热关注] / 市场 / 主线`），地球通过 `#map[data-inset="#rail"]` 扣除右栏宽度；首屏以下点击事件滑出宽阅读抽屉 `#reader`（锁滚动不改 `scrollY`），首屏内点选在右栏原位切换。
  - **手机（<960px）**：`100dvh` 底部 4 格 Tab Bar（`地球 / 要闻 / 市场 / 数据`），地球屏底带横向 `scroll-snap` 五件大事联动卡，全屏 `100dvh` 详情抽屉 `#sheet`（支持返回栈与下拉关闭）；画布直通 `touch-action: none` 无手势冲突。
- **首屏以下 Bento**：大盘走势/实时大盘 → A 股复盘 + 今晚美股日程 + 美国经济速览 → 美联储利率预期与 SEP 点阵图 + 官员鹰鸽指数（12 列）→ 主线进展卡片与详情浮层 → 全球数据（商品、汇率默认人民币视角、海上咽喉、国债收益率曲线、地震与灾害）→ 全部要闻（排序/涉华/类别/搜索）。

## 日程三态与快轨

| 状态 | 展示 | 徽章 |
|---|---|---|
| `upcoming` | 预期 / 前值（财报：市值 / 预期 EPS） | 1h 内显示倒计时（仅最新版） |
| `pending` | 预期 / 前值 | 中性 `待公布`（财报超 45min 写 `待同步`） |
| `released` | **实际** / 预期 / 前值 | `高于预期 / 低于预期 / 符合预期`（中性强调色，不表好坏） |

仅最新版次（`!state.keepE`）轮询叠加 `calendar-live.json` 与 `market-live.json`；往期版次立即停轮询且严格隔离；`document.hidden` 暂停轮询。

## 跨模块与构建硬契约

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
| `mobile-tabs.js` / `mobile-cards.js` | 手机 4-Tab 分页、总述首句展开、横向联动五件大事卡片流 |
| `map.js` / `map/{projection,camera,layout,surface,tooltip}.js` | 地球引擎门面、3D/平面投影插值、拖动惯性/飞行、零 DOM 纯几何布局（Liang–Barsky `segRect` + 束搜索）、地球表面质感、浮卡 |
| `map/themes/{index,news,shipping,stocks}.js` / `lanes.js` | 三专题两阶段绘制（`news.js` 含布局帧缓存）与 9 条主航道定义 |
| `panels.js` / `barometer.js` / `usmacro.js` / `fedwatch.js` | 右栏/主线/全部要闻、脉搏条与全球数据卡、美国经济速览、美联储利率预期与 SEP 点阵图 |
| `hawkdove.js` | 官员鹰鸽指数（`data.fed_hawk_dove`）：嵌在利率预期卡右栏点阵图下方，读数 + 偏鹰/偏鸽徽章、−10~+10 刻度条、近一年走势（零轴上橙下蓝，▲加息 ▼降息）；鹰鸽配色固定橙/蓝不跟 `--accent`，底栏注明来源 |
| `livecal.js` / `marketlive.js` | 双快轨纯函数合并、轮询计划、分时走势与收盘形态概要 |
| `util.js` / `timefmt.js` / `theme.js` / `xmas/*` | 字典/图标/`makeGeo` BBox 索引/`publicEditions`、北京时间格式化、主题切换、圣诞皮肤（`XMAS_AUTO` 已开启） |
