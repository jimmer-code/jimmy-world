# 今日世界 · World Today

[![Live](https://img.shields.io/badge/live-world.acity.me-2f6fdf)](https://world.acity.me) [![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

[![今日世界](.github/assets/screenshot.jpg)](https://world.acity.me)

以亚洲为中心的「今天世界上发生了什么」。每天四版中文要闻（北京时间 08 / 12 / 16 / 21 点），摊在一个可以转动的 3D 地球上，旁边是实时大盘、A 股复盘、美股日程、美联储预期和航运咽喉数据。

**线上：<https://world.acity.me>**

## 有什么

- **要闻地图**：3D 地球和平面地图两种视图，每条新闻按地点落图，按重要度编号，点开看来龙去脉和「对中国的影响」。
- **主线**：把相关报道串成一条线，看事件怎么一步步发展。
- **市场与宏观**：纳指、恒指、原油、黄金、汇率实时滚动；A 股复盘、美股日程、美联储利率预期、国债和地震等数据层。
- **手机版**：与桌面同源的响应式布局，交互地球支持横向拖拽与纵向顺滑翻页，分享海报支持微信长按保存。
- **对外输出**：每期归档 JSON、RSS 和 `llms.txt`，方便别的工具和 Agent 读取。

## 怎么做到可信

这个项目最核心的设计是：**事实交给代码，写作交给模型。**

- 涨跌方向、交易时段、北京时间、各类派生数字都由确定性 Python 计算，不经过模型。
- LLM 只负责排序、写稿、去重和翻译，产出必须通过 14 条事实闸门（契约校验、数字与实体溯源、修辞净化），过不了就不发布。
- 850+ 个测试，包括架构守门、性质测试和 Z3 形式化证明，全量跑一遍约 10 秒；配套 `.agents/skills/verify-jimmy-world/` 真实浏览器端到端验证。

```text
慢轨  RSS / 数据源 → 抓取 → 语义聚类 → 盲评打分 → 写稿 / 翻译 → 事实闸门 → 静态 JSON
快轨  常驻采集器（纯标准库，零 LLM）→ 实时行情与日程
前端  原生 ES Modules + d3-geo，纯静态托管，没有数据库
```

## 本地运行

```bash
cd pipeline
uv venv && uv pip install -e '.[dev]'
.venv/bin/pytest                                   # 全量测试
.venv/bin/python -m jworld run --out ../web/data   # 跑一轮流水线（需要 LLM API Key）

# 本地构建并用完整离线 v2 夹具拉起隔离预览服务（无需外部数据）
cd ..
.agents/skills/verify-jimmy-world/scripts/control-jworld launch --run-id local
.agents/skills/verify-jimmy-world/scripts/control-jworld cleanup --run-id local
```

写稿用 OpenAI 兼容接口，读 `OPENCODE_API_KEY` 环境变量。开发约定见 [`AGENTS.md`](AGENTS.md)。

---

## English

**World Today** is an Asia-centred daily news atlas in Chinese. Four editions a day (08:00 / 12:00 / 16:00 / 21:00 CST) are laid out on an interactive 3D globe, next to live markets, an A-share recap, the US calendar, Fed expectations and shipping chokepoint data. Live at <https://world.acity.me>.

The core design rule: **facts come from code, prose comes from the model.** Price direction, trading sessions, timestamps and derived numbers are computed deterministically in Python. The LLM only ranks, writes, dedupes and translates, and every edition must pass 14 fact gates (schema checks, number and entity provenance, rhetoric cleanup) before it ships. 850+ tests, including architecture guards, property tests and Z3 proofs, run in about ten seconds, paired with a project-local Chromium verification skill under `.agents/skills/verify-jimmy-world/`.

Stack: Python pipeline, vanilla ES modules + d3-geo frontend, fully static hosting, no database.

## License

[MIT](LICENSE)
