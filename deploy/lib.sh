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

# 预压缩一版数据：latest/index/feed/llms 每次都重做，历史版次只在缺 .gz 时补
precompress_edition() {
  local out="$1" ef
  precompress "$out/latest.json"
  precompress "$out/index.json"
  precompress "$out/feed.xml"
  precompress "$out/llms.txt"
  for ef in "$out"/editions/*.json; do
    [[ -f "$ef" ]] || continue
    [[ -f "${ef}.gz" && "${ef}.gz" -nt "$ef" ]] || precompress "$ef"
  done
}

# 同步构建好的静态站产物（保留线上 data/ 目录）；在 macOS openrsync 上运行不传 GNU 专属 --chmod=D755,F644
sync_static() {
  local dist="$1" host="$2" remote="$3"
  rsync -az --delete --exclude data/ "$dist/" "$host:$remote/"
}

# 同步一版数据到静态站：顺序固定为先历史版次、后 latest/index（网页不会读到指向不存在文件的 index）
sync_edition() {
  local out="$1" host="$2" remote="$3"
  rsync -az --chmod=D755,F644 "$out/editions/" "$host:$remote/editions/"
  rsync -az --delete --include='latest.json' --include='latest.json.*' --include='index.json' --include='index.json.*' \
    --include='feed.xml' --include='feed.xml.*' --include='llms.txt' --include='llms.txt.*' \
    --exclude='*' --chmod=D755,F644 "$out/" "$host:$remote/"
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
