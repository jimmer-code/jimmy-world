#!/usr/bin/env bash
# 从 Mac 发布：网页构建产物 → 腾讯云首尔 /var/www/world（不动 data/）；流水线代码 → InstaBox /data/home/world/app。
set -euo pipefail
cd "$(dirname "$0")/.."
. deploy/lib.sh
WEB_HOST="ubuntu@43.131.233.151"
BOX=instabox-agent-browser-x1dg

what=${1:-all}
if [[ $what == web || $what == all ]]; then
  DIST=$(mktemp -d "${TMPDIR:-/tmp}/jworld-dist.XXXXXX")
  trap 'rm -rf "$DIST"' EXIT
  python3 deploy/build_web.py --src web --out "$DIST"
  sync_static "$DIST" "$WEB_HOST" /var/www/world
  # 保留兼容路径 data/countries.json 及其预压缩副本
  DATA_TMP="$DIST/_data_compat"
  mkdir -p "$DATA_TMP"
  cp web/data/countries.json "$DATA_TMP/countries.json"
  gzip -9 -k "$DATA_TMP/countries.json"
  command -v brotli >/dev/null 2>&1 && brotli -q 11 -k "$DATA_TMP/countries.json" || true
  command -v zstd >/dev/null 2>&1 && zstd -19 -q -k "$DATA_TMP/countries.json" || true
  rsync -az --chmod=D755,F644 "$DATA_TMP/" "$WEB_HOST:/var/www/world/data/"
  echo "web 已发布（含内容指纹与预压缩）"
fi
if [[ $what == caddy ]]; then
  rsync -az deploy/world.caddy "$WEB_HOST:/tmp/world.caddy"
  ssh "$WEB_HOST" 'sudo install -m 644 /tmp/world.caddy /etc/caddy/world.caddy && rm -f /tmp/world.caddy && sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy'
  echo "caddy 已更新并重载"
fi
if [[ $what == pipeline || $what == all ]]; then
  ssh "$BOX" 'mkdir -p /data/home/world/app/web/data /data/home/world/log'
  rsync -az --delete --exclude .venv/ --exclude .cache/ --exclude __pycache__/ --chmod=D755,F644 pipeline/ "$BOX:/data/home/world/app/pipeline/"
  rsync -az --chmod=D755,F644 web/data/countries.json "$BOX:/data/home/world/app/web/data/countries.json"
  rsync -az --chmod=D755,F644 deploy/run-remote.sh deploy/lib.sh "$BOX:/data/home/world/"
  ssh "$BOX" 'cd /data/home/world/app/pipeline && (test -d .venv || uv venv -q) && uv pip install -q -e . && chmod +x /data/home/world/run-remote.sh'
  echo "pipeline 已发布"
fi
if [[ $what == beta || $what == beta-web ]]; then
  DIST=$(mktemp -d "${TMPDIR:-/tmp}/jworld-beta-dist.XXXXXX")
  trap 'rm -rf "$DIST"' EXIT
  python3 deploy/build_web.py --src web --out "$DIST"
  ssh "$WEB_HOST" 'sudo mkdir -p /var/www/world-beta/data/editions && sudo chown -R ubuntu:ubuntu /var/www/world-beta'
  sync_static "$DIST" "$WEB_HOST" /var/www/world-beta
  DATA_TMP="$DIST/_data_compat"
  mkdir -p "$DATA_TMP"
  cp web/data/countries.json "$DATA_TMP/countries.json"
  gzip -9 -k "$DATA_TMP/countries.json"
  command -v brotli >/dev/null 2>&1 && brotli -q 11 -k "$DATA_TMP/countries.json" || true
  command -v zstd >/dev/null 2>&1 && zstd -19 -q -k "$DATA_TMP/countries.json" || true
  rsync -az --chmod=D755,F644 "$DATA_TMP/" "$WEB_HOST:/var/www/world-beta/data/"
  # 共用正式站的双快轨实时数据，零重复进程
  ssh "$WEB_HOST" 'ln -sfn /var/www/world/data/calendar-live.json /var/www/world-beta/data/calendar-live.json && ln -sfn /var/www/world/data/market-live.json /var/www/world-beta/data/market-live.json'
  echo "beta-web 已发布 → /var/www/world-beta"
fi
if [[ $what == beta || $what == beta-pipeline ]]; then
  ssh "$BOX" 'mkdir -p /data/home/world-beta/app/web/data /data/home/world-beta/data/editions /data/home/world-beta/log'
  rsync -az --delete --exclude .venv/ --exclude .cache/ --exclude __pycache__/ --chmod=D755,F644 pipeline/ "$BOX:/data/home/world-beta/app/pipeline/"
  rsync -az --chmod=D755,F644 web/data/countries.json "$BOX:/data/home/world-beta/app/web/data/countries.json"
  rsync -az --chmod=D755,F644 deploy/run-beta.sh deploy/lib.sh "$BOX:/data/home/world-beta/"
  ssh "$BOX" 'cd /data/home/world-beta/app/pipeline && (test -d .venv || uv venv -q) && uv pip install -q -e . && chmod +x /data/home/world-beta/run-beta.sh'
  echo "beta-pipeline 已发布 → /data/home/world-beta"
fi
