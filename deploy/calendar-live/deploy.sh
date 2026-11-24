#!/usr/bin/env bash
# 日程快轨上线到 tencent：采集器 → /opt/world-calendar-live + systemd；Caddy 给 calendar-live.json 加 no-cache。
# 用法：bash deploy/calendar-live/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
REMOTE=ubuntu@43.131.233.151
SSH=(ssh -o BatchMode=yes "$REMOTE")
OUT=/var/www/world/data/calendar-live.json

echo "==> [1/4] 本地检查"
python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" pipeline/jworld/calendar_live.py

echo "==> [2/4] 采集器 -> $REMOTE:/opt/world-calendar-live + systemd"
"${SSH[@]}" "sudo mkdir -p /opt/world-calendar-live && sudo chown ubuntu:ubuntu /opt/world-calendar-live"
rsync -az -e "ssh -o BatchMode=yes" pipeline/jworld/calendar_live.py "$REMOTE:/opt/world-calendar-live/calendar_live.py"
"${SSH[@]}" "/usr/bin/python3 /opt/world-calendar-live/calendar_live.py --once --out $OUT"
rsync -az -e "ssh -o BatchMode=yes" deploy/calendar-live/world-calendar-live.service "$REMOTE:/tmp/world-calendar-live.service"
"${SSH[@]}" "sudo cp /tmp/world-calendar-live.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable world-calendar-live.service >/dev/null 2>&1 && sudo systemctl restart world-calendar-live.service"

echo "==> [3/4] Caddy：calendar-live.json 不缓存"
rsync -az -e "ssh -o BatchMode=yes" deploy/world.caddy "$REMOTE:/tmp/world.caddy"
"${SSH[@]}" "sudo cp /tmp/world.caddy /etc/caddy/world.caddy && sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null && sudo systemctl reload caddy"

echo "==> [4/4] health"
sleep 3
"${SSH[@]}" "systemctl is-active world-calendar-live.service" | grep -qx active || { echo "✗ 服务没起来"; "${SSH[@]}" "sudo journalctl -u world-calendar-live -n 30 --no-pager"; exit 1; }
curl -fsSI --max-time 10 https://world.acity.me/data/calendar-live.json | grep -i '^cache-control: no-cache' >/dev/null || { echo "✗ calendar-live.json 缺 no-cache 头"; exit 1; }
curl -fsS --max-time 10 https://world.acity.me/data/calendar-live.json | python3 -c "import json,sys;J=json.load(sys.stdin);r=lambda k:sum(x['status']=='released' for x in J[k]);print('    calendar-live', J['asof'], J['mode'], J['sources'], '宏观', len(J['economic']), '已公布', r('economic'), '财报', len(J['earnings']), '已公布', r('earnings'))"
echo "✓ 日程快轨已上线：https://world.acity.me/data/calendar-live.json"
