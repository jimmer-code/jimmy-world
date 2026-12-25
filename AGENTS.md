# jimmy-world

今日世界（https://world.acity.me）：`pipeline/` 产出 `web/data/*.json`，`web/` 是纯静态前端。测试：`cd pipeline && .venv/bin/pytest`。

## 发布与运维

- `bash deploy/publish.sh [all|web|pipeline|caddy|beta]`。大改动先发 `beta`（https://world-beta.acity.me）验收再推正式站；手动跑一轮灰度流水线用 `ssh dev-mini 'bash /Users/jimmy/workspace/jimmy-world-beta/run-beta.sh'`。
- 首尔双快轨 systemd 服务 `world-calendar-live`、`world-market-live`，用 `bash deploy/calendar-live/deploy.sh`、`bash deploy/market-live/deploy.sh` 发布。

## 运维登记

- ops-hub：`~/ops-hub/portfolio.yaml` 的 `jimmy-world` 条目。
- 生产站点：`https://world.acity.me`（灰度 `https://world-beta.acity.me`），由 `dev-mini`（`launchd com.jimmy.jimmy-world`，北京时间 08 / 12 / 16 / 21 点共 4 档/日）定时生成并同步至首尔 `tencent` 静态托管。
- 改了部署、域名或路径，同步 `~/ops-hub/portfolio.yaml` 的 `jimmy-world` 条目并跑 `ops docs`。
