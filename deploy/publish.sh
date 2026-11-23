#!/usr/bin/env bash
# 从 Mac 发布：网页代码 → 腾讯云首尔 /var/www/world（不动 data/）；流水线代码 → InstaBox /data/home/world/app。
set -euo pipefail
cd "$(dirname "$0")/.."
WEB_HOST="ubuntu@43.131.233.151"
BOX=instabox-agent-browser-x1dg

what=${1:-all}
if [[ $what == web || $what == all ]]; then
  rsync -az --delete --exclude data/ --exclude reference/ web/ "$WEB_HOST:/var/www/world/"
  rsync -az web/data/countries.json "$WEB_HOST:/var/www/world/data/countries.json"
  echo "web 已发布"
fi
if [[ $what == pipeline || $what == all ]]; then
  ssh "$BOX" 'mkdir -p /data/home/world/app/web/data /data/home/world/log'
  rsync -az --delete --exclude .venv/ --exclude .cache/ --exclude __pycache__/ pipeline/ "$BOX:/data/home/world/app/pipeline/"
  rsync -az web/data/countries.json "$BOX:/data/home/world/app/web/data/countries.json"
  rsync -az deploy/run-remote.sh "$BOX:/data/home/world/run-remote.sh"
  ssh "$BOX" 'cd /data/home/world/app/pipeline && (test -d .venv || uv venv -q) && uv pip install -q -e . && chmod +x /data/home/world/run-remote.sh'
  echo "pipeline 已发布"
fi
