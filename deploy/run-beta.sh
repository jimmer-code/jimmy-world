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
# 按「中国投资者」视角打分（与正式站 run-remote.sh 一致）
export JW_JEV_LENS="${JW_JEV_LENS:-investor}"

echo "=== world-beta $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT/editions"
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true

cd "$ROOT/app/pipeline"
.venv/bin/python -m jworld run --out "$OUT" "$@"
.venv/bin/python -m jworld validate "$OUT/latest.json"

precompress_edition "$OUT"
sync_edition "$OUT" "$TENCENT_HOST" "$REMOTE"
echo "=== world-beta $(date -u +%FT%TZ) done ==="
