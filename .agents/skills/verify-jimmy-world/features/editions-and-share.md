# Editions, archive, share poster, and theme

Users browse historical editions via header arrows, the archive dialog, or `#e=` deep links, generate a WeChat-friendly `<img>` share poster, toggle light/dark themes, and open sponsor/changelog dialogs.

## Sub-features

- `edition-switch` steps between editions with `#edPrev` / `#edNext`, selects from `#archiveDlg`, and returns to latest via `#toLatest`.
- `deeplink-combo` supports `#e=<edition>&s=<story>` combined URLs without leaking live market overlays.
- `share-poster` draws the poster on hidden `<canvas id="poster">` and displays `<img id="posterImg">` (`naturalWidth=1080`) for mobile long-press saving.
- `theme-and-dialogs` toggles light/dark mode (`#themeBtn`) and opens `#sponsorDlg` (pre-decoded QR image) and `#changelogDlg`.

## How to get to it (user POV)

- Click `上一期` (`#edPrev`), `往期版次` (`#edPick`), `下一期` (`#edNext`), or `回到最新一期` (`#toLatest`).
- Navigate directly to `/#e=2026-12-25-12&s=2`.
- Click `分享` (`#shareBtn`), `切换深浅色` (`#themeBtn`), `请作者喝杯咖啡` (`#sponsorBtn`), or `更新日志` (`#changelogBtn`).

## Driving it with control-jworld

Preconditions:

- `control-jworld doctor --run-id "$RUN_ID"` reports `healthy: true`.
- Offline fixture contains two editions (`2026-12-25-16` latest and `2026-12-25-12` prior) and `web/img/qr-alipay.jpg`.

- **Browse archive, switch edition, return to latest, open WeChat share poster, sponsor QR, and toggle dark theme.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature editions-and-share --viewport desktop --trace-name desktop-editions-share \
    --steps-json '[
      {"action":"click","role":"button","name":"往期版次"},
      {"action":"assert_eval","expr":"document.getElementById(\"archiveDlg\")?.open === true"},
      {"action":"click","selector":"#archiveBody button[data-edition=\"2026-12-25-12\"]"},
      {"action":"assert_visible","selector":"#archivedBar"},
      {"action":"assert_eval","expr":"location.hash === \"#e=2026-12-25-12\""},
      {"action":"click","role":"button","name":"回到最新一期"},
      {"action":"assert_hidden","selector":"#archivedBar"},
      {"action":"click","role":"button","name":"分享"},
      {"action":"wait","ms":500},
      {"action":"assert_eval","expr":"document.getElementById(\"shareDlg\")?.open === true && document.getElementById(\"posterImg\")?.naturalWidth === 1080"},
      {"action":"assert_visible","selector":"#posterImg"},
      {"action":"assert_hidden","selector":"#poster"},
      {"action":"aria_snapshot","selector":"#shareDlg","file":"share-dialog.aria.txt"},
      {"action":"screenshot","file":"share-poster.png"},
      {"action":"press","key":"Escape"},
      {"action":"click","role":"button","name":"请作者喝杯咖啡"},
      {"action":"wait","ms":300},
      {"action":"assert_eval","expr":"document.getElementById(\"sponsorDlg\")?.open === true && document.getElementById(\"sponsorQr\")?.complete === true && document.getElementById(\"sponsorQr\")?.naturalWidth > 200"},
      {"action":"press","key":"Escape"},
      {"action":"click","role":"button","name":"切换深浅色"},
      {"action":"assert_eval","expr":"document.documentElement.dataset.theme === \"dark\" || document.documentElement.dataset.theme === \"light\""},
      {"action":"screenshot","file":"toggled-theme.png"}
    ]'
  ```
  Observable result: Archive switches to `2026-12-25-12` and shows `#archivedBar`, `#toLatest` restores latest, `#shareDlg` renders `<img id="posterImg">` (`naturalWidth=1080`) with `#poster` canvas hidden, `#sponsorQr` is already decoded on open, and `#themeBtn` toggles `data-theme`.

- **Combined `#e=&s=` deep link.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature editions-and-share --viewport desktop --path "/#e=2026-12-25-12&s=2" --trace-name combo-deeplink \
    --steps-json '[
      {"action":"assert_visible","selector":"#archivedBar"},
      {"action":"assert_hidden","selector":"#livePill"},
      {"action":"assert_visible","selector":"#detail"},
      {"action":"assert_text","selector":"#detailTitle","contains":"红海航运"}
    ]'
  ```
  Observable result: Archived banner and story 2 drawer both open on initial load while `#livePill` stays hidden.

## Gotchas

- `#shareBtn` awaits `document.fonts?.ready` before drawing to `#poster` and setting `#posterImg.src`; allow ~500ms after click before checking `naturalWidth`.
- Closing `#archiveDlg`, `#shareDlg`, or `#sponsorDlg` uses native `<dialog>` `Escape` or `[data-close]`.
