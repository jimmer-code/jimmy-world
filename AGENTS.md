# jimmy-world · 今日世界

给 Jimmy 和家人看的「今天世界上发生了什么」网站：一颗以亚洲为中心的交互式 3D 世界地球（支持 3D / 平面切换），标出今天的大事、事件关联与主线进展，配大盘走势 / 实时大盘、A 股复盘、美股日程和全球数据（商品、汇率、海上咽喉、国债收益率、地震灾害）。全部简体中文。线上地址：https://world.acity.me。

设计参考开源项目 WorldMonitor 的态势控制台风格，但代码自己写：WorldMonitor 是 AGPL，本仓库不拷它的代码和数据文件。

## 目录

| 路径 | 内容 |
|---|---|
| `pipeline/` | Python 数据流水线：抓新闻（`feeds.json` 自选源 + news.acity.me 中文稿，26h 窗口截断）、抓数据层与确定性事实层、本地聚类 + OpenRouter Jev 四维打分、默认直连 OpenCode Go `deepseek-v4.1-flash`（回退 Magpie）写中文卡片与主线、纯 Python 确定性生成 `data_notes`、语义事实闸门校对，输出版次 JSON；另含 tencent 常驻快轨 `calendar_live.py` / `market_live.py` |
| `web/` | 纯静态网站（无构建步骤）：`index.html` + ES modules + 自带 d3（`web/vendor/`）和字体；读 `data/latest.json`、`calendar-live.json`、`market-live.json` |
| `web/reference/prototype-flat.html` | 已认可的原型（2026-11-24），视觉方向以它为准 |
| `web/reference/news-map-proto.html` | 要闻地图三方案对比原型（2026-11-24），选定「A+B 结合」：国家件数热度 + 五件大事标题卡 |
| `docs/data-contract.md` | pipeline → web 的数据格式，两边都以它为准，改格式先改这里 |
| `docs/ux.md` | 界面规范：给谁用、页面结构、交互与前端模块表 |
| `deploy/` | 部署脚本（`publish.sh`、`run-remote.sh`、`calendar-live/`、`market-live/`）与 Caddy 片段 |

## 规则

- 网站上所有给人看的文字都是简体中文；统一做到直白、准确、有深度、有数据支撑，不堆砌术语装腔。
- 生成内容默认直连 OpenCode Go 官方端点 `https://opencode.ai/zen/go/v1/chat/completions`（付费模型 `deepseek-v4.1-flash`，key 从环境变量 `OPENCODE_API_KEY` 读，不进仓库；缺失时自动回退 Magpie 网关 `MAGPIE_API_KEY` + `opencode-go/deepseek-v4.1-flash`）。这个模型会先思考，`max_tokens` 至少给 32000，否则正文为空。
- 数据源只用免费、不用注册的；要注册的先问 Jimmy。
- 网站不引用外部 CDN 和 Google Fonts（国内访问），所有资源放本站。
- 唯一例外是访问统计：`index.html` 引了 ops-hub 自建 Umami 的 `https://analytics.kangupiao.cn/script.js`（站点名 `jimmy-world`，只在 world.acity.me 计数）。每天访客数看 `ops status` 面板的访问量一栏，或 `ops monitor` 打开 Umami。
- Python 用项目自己的 `.venv`（`uv venv && uv pip install -e pipeline`）；不往系统或 Homebrew Python 装包。

## 运行与发布

```bash
cd pipeline && .venv/bin/pytest                                      # 跑全部流水线测试
cd pipeline && .venv/bin/python -m jworld run --out ../web/data      # 跑一轮，写 web/data/latest.json 等
cd web && python3 -m http.server 8080                                # 本地看
bash deploy/publish.sh [all|web|pipeline]                            # 发布网页到 tencent / 流水线到 InstaBox
```

## 运维登记

- 日程快轨：tencent 上常驻 systemd 服务 `world-calendar-live`（代码 `/opt/world-calendar-live/calendar_live.py`，来源 `pipeline/jworld/calendar_live.py`，只用标准库），写 `/var/www/world/data/calendar-live.json`；上线和更新用 `bash deploy/calendar-live/deploy.sh`，日志 `sudo journalctl -u world-calendar-live -n 100`。
- 实时大盘：tencent 上常驻 systemd 服务 `world-market-live`（代码 `/opt/world-market-live/market_live.py`，来源 `pipeline/jworld/market_live.py`，只用标准库），写 `/var/www/world/data/market-live.json`，读同机 `/var/www/panel/nt/live.json`；上线和更新用 `bash deploy/market-live/deploy.sh`，日志 `sudo journalctl -u world-market-live -n 100`。
- ops-hub 登记名：`jimmy-world`（`~/ops-hub/portfolio.yaml`，查看用 `ops info jimmy-world`）
- 本项目负责流水线、网页和部署脚本；ops-hub 负责部署位置、域名、探活。改了部署方式、域名或数据路径后同步更新 ops-hub 登记，再在 ops-hub 里运行 `ops docs` 检查。
