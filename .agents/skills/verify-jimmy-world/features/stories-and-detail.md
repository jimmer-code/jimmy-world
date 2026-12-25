# Stories, filters, drawer, and lightbox

Users filter all stories by change status, China lens, or category, inspect full analysis in the slide-over detail drawer with keyboard navigation, and zoom story photos in a fullscreen HD lightbox.

## Sub-features

- `news-filters` filters `#grid` by `全部`, `新增`, `有进展`, `持续`, `中国相关`, and categories present in the edition.
- `detail-drawer` opens `#detail` from Hero Top-5, `#grid`, `#threads`, globe markers, or `#s=<id>` deep links, syncing `location.hash`.
- `detail-keyboard` navigates next/previous stories with `j` / `k` (or `ArrowDown` / `ArrowUp`) and closes with `Escape`.
- `detail-lightbox` clicks `.d-pic img` to open `<dialog id="lightDlg">` with `-1280.webp` and photo credit; pressing `Escape` closes only the lightbox while keeping `#detail` open.

## How to get to it (user POV)

- Click any filter chip in `#filters`.
- Click a story in `#topList`, a deep card or brief row in `#grid`, a story button inside `#threadList`, or a news label on `#globe`.
- Open a deep link directly (`/#s=1`).
- Inside `#detail`, click `上一条` / `下一条`, press `j` / `k`, click the story image (`查看大图`), or press `Escape`.

## Driving it with control-jworld

Preconditions:

- `control-jworld doctor --run-id "$RUN_ID"` reports `healthy: true`.
- Offline fixture includes deep story `id=1` with `data/img/story-1-1280.webp` and credit `Reuters`, plus stories across `new`, `developing`, and `ongoing`.

- **Filter news, open detail drawer, open HD lightbox, verify `Esc` isolation, and navigate via keyboard.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature stories-and-detail --viewport desktop --trace-name desktop-detail \
    --steps-json '[
      {"action":"click","selector":"#filters button[data-filter=\"ongoing\"]"},
      {"action":"assert_eval","expr":"document.querySelector(\"#filters button[data-filter=ongoing]\")?.getAttribute(\"aria-pressed\") === \"true\""},
      {"action":"click","selector":"#filters button[data-filter=\"all\"]"},
      {"action":"click","selector":"#grid .card-hit","nth":0},
      {"action":"assert_visible","selector":"#detail"},
      {"action":"assert_eval","expr":"location.hash === \"#s=1\""},
      {"action":"assert_text","selector":"#detail","contains":"为什么重要"},
      {"action":"click","selector":"#detail .d-pic img"},
      {"action":"wait","ms":350},
      {"action":"assert_eval","expr":"document.getElementById(\"lightDlg\")?.open === true && document.querySelector(\"#lightDlg img\")?.naturalWidth === 1280"},
      {"action":"assert_text","selector":"#lightDlg figcaption","contains":"图源 Reuters"},
      {"action":"screenshot","file":"detail-lightbox.png"},
      {"action":"press","key":"Escape"},
      {"action":"assert_eval","expr":"document.getElementById(\"lightDlg\")?.open === false"},
      {"action":"assert_visible","selector":"#detail"},
      {"action":"press","key":"j"},
      {"action":"assert_eval","expr":"location.hash === \"#s=2\""},
      {"action":"aria_snapshot","selector":"#detail","file":"detail-story-2.aria.txt"},
      {"action":"press","key":"Escape"},
      {"action":"assert_hidden","selector":"#detail"},
      {"action":"assert_eval","expr":"location.hash === \"\""}
    ]'
  ```
  Observable result: `ongoing` filter toggles cleanly, clicking card 1 opens `#detail` with `#s=1`, clicking `.d-pic img` opens `#lightDlg` at `naturalWidth=1280` with `图源 Reuters`, first `Escape` closes only `#lightDlg` leaving `#detail` open, `j` advances to `#s=2`, and second `Escape` closes `#detail` and clears the hash.

- **Direct `#s=1` deep link entry point.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature stories-and-detail --viewport mobile --path "/#s=1" --trace-name mobile-deeplink \
    --steps-json '[
      {"action":"assert_visible","selector":"#detail"},
      {"action":"assert_text","selector":"#detailTitle","contains":"全球半导体"},
      {"action":"screenshot","file":"mobile-detail.png"}
    ]'
  ```
  Observable result: `#detail` opens automatically on load at `390x844` with `overflow: false`.

## Gotchas

- If a story image URL returns 404, `main.js` intentionally removes `.d-pic` / `.card-pic` via a capture-phase `error` handler so broken icons never show. Verify with `failed_requests: []` and valid local `.webp` assets (which `control-jworld launch` seeds automatically).
- `j` / `k` / `Escape` listeners ignore events whose target is inside `<dialog>`, `<input>`, or `<textarea>`, which is why pressing `Escape` inside `<dialog id="lightDlg">` closes only the lightbox.
