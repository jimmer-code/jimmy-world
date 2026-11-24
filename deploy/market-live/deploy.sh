#!/usr/bin/env bash
# 实时大盘上线到 tencent：采集器 → /opt/world-market-live + systemd；Caddy 给 market-live.json 加 no-cache。
# 用法：bash deploy/market-live/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
REMOTE=ubuntu@43.131.233.151
SSH=(ssh -o BatchMode=yes "$REMOTE")
OUT=/var/www/world/data/market-live.json

echo "==> [1/4] 本地检查"
python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" pipeline/jworld/market_live.py

echo "==> [2/4] 采集器 -> $REMOTE:/opt/world-market-live + systemd"
"${SSH[@]}" "sudo mkdir -p /opt/world-market-live && sudo chown ubuntu:ubuntu /opt/world-market-live"
rsync -az -e "ssh -o BatchMode=yes" pipeline/jworld/market_live.py "$REMOTE:/opt/world-market-live/market_live.py"
"${SSH[@]}" "NT_LIVE_FILE=/var/www/panel/nt/live.json /usr/bin/python3 /opt/world-market-live/market_live.py --once --out $OUT"
rsync -az -e "ssh -o BatchMode=yes" deploy/market-live/world-market-live.service "$REMOTE:/tmp/world-market-live.service"
"${SSH[@]}" "sudo cp /tmp/world-market-live.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable world-market-live.service >/dev/null 2>&1 && sudo systemctl restart world-market-live.service"

echo "==> [3/4] Caddy：market-live.json 不缓存"
rsync -az -e "ssh -o BatchMode=yes" deploy/world.caddy "$REMOTE:/tmp/world.caddy"
"${SSH[@]}" "sudo cp /tmp/world.caddy /etc/caddy/world.caddy && sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null && sudo systemctl reload caddy"

echo "==> [4/4] health"
sleep 3
"${SSH[@]}" "systemctl is-active world-market-live.service" | grep -qx active || { echo "✗ 服务没起来"; "${SSH[@]}" "sudo journalctl -u world-market-live -n 30 --no-pager"; exit 1; }
curl -fsSI --max-time 10 https://world.acity.me/data/market-live.json | grep -i '^cache-control: no-cache' >/dev/null || { echo "✗ market-live.json 缺 no-cache 头"; exit 1; }
curl -fsS --max-time 10 https://world.acity.me/data/market-live.json | python3 -c "import json,sys;J=json.load(sys.stdin);print('    market-live', J['asof_bj'], 'A股', J['cn']['session'], len(J['cn']['indices']), '美股', J['us']['session'], len(J['us']['indices']), '国家队', (J.get('nt') or {}).get('title'))"
echo "✓ 实时大盘已上线：https://world.acity.me/data/market-live.json"
