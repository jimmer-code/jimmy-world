# jimmy-world verification map

This directory is the maintained source for verifying user-facing behavior of **今日世界 (`jimmy-world`)**. Read this index before driving the app, then follow the matching feature file.

## Baseline preconditions

- Launch an isolated built instance via `.agents/skills/verify-jimmy-world/scripts/control-jworld launch --run-id "$RUN_ID"`.
- Confirm health with `.agents/skills/verify-jimmy-world/scripts/control-jworld doctor --run-id "$RUN_ID"` (`healthy: true`, fingerprinted `assets/app.*.js` & `assets/app.*.css` returning HTTP 200).
- Offline fixture seeds two editions (`2026-12-25-16` latest, `2026-12-25-12` prior), 6 stories (2 with 320/640/1280px `.webp` images), 2 threads, full markets/macro/planet panels, and fresh `market-live.json` + `calendar-live.json`.
- Never drive an instance that was not started by this verification run, and never mutate `web/data/`.

## Driving conventions

- Start every recipe from the baseline state unless its `Preconditions:` specify `--path` or `--viewport mobile`.
- Prefer ARIA roles, accessible names, and stable `data-*` / `#id` handles over raw coordinates.
- Treat every `control-jworld` command as literal; keep quoted names and flags unchanged.
- Run browser journeys through `.agents/skills/verify-jimmy-world/scripts/control-jworld browser`.
- Run repo CLI checks through `.agents/skills/verify-jimmy-world/scripts/control-jworld cli -- <cmd>`.
- Always run `control-jworld cleanup --run-id "$RUN_ID"` after verification (including after failures); proof artifacts under `/tmp/jworld-verify-$RUN_ID/artifacts/` survive cleanup.

## Proof and skip reporting

- Capture both the user action and the resulting state, not only a final screenshot.
- UI proof includes `trace.json` (zero console/page errors, zero failed requests, `overflow: false`), an ARIA snapshot (`*.aria.txt`), and a viewport screenshot (`*.png`) showing the app header/content.
- CLI proof includes the command, stdout, stderr, and exit code (`*.cli.json`).
- Record the feature ID, viewport, and entry point exercised with every proof artifact.
- If a precondition is unmet (for example, live data has 0 earnings on a holiday), report the failure or unmet precondition honestly rather than weakening assertions.
- Never claim a skipped entry point was verified through another path.

## Feature entry contract

Each feature file starts with an H1 title and one summary paragraph, followed by exactly four H2 sections in this order:

1. `Sub-features` lists short IDs with one line per user-visible behavior.
2. `How to get to it (user POV)` lists every user entry point.
3. `Driving it with control-jworld` starts with `Preconditions:` and pairs each user action with an exact command and observable result.
4. `Gotchas` lists traps that can waste or invalidate a verification run.

## Features

- [Hero and interactive globe](./hero-and-globe.md) covers world/China lens switching, delta pills, Top-5 hover/open, 3D/2D view switching, 4 globe layers, on-globe news labels, and pinned info cards.
- [Hero ticker and markets](./ticker-and-markets.md) covers marquee auto-scroll, hover pause, pointer drag, step buttons, click-to-jump market highlight, live overlay vs archived isolation.
- [Stories, filters, drawer, and lightbox](./stories-and-detail.md) covers category/status filters (including `持续`), story detail drawer, keyboard `j`/`k`/`Esc` navigation, HD image lightbox, and `#s=` deep links.
- [Editions, archive, share poster, and theme](./editions-and-share.md) covers edition stepping, archive dialog, archived banner, `#e=` & `#e=...&s=` deep links, WeChat `<img>` share poster, dark/light toggle, and sponsor QR.
- [Macro charts, calendar, and planet](./macro-and-planet.md) covers Fed expectations, interactive hover/tap/focus readouts on Yield curves, Dot plot, Hawk/Dove, and US Macro cards, live calendar overlay, and shipping/quake locate-on-globe.
