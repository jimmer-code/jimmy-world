#!/usr/bin/env bash
# 今日世界 · Beta 灰度流水线：在 dev-mini 隔离目录运行，产出同步到首尔 /var/www/world-beta/data。
# 绝不读写正式站 data 或 /var/www/world/data；仅复用正式目录 .env 里的 API Key。
set -euo pipefail
umask 022
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"

ROOT="$(cd "$(dirname "$0")" && pwd)"
PROD_ENV="${PROD_ENV:-/Users/jimmy/workspace/jimmy-world/.env}"
OUT="$ROOT/data"
TENCENT_HOST="${TENCENT_HOST:-jimmy-tencent}"
REMOTE=/var/www/world-beta/data
. "$ROOT/lib.sh"

acquire_lock "jimmy-world-beta" || { echo "=== beta skipped: previous run still active ==="; exit 0; }
trap 'release_lock "jimmy-world-beta"' EXIT

set -a; . "$PROD_ENV"; set +a
[[ -z "${SSL_CERT_FILE:-}" && -f /etc/ssl/cert.pem ]] && export SSL_CERT_FILE=/etc/ssl/cert.pem
setup_local_proxy

echo "=== world-beta $(date -u +%FT%TZ) start ==="
mkdir -p "$OUT/editions" "$OUT/seo"
rsync -az "$TENCENT_HOST:$REMOTE/editions/" "$OUT/editions/" || true
rsync -az "$TENCENT_HOST:$REMOTE/index.json" "$OUT/index.json" || true
[[ -f "$OUT/latest.json" ]] || rsync -az "$TENCENT_HOST:$REMOTE/latest.json" "$OUT/latest.json" || true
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
