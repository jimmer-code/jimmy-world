#!/usr/bin/env bash
# 部署共享函数：预压缩、版次同步、systemd 安装、Caddy 重载。
# 由 publish.sh / run-remote.sh / run-beta.sh / calendar-live/deploy.sh / market-live/deploy.sh source。

# 预压缩单个静态数据文件（.gz / .zst / .br）；先清旧 sidecar，避免压缩器缺失时残留过期副本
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

# 预压缩一版数据：latest/index/feed/llms 每次都重做，历史版次与 seo 静态页按 mtime 增量补
precompress_edition() {
  local out="$1" ef sf
  precompress "$out/latest.json"
  precompress "$out/index.json"
  precompress "$out/feed.xml"
  precompress "$out/llms.txt"
  for ef in "$out"/editions/*.json; do
    [[ -f "$ef" ]] || continue
    [[ -f "${ef}.gz" && "${ef}.gz" -nt "$ef" ]] || precompress "$ef"
  done
  if [[ -d "$out/seo" ]]; then
    while IFS= read -r -d '' sf; do
      [[ -f "${sf}.gz" && "${sf}.gz" -nt "$sf" ]] || precompress "$sf"
    done < <(find "$out/seo" -type f \( -name '*.html' -o -name '*.xml' -o -name '*.txt' \) ! -name 'index.tpl.html' -print0)
  fi
}

# 同步构建好的静态站产物（保留线上 data/ 目录）；在 macOS openrsync 上运行不传 GNU 专属 --chmod=D755,F644
sync_static() {
  local dist="$1" host="$2" remote="$3"
  rsync -az --delete --exclude data/ "$dist/" "$host:$remote/"
}

# 跨平台排他锁：Linux 用 flock，macOS 用原子 mkdir + PID 存活检测
acquire_lock() {
  local name="$1"
  if command -v flock >/dev/null 2>&1; then
    exec 9>"/tmp/${name}.lock"
    flock -n 9 || return 1
    return 0
  fi
  local lockdir="/tmp/${name}.lock.d"
  if mkdir "$lockdir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lockdir/pid"
    return 0
  fi
  local pid=""
  [[ -f "$lockdir/pid" ]] && pid=$(cat "$lockdir/pid" 2>/dev/null || true)
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    return 1
  fi
  rm -rf "$lockdir"
  if mkdir "$lockdir" 2>/dev/null; then
    printf '%s\n' "$$" > "$lockdir/pid"
    return 0
  fi
  return 1
}

release_lock() {
  local name="$1"
  rm -rf "/tmp/${name}.lock.d"
}

# 自动检测本地代理（dev-mini 上 FlClash 监听 127.0.0.1:7890）
setup_local_proxy() {
  [[ -z "${HTTPS_PROXY:-}" && -z "${https_proxy:-}" ]] || return 0
  local port="${JW_LOCAL_PROXY_PORT:-7890}"
  if nc -z -w 1 127.0.0.1 "$port" >/dev/null 2>&1; then
    export HTTP_PROXY="http://127.0.0.1:${port}"
    export HTTPS_PROXY="http://127.0.0.1:${port}"
    export ALL_PROXY="http://127.0.0.1:${port}"
    export http_proxy="$HTTP_PROXY"
    export https_proxy="$HTTPS_PROXY"
    export all_proxy="$ALL_PROXY"
    export NO_PROXY="127.0.0.1,localhost,100.64.0.0/10"
    export no_proxy="$NO_PROXY"
  fi
}

# GNU rsync 支持 --chmod=D755,F644，macOS openrsync 不支持
_rsync_chmod_args() {
  if rsync --version 2>/dev/null | grep -qi openrsync; then
    return 0
  fi
  printf '%s' "--chmod=D755,F644"
}

# 同步一版数据到静态站：顺序固定为先历史版次、后 seo 静态页、最后 latest/index（网页不会读到指向不存在文件的 index）
sync_edition() {
  local out="$1" host="$2" remote="$3" chmod_arg
  chmod_arg=$(_rsync_chmod_args)
  local extra=()
  [[ -n "$chmod_arg" ]] && extra+=("$chmod_arg")
  rsync -az ${extra[@]+"${extra[@]}"} "$out/editions/" "$host:$remote/editions/"
  if [[ -d "$out/seo" ]]; then
    rsync -az --delete --exclude='/index.tpl.html' --exclude='/home.html*' --exclude='/index.html*' ${extra[@]+"${extra[@]}"} "$out/seo/" "$host:$remote/seo/"
  fi
  if [[ -d "$out/img" ]]; then
    rsync -az ${extra[@]+"${extra[@]}"} "$out/img/" "$host:$remote/img/"
  fi
  rsync -az --delete --include='latest.json' --include='latest.json.*' --include='index.json' --include='index.json.*' \
    --include='feed.xml' --include='feed.xml.*' --include='llms.txt' --include='llms.txt.*' \
    --exclude='*' ${extra[@]+"${extra[@]}"} "$out/" "$host:$remote/"
}

# 将慢轨注入后的首页快照与预压缩副本同步到站点根目录
sync_home_html() {
  local out="$1" host="$2" site_root="$3" chmod_arg
  [[ -f "$out/seo/home.html" ]] || return 0
  chmod_arg=$(_rsync_chmod_args)
  local extra=()
  [[ -n "$chmod_arg" ]] && extra+=("$chmod_arg")
  cp -f "$out/seo/home.html" "$out/seo/index.html"
  precompress "$out/seo/index.html"
  rsync -az --include='index.html' --include='index.html.*' --exclude='*' ${extra[@]+"${extra[@]}"} "$out/seo/" "$host:$site_root/"
  rm -f "$out/seo/index.html" "$out/seo/index.html.gz" "$out/seo/index.html.zst" "$out/seo/index.html.br"
}

# 安装 systemd unit 并重启（unit 已 rsync 到 /tmp）
deploy_systemd() {
  local unit="$1" name="$2" remote="$3"
  rsync -az -e "ssh -o BatchMode=yes" "$unit" "$remote:/tmp/$name"
  ssh -o BatchMode=yes "$remote" "sudo cp /tmp/$name /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable $name >/dev/null 2>&1 && sudo systemctl restart $name"
}

# 下发 Caddy 配置并热重载
deploy_caddy() {
  local caddy="$1" remote="$2"
  rsync -az -e "ssh -o BatchMode=yes" "$caddy" "$remote:/tmp/world.caddy"
  ssh -o BatchMode=yes "$remote" "sudo cp /tmp/world.caddy /etc/caddy/world.caddy && sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null && sudo systemctl reload caddy"
}
