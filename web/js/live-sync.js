// 双快轨轮询：美股日程 calendar-live 与实时大盘 market-live，只叠加到最新版次并局部重渲染。
import { fetchLiveJSON, writeSnapshot } from "./data-cache.js"; import { LIVE_URL, TICK_MS, REFRESH_MS, mergeCalendar, pollPlan } from "./livecal.js";
import { MARKET_LIVE_URL, marketPlan, marketLiveCard, cnCover } from "./marketlive.js"; import { calendarCard, marketTab, ashareCard } from "./barometer.js";
import { fedCard } from "./fedwatch.js"; import { coreAssetsCard, marketOpenNow } from "./core-assets.js";

export function createLiveSync({ state, getEl, onCalendarUpdated, onMarketUpdated }) {
  /* ---------- 日程快轨（data/calendar-live.json，只叠加到最新版次） ---------- */
  const live = { doc: null, timer: 0, lastFetch: 0, busy: false };
  /* ---------- 实时大盘（data/market-live.json，只叠加到最新版次） ---------- */
  const mkt = { doc: null, timer: 0, busy: false, coverKey: "null" }; const isLatest = () => !!state.ed && !state.keepE;
  const liveOpt = () => ({ latest: isLatest(), nowMs: Date.now() });
  // 往期版次 mergeCalendar 原样返回，严格不读快轨
  function liveEd() { const ed = state.ed;
    const cal = ed?.data?.calendar; const merged = mergeCalendar(cal, live.doc, liveOpt());
    return merged === cal ? ed : { ...ed, data: { ...ed.data, calendar: merged } };
  }
  // 实时卡与版次 A 股数据是同一交易日时，A 股复盘卡去掉重复的指数 / 成交额 / 国家队
  const mktCover = () => (isLatest() ? cnCover(mkt.doc, Date.now(), state.ed?.data?.ashare?.trade_date) : null);

  // 局部重渲染：只换日程卡和右栏「市场」页，不动地球和其它卡
  function renderCalendar() { if (!state.ed) return;
    const ed = liveEd(); const opt = liveOpt();
    const card = getEl("baro-calendar"); const html = calendarCard(ed, { ...opt, earnOpen: !!card?.querySelector(".cal-more")?.open });
    if (card && html) card.outerHTML = html;
    else if (!card && html) { getEl("upcoming").innerHTML = html; getEl("sec-upcoming").hidden = false; } const fed = getEl("baro-fed");
    const fedHtml = fedCard(ed, opt); if (fed && fedHtml) fed.outerHTML = fedHtml;
    const market = marketTab(ed, { hasBriefing: !getEl("sec-briefing").hidden, live: opt });
    if (market !== state.marketHtml) { state.marketHtml = market;
      onCalendarUpdated?.();
    }
  }
  async function fetchLive({ revalidate = true } = {}) { if (live.busy || !isLatest()) return;
    live.busy = true; const edId = state.ed.id;
    try { const doc = await fetchLiveJSON(LIVE_URL, { revalidate, priority: "low" });
      if (state.ed?.id === edId && isLatest()) { live.doc = doc;
        writeSnapshot("calendar-live", doc);
      }
    } catch { /* 快轨缺失或失败：静默退回版次数据 */ }
    live.lastFetch = Date.now(); live.busy = false;
    if (isLatest()) renderCalendar();
  }
  // 60 秒一拍：有待公布或 5 分钟内到点的条目就拉快轨；1 小时内有条目就本地刷新倒计时；否则 10 分钟兜底拉一次
  function liveTick() { if (!isLatest() || document.hidden) return;
    const plan = pollPlan(liveEd().data?.calendar, liveOpt()); if (plan.fetch || Date.now() - live.lastFetch >= REFRESH_MS) fetchLive();
    else if (plan.tick) renderCalendar();
  }
  function syncLive({ prefetched = null } = {}) { clearInterval(live.timer);
    live.timer = 0; if (!isLatest()) { live.doc = null; return; }
    if (!state.ed?.data?.calendar) return; live.timer = setInterval(liveTick, TICK_MS);
    if (prefetched) {
      prefetched.then((doc) => { if (!doc || !isLatest()) return;
        live.doc = doc; live.lastFetch = Date.now();
        writeSnapshot("calendar-live", doc); renderCalendar();
      }).catch(() => {}); return;
    }
    if (!document.hidden) fetchLive();
  }

  const marketLiveHtml = () => (isLatest() ? marketLiveCard(mkt.doc, Date.now()) : "");
  const mktDoc = () => (isLatest() ? mkt.doc : null);
  // 时间轴胶囊：A 股或美股正在交易写「现在 · 进行中」，否则「现在与最近收盘」
  const syncNowPill = () => { const el = getEl("nowPill"); const on = marketOpenNow(mktDoc(), Date.now());
    if (el) { el.textContent = on ? "现在 · 进行中" : "现在与最近收盘"; el.classList.toggle("is-live", on); }
  };
  // 局部重渲染：只换 #mkt-live，不动其它卡；卡出现 / 消失时连带「今日市场」整段显隐
  function renderMarketLive() { const html = marketLiveHtml();
    const card = getEl("mkt-live"); if (card) { if (html) card.outerHTML = html; else card.remove(); }
    else if (html) getEl("briefing").insertAdjacentHTML("afterbegin", html); const cover = mktCover();
    const key = JSON.stringify(cover); const ash = getEl("baro-ashare");
    if (key !== mkt.coverKey && ash) { mkt.coverKey = key; ash.outerHTML = ashareCard(state.ed, cover); }
    // 五大资产跟着快轨刷新（A 股 / 美股实时报价），卡不存在时插在实时卡之后
    const assets = state.ed ? coreAssetsCard(state.ed, mktDoc(), Date.now()) : ""; const ca = getEl("baro-assets");
    if (ca) { if (assets) ca.outerHTML = assets; else ca.remove(); }
    else if (assets) (getEl("mkt-live") || getEl("briefing")).insertAdjacentHTML(getEl("mkt-live") ? "afterend" : "afterbegin", assets);
    getEl("sec-briefing").hidden = !getEl("briefing").children.length; syncNowPill(); onMarketUpdated?.();
  }
  async function mktFetch({ prefetched = null } = {}) { clearTimeout(mkt.timer);
    if (!isLatest()) { mkt.doc = null; renderMarketLive(); return; }
    if (prefetched) {
      try { const doc = await prefetched;
        if (doc && isLatest()) { mkt.doc = doc; writeSnapshot("market-live", doc); renderMarketLive(); }
      } catch { /* 实时缺失：静默不出卡 */ }
      mkt.timer = setTimeout(mktFetch, marketPlan(mkt.doc, Date.now()).wait); return;
    }
    if (!document.hidden && !mkt.busy) { mkt.busy = true;
      try { const doc = await fetchLiveJSON(MARKET_LIVE_URL, { revalidate: true, priority: "low" });
        if (isLatest()) { mkt.doc = doc; writeSnapshot("market-live", doc); }
      } catch { /* 实时缺失：静默不出卡 */ }
      mkt.busy = false; renderMarketLive();
    }
    mkt.timer = setTimeout(mktFetch, marketPlan(mkt.doc, Date.now()).wait);
  }

  document.addEventListener("visibilitychange", () => { if (!document.hidden && live.timer) fetchLive();  // 切回页面立即拉一次
    if (!document.hidden && isLatest()) mktFetch();
  });

  return { live, mkt, isLatest, liveOpt, liveEd, mktCover, mktDoc, syncNowPill, renderCalendar, fetchLive, liveSync: syncLive, marketLiveHtml, renderMarketLive, mktFetch };
}
