---
name: verify-jimmy-world
description: "Drive and verify jimmy-world (今日世界) the way a real user does: build the static web bundle, launch an isolated local server with complete v2 edition and fast-track data, exercise the 3D/2D globe, hero ticker, story drawer/lightbox, archive/share modals, and macro charts in Chromium (desktop and mobile), plus pipeline and calendar-live CLIs. Use after any web/, deploy/build_web.py, pipeline/, or Caddy/schedule change to prove real behavior with surviving artifacts."
---

# Verify jimmy-world (今日世界)

Project-local verification harness for **今日世界** (`web/` static ES Modules + `deploy/build_web.py` + `pipeline/` Python CLI + `calendar_live.py` fast-track).

- **Primary surface:** Pure static web UI (`web/index.html`, 10 ES Modules in `web/js/`, `d3-geo` Canvas 2D globe) built into fingerprinted `dist/` by `deploy/build_web.py` and served over HTTP.
- **Secondary surfaces:** `pipeline/` pytest suite (`cd pipeline && .venv/bin/pytest`), standalone fast-track collector (`python3 -m jworld.calendar_live --print`), and Caddy/launchd deploy scripts (`deploy/`).
- **Why not `python3 -m http.server` inside `web/`:** The checked-in `web/data/latest.json` is an old `2026-11-24-am` snapshot missing `ashare`, `markets`, `fed`, `hawk_dove`, `us_macro`, `calendar`, `stats.delta`, story images, and fast-track JSONs. `control-jworld launch` builds `web/` into an isolated temp directory and seeds a complete v2 dataset (2 editions + fresh `market-live.json` & `calendar-live.json` + 320/640/1280px `.webp` story images) so every UI surface starts in a usable state without touching `web/data/`.
- **Concurrency & isolation:** Every run uses a distinct `--run-id <id>`, an isolated temp directory `/tmp/jworld-verify-<id>/`, and an ephemeral port on `127.0.0.1` (`--port 0`). Multiple runs can execute side by side safely. Never drive production (`https://world.acity.me`) or beta (`https://world-beta.acity.me`) as a substitute for verifying local edits unless explicitly verifying a post-deploy rollout.

Before driving any feature, read the maintained feature index at [features/README.md](features/README.md).

## Launch

Build the real `web/` bundle with `deploy/build_web.py`, seed disposable v2 data, and start an isolated local HTTP server:

```bash
RUN_ID="verify-$(date +%s)"
.agents/skills/verify-jimmy-world/scripts/control-jworld launch --run-id "$RUN_ID"
```

Optional flags:
- `--live-data`: snapshot current production `latest.json`, `index.json`, `editions/*.json`, `market-live.json`, and `calendar-live.json` from `https://world.acity.me/data/` (plus local `.webp` placeholders for referenced story images) instead of the deterministic offline fixture.
- `--no-bundle`: pass `--no-bundle` to `deploy/build_web.py` if testing unbundled ES modules.
- `--port <N>`: bind a specific `127.0.0.1` port (default `0` picks a free port).

**Ready condition:** `launch` waits until `GET /data/latest.json` returns HTTP 200 and prints JSON containing `pid`, `url`, `build_version`, `git_sha`, `dist_dir`, and `artifacts_dir`. In the browser, usable readiness means `document.documentElement.classList.contains("ready")` is `true` (all panes rendered, `#headline` populated, `#globe canvas` mounted), not merely that HTTP returned 200.

## Doctor

Run this read-only check before driving features or whenever anything looks off:

```bash
.agents/skills/verify-jimmy-world/scripts/control-jworld doctor --run-id "$RUN_ID"
```

Doctor verifies without mutating state:
1. The exact HTTP server `pid` recorded in `/tmp/jworld-verify-$RUN_ID/state.json` is alive.
2. `dist_dir` lives inside the temp run directory (not `web/data/`).
3. `/`, `/favicon.ico`, `/data/latest.json`, `/data/index.json`, `/data/market-live.json`, and `/data/calendar-live.json` all return HTTP 200 with non-empty bodies.
4. `index.html` references fingerprinted `assets/app.<hash>.js` / `assets/app.<hash>.css` / geo JSONs matching `build_version`, and those asset URLs return HTTP 200.

If `doctor` exits non-zero, stop and inspect `/tmp/jworld-verify-$RUN_ID/server.log` rather than debugging browser failures against a broken build.

## Drive

### Browser journeys (`control-jworld browser`)

`control-jworld browser` runs a stateful Playwright Chromium session (auto-locating Playwright in `~/.venvs/main/bin/python` or `JWORLD_PLAYWRIGHT_PYTHON`), stubs only the third-party `analytics.kangupiao.cn` script so offline runs stay noise-free, asserts zero horizontal overflow, zero console/page errors, and zero 4xx/5xx responses, saves trace + ARIA snapshots + screenshots, and always closes Chromium in `finally:`.

```bash
.agents/skills/verify-jimmy-world/scripts/control-jworld browser \
  --run-id "$RUN_ID" \
  --feature stories-and-detail \
  --viewport desktop \
  --path "/" \
  --steps-json '[
    {"action":"click","role":"button","name":"全部"},
    {"action":"aria_snapshot","selector":"#news","file":"news.aria.txt"},
    {"action":"screenshot","file":"news.png"}
  ]'
```

Supported viewports: `desktop` (`1440x900`), `mobile` (`390x844`, touch enabled), or any `WxH` string.
Supported step actions: `goto`, `click`, `hover`, `drag`, `press`, `wait`, `assert_visible`, `assert_hidden`, `assert_text`, `assert_eval`, `aria_snapshot`, `screenshot`.
Prefer stable handles from `web/index.html` and `web/js/`:
- Accessible roles & names: `role="tab"` (`世界大事`, `中国视角`, `要闻`, `股市`, `航运`, `地震`), `role="button"` (`上一期`, `往期版次`, `下一期`, `分享`, `切换深浅色`, `切换平面图`, `查看大图`, `关闭`, `向右滚动行情`, `回到顶部与地球`), `role="dialog"` (`#detail`, `#archiveDlg`, `#shareDlg`, `#lightDlg`, `#sponsorDlg`).
- Stable IDs & data attributes: `#headline`, `#topList`, `#delta`, `#globe`, `#tickerBox`, `#ticker`, `#filters`, `#grid`, `#detail`, `#lightDlg`, `#posterImg`, `#paneA`, `#paneUS`, `#paneCom`, `#paneFX`, `#paneG`, `#paneFed`, `#paneHD`, `#paneYC`, `#paneCal`, `#paneMac`, `#paneCP`, `#paneQK`, `#toTop`, `[data-story]`, `[data-filter]`, `[data-mode]`, `[data-edition]`, `[data-choke]`, `[data-quake]`, `[data-tip]`.

### Repo CLI commands (`control-jworld cli`)

Capture structured stdout, stderr, elapsed time, and exit code into the run's evidence directory:

```bash
.agents/skills/verify-jimmy-world/scripts/control-jworld cli \
  --run-id "$RUN_ID" --feature cli-checks --name pytest \
  --cwd pipeline -- .venv/bin/pytest -q
```

For fast-track verification (pure stdlib, hits live WSCN + TradingView Scanner — requires network):

```bash
.agents/skills/verify-jimmy-world/scripts/control-jworld cli \
  --run-id "$RUN_ID" --feature cli-checks --name calendar-live \
  --cwd pipeline -- /usr/bin/python3 -m jworld.calendar_live --print
```

## Evidence

All proof artifacts live under `/tmp/jworld-verify-<run_id>/artifacts/<feature>/` and **survive cleanup**:
- `<trace_name>.json`: every executed step, target, assertion result, `url`, `overflow`, `console_errors`, `page_errors`, `failed_requests`.
- `*.aria.txt`: Playwright ARIA snapshots of interactive regions (drawer, dialogs, hero, ticker, macro panes).
- `*.png`: real rendered viewport screenshots (inspect directly with `read_file` without downscaling to check clipping, overlap, and alignment).
- `*.cli.json`: exact command, cwd, stdout, stderr, and exit code for CLI checks.

**Proof standards:**
1. Exercise real user controls (clicks, hovers, drags, keyboard keys, hash URLs) — never call internal JS state setters.
2. Capture both the triggering action and the resulting observable state (e.g., before/after `scrollLeft`, drawer open -> lightbox open -> `Esc` keeps drawer open, archive selection -> `#archivedBar` visible & `#livePill` hidden).
3. Inspect rendered screenshots directly whenever UI, layout, globe rendering, or charts changed.
4. Only `https://analytics.kangupiao.cn/**` is stubbed at the network boundary; all local HTML/CSS/JS/JSON/image assets are served for real from the built `dist/`.
5. If a feature map lists multiple user entry points (e.g., opening a story from Hero Top-5 vs `#grid` vs `#s=` deep link), report explicitly which entry points were exercised and which were skipped.

## Cleanup

Always tear down the local server after finishing — **and after any failed iteration** — so no orphan server process or scratch `dist/` lingers:

```bash
.agents/skills/verify-jimmy-world/scripts/control-jworld cleanup --run-id "$RUN_ID"
```

Cleanup rules:
- Kills **only** the exact `pid` stored in `/tmp/jworld-verify-$RUN_ID/state.json` (`SIGTERM`, escalating to `SIGKILL` only for that PID if still alive after 3s). Never kills by process name (`pkill python` / `pkill chromium`).
- Deletes `dist/` and `server.log`.
- **Preserves** `/tmp/jworld-verify-$RUN_ID/artifacts/` and prints the exact list of surviving artifact files.

## Helpers

- [scripts/control-jworld](scripts/control-jworld): Executable Python 3.10+ CLI implementing `launch`, `doctor`, `browser`, `cli`, and `cleanup`. Uses stdlib only for server/build/seed/doctor/cleanup and automatically delegates `browser` to a Playwright-enabled Python interpreter (`$JWORLD_PLAYWRIGHT_PYTHON`, `~/.venvs/main/bin/python`, or `pipeline/.venv/bin/python`).
- [features/README.md](features/README.md): Index of user-facing feature maps (`hero-and-globe`, `ticker-and-markets`, `stories-and-detail`, `editions-and-share`, `macro-and-planet`).
