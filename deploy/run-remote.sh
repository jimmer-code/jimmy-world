#!/usr/bin/env bash
# 今日世界：在 dev-mini 上跑一轮流水线，把数据同步到腾讯云首尔的静态站。
# launchd（北京时间）：08 / 12 / 16 / 21 点，每天 4 档版次。
set -euo pipefail
umask 022
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="$ROOT/data"
TENCENT_HOST="${TENCENT_HOST:-jimmy-tencent}"
REMOTE=/var/www/world/data
. "$ROOT/lib.sh"

acquire_lock "jimmy-world" || { echo "=== skipped: previous run still active ==="; exit 0; }

set -a; . "$ROOT/.env"; set +a          # OPENCODE_API_KEY（直连 OpenCode Go）、MAGPIE_API_KEY（回退）、OPENROUTER_API_KEY、NTFY_TOPIC（不进 git）
[[ -z "${SSL_CERT_FILE:-}" && -f /etc/ssl/cert.pem ]] && export SSL_CERT_FILE=/etc/ssl/cert.pem
setup_local_proxy

notify() {
  [[ -n "${NTFY_TOPIC:-}" ]] || return 0
  curl -fsS --max-time 8 -H "Title: jimmy-world 失败" -H "Priority: high" -d "$1" "https://ntfy.sh/$NTFY_TOPIC" >/dev/null || true
}
trap 'release_lock "jimmy-world"' EXIT
trap 'notify "流水线失败 exit=$? @ $(date -u +%FT%TZ)"' ERR

echo "=== world $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT/editions" "$OUT/img"
# 先从线上拉回历史版次与配图，本地目录重置时也不会清空往期归档或误删在用配图
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/img/" "$OUT/img/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true
[[ -f "$OUT/latest.json" ]] || rsync -az "$TENCENT_HOST:$REMOTE/latest.json" "$OUT/latest.json" || true
# 上一版从线上拉回来（主线延续要用），本地有就用本地
cd "$ROOT/app/pipeline"
.venv/bin/python -m jworld run --out "$OUT"
.venv/bin/python -m jworld validate "$OUT/latest.json"

# 预压缩静态数据（.gz / .zst / .br），配合 Caddy precompressed 零 CPU 返回最小体积
precompress_edition "$OUT"
sync_edition "$OUT" "$TENCENT_HOST" "$REMOTE"
echo "=== world $(date -u +%FT%TZ) done ==="
