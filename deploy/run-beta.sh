#!/usr/bin/env bash
# 今日世界 · Beta 灰度流水线：在 InstaBox 隔离目录运行，产出同步到首尔 /var/www/world-beta/data。
# 绝不读写正式站 /data/home/world/data 或 /var/www/world/data；仅复用 /data/home/world/.env 里的 API Key。
set -euo pipefail

ROOT=/data/home/world-beta
PROD_ENV=/data/home/world/.env
OUT=$ROOT/data
TENCENT_HOST="ubuntu@100.95.230.77"
REMOTE=/var/www/world-beta/data
. "$(dirname "$0")/lib.sh"

exec 9>/tmp/jimmy-world-beta.lock
flock -n 9 || { echo "=== beta skipped: previous run still active ==="; exit 0; }

set -a; . "$PROD_ENV"; set +a
echo "=== world-beta $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT/editions" "$OUT/seo"
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true
rsync -az "$TENCENT_HOST:/var/www/world-beta/index.tpl.html" "$OUT/seo/index.tpl.html" || true

cd "$ROOT/app/pipeline"
.venv/bin/python -m jworld run --out "$OUT" "$@"
.venv/bin/python -m jworld validate "$OUT/latest.json"
.venv/bin/python -m jworld seo --out "$OUT" --site-url "https://world-beta.acity.me" \
  --template "$OUT/seo/index.tpl.html" --home-out "$OUT/seo/home.html"

precompress_edition "$OUT"
sync_edition "$OUT" "$TENCENT_HOST" "$REMOTE"
sync_home_html "$OUT" "$TENCENT_HOST" /var/www/world-beta
echo "=== world-beta $(date -u +%FT%TZ) done ==="
