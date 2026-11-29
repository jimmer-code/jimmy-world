#!/usr/bin/env bash
# 今日世界：在 InstaBox 上跑一轮流水线，把数据同步到腾讯云首尔的静态站。
# cron（UTC）：0 1,4,7,10,13,16,22 * * *  → 北京 00/06/09/12/15/18/21 点，每天 7 档版次。
set -euo pipefail

ROOT=/data/home/world
OUT=$ROOT/data
TENCENT_HOST="ubuntu@100.95.230.77"
REMOTE=/var/www/world/data
. "$(dirname "$0")/lib.sh"

exec 9>/tmp/jimmy-world.lock
flock -n 9 || { echo "=== skipped: previous run still active ==="; exit 0; }

set -a; . "$ROOT/.env"; set +a          # OPENCODE_API_KEY（直连 OpenCode Go）、MAGPIE_API_KEY（回退）、OPENROUTER_API_KEY、NTFY_TOPIC（不进 git）
# 按「中国投资者」视角打分（Jev investor 视角，2026-11-28 灰度 A/B 后上线正式站）
export JW_JEV_LENS="${JW_JEV_LENS:-investor}"

notify() {
  [[ -n "${NTFY_TOPIC:-}" ]] || return 0
  curl -fsS --max-time 8 -H "Title: jimmy-world 失败" -H "Priority: high" -d "$1" "https://ntfy.sh/$NTFY_TOPIC" >/dev/null || true
}
trap 'notify "流水线失败 exit=$? @ $(date -u +%FT%TZ)"' ERR

echo "=== world $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT"
# 先从线上拉回历史版次，InstaBox 目录重置时也不会清空往期归档
mkdir -p "$OUT/editions"
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true
# 上一版从线上拉回来（主线延续要用），本地有就用本地
cd "$ROOT/app/pipeline"
.venv/bin/python -m jworld run --out "$OUT"
.venv/bin/python -m jworld validate "$OUT/latest.json"

# 预压缩静态数据文件（.gz / .zst / .br），配合 Caddy precompressed 零 CPU 返回最小体积
precompress_edition "$OUT"
sync_edition "$OUT" "$TENCENT_HOST" "$REMOTE"
echo "=== world $(date -u +%FT%TZ) done ==="
