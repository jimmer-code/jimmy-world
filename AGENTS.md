# jimmy-world · 今日世界

给 Jimmy 和家人看的「今天世界上发生了什么」网站：一颗以亚洲为中心的交互式 3D 世界地球（支持 3D / 平面切换），标出今天的大事、事件关联与主线进展，配大盘走势 / 实时大盘、A 股复盘、美股日程和全球数据（商品、汇率、海上咽喉、国债收益率、地震灾害）。全部简体中文。线上地址：https://world.acity.me。

设计参考开源项目 WorldMonitor 的态势控制台风格，但代码自己写：WorldMonitor 是 AGPL，本仓库不拷它的代码和数据文件。

## 全栈拓扑

```text
[上游] panel.kangupiao.cn (live/panel) + news.acity.me/world-feed.json + 免费公开源
   ├── 慢轨（InstaBox cron，每天 7 档）
   │     news.py + layers/ (→ basis.py / facts.py) → stories/ (rank→write→dedupe→synthesize)
   │     → data_notes.py → edition.py (+ syndication.py) → validation/ (schema + normalizers + 13条规则闸门)
   │     → 同步 editions/ + latest.json + index.json + feed.xml + llms.txt → tencent /var/www/world/data/
   ├── 快轨（tencent 常驻 systemd，纯标准库单文件，零 LLM）
   │     calendar_live.py → /var/www/world/data/calendar-live.json（慢轨 layers/calendar.py 单向复用）
   │     market_live.py   → /var/www/world/data/market-live.json（直读本机 /var/www/panel/nt/live.json）
   └── 前端（tencent 静态站，零构建原生 ES Modules + 本地 d3/字体）
         web/js/{main,drawer,live-sync,archive,map.js,map/*,barometer,detail,panels,livecal,marketlive,util}.js
```

## 目录

| 路径 | 内容 |
|---|---|
| `pipeline/jworld/layers/` | 插件化数据层：`base`/`cache`/`runner`（`LAYERS` + `POST_FETCH_HOOKS`）+ 7 个独立源模块 + 纯确定性内核 `basis.py`/`facts.py` |
| `pipeline/jworld/stories/` | 显式阶段新闻流水线：`prompts` / `context`（`StageMeta`）/ `rank` / `write` / `dedupe` / `synthesize` / `translate` |
| `pipeline/jworld/validation/` | 契约校验与三段式语义事实闸门：`schema` / `normalizers` / `rules`（13 条 `Rule` 注册表，含 `wording`/`grounding`）/ `gate`；`validate.py` 为兼容门面 |
| `pipeline/jworld/syndication.py` | 纯标准库静态分发产物生成：RSS 2.0（`feed.xml`）与 Agent 清单（`llms.txt`），随 `edition.save()` 原子写出 |
| `pipeline/jworld/{calendar,market}_live.py` | tencent 常驻双快轨采集器（**纯标准库单文件**，独立部署） |
| `web/` | 纯静态网站（零构建）：`index.html` + `web/js/map/`（投影/相机/纯几何布局/浮卡/三专题策略）+ `drawer`/`live-sync`/`archive` 等模块 |
| `docs/data-contract.md` | pipeline → web 数据契约，两边均以它为准，改格式先改这里 |
| `docs/ux.md` | 界面规范、跨模块契约与前端模块表 |
| `deploy/` | 部署脚本（`publish.sh`、`run-remote.sh`、`run-beta.sh`、`calendar-live/`、`market-live/`）与 Caddy 片段（含 `world-beta.acity.me` 灰度站） |

## 架构红线（由 `pipeline/tests/test_architecture.py` + `test_map_layout_js.py` 自动守门）

1. **单文件软上限 ~450 行**：已拆分包及新增模块不超过 450 行，禁止把业务逻辑塞回 `validate.py` / `map.js` / `main.js` 门面。
2. **新增数据源**：在 `pipeline/jworld/layers/` 新建独立文件并登记到 `layers/runner.py` 的 `LAYERS`；跨层一致性校正挂进 `POST_FETCH_HOOKS`。
3. **新增防幻觉校验**：确定性可修的加到 `validation/normalizers.py`；检查规则以 `Rule(id, scope, check)` 注册到 `validation/rules.py` 的 `RULES` 并附带回归测试。
4. **确定性事实归 Python**：涨跌方向、差值、倒挂、交易时段与北京时间口径一律在 `layers/basis.py` 与 `layers/facts.py`（`derived_facts`）算好喂给模型，严禁让大模型自行推理。
5. **快轨纯标准库红线**：`calendar_live.py` / `market_live.py` 只许 import Python 标准库、禁止依赖 `jworld.*`，依赖方向只允许慢轨单向复用快轨。

## 规则

- 网站上所有给人看的文字都是简体中文；统一做到直白、准确、有深度、有数据支撑，不堆砌术语装腔。
- 生成内容默认直连 OpenCode Go 官方端点 `https://opencode.ai/zen/go/v1/chat/completions`（付费模型 `deepseek-v4.1-flash`，key 读 `OPENCODE_API_KEY`，不进仓库；缺失回退 Magpie 网关 `MAGPIE_API_KEY` + `opencode-go/deepseek-v4.1-flash`）。该模型会先思考，`max_tokens` 至少给 32000。
- 数据源只用免费、不用注册的；要注册的先问 Jimmy。网站不引用外部 CDN 和 Google Fonts，唯一例外是 `index.html` 的自建 Umami 统计 `https://analytics.kangupiao.cn/script.js`（站点 `jimmy-world`）。
- Python 用项目自己的 `.venv`（`uv venv && uv pip install -e pipeline`）；不往系统或 Homebrew Python 装包。

## 运行与发布

```bash
cd pipeline && .venv/bin/pytest                                      # 跑全部流水线、架构守卫与前端纯函数测试
cd pipeline && .venv/bin/python -m jworld run --out ../web/data      # 跑一轮，写 web/data/latest.json 等
cd web && python3 -m http.server 8080                                # 本地看
bash deploy/publish.sh [all|web|pipeline|caddy|beta]                 # 发布正式站 / Caddy / 隔离灰度站 world-beta.acity.me
ssh instabox-agent-browser-x1dg 'bash /data/home/world-beta/run-beta.sh'  # 手动触发一轮灰度流水线（不挂 cron，零污染正式数据与缓存）
```

## 运维登记

- 灰度环境：`https://world-beta.acity.me`（首尔 `/var/www/world-beta` + InstaBox `/data/home/world-beta`，软链共用正式站双快轨，大版本上线前先用 `bash deploy/publish.sh beta` 与手动跑 `run-beta.sh` 做同源 A/B 验收，确认正向优化后再推正式站）。

- 日程快轨：tencent systemd `world-calendar-live`（`/opt/world-calendar-live/calendar_live.py`，来源 `pipeline/jworld/calendar_live.py`）写 `/var/www/world/data/calendar-live.json`；发布 `bash deploy/calendar-live/deploy.sh`。
- 实时大盘：tencent systemd `world-market-live`（`/opt/world-market-live/market_live.py`，来源 `pipeline/jworld/market_live.py`）写 `/var/www/world/data/market-live.json`；发布 `bash deploy/market-live/deploy.sh`。
- ops-hub 登记名：`jimmy-world`（`~/ops-hub/portfolio.yaml`，查看用 `ops info jimmy-world`）；改了部署方式、域名或数据路径后同步更新登记并跑 `ops docs`。
