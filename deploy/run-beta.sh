#!/usr/bin/env bash
# 今日世界 · Beta 灰度流水线：在 InstaBox 隔离目录运行，产出同步到首尔 /var/www/world-beta/data。
# 绝不读写正式站 /data/home/world/data 或 /var/www/world/data；仅复用 /data/home/world/.env 里的 API Key。
set -euo pipefail

ROOT=/data/home/world-beta
PROD_ENV=/data/home/world/.env
OUT=$ROOT/data
TENCENT_HOST="ubuntu@100.95.230.77"
REMOTE=/var/www/world-beta/data

exec 9>/tmp/jimmy-world-beta.lock
flock -n 9 || { echo "=== beta skipped: previous run still active ==="; exit 0; }

set -a; . "$PROD_ENV"; set +a
# 灰度 A/B：按「中国投资者」视角打分（正式站 run-remote.sh 为 china 读者视角）
export JW_JEV_LENS="${JW_JEV_LENS:-investor}"

echo "=== world-beta $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT/editions"
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true

cd "$ROOT/app/pipeline"
.venv/bin/python -m jworld run --out "$OUT" "$@"
.venv/bin/python -m jworld validate "$OUT/latest.json"

precompress() {
  local f="$1"
  [[ -f "$f" ]] || return 0
  rm -f "${f}.gz" "${f}.zst" "${f}.br"
  gzip -9 -c "$f" > "${f}.gz.tmp" && mv "${f}.gz.tmp" "${f}.gz"
  if command -v zstd >/dev/null 2>&1; then
    zstd -19 -q -c "$f" > "${f}.zst.tmp" && mv "${f}.zst.tmp" "${f}.zst"
  fi
  if command -v brotli >/dev/null 2>&1; then
    brotli -q 11 -c "$f" > "${f}.br.tmp" && mv "${f}.br.tmp" "${f}.br"
  fi
}
precompress "$OUT/latest.json"
precompress "$OUT/index.json"
precompress "$OUT/feed.xml"
precompress "$OUT/llms.txt"
for ef in "$OUT"/editions/*.json; do
  [[ -f "$ef" ]] || continue
  [[ -f "${ef}.gz" ]] || precompress "$ef"
done

rsync -az --chmod=D755,F644 "$OUT/editions/" "$TENCENT_HOST:$REMOTE/editions/"
rsync -az --delete --include='latest.json' --include='latest.json.*' --include='index.json' --include='index.json.*' --include='feed.xml' --include='feed.xml.*' --include='llms.txt' --include='llms.txt.*' --exclude='*' --chmod=D755,F644 "$OUT/" "$TENCENT_HOST:$REMOTE/"
echo "=== world-beta $(date -u +%FT%TZ) done ==="
