# Hero ticker and markets

The ticker strip below the hero auto-scrolls key global quotes, supports pause, mouse drag, step buttons, and click-to-jump into `#markets`, while live fast-track quotes overlay only the latest edition.

## Sub-features

- `ticker-marquee` automatically scrolls overflowing quotes when visible and pauses on hover, focus, or toggle button (`[data-tk="play"]`).
- `ticker-drag-step` lets desktop users drag horizontally or click previous/next step buttons (`[data-tk="prev"]`, `[data-tk="next"]`).
- `ticker-jump` clicks a ticker quote to scroll to and flash-highlight its corresponding market pane (`#paneA`, `#paneUS`, `#paneCom`, `#paneFX`, `#paneG`).
- `live-overlay-isolation` overlays `market-live.json` on the latest edition (`#livePill` visible when session is open) and never leaks live data onto archived editions.

## How to get to it (user POV)

- Scroll slightly below the hero (or view on tall desktop) to see `#tickerBox`.
- Hover over `#tickerBox .tk-vp`, drag horizontally with the pointer, or click `向左滚动行情` / `向右滚动行情` / `暂停滚动行情`.
- Click any quote button inside `#ticker` to jump directly to its card in `#markets`.
- Switch to an archived edition (`#edPrev` or `#edPick`) and inspect `#livePill` and `#paneA`.

## Driving it with control-jworld

Preconditions:

- `control-jworld doctor --run-id "$RUN_ID"` reports `healthy: true`.
- Offline fixture provides fresh `market-live.json` with `cn.session: "open"` (`上证指数 3,568.42`) vs edition snapshot (`3,556.08`).

- **Verify marquee scroll, hover pause, drag, step button, and click-to-jump.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature ticker-and-markets --viewport desktop --trace-name desktop-ticker \
    --steps-json '[
      {"action":"assert_visible","selector":"#livePill"},
      {"action":"assert_text","selector":"#paneA","contains":"3,568.42"},
      {"action":"assert_eval","expr":"document.querySelector(\"#tickerBox .tk-vp\").scrollIntoView({block:\"center\"}) || true"},
      {"action":"wait","ms":250},
      {"action":"assert_eval","expr":"(window.__t0 = document.querySelector(\"#tickerBox .tk-vp\").scrollLeft) >= 0"},
      {"action":"wait","ms":1100},
      {"action":"assert_eval","expr":"document.querySelector(\"#tickerBox .tk-vp\").scrollLeft > window.__t0"},
      {"action":"hover","selector":"#tickerBox .tk-vp"},
      {"action":"assert_eval","expr":"(window.__th = document.querySelector(\"#tickerBox .tk-vp\").scrollLeft) >= 0"},
      {"action":"wait","ms":500},
      {"action":"assert_eval","expr":"Math.abs(document.querySelector(\"#tickerBox .tk-vp\").scrollLeft - window.__th) < 2"},
      {"action":"drag","selector":"#tickerBox .tk-vp","dx":-240,"dy":0},
      {"action":"assert_eval","expr":"document.querySelector(\"#tickerBox .tk-vp\").scrollLeft !== window.__th"},
      {"action":"click","role":"button","name":"向右滚动行情"},
      {"action":"click","selector":"#ticker button[data-pane=\"paneCom\"]","nth":0},
      {"action":"wait","ms":450},
      {"action":"assert_eval","expr":"window.scrollY > 300"},
      {"action":"aria_snapshot","selector":"#tickerBox","file":"ticker.aria.txt"},
      {"action":"screenshot","file":"markets-after-jump.png"}
    ]'
  ```
  Observable result: `#livePill` is visible, `#paneA` shows live `3,568.42`, marquee advances automatically, pauses on hover, moves on pointer drag and step button, and clicking a commodity ticker item scrolls smoothly to `#paneCom`.

- **Verify archived edition suppresses live overlay.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature ticker-and-markets --viewport desktop --path "/#e=2026-12-25-12" --trace-name archived-no-live \
    --steps-json '[
      {"action":"assert_visible","selector":"#archivedBar"},
      {"action":"assert_hidden","selector":"#livePill"},
      {"action":"assert_text","selector":"#paneA","contains":"3,556.08"},
      {"action":"screenshot","file":"archived-markets.png"}
    ]'
  ```
  Observable result: `#archivedBar` is visible, `#livePill` is hidden, and `#paneA` displays the archived snapshot `3,556.08` rather than live `3,568.42`.

## Gotchas

- The ticker marquee pauses whenever `#tickerBox` is outside the viewport (via `IntersectionObserver`). Always scroll `#tickerBox .tk-vp` into view before measuring `scrollLeft`.
- On mobile (`390x844`), step buttons (`[data-tk="prev"]` / `[data-tk="next"]`) are intentionally hidden in favor of native horizontal touch scrolling.
- If OS `prefers-reduced-motion: reduce` is enabled, auto-scroll is disabled by design; drag and step buttons still work.
