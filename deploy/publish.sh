#!/usr/bin/env bash
# 从 Mac 发布：网页构建产物 → 腾讯云首尔 /var/www/world（不动 data/）；流水线代码 → dev-mini ~/workspace/jimmy-world/app。
set -euo pipefail
cd "$(dirname "$0")/.."
. deploy/lib.sh
WEB_HOST="ubuntu@43.131.233.151"
BOX="dev-mini"
REMOTE_ROOT="/Users/jimmy/workspace/jimmy-world"
REMOTE_BETA_ROOT="/Users/jimmy/workspace/jimmy-world-beta"
DIST=""

cleanup() {
  if [[ -n "${DIST:-}" ]]; then
    rm -rf "$DIST"
  fi
  rm -f pipeline/.git_sha
}
trap cleanup EXIT

stamp_git_sha() {
  local sha
  sha=$(git rev-parse --short HEAD) || return 1
  printf '%s\n' "$sha" > pipeline/.git_sha
  printf '%s' "$sha"
}

verify_git_sha() {
  local remote="$1" expected="$2" actual
  actual=$(ssh "$BOX" "cat '$remote/.git_sha' 2>/dev/null" || true)
  if [[ "$actual" != "$expected" ]]; then
    echo "pipeline/.git_sha 校验失败：远端 ${actual:-缺失}，本地 $expected" >&2
    exit 1
  fi
}

inject_dist_home() {
  local dist="$1" host="$2" remote="$3" site_url="$4" tmp_ed="$1/_latest.json"
  if rsync -az "$host:$remote/data/latest.json" "$tmp_ed" 2>/dev/null && [[ -s "$tmp_ed" ]]; then
    python3 pipeline/jworld/seo_pages.py inject-home --template "$dist/index.tpl.html" --edition "$tmp_ed" --out "$dist/index.html" --site-url "$site_url"
    precompress "$dist/index.html"
  fi
  rm -f "$tmp_ed"
}

what=${1:-all}
if [[ $what == web || $what == all ]]; then
  DIST=$(mktemp -d "${TMPDIR:-/tmp}/jworld-dist.XXXXXX")
  python3 deploy/build_web.py --src web --out "$DIST"
  inject_dist_home "$DIST" "$WEB_HOST" /var/www/world "https://world.acity.me"
  sync_static "$DIST" "$WEB_HOST" /var/www/world
  # 保留兼容路径 data/countries.json 及其预压缩副本
  DATA_TMP="$DIST/_data_compat"
  mkdir -p "$DATA_TMP"
  cp web/data/countries.json "$DATA_TMP/countries.json"
  gzip -9 -k "$DATA_TMP/countries.json"
  command -v brotli >/dev/null 2>&1 && brotli -q 11 -k "$DATA_TMP/countries.json" || true
  command -v zstd >/dev/null 2>&1 && zstd -19 -q -k "$DATA_TMP/countries.json" || true
  rsync -az "$DATA_TMP/" "$WEB_HOST:/var/www/world/data/"
  echo "web 已发布（含内容指纹与预压缩）"
fi
if [[ $what == caddy ]]; then
  rsync -az deploy/world.caddy "$WEB_HOST:/tmp/world.caddy"
  ssh "$WEB_HOST" 'sudo install -m 644 /tmp/world.caddy /etc/caddy/world.caddy && rm -f /tmp/world.caddy && sudo touch /var/log/caddy/world.access.log && sudo chown caddy:caddy /var/log/caddy/world.access.log && sudo chmod 640 /var/log/caddy/world.access.log && sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy'
  echo "caddy 已更新并重载"
fi
if [[ $what == pipeline || $what == all ]]; then
  ssh "$BOX" "mkdir -p '$REMOTE_ROOT/app/web/data' '$REMOTE_ROOT/log'"
  SHA=$(stamp_git_sha)
  rsync -az --delete --exclude .venv/ --exclude .cache/ --exclude __pycache__/ pipeline/ "$BOX:$REMOTE_ROOT/app/pipeline/"
  verify_git_sha "$REMOTE_ROOT/app/pipeline" "$SHA"
  rsync -az web/data/countries.json "$BOX:$REMOTE_ROOT/app/web/data/countries.json"
  rsync -az deploy/run-remote.sh deploy/lib.sh "$BOX:$REMOTE_ROOT/"
  ssh "$BOX" "export PATH=\"/opt/homebrew/bin:/usr/local/bin:\$PATH\"; cd '$REMOTE_ROOT/app/pipeline' && (test -d .venv || uv venv -q --python 3.12) && uv pip install -q -e . && chmod +x '$REMOTE_ROOT/run-remote.sh'"
  echo "pipeline 已发布 → $BOX:$REMOTE_ROOT"
fi
if [[ $what == beta || $what == beta-web ]]; then
  DIST=$(mktemp -d "${TMPDIR:-/tmp}/jworld-beta-dist.XXXXXX")
  python3 deploy/build_web.py --src web --out "$DIST"
  ssh "$WEB_HOST" 'sudo mkdir -p /var/www/world-beta/data/editions /var/www/world-beta/data/seo && sudo chown -R ubuntu:ubuntu /var/www/world-beta'
  inject_dist_home "$DIST" "$WEB_HOST" /var/www/world-beta "https://world-beta.acity.me"
  sync_static "$DIST" "$WEB_HOST" /var/www/world-beta
  DATA_TMP="$DIST/_data_compat"
  mkdir -p "$DATA_TMP"
  cp web/data/countries.json "$DATA_TMP/countries.json"
  gzip -9 -k "$DATA_TMP/countries.json"
  command -v brotli >/dev/null 2>&1 && brotli -q 11 -k "$DATA_TMP/countries.json" || true
  command -v zstd >/dev/null 2>&1 && zstd -19 -q -k "$DATA_TMP/countries.json" || true
  rsync -az "$DATA_TMP/" "$WEB_HOST:/var/www/world-beta/data/"
  # 共用正式站的双快轨实时数据，零重复进程
  ssh "$WEB_HOST" 'ln -sfn /var/www/world/data/calendar-live.json /var/www/world-beta/data/calendar-live.json && ln -sfn /var/www/world/data/market-live.json /var/www/world-beta/data/market-live.json'
  echo "beta-web 已发布 → /var/www/world-beta"
fi
if [[ $what == beta || $what == beta-pipeline ]]; then
  ssh "$BOX" "mkdir -p '$REMOTE_BETA_ROOT/app/web/data' '$REMOTE_BETA_ROOT/data/editions' '$REMOTE_BETA_ROOT/log'"
  SHA=$(stamp_git_sha)
  rsync -az --delete --exclude .venv/ --exclude .cache/ --exclude __pycache__/ pipeline/ "$BOX:$REMOTE_BETA_ROOT/app/pipeline/"
  verify_git_sha "$REMOTE_BETA_ROOT/app/pipeline" "$SHA"
  rsync -az web/data/countries.json "$BOX:$REMOTE_BETA_ROOT/app/web/data/countries.json"
  rsync -az deploy/run-beta.sh deploy/lib.sh "$BOX:$REMOTE_BETA_ROOT/"
  ssh "$BOX" "export PATH=\"/opt/homebrew/bin:/usr/local/bin:\$PATH\"; cd '$REMOTE_BETA_ROOT/app/pipeline' && (test -d .venv || uv venv -q --python 3.12) && uv pip install -q -e . && chmod +x '$REMOTE_BETA_ROOT/run-beta.sh'"
  echo "beta-pipeline 已发布 → $BOX:$REMOTE_BETA_ROOT"
fi
