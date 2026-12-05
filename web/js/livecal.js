export const LIVE_URL = "data/calendar-live.json"; export const LIVE_MAX_AGE_MS = 2 * 3600e3;
export const TICK_MS = 60e3; export const REFRESH_MS = 10 * 60e3;
const FETCH_LEAD_MS = 5 * 60e3;
const TICK_LEAD_MS = 60 * 60e3;
const EARN_WINDOW_MS = 45 * 60e3;

const OVERLAY = ["release_at", "time_bj", "status", "actual", "revised", "forecast", "previous",
  "surprise", "surprise_zh", "eps_actual", "surprise_pct", "eps_forecast", "fiscal_quarter"]; const CJK = /[一-鿿]/;

export function releaseMs(row) { const t = Date.parse(row?.release_at ?? "");
  if (Number.isFinite(t)) return t; const m = /(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(String(row?.time_bj ?? ""));
  if (!m) return null;
  const b = Date.parse(`${m[1]}T${m[2]}:00+08:00`); return Number.isFinite(b) ? b : null;
}

export function liveFresh(live, nowMs) { if (!live || typeof live !== "object" || live.schema !== 1) return false;
  const asof = Date.parse(live.asof ?? ""); return Number.isFinite(asof) && nowMs - asof <= LIVE_MAX_AGE_MS && asof - nowMs <= 10 * 60e3;
}

function mergeRows(base, extra) { const rows = (Array.isArray(base) ? base : []).filter(Boolean);
  const add = (Array.isArray(extra) ? extra : []).filter((x) => x && x.id); if (!add.length) return rows;
  const byId = new Map(add.map((x) => [x.id, x])); const seen = new Set();
  const out = rows.map((row) => { const hit = row.id != null ? byId.get(row.id) : null;
    if (!hit) return row; seen.add(row.id);
    const merged = { ...row }; for (const k of OVERLAY) if (k in hit) merged[k] = hit[k];
    for (const k of ["title", "name"]) { if (hit[k] && !CJK.test(String(row[k] ?? "")) && CJK.test(String(hit[k]))) merged[k] = hit[k];
    }
    return merged;
  }); for (const x of add) if (!seen.has(x.id)) out.push({ ...x });
  return out.sort((a, b) => (releaseMs(a) ?? Infinity) - (releaseMs(b) ?? Infinity));
}

export function mergeCalendar(cal, live, { latest, nowMs }) { if (!latest || !cal || typeof cal !== "object" || !liveFresh(live, nowMs)) return cal;
  return { ...cal,
    live_asof: live.asof,
    economic: mergeRows(cal.economic, live.economic),
    earnings: mergeRows(cal.earnings, live.earnings),
  };
}

export function viewStatus(row, { latest, nowMs }) { const st = row?.status;
  if (!st) return null; if (!latest) return st === "released" ? "released" : null;
  if (st === "upcoming") { const t = releaseMs(row);
    return t != null && t <= nowMs ? "pending" : "upcoming";
  }
  return st === "pending" || st === "released" ? st : null;
}

export function countdown(row, nowMs) { const t = releaseMs(row);
  if (t == null || t <= nowMs || t - nowMs > TICK_LEAD_MS) return ""; const min = Math.max(1, Math.ceil((t - nowMs) / 60e3));
  return `还有 ${min} 分`;
}

export function pendingLabel(row, kind, nowMs) { if (kind !== "earnings") return "待公布";
  const t = releaseMs(row); return t != null && nowMs > t + EARN_WINDOW_MS ? "待同步" : "待公布";
}

export function pollPlan(cal, { latest, nowMs }) { if (!latest || !cal) return { fetch: false, tick: false };
  let fetch = false; let tick = false;
  const rows = [...(cal.economic || []).map((r) => [r, "economic"]), ...(cal.earnings || []).map((r) => [r, "earnings"])];
  for (const [row, kind] of rows) { if (!row || !row.status) continue;
    const st = viewStatus(row, { latest, nowMs }); if (st === "released") continue;
    const t = releaseMs(row);
    if (st === "pending") { tick = true;
      if (!(kind === "earnings" && t != null && nowMs > t + EARN_WINDOW_MS)) fetch = true; continue;
    }
    if (t == null) continue; if (t - nowMs <= FETCH_LEAD_MS) fetch = true;
    if (t - nowMs <= TICK_LEAD_MS) tick = true;
  }
  return { fetch, tick: tick || fetch };
}
