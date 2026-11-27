// 圣诞页头小饰与首屏以下装饰：品牌圣诞帽、圣诞倒计时、区块小插画、四种稀疏卡片装扮。
import { daysUntilChristmas } from "./schedule.js";
import { rng } from "./scene.js";

const SECTION_ICONS = {
  "sec-briefing": `<svg viewBox="0 0 28 28"><defs><linearGradient id="xg-bell" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="var(--xm-gold-hi)"/><stop offset=".55" stop-color="var(--xm-gold)"/><stop offset="1" stop-color="var(--xm-gold-lo)"/></linearGradient></defs>
    <circle cx="14" cy="4.6" r="1.6" fill="none" stroke="var(--xm-gold-lo)" stroke-width="1.3"/>
    <path d="M14 6.2c-4 0-6.4 3-6.4 7.2v3.6l-2.2 3.4h17.2l-2.2-3.4v-3.6c0-4.2-2.4-7.2-6.4-7.2z" fill="url(#xg-bell)"/>
    <path d="M5.4 20.4h17.2" stroke="var(--xm-gold-lo)" stroke-width="1.2" stroke-linecap="round"/><circle cx="14" cy="22.8" r="1.9" fill="var(--xm-gold-lo)"/>
    <path d="M10.2 10.4c.5-1.5 1.5-2.4 2.8-2.7" stroke="#fff" stroke-opacity=".7" stroke-width="1.1" fill="none" stroke-linecap="round"/></svg>`,
  "sec-threads": `<svg viewBox="0 0 28 28"><path d="M14 15 4.2 10.8l1.9-.4-.6-1.9 2 .5.4-2 1.4 1.5 1.3-1.6.3 2 2-.4-.8 1.9 1.9.6z" fill="var(--xm-holly)"/>
    <path d="M14 15l9.4-5.2-1.9-.3.5-1.9-2 .6-.5-2-1.3 1.6-1.4-1.5-.2 2-2-.3.9 1.9-1.9.7z" fill="var(--xm-holly-hi)"/>
    <circle cx="12.2" cy="16.6" r="2.6" fill="var(--xm-berry)"/><circle cx="16.6" cy="16.2" r="2.6" fill="var(--xm-berry)"/><circle cx="14.4" cy="20.2" r="2.6" fill="var(--xm-berry)"/>
    <circle cx="11.4" cy="15.8" r=".8" fill="#fff" fill-opacity=".75"/><circle cx="15.8" cy="15.4" r=".8" fill="#fff" fill-opacity=".75"/><circle cx="13.6" cy="19.4" r=".8" fill="#fff" fill-opacity=".75"/></svg>`,
  "sec-baro": `<svg viewBox="0 0 28 28" fill="none" stroke="var(--xm-gold)" stroke-width="1.6" stroke-linecap="round"><g transform="translate(14 14)">
    ${[0, 60, 120].map((a) => `<g transform="rotate(${a})"><path d="M0-10.5V10.5M0-7.2l-2.6-2.4M0-7.2l2.6-2.4M0 7.2l-2.6 2.4M0 7.2l2.6 2.4"/></g>`).join("")}
    <circle r="1.6" fill="var(--xm-gold)" stroke="none"/></g></svg>`,
  "sec-all": `<svg viewBox="0 0 28 28"><defs><linearGradient id="xg-box" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="var(--xm-berry-hi)"/><stop offset=".4" stop-color="var(--xm-berry)"/><stop offset="1" stop-color="var(--xm-berry-lo)"/></linearGradient></defs>
    <rect x="5" y="12" width="18" height="12" rx="1.6" fill="url(#xg-box)"/><rect x="3.8" y="8.6" width="20.4" height="4.4" rx="1.4" fill="var(--xm-berry)"/>
    <path d="M14 8.6V24" stroke="var(--xm-gold)" stroke-width="2.4"/>
    <path d="M14 8.4c-1.4-3.6-6-4.4-6-1.6 0 1.6 3 1.8 6 1.6zM14 8.4c1.4-3.6 6-4.4 6-1.6 0 1.6-3 1.8-6 1.6z" fill="none" stroke="var(--xm-gold)" stroke-width="1.6" stroke-linejoin="round"/></svg>`,
};

export function mountHeaderAccents() {
  const brand = document.querySelector(".brand-mark");
  if (brand && !brand.querySelector(".xm-hat")) {
    brand.insertAdjacentHTML(
      "beforeend",
      `<g transform="rotate(-16 12 4)"><path class="xm-hat" d="M6.2 5.2C6.6 1.6 9.6-.9 13.4-.9c3 0 5.4 1.7 6.9 4.4l-2 1C17.3 3.1 16.2 2.2 15 1.9c1 1.1 1.6 2.2 1.8 3.3z"/><rect class="xm-trim" x="5" y="4.3" width="13" height="2.8" rx="1.4"/><circle class="xm-trim" cx="20.1" cy="4" r="1.6"/></g>`
    );
  }
  const days = daysUntilChristmas();
  const badge = document.getElementById("editionBadge");
  if (days == null || !badge || document.querySelector(".xm-count")) return;
  const tree = `<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4.2 16.2 10h-2.4l3.7 5h-2.8l3.3 4.5H6l3.3-4.5H6.5l3.7-5H7.8z"/><path d="M12 19.5V22"/><path d="M12 1.2l.55 1.1 1.2.18-.87.85.2 1.2L12 3.97l-1.08.56.2-1.2-.87-.85 1.2-.18z" fill="currentColor" stroke-width="0.6"/></svg>`;
  const html = days === 0 ? "圣诞快乐" : days === 1 ? "平安夜" : `<span class="xm-long">距圣诞</span><b class="num">${days}</b>天`;
  const chip = document.createElement("span");
  chip.className = "xm-count";
  chip.innerHTML = tree + html;
  badge.after(chip);
}

function driftPath(w, side, rand) {
  const pad = 18;
  const span = Math.max(96, Math.min(260, w * (0.34 + rand() * 0.12)));
  const a = side === "left" ? pad : Math.max(pad, w - pad - span);
  const b = Math.min(w - pad, a + span);
  const base = 7.5;
  const n = Math.max(14, Math.round((b - a) / 6));
  const top = [], bot = [];
  const ph1 = rand() * 6, ph2 = rand() * 6;
  const dripX = a + (b - a) * (0.32 + rand() * 0.36);
  const dripD = 2.4 + rand() * 2.8, dripW = 6 + rand() * 4;
  for (let i = 0; i <= n; i++) {
    const t = i / n, x = a + (b - a) * t;
    const skew = side === "left" ? Math.pow(Math.sin(Math.PI * Math.pow(t, 0.78)), 0.7) : Math.pow(Math.sin(Math.PI * Math.pow(1 - t, 0.78)), 0.7);
    const yTop = base - skew * (3.1 + 1.15 * Math.sin(x * 0.055 + ph1) + 0.55 * Math.sin(x * 0.14 + ph2));
    let yBot = base + skew * (1.25 + 0.45 * Math.sin(x * 0.08 + ph2));
    const u = (x - dripX) / dripW;
    if (Math.abs(u) < 1) yBot += skew * dripD * (1 - u * u);
    top.push([x, yTop]); bot.push([x, yBot]);
  }
  const f = (p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
  let topLine = `M${f(top[0])}`;
  for (let i = 1; i < top.length; i++) {
    const m = [(top[i - 1][0] + top[i][0]) / 2, (top[i - 1][1] + top[i][1]) / 2];
    topLine += `Q${f(top[i - 1])} ${f(m)}`;
  }
  topLine += `L${f(top.at(-1))}`;
  let full = topLine;
  for (let i = bot.length - 1; i > 0; i--) {
    const m = [(bot[i][0] + bot[i - 1][0]) / 2, (bot[i][1] + bot[i - 1][1]) / 2];
    full += `Q${f(bot[i])} ${f(m)}`;
  }
  return { full: full + "Z", rim: topLine, a, b };
}

let capSeq = 0;
function mountSnow(el, seed, side = "left") {
  const w = Math.round(el.offsetWidth);
  if (!w) return;
  let cap = el.querySelector(":scope > .xm-cap");
  if (cap && cap.dataset.w === String(w)) return;
  if (!cap) {
    cap = document.createElement("div");
    cap.className = "xm-cap"; cap.setAttribute("aria-hidden", "true");
    el.classList.add("xm-snowy"); el.prepend(cap);
  }
  cap.dataset.w = String(w);
  const gid = `xm-cap-g-${++capSeq}`;
  const rand = rng(seed);
  const { full, rim, a, b } = driftPath(w, side, rand);
  const flakes = Array.from({ length: 4 }, (_, j) => {
    const px = a + 14 + rand() * Math.max(12, b - a - 28);
    return `<i style="left:${px.toFixed(1)}px;--d:${(j * 0.18).toFixed(2)}s;--x:${((rand() - 0.5) * 14).toFixed(1)}px"></i>`;
  }).join("");
  cap.innerHTML = `<svg width="${w}" height="18" viewBox="0 0 ${w} 18"><defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--xm-cap-top)"/><stop offset="1" stop-color="var(--xm-cap-bot)"/></linearGradient></defs><path class="xm-cap-fill" d="${full}" fill="url(#${gid})"/><path class="xm-cap-rim" d="${rim}"/></svg>${flakes}`;
}

function mountLights(el, seed, align = "right") {
  const w = Math.round(el.offsetWidth);
  if (!w) return;
  let box = el.querySelector(":scope > .xm-lights");
  if (box && box.dataset.w === String(w)) return;
  if (!box) {
    box = document.createElement("div");
    box.className = "xm-lights"; box.setAttribute("aria-hidden", "true");
    el.classList.add("xm-lit"); el.prepend(box);
  }
  box.dataset.w = String(w);
  const rand = rng(seed);
  const span = Math.max(120, Math.min(240, w * 0.38));
  const x0 = align === "right" ? w - 22 - span : 22;
  const x1 = x0 + span, xm = (x0 + x1) / 2, sag = 10, count = 6;
  const bulbs = [];
  for (let i = 0; i < count; i++) {
    const t = (i + 0.5) / count;
    const bx = (1 - t) * (1 - t) * x0 + 2 * (1 - t) * t * xm + t * t * x1;
    const by = (1 - t) * (1 - t) * 1 + 2 * (1 - t) * t * sag + t * t * 1;
    const delay = (rand() * 2.8).toFixed(2), dur = (2.6 + rand() * 1.4).toFixed(2);
    bulbs.push(`<g class="xm-lbulb" style="--ld:${delay}s;--lt:${dur}s"><circle class="xm-lh" cx="${bx.toFixed(1)}" cy="${(by + 2.2).toFixed(1)}" r="5.5"/><circle class="xm-lc" cx="${bx.toFixed(1)}" cy="${(by + 2.2).toFixed(1)}" r="1.65"/></g>`);
  }
  box.innerHTML = `<svg width="${w}" height="18" viewBox="0 0 ${w} 18"><path class="xm-lwire" d="M${x0.toFixed(1)} 1 Q${xm.toFixed(1)} ${sag} ${x1.toFixed(1)} 1"/>${bulbs.join("")}</svg>`;
}

function mountFoil(el) {
  if (el.classList.contains("xm-foil")) return;
  el.classList.add("xm-foil");
  el.insertAdjacentHTML(
    "beforeend",
    `<span class="xm-foil-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="14" height="14"><path d="M12 2.2 13.8 9.2 20.8 11 13.8 12.8 12 19.8 10.2 12.8 3.2 11 10.2 9.2z" fill="currentColor"/></svg></span>`
  );
}

function mountSprig(el) {
  if (el.querySelector(":scope > .xm-sprig")) return;
  el.classList.add("xm-has-sprig");
  el.insertAdjacentHTML(
    "beforeend",
    `<span class="xm-sprig" aria-hidden="true"><svg viewBox="0 0 46 34" width="46" height="34">
      <path d="M40 28 C31 24, 21 20, 8 18" fill="none" stroke="var(--xm-spruce-2)" stroke-width="1.35" stroke-linecap="round"/>
      <path d="M36 26 C33 19, 29 12, 24 6" fill="none" stroke="var(--xm-spruce-2)" stroke-width="1.2" stroke-linecap="round"/>
      <g stroke="var(--xm-spruce-4)" stroke-width="1.05" stroke-linecap="round">
        <path d="M34 25 l-6-2.5 M30 23.5 l-6-3.5 M25 21.5 l-6-3.8 M20 20 l-6-3.5 M15 19 l-5-2.8"/>
        <path d="M32 25.5 l-5 3 M26 23 l-5.5 2.8 M20 21 l-5.5 2.4 M14 19.5 l-4.5 2"/>
        <path d="M33 21 l-2-6 M30 16 l-2.5-5.5 M27 12 l-2-5 M33.5 20.5 l4-4.5 M30.5 15.5 l4-4 M27.5 11.5 l3.2-3.8"/>
      </g>
      <g stroke="var(--xm-spruce-5)" stroke-width="0.9" stroke-linecap="round" opacity=".8">
        <path d="M28 22.5 l-5-1.5 M22 20.5 l-5-1.8 M31 18 l-1-5 M28 13.5 l1.8-4.5"/>
      </g>
      <circle cx="34.2" cy="24.2" r="2.7" fill="var(--xm-berry)"/><circle cx="38.2" cy="26.3" r="2.4" fill="var(--xm-berry-lo)"/><circle cx="37.6" cy="22.1" r="2.2" fill="var(--xm-berry)"/>
      <circle cx="33.4" cy="23.4" r=".75" fill="#fff" fill-opacity=".75"/><circle cx="36.9" cy="21.4" r=".65" fill="#fff" fill-opacity=".7"/>
    </svg></span>`
  );
}

export function mountBelowFold() {
  let busy = false;
  const apply = () => {
    if (busy) return;
    busy = true;
    try {
      for (const [id, svg] of Object.entries(SECTION_ICONS)) {
        const h = document.querySelector(`#${id} .sec-h h2`);
        if (h && !h.querySelector(".xm-hico")) h.insertAdjacentHTML("beforeend", `<span class="xm-hico" aria-hidden="true">${svg}</span>`);
      }
      const briefing = document.getElementById("briefing");
      if (briefing) {
        const fed = briefing.querySelector("#baro-fed");
        const ash = briefing.querySelector("#baro-ashare");
        const litTarget = briefing.querySelector("#mkt-live") || briefing.querySelector("#baro-calendar");
        if (fed) mountFoil(fed);
        if (ash) mountSnow(ash, 101, "left");
        if (litTarget) mountLights(litTarget, 103, "right");
      }

      const threads = [...document.querySelectorAll("#threads > .tile")];
      if (threads[0]) mountFoil(threads[0]);
      if (threads[2]) mountSnow(threads[2], 207, "left");
      if (threads[4]) mountSprig(threads[4]);
      else if (threads[3]) mountSprig(threads[3]);

      const baro = document.getElementById("baro");
      if (baro) {
        const fx = baro.querySelector(".t-fx"), mk = baro.querySelector(".t-markets");
        const ships = baro.querySelector(".t-ships"), yields = baro.querySelector(".t-yields"), quakes = baro.querySelector(".t-quakes");
        if (fx) mountSnow(fx, 305, "left");
        if (mk) mountLights(mk, 309, "right");
        else if (ships) mountLights(ships, 309, "right");
        if (yields) mountFoil(yields);
        if (quakes) mountSprig(quakes);
      }

      const ccards = [...document.querySelectorAll("#catalog .cgrid .ccard")];
      if (ccards[1]) mountSnow(ccards[1], 401, "right");
      if (ccards[5]) mountFoil(ccards[5]);
      if (ccards[10]) mountSprig(ccards[10]);
    } finally {
      busy = false;
    }
  };

  apply();
  let t = 0;
  const sched = () => { if (busy) return; clearTimeout(t); t = setTimeout(apply, 80); };
  const main = document.querySelector("main");
  if (main) new MutationObserver(sched).observe(main, { childList: true, subtree: true });
  new MutationObserver(sched).observe(document.body, { attributes: true, attributeFilter: ["data-mtab", "data-mnews"] });
  let rt = 0;
  addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(apply, 140); });
}
