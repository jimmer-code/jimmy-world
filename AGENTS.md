# jimmy-world · 今日世界

给 Jimmy 和家人看的「今天世界上发生了什么」纯简体中文态势站（https://world.acity.me）：亚洲中心交互式 3D / 平面地球 + 今日要闻、关联与主线 + 实时大盘 / A 股复盘 / 美股日程 / 美联储预期 / 全球宏观与数据。设计参考 WorldMonitor，代码与数据全部自写（零 AGPL 拷贝）。

## 改什么 → 直接看哪里（AI 开发入口）

| 任务 | 直接入口文件 | 必守约束 / 对应测试 |
|---|---|---|
| 新增或修改慢轨数据源 | `pipeline/jworld/layers/runner.py`（登记 `LAYERS` / `POST_FETCH_HOOKS`）+ `layers/<源>.py` | `layers/*.py` ≤ 450 行；`test_data_layers_v2.py` |
| 涨跌方向 / 交易时段 / 北京时间 / 派生事实 | `pipeline/jworld/layers/basis.py`、`layers/facts.py` | **零网络、零 LLM**；严禁交给模型推理 |
| 新闻抓取 / 滚动库 / 聚类 / Jev 盲评 | `pipeline/jworld/news.py`、`news_store.py`、`cluster.py`、`jev.py` | 共享工具放 `kit.py`；`test_jev_cluster.py` |
| 排序 / 写稿 / 去重 / 综合 / 翻译 | `pipeline/jworld/stories/{rank,write,dedupe,synthesize,translate,context,prompts}.py` | `stories/` 固定 8 文件且各 ≤ 450 行；不 import `layers` |
| 契约校验 / 防幻觉规范化 / 13 条事实闸门 | `pipeline/jworld/validation/{schema,normalizers,rules,gate}.py` | 规则以 `Rule(id, scope, check)` 注册到 `RULES`；`validate.py` 仅作薄门面（≤120 行、零 `def/class`） |
| 归档 / 索引 / RSS / `llms.txt` / 导语 | `pipeline/jworld/edition.py`、`syndication.py`、`data_notes.py` | `atomic_write_json` 必须 `0o644`；`test_edition.py` |
| 双快轨常驻采集器（日程 / 实时大盘） | `pipeline/jworld/calendar_live.py`、`market_live.py` | **纯标准库单文件**，禁 import `jworld.*`；仅慢轨单向复用快轨 |
| 前端地图 / 布局 / 专题 / 表面质感 | `web/js/map.js`、`web/js/map/{projection,camera,layout,surface,tooltip,themes/*}.js` | `layout.js` 零 DOM/`d3`；仅用 `d3-geo.min.js` 导出符号 |
| 前端页面 / 抽屉 / 数据卡 / 手机 4-Tab | `web/js/{main,router,drawer,live-sync,barometer,panels,detail,fedwatch,usmacro,marketlive,livecal,mobile-tabs,mobile-cards,dialog,util}.js` | 跨模块契约见 `docs/ux.md`；`test_map_layout_js.py` 守文件行数与导出 |
| 前端打包 / 发布 / 灰度 | `deploy/{build_web.py,publish.sh,lib.sh,run-remote.sh,run-beta.sh}` | 保留 `index.html` 构建锚点；macOS `publish.sh` 不用 GNU `--chmod` |
| 性质测试 / Z3 形式化证明 / 架构守门 | `pipeline/tests/{test_architecture,test_map_layout_js,test_invariants_formal,test_bug_properties_*}.py` | 任何改动跑 `cd pipeline && .venv/bin/pytest` 全绿 |

## 全栈拓扑

```text
[上游] panel.kangupiao.cn (live/panel) + news.acity.me/world-feed.json + 免费公开源
   ├── 慢轨（InstaBox cron，每天 7 档：00/06/09/12/15/18/21）
   │     news.py + layers/ (并发抓取 → basis/facts) → cluster/jev → stories/ (rank→write→dedupe→synthesize)
   │     → data_notes.py → validation/ (schema + normalizers + 13条规则闸门) → edition.py (+ syndication.py)
   │     → 同步 editions/ + latest.json + index.json + feed.xml + llms.txt → 首尔 /var/www/world/data/
   ├── 快轨（首尔常驻 systemd，纯标准库单文件，零 LLM）
   │     calendar_live.py → /var/www/world/data/calendar-live.json（慢轨 layers/calendar.py 单向复用）
   │     market_live.py   → /var/www/world/data/market-live.json（直读本机 /var/www/panel/nt/live.json）
   └── 前端（首尔静态站，开发零构建原生 ES Modules；发布由 deploy/build_web.py 打包指纹+预压缩）
```

## 文档约定（全仓仅维护 3 份）

- `AGENTS.md`（本文件）：总览、代码入口速查、架构红线与发布运维。
- `docs/data-contract.md`：pipeline ↔ web 数据契约、双快轨格式、闸门规则与上游只读接口（改字段先改这里）。
- `docs/ux.md`：视觉令牌、布局与跨模块交互契约、`web/js/` 模块表。

## 规则

- 所有给人看的文字均为简体中文，直白准确有数据支撑；数据源只用免费免注册源，前端零外部 CDN/字体（唯一例外：`index.html` 自建 Umami `https://analytics.kangupiao.cn/script.js`）。
- LLM 默认直连 OpenCode Go（`deepseek-v4.1-flash`，读 `OPENCODE_API_KEY`，缺失回退 Magpie `MAGPIE_API_KEY`）；思考模型 `max_tokens ≥ 32000`。
- Python 一律使用项目 `.venv`（`uv venv && uv pip install -e "pipeline[dev]"`），不向系统或 Homebrew Python 装包。

## 常用命令与运维登记

```bash
cd pipeline && .venv/bin/pytest                                          # 全量 750+ 测试（含架构/性质/Z3 证明，~6s）
cd pipeline && .venv/bin/python -m jworld run --out ../web/data          # 本地跑一轮慢轨
cd web && python3 -m http.server 8080                                    # 本地零构建预览
bash deploy/publish.sh [all|web|pipeline|caddy|beta]                     # 发布正式站或灰度站 world-beta.acity.me
ssh instabox-agent-browser-x1dg 'bash /data/home/world-beta/run-beta.sh' # 手动跑一轮灰度流水线（不挂 cron，零污染正式数据）
bash deploy/calendar-live/deploy.sh && bash deploy/market-live/deploy.sh # 发布首尔双快轨 systemd 服务
```

- **灰度环境**：`https://world-beta.acity.me`（首尔 `/var/www/world-beta` + InstaBox `/data/home/world-beta`，软链共用正式站双快轨）；大改动先发 `beta` 验收再推正式站。
- **双快轨 systemd**：`world-calendar-live`（`/opt/world-calendar-live/calendar_live.py`）、`world-market-live`（`/opt/world-market-live/market_live.py`）。
- **ops-hub 登记**：`jimmy-world`（`~/ops-hub/portfolio.yaml`，`ops info jimmy-world`）；变更部署/域名/路径后同步更新并跑 `ops docs`。
