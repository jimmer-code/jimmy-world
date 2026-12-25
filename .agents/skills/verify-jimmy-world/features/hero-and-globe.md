# Hero and interactive globe

The hero section summarizes the current edition alongside an interactive 3D/2D globe displaying direct on-globe news headlines, four data layers, and clickable pinned cards.

## Sub-features

- `hero-lens` switches between `世界大事` and `中国视角`, updating the headline, Top-5 list, and globe news markers.
- `hero-delta` lets users click `新增`, `有进展`, or `持续` pills to filter `#news` and scroll down.
- `globe-view-layers` toggles 3D globe vs flat map (`#viewBtn`) and switches between `要闻`, `股市`, `航运`, and `地震` tabs (`#modes`).
- `globe-pick` opens the story drawer from a news marker or pins a `.gtip` card with a list-jump button on non-news layers.

## How to get to it (user POV)

- Load `/` on desktop or mobile to see the Hero summary and 3D globe immediately above the fold.
- Click `世界大事` / `中国视角` tabs in `.lens`, or click any Top-5 item in `#topList`.
- Click `新增` / `有进展` / `持续` buttons in `#delta`.
- Click layer tabs (`要闻`, `股市`, `航运`, `地震`) in `#modes`, or the view/auto-rotate/zoom buttons in `.g-ctrl`.
- Click a story callout on the globe, or click/tap a shipping chokepoint, earthquake, or country on non-news layers.

## Driving it with control-jworld

Preconditions:

- `control-jworld doctor --run-id "$RUN_ID"` reports `healthy: true`.
- Offline fixture (or live data with `world`, `chokepoints`, and `quakes` populated) is active.

- **Switch Hero lens and verify Top-5 + globe tabs.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature hero-and-globe --viewport desktop --trace-name desktop-hero \
    --steps-json '[
      {"action":"assert_visible","selector":"#globe canvas"},
      {"action":"assert_text","selector":"#headline","contains":"全球半导体"},
      {"action":"click","role":"tab","name":"中国视角"},
      {"action":"assert_text","selector":"#headline","contains":"国内设备更新"},
      {"action":"click","role":"tab","name":"世界大事"},
      {"action":"hover","selector":"#topList li button","nth":0},
      {"action":"click","role":"tab","name":"航运"},
      {"action":"assert_eval","expr":"document.querySelector(\"#modes [data-mode=ships]\")?.getAttribute(\"aria-selected\") === \"true\""},
      {"action":"click","role":"button","name":"切换平面图"},
      {"action":"assert_eval","expr":"document.getElementById(\"viewBtn\")?.classList.contains(\"on\") === true"},
      {"action":"aria_snapshot","selector":".hero","file":"hero-flat-ships.aria.txt"},
      {"action":"screenshot","file":"hero-flat-ships.png"}
    ]'
  ```
  Observable result: `#headline` changes on lens toggle, `航运` tab selects cleanly, `#viewBtn` enters flat-map state (`.on`), zero console/page/network errors, `overflow: false`, and `hero-flat-ships.png` shows the flat map with shipping markers.

- **Click `持续` delta pill from Hero.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature hero-and-globe --viewport desktop --trace-name hero-delta \
    --steps-json '[
      {"action":"click","selector":"#delta button[data-filter=\"ongoing\"]"},
      {"action":"assert_eval","expr":"document.querySelector(\"#filters button[data-filter=ongoing]\")?.getAttribute(\"aria-pressed\") === \"true\""},
      {"action":"aria_snapshot","selector":"#filters","file":"filters-ongoing.aria.txt"},
      {"action":"screenshot","file":"hero-delta-ongoing.png"}
    ]'
  ```
  Observable result: `#filters button[data-filter="ongoing"]` becomes `aria-pressed="true"` and the page scrolls to `#news`.

- **Mobile layout and globe touch isolation.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature hero-and-globe --viewport mobile --trace-name mobile-hero \
    --steps-json '[
      {"action":"assert_visible","selector":"#globe canvas"},
      {"action":"assert_eval","expr":"getComputedStyle(document.querySelector(\"#globe canvas\")).touchAction === \"pan-y\""},
      {"action":"screenshot","file":"mobile-hero.png"}
    ]'
  ```
  Observable result: `overflow: false`, canvas `touch-action` is `pan-y` so vertical page scrolling is not trapped, and `mobile-hero.png` renders cleanly at `390x844`.

## Gotchas

- `bathy.json` and `cities.json` load via `requestIdleCallback(..., { timeout: 2500 })`; wait at least ~600ms–2600ms if verifying bathymetry or night city lights visually.
- Wheel events over `#globe` intentionally scroll the page unless `Ctrl`/`⌘` is held or the globe was just interacted with.
- On the `要闻` layer, urgent pulse animations keep `requestAnimationFrame` active; never wait on network/animation quiescence beyond `networkidle` + `document.documentElement.classList.contains("ready")`.
