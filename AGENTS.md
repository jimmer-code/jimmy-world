# jimmy-world

今日世界（https://world.acity.me）：`pipeline/` 产出 `web/data/*.json`，`web/` 是纯静态前端。测试：`cd pipeline && .venv/bin/pytest`。

## 发布与运维

- `bash deploy/publish.sh [all|web|pipeline|caddy|beta]`。大改动先发 `beta`（https://world-beta.acity.me）验收再推正式站；手动跑一轮灰度流水线用 `ssh instabox-agent-browser-x1dg 'bash /data/home/world-beta/run-beta.sh'`。
- 首尔双快轨 systemd 服务 `world-calendar-live`、`world-market-live`，用 `bash deploy/calendar-live/deploy.sh`、`bash deploy/market-live/deploy.sh` 发布。
- 改了部署、域名或路径，同步 `~/ops-hub/portfolio.yaml` 的 `jimmy-world` 条目并跑 `ops docs`。
