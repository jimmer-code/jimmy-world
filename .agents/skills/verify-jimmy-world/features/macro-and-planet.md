# Macro charts, calendar, and planet

The lower half of the page renders Fed expectations, interactive SVG macro charts with hover/tap/focus readouts, the live-overlaid economic/earnings calendar, shipping chokepoints and earthquakes that locate on the globe, plus the floating back-to-top navigation.

## Sub-features

- `macro-chart-tips` shows precise readouts in `.ctip` when hovering, tapping, or focusing `[data-tip]` targets inside `#paneYC` (yield curves), `#paneFed` (dot plot), `#paneHD` (hawk/dove), and `#paneMac` (10 US macro cards).
- `calendar-overlay` renders `#paneCal` with `calendar-live.json` overlaid on the latest edition.
- `planet-locate` clicks a shipping chokepoint (`[data-choke]`) or earthquake (`[data-quake]`) to switch the globe layer, scroll back to `#globe`, and fly to that coordinate.
- `back-to-top` reveals `#toTop` once `.hero` scrolls out of view and returns smoothly to the top when clicked.

## How to get to it (user POV)

- Click `宏观` or `航运与地震` in the top navigation bar (`.secnav`), or scroll down past `#markets`.
- Hover (desktop), tap (mobile), or Tab-focus chart regions in `#paneYC`, `#paneFed`, `#paneHD`, and `#paneMac`.
- Click any row in `#paneCP` (shipping chokepoints) or `#paneQK` (earthquakes).
- Click the floating `地球` button (`#toTop`) in the bottom-right corner.

## Driving it with control-jworld

Preconditions:

- `control-jworld doctor --run-id "$RUN_ID"` reports `healthy: true`.
- Offline fixture populates `fed`, `hawk_dove`, `yields`, `us_macro`, `calendar`, `chokepoints`, and `quakes`.

- **Verify macro chart tooltip readout, back-to-top visibility, and planet locate-on-globe.** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld browser \
    --run-id "$RUN_ID" --feature macro-and-planet --viewport desktop --trace-name desktop-macro-planet \
    --steps-json '[
      {"action":"hover","selector":"#paneYC svg [data-tip]","nth":0},
      {"action":"assert_eval","expr":"(() => { const t = document.querySelector(\".ctip:not([hidden])\"); return Boolean(t && t.textContent.includes(\"美国\")); })()"},
      {"action":"aria_snapshot","selector":"#macro","file":"macro.aria.txt"},
      {"action":"screenshot","file":"macro-yield-tip.png"},
      {"action":"assert_visible","selector":"#toTop"},
      {"action":"click","selector":"#paneCP [data-choke]","nth":0},
      {"action":"wait","ms":500},
      {"action":"assert_eval","expr":"document.querySelector(\"#modes [data-mode=ships]\")?.getAttribute(\"aria-selected\") === \"true\""},
      {"action":"screenshot","file":"planet-locate-ship.png"}
    ]'
  ```
  Observable result: Hovering `#paneYC svg [data-tip]` shows `.ctip` with multi-country yield figures, `#toTop` is visible while scrolled down, and clicking a shipping chokepoint switches `#modes` to `航运` (`ships`) and scrolls back to `#globe`.

- **Verify standalone `calendar_live.py` CLI collector (network check).** Run:
  ```bash
  .agents/skills/verify-jimmy-world/scripts/control-jworld cli \
    --run-id "$RUN_ID" --feature macro-and-planet --name calendar-live \
    --cwd pipeline -- /usr/bin/python3 -m jworld.calendar_live --print
  ```
  Observable result: Exits `0` in under 15 seconds using stdlib `/usr/bin/python3` (no venv), returning JSON with `"schema": 1` and `"sources": {"economic": "wscn", "earnings": "tradingview"}`.

## Gotchas

- `calendar_live.py` is deployed standalone to Seoul systemd with system `/usr/bin/python3` (no third-party packages); always test it with `/usr/bin/python3`, not `pipeline/.venv/bin/python`, to catch accidental non-stdlib imports.
- On market holidays (e.g., Dec 25), live `calendar_live` legitimately returns `earnings: []`; verify `"sources.earnings == \"tradingview\""` and exit code `0` rather than assuming non-empty earnings on every date.
- `#toTop` scrolls with `behavior: "smooth"` (unless `prefers-reduced-motion: reduce`), so allow ~900ms if asserting final `window.scrollY === 0`.
