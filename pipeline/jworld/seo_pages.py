"""静态 SEO/GEO 页面与发现文件生成器（纯 Python 标准库，零 LLM，零外部依赖）。

基于已通过 14 条事实闸门的版次 JSON，原子写出到 `<out>/seo/`：
- 根目录发现文件：robots.txt、sitemap.xml、llms.txt
- 4 个常青结构化数据页：data/{shipping,fed,calendar,ashare}/index.html
- 活跃主线页：topics/<thread-id>/index.html
- 近 30 天按日规范日报页：editions/<YYYY-MM-DD>/index.html（当日原地更新，往日缺则补、不覆写）
- 首页无侵入语义注入：inject_homepage / inject_home_file（也可独立 CLI 执行）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

BRAND = "今日世界"
DEFAULT_SITE_URL = "https://world.acity.me"
BEIJING = timezone(timedelta(hours=8))
DAILY_RETENTION = 30
UMAMI_TAG = (
    '<script defer fetchpriority="low" src="https://analytics.kangupiao.cn/script.js" '
    'data-website-id="30452539-fdf1-4d05-b36a-9c8cf6c20124" data-domains="world.acity.me"></script>'
)
CAT_ZH = {"conflict": "冲突", "politics": "政治", "economy": "经济", "tech": "科技",
          "disaster": "灾害", "society": "社会", "science": "科学"}
DATA_TOPICS = (
    ("全球海上咽喉监测", "/data/shipping/", "IMF PortWatch 28 条航道 7 日均通航量与 4 周基线对比"),
    ("美联储利率预期与国债收益率", "/data/fed/", "Polymarket 议息概率、MacroMargin 鹰鸽指数与中美日德利差"),
    ("今晚美股日程与财经日历", "/data/calendar/", "全北京时间换算的宏观经济数据与重点美股财报时间表"),
    ("今日 A 股复盘与国家队动向", "/data/ashare/", "A 股指数、成交量能、涨跌家数与国家队宽基 ETF 动向"),
)
_SLOT_ALIAS = {"am": 7, "pm": 17}
_PAGE_STYLE = (
    ":root{color-scheme:light dark;--bg:#f5f5f7;--fg:#1d1d1f;--muted:#6e6e73;--card:#fff;--bd:#e5e5ea;--accent:#0071e3}"
    "@media(prefers-color-scheme:dark){:root{--bg:#0b0d12;--fg:#f5f5f7;--muted:#a1a1a6;--card:#141821;--bd:#262b36;--accent:#4da3ff}}"
    "body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.7 -apple-system,BlinkMacSystemFont,'PingFang SC','Noto Sans SC',sans-serif}"
    ".wrap{max-width:860px;margin:0 auto;padding:24px 18px 64px}"
    "header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;padding-bottom:14px;border-bottom:1px solid var(--bd);margin-bottom:20px}"
    "nav.bc,nav.sub{font-size:13px;color:var(--muted)}nav.sub{margin:12px 0 20px;display:flex;flex-wrap:wrap;gap:10px}"
    "a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}"
    "h1{font-size:24px;line-height:1.35;margin:10px 0 8px}h2{font-size:18px;margin:26px 0 10px}h3{font-size:16px;margin:0 0 6px}"
    ".meta{font-size:13px;color:var(--muted);margin:0 0 18px}.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:16px 18px;margin:12px 0}"
    "table{width:100%;border-collapse:collapse;font-size:14px;background:var(--card);border:1px solid var(--bd)}"
    "th,td{padding:9px 10px;border-bottom:1px solid var(--bd);text-align:left}th{font-weight:600}"
    ".cta{display:inline-block;padding:7px 14px;border-radius:999px;background:var(--accent);color:#fff;font-size:13px}"
    "footer{margin-top:36px;padding-top:16px;border-top:1px solid var(--bd);font-size:13px;color:var(--muted)}"
)


def _site(site_url: str | None) -> str:
    return str(site_url or DEFAULT_SITE_URL).strip().rstrip("/") or DEFAULT_SITE_URL


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _bj_str(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(BEIJING).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(iso)


def _edition_date(ed: dict) -> str:
    eid = str((ed or {}).get("id") or "")
    if re.match(r"^\d{4}-\d{2}-\d{2}", eid):
        return eid[:10]
    bj = _bj_str((ed or {}).get("generated"))
    return bj[:10] if len(bj) >= 10 else "latest"


def _edition_sort_key(eid: str) -> tuple[str, int]:
    day, _, suf = str(eid or "").rpartition("-")
    slot = _SLOT_ALIAS.get(suf)
    if slot is None:
        slot = int(suf) if suf.isdigit() else -1
    return (day, slot)


def _stories_by_id(ed: dict) -> dict[int, dict]:
    return {s["id"]: s for s in (ed.get("stories") or []) if isinstance(s, dict) and "id" in s}


def _top_stories(ed: dict, limit: int = 10) -> list[dict]:
    by_id = _stories_by_id(ed)
    out = [by_id[i] for i in (ed.get("top_world") or ed.get("top") or []) if i in by_id]
    seen = {s["id"] for s in out}
    for s in ed.get("stories") or []:
        if len(out) >= limit:
            break
        if isinstance(s, dict) and s.get("id") not in seen:
            out.append(s)
            seen.add(s.get("id"))
    return out[:limit]


def _jsonld_tag(obj: dict) -> str:
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + "</script>"


def _dataset_ld(name: str, desc: str, url: str, gen: str, **extra) -> dict:
    return {"@context": "https://schema.org", "@type": "Dataset", "name": name, "description": desc,
            "url": url, "dateModified": gen, "inLanguage": "zh-CN", "creator": {"@type": "Organization", "name": BRAND}, **extra}


def _table(headers: list[str], rows: list[list[str]], empty: str) -> str:
    th = "".join(f"<th>{escape(h)}</th>" for h in headers)
    if not rows:
        tb = f'<tr><td colspan="{len(headers)}">{escape(empty)}</td></tr>'
    else:
        tb = "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>"


def _render_shell(*, site: str, title: str, desc: str, canonical: str, body: str,
                  jsonld: list[dict], crumb: str, updated_iso: str) -> str:
    bc = [(BRAND, f"{site}/"), (crumb, canonical)]
    bc_ld = {"@context": "https://schema.org", "@type": "BreadcrumbList",
             "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(bc)]}
    scripts = "\n".join(_jsonld_tag(x) for x in [*jsonld, bc_ld])
    sub_nav = "".join(f'<a href="{escape(p)}">{escape(n)}</a>' for n, p, _ in DATA_TOPICS)
    return (
        f'<!doctype html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{escape(title)}</title>\n<meta name="description" content="{escape(desc)}">\n'
        f'<link rel="canonical" href="{escape(canonical)}">\n'
        f'<meta property="og:type" content="article"><meta property="og:site_name" content="{BRAND}">'
        f'<meta property="og:title" content="{escape(title)}"><meta property="og:description" content="{escape(desc)}">'
        f'<meta property="og:url" content="{escape(canonical)}"><meta property="og:image" content="{site}/img/og-cover.png">\n'
        f'<link rel="alternate" type="application/rss+xml" title="{BRAND}" href="/data/feed.xml">\n'
        f'{scripts}\n<style>{_PAGE_STYLE}</style>\n</head>\n<body>\n<div class="wrap">\n'
        f'<header><nav class="bc" aria-label="面包屑"><a href="{site}/">{BRAND}</a> / <span>{escape(crumb)}</span></nav>'
        f'<a class="cta" href="/">打开交互式 3D 地球主站 →</a></header>\n'
        f'<nav class="sub" aria-label="数据专题">{sub_nav}</nav>\n<main>\n{body}\n</main>\n'
        f'<footer><p>更新时间：{escape(_bj_str(updated_iso))}（北京时间） · '
        f'<a href="/">交互式 3D 地球</a> · <a href="/data/feed.xml">RSS</a> · '
        f'<a href="/llms.txt">llms.txt</a> · <a href="/sitemap.xml">站点地图</a></p></footer>\n'
        f'</div>\n{UMAMI_TAG}\n</body>\n</html>\n'
    )


def render_shipping_page(ed: dict, site: str) -> str:
    gen, cps = str(ed.get("generated") or ""), [x for x in ((ed.get("data") or {}).get("chokepoints") or []) if isinstance(x, dict)]
    note = (ed.get("data_notes") or {}).get("chokepoints") or "基于 IMF PortWatch 追踪全球主要海上咽喉船舶通行量。"
    asof = max((str(c.get("asof") or "") for c in cps), default=_edition_date(ed))
    rows = []
    for c in sorted(cps, key=lambda x: ((x.get("week") or 0) / max(x.get("base") or 1, 0.01))):
        w, b = c.get("week"), c.get("base")
        pct = f"{(w - b) / b * 100:+.0f}%" if isinstance(w, (int, float)) and isinstance(b, (int, float)) and b > 0 else "—"
        rows.append([c.get("name_zh") or c.get("name") or "", f"{w if w is not None else '—'} 艘/日",
                     f"{b if b is not None else '—'} 艘/日", pct, f"{c.get('tanker', '—')} / {c.get('container', '—')}", c.get("asof") or ""])
    body = (f"<h1>全球海上咽喉船舶通行量监测（IMF PortWatch 中文数据）</h1>\n"
            f'<p class="meta">数据截至：{escape(asof)} · 版次更新：{escape(_bj_str(gen))}（北京时间） · 来源：IMF PortWatch</p>\n'
            f'<div class="card"><p>{escape(note)}</p></div>\n<h2>{len(rows)} 条全球主要海峡与运河 7 日均通航量对比</h2>\n'
            + _table(["海上咽喉", "近 7 天日均", "前 4 周基线", "变化幅度", "油轮 / 集装箱", "统计截至"], rows, "暂无航运数据"))
    url = f"{site}/data/shipping/"
    return _render_shell(site=site, title=f"全球海上咽喉船舶通行量（霍尔木兹海峡/苏伊士运河）— {BRAND}",
                         desc=f"基于 IMF PortWatch 追踪霍尔木兹海峡、苏伊士运河等 {len(rows)} 条关键航道近 7 日通航量。{note[:80]}",
                         canonical=url, body=body, crumb="全球海上咽喉监测", updated_iso=gen,
                         jsonld=[_dataset_ld("全球海上咽喉船舶通行量中文监测表（IMF PortWatch）", note, url, gen, isBasedOn="https://portwatch.imf.org/")])


def render_fed_page(ed: dict, site: str) -> str:
    gen, d = str(ed.get("generated") or ""), ed.get("data") or {}
    fr, fhd = d.get("fed_rates") or {}, d.get("fed_hawk_dove") or {}
    nm, cur, yields = fr.get("next_meeting") or {}, fr.get("current") or {}, d.get("yields") or {}
    y_note = (ed.get("data_notes") or {}).get("yields") or "中美日德四国国债收益率曲线与中美 10 年期利差。"
    out_rows = [[o.get("label") or "", f"{o.get('prob', 0):.1f}%", f"{o.get('delta_1d', 0):+.1f}%"]
                for o in (nm.get("outcomes") or []) if isinstance(o, dict)]
    um_rows = [[x.get("name") or "", f"{x.get('value')}{x.get('unit') or ''}", f"{x.get('prev')}{x.get('unit') or ''}", x.get("period") or ""]
               for x in ((d.get("us_macro") or {}).get("items") or []) if isinstance(x, dict)]
    y_rows = []
    for cc, lbl in (("US", "美国国债"), ("CN", "中国国债"), ("DE", "德国国债"), ("JP", "日本国债")):
        yc = yields.get(cc) or {}
        pts = {k: v for k, _, v in (yc.get("curve") or []) if isinstance(k, str)}
        y_rows.append([lbl, f"{pts.get('2Y', '—')}%", f"{pts.get('10Y', '—')}%", f"{pts.get('30Y', '—')}%", yc.get("date") or ""])
    stance_zh = {"hawkish": "偏鹰派", "dovish": "偏鸽派", "neutral": "中性"}.get(fhd.get("stance"), "—")
    chg_m = f"{fhd.get('change_since_meeting'):+.2f}" if isinstance(fhd.get("change_since_meeting"), (int, float)) else "—"
    body = (f"<h1>美联储议息概率、鹰鸽指数与中美日德国债收益率</h1>\n"
            f'<p class="meta">更新时间：{escape(_bj_str(gen))}（北京时间） · 现行目标利率：{cur.get("low", "—")}%–{cur.get("high", "—")}%（EFFR {cur.get("effr", "—")}%）</p>\n'
            f'<div class="card"><p><strong>下次 FOMC 议息决议（北京时间 {escape(str(nm.get("time_bj") or "待定"))}）</strong>：来源 {escape(str(fr.get("source") or "Polymarket"))}。</p>'
            f'<p><strong>美联储鹰鸽指数（宏观边际 MacroMargin）</strong>：{fhd.get("index", "—")}（{stance_zh}，较上次议息变动 {chg_m}，日期 {escape(str(fhd.get("date") or "—"))}）。</p></div>\n'
            f"<h2>下次 FOMC 议息市场隐含概率</h2>\n" + _table(["利率情景", "市场概率", "24h 变化"], out_rows, "暂无议息概率数据")
            + f'\n<h2>中美日德国债收益率曲线与中美利差</h2>\n<div class="card"><p>{escape(y_note)}</p></div>\n'
            + _table(["国家", "2 年期", "10 年期", "30 年期", "收盘日期"], y_rows, "暂无国债数据")
            + "\n<h2>美国核心宏观指标（FRED 官方口径）</h2>\n" + _table(["指标", "最新值", "前值", "统计期"], um_rows, "暂无宏观指标"))
    url = f"{site}/data/fed/"
    return _render_shell(site=site, title=f"美联储议息概率、鹰鸽指数与中美10年期国债利差 — {BRAND}",
                         desc=f"追踪美联储 {nm.get('time_bj', '')} FOMC 议息概率、MacroMargin 鹰鸽指数、FRED 通胀就业数据及中美日德 10 年期国债利差。",
                         canonical=url, body=body, crumb="美联储与全球债市", updated_iso=gen,
                         jsonld=[_dataset_ld("美联储议息概率、鹰鸽指数与中美日德国债收益率", y_note, url, gen)])


def render_calendar_page(ed: dict, site: str) -> str:
    gen, cal = str(ed.get("generated") or ""), (ed.get("data") or {}).get("calendar") or {}
    note = (ed.get("data_notes") or {}).get("calendar") or "全北京时间换算的美国及全球重要宏观经济数据与美股重点财报日程。"
    econ = [[e.get("time_bj") or "", e.get("country_zh") or "", e.get("title") or "", e.get("forecast") or "—",
             e.get("previous") or "—", e.get("actual") or "待公布"] for e in (cal.get("economic") or []) if isinstance(e, dict)]
    earn = [[e.get("time_bj") or e.get("date") or "", f"{e.get('name_zh') or e.get('name') or ''} ({e.get('symbol') or ''})",
             e.get("when_zh") or e.get("when") or "", e.get("eps_est") or "—", e.get("eps_actual") or "待公布"]
            for e in (cal.get("earnings") or []) if isinstance(e, dict)]
    body = (f"<h1>今晚美股日程与全球重要宏观财经日历（北京时间）</h1>\n"
            f'<p class="meta">窗口：{escape(str(cal.get("window_label") or "未来 24 小时"))} · 更新时间：{escape(_bj_str(gen))}（北京时间）</p>\n'
            f'<div class="card"><p>{escape(note)}</p></div>\n<h2>重点宏观经济数据时间表（北京时间）</h2>\n'
            + _table(["北京时间", "国家/地区", "指标名称", "预期", "前值", "实际值"], econ, "本窗口暂无高重要性宏观数据")
            + "\n<h2>重点美股财报时间表（北京时间）</h2>\n"
            + _table(["时间（北京时间）", "公司（代码）", "时段", "EPS 预期", "EPS 实际"], earn, "本窗口暂无重点美股财报"))
    url = f"{site}/data/calendar/"
    return _render_shell(site=site, title=f"今晚美股财经日历与重点财报时间表（北京时间）— {BRAND}",
                         desc=f"全北京时间换算：{note[:115]}", canonical=url, body=body, crumb="美股与全球财经日历", updated_iso=gen,
                         jsonld=[_dataset_ld("今晚美股与全球宏观财经日历（北京时间）", note, url, gen)])


def render_ashare_page(ed: dict, site: str) -> str:
    gen, ash = str(ed.get("generated") or ""), (ed.get("data") or {}).get("ashare") or {}
    note = (ed.get("data_notes") or {}).get("ashare") or "今日 A 股主要指数、成交额、涨跌家数、领涨领跌行业与国家队宽基 ETF 动向。"
    idx_rows = [[i.get("name") or "", i.get("price", "—"), f"{i.get('change_pct', 0):+.2f}%", i.get("amount_bn", "—")]
                for i in (ash.get("indices") or []) if isinstance(i, dict)]
    nt, br = ash.get("national_team") or {}, ash.get("breadth") or {}
    cfm, td = nt.get("confirm") or {}, str(ash.get("trade_date") or _edition_date(ed))
    leaders = "、".join(f"{x.get('name')}（{x.get('change_pct', 0):+.2f}%）" for x in (ash.get("leaders") or [])[:5] if isinstance(x, dict))
    laggards = "、".join(f"{x.get('name')}（{x.get('change_pct', 0):+.2f}%）" for x in (ash.get("laggards") or [])[:5] if isinstance(x, dict))
    delta = f"{ash.get('turnover_delta_bn'):+.1f}" if isinstance(ash.get("turnover_delta_bn"), (int, float)) else "—"
    body = (f"<h1>今日 A 股复盘：成交额、涨跌家数与国家队宽基 ETF 动向（{escape(td)}）</h1>\n"
            f'<p class="meta">更新时间：{escape(_bj_str(gen))}（北京时间） · 状态：{escape(str(ash.get("session") or ""))}</p>\n'
            f'<div class="card"><p>{escape(note)}</p></div>\n<h2>主要指数表现</h2>\n'
            + _table(["指数", "点位", "涨跌幅", "成交额（亿元）"], idx_rows, "暂无 A 股指数数据")
            + f'\n<h2>市场广度、行业强弱与国家队信号</h2>\n<div class="card">'
            f"<p><strong>两市成交额</strong>：{ash.get('turnover_bn', '—')} 亿元（较上日 {delta} 亿元）</p>"
            f"<p><strong>涨跌家数</strong>：上涨 {br.get('up', '—')} 家 / 下跌 {br.get('down', '—')} 家（涨停 {br.get('limit_up', '—')} / 跌停 {br.get('limit_down', '—')}）</p>"
            f"<p><strong>领涨行业</strong>：{escape(leaders or '—')} ｜ <strong>领跌行业</strong>：{escape(laggards or '—')}</p>"
            f"<p><strong>国家队盘面信号</strong>：{escape(str(nt.get('title') or '—'))}（概率 {nt.get('p', '—')}）；"
            f"最近确认日（{escape(str(cfm.get('d') or '—'))}）宽基 ETF 净申购 {cfm.get('net', '—')} 亿元。</p></div>")
    url = f"{site}/data/ashare/"
    return _render_shell(site=site, title=f"今日 A 股复盘、成交额与国家队动向（{td}）— {BRAND}",
                         desc=note[:140], canonical=url, body=body, crumb="A 股复盘与国家队动向", updated_iso=gen,
                         jsonld=[_dataset_ld(f"A 股盘面复盘与国家队宽基 ETF 动向（{td}）", note, url, gen)])


def _story_cards(stories: list[dict], numbered: bool = False) -> str:
    return "".join(
        f'<article class="card"><h3>{f"{idx}. " if numbered else ""}{escape(str(s.get("title") or ""))}</h3>'
        f'<p>{escape(str(s.get("brief") or ""))}</p>'
        + (f'<p><strong>为什么重要</strong>：{escape(str(s.get("why")))}</p>' if s.get("why") else "")
        + (f'<p><strong>市场反应</strong>：{escape(str(s.get("market_reaction")))}</p>' if s.get("market_reaction") else "")
        + f'<p class="meta">地点：{escape(str(s.get("place") or s.get("country") or "—"))}'
        + (f' · 分类：{escape(CAT_ZH.get(s.get("cat"), str(s.get("cat") or "")))}' if s.get("cat") else "")
        + "</p></article>"
        for idx, s in enumerate(stories, 1)
    )


def render_topic_page(ed: dict, thread: dict, site: str) -> str:
    gen, tid = str(ed.get("generated") or ""), str(thread["id"])
    name, note = str(thread.get("name") or tid), str(thread.get("note") or "")
    by_id = _stories_by_id(ed)
    items = [by_id[i] for i in (thread.get("story_ids") or []) if i in by_id]
    hist = "".join(f'<li><strong>{escape(str(h.get("edition") or ""))}</strong>：{escape(str(h.get("note") or ""))}</li>'
                   for h in (thread.get("history") or []) if isinstance(h, dict))
    body = (f"<h1>{escape(name)} — 最新进展与连续时间线</h1>\n"
            f'<p class="meta">更新时间：{escape(_bj_str(gen))}（北京时间） · 关联事件 {len(items)} 件</p>\n'
            f'<div class="card"><p>{escape(note)}</p></div>\n<h2>本期关联要闻</h2>\n{_story_cards(items) or "<p>暂无关联要闻</p>"}\n'
            f"<h2>往期主线时间线</h2>\n<ul>{hist or '<li>本主线为新出现主题，暂无往期节点</li>'}</ul>")
    url = f"{site}/topics/{tid}/"
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{name}最新进展时间线",
           "description": note, "url": url, "dateModified": gen, "inLanguage": "zh-CN"}]
    return _render_shell(site=site, title=f"{name}最新进展与时间线 — {BRAND}", desc=note[:140],
                         canonical=url, body=body, jsonld=ld, crumb=f"主线：{name}", updated_iso=gen)


def render_daily_edition_page(ed: dict, day: str, site: str) -> str:
    eid, gen, headline = str(ed.get("id") or day), str(ed.get("generated") or ""), str(ed.get("headline") or "")
    notes = ed.get("data_notes") or {}
    labels = (("ashare", "A 股"), ("calendar", "美股日程"), ("markets", "全球市场"),
              ("yields", "国债收益率"), ("chokepoints", "航运咽喉"), ("fx", "汇率"))
    data_sec = "".join(f"<p><strong>{lbl}</strong>：{escape(str(notes[k]))}</p>" for k, lbl in labels if notes.get(k))
    url = f"{site}/editions/{day}/"
    body = (f"<h1>{escape(day)} 全球要闻与市场日报</h1>\n"
            f'<p class="meta">版次：{escape(eid)} · 更新时间：{escape(_bj_str(gen))}（北京时间） · 共收录 {len(ed.get("stories") or [])} 件事件</p>\n'
            f'<div class="card"><p><strong>本期总述</strong>：{escape(headline)}</p></div>\n'
            f"<h2>今日核心要闻</h2>\n{_story_cards(_top_stories(ed, 10), numbered=True)}\n"
            f'<h2>本期市场与全球数据摘要</h2>\n<div class="card">{data_sec}</div>')
    ld = [{"@context": "https://schema.org", "@type": "NewsArticle", "headline": f"{day} 全球要闻：{headline[:80]}",
           "datePublished": gen, "dateModified": gen, "inLanguage": "zh-CN", "mainEntityOfPage": url,
           "author": {"@type": "Organization", "name": BRAND}, "publisher": {"@type": "Organization", "name": BRAND}}]
    return _render_shell(site=site, title=f"{day} 全球要闻与市场日报 — {BRAND}", desc=headline[:140],
                         canonical=url, body=body, jsonld=ld, crumb=f"{day} 日报", updated_iso=gen)


def build_robots_txt(site_url: str = DEFAULT_SITE_URL) -> str:
    site = _site(site_url)
    return "\n".join([
        "User-agent: *", "Allow: /", "Disallow: /assets/", "",
        "User-agent: Baiduspider", "Allow: /",
        "User-agent: Bytespider", "Allow: /",
        "User-agent: Sogou web spider", "Allow: /",
        "User-agent: YisouSpider", "Allow: /", "",
        f"Sitemap: {site}/sitemap.xml", "",
    ])


def build_sitemap_xml(urls: list[tuple[str, str, str, str]]) -> str:
    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", ns)
    root, seen = ET.Element(f"{{{ns}}}urlset"), set()
    for loc, lastmod, freq, prio in urls:
        if not loc or "#" in loc or loc in seen:
            continue
        seen.add(loc)
        node = ET.SubElement(root, f"{{{ns}}}url")
        ET.SubElement(node, f"{{{ns}}}loc").text = loc
        if lastmod:
            ET.SubElement(node, f"{{{ns}}}lastmod").text = lastmod
        ET.SubElement(node, f"{{{ns}}}changefreq").text = freq
        ET.SubElement(node, f"{{{ns}}}priority").text = prio
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def build_root_llms_txt(ed: dict, site_url: str = DEFAULT_SITE_URL) -> str:
    site, gen, day = _site(site_url), str(ed.get("generated") or ""), _edition_date(ed)
    lines = [
        f"# {BRAND}", "",
        "> 以亚洲为中心的每日全球要闻与金融市场结构化数据静态站，全部核心事实经 14 条确定性口径规则校验。", "",
        "## 结构化专题页（零 JS 静态 HTML，推荐引用）", "",
        *[f"- [{n}]({site}{p})：{d}" for n, p, d in DATA_TOPICS],
        f"- [{day} 全球要闻日报]({site}/editions/{day}/)：当期十大要闻与市场摘要", "",
        "## 原始数据接口", "",
        f"- [`data/latest.json`]({site}/data/latest.json)：最新完整版次 JSON（版次 `{ed.get('id', '')}`，{_bj_str(gen)} 北京时间）",
        f"- [`data/index.json`]({site}/data/index.json)：版次归档索引",
        f"- [`data/market-live.json`]({site}/data/market-live.json)：A 股/美股实时大盘快轨",
        f"- [`data/calendar-live.json`]({site}/data/calendar-live.json)：美股宏观与财报日程快轨",
        f"- [`data/feed.xml`]({site}/data/feed.xml)：近 24 小时要闻 RSS 2.0", "",
        "## 本期核心总述", "", f"- 世界大事：{ed.get('headline', '')}",
    ]
    if ed.get("headline_china"):
        lines.append(f"- 中国视角与市场：{ed['headline_china']}")
    lines.extend(["", "## 活跃事件主线", ""])
    for th in ed.get("threads") or []:
        if isinstance(th, dict) and th.get("id"):
            lines.append(f"- [{th.get('name') or th['id']}]({site}/topics/{th['id']}/)：{th.get('note', '')}")
    return "\n".join(lines).rstrip() + "\n"


def inject_homepage(template_html: str, ed: dict, *, site_url: str = DEFAULT_SITE_URL) -> str:
    """幂等向首页 HTML 注入 JSON-LD、首屏真实标题与无 JS 静态摘要块（JS 启动后隐藏）。"""
    site, gen, day = _site(site_url), str(ed.get("generated") or ""), _edition_date(ed)
    eid, headline, notes = str(ed.get("id") or ""), str(ed.get("headline") or ""), ed.get("data_notes") or {}
    website_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": BRAND, "url": f"{site}/", "inLanguage": "zh-CN",
                  "description": "以亚洲为中心的每日全球要闻与金融市场结构化数据站：全球要闻主线、A 股复盘与国家队动向、美股北京时间日程、美联储利率预期与鹰鸽指数、IMF PortWatch 全球航运咽喉监测。"}
    article_ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": headline[:110] or BRAND,
                  "datePublished": gen, "dateModified": gen, "inLanguage": "zh-CN", "mainEntityOfPage": f"{site}/",
                  "author": {"@type": "Organization", "name": BRAND, "url": f"{site}/"},
                  "publisher": {"@type": "Organization", "name": BRAND, "url": f"{site}/"}}
    head_block = f"<!-- seo-head:start -->\n{_jsonld_tag(website_ld)}\n{_jsonld_tag(article_ld)}\n<!-- seo-head:end -->"
    story_li = "".join(
        f"<li><h3>{escape(str(s.get('title') or ''))}</h3><p>{escape(str(s.get('brief') or ''))}</p>"
        + (f"<p>影响：{escape(str(s.get('why')))}</p>" if s.get("why") else "") + "</li>"
        for s in _top_stories(ed, 10)
    )
    thread_li = "".join(
        f'<li><a href="/topics/{escape(str(t["id"]))}/"><strong>{escape(str(t.get("name") or t["id"]))}</strong></a>：{escape(str(t.get("note") or ""))}</li>'
        for t in (ed.get("threads") or []) if isinstance(t, dict) and t.get("id")
    )
    note_html = "".join(
        f"<h3>{lbl}</h3><p>{escape(str(notes[k]))}</p>"
        for k, lbl in (("ashare", "A 股盘面与国家队"), ("calendar", "今晚美股日程与美联储预期"),
                       ("markets", "全球大盘与大宗商品"), ("yields", "中美日德国债收益率"), ("chokepoints", "全球海上咽喉通行量"))
        if notes.get(k)
    )
    nav_html = " · ".join([*(f'<a href="{p}">{n}</a>' for n, p, _ in DATA_TOPICS), f'<a href="/editions/{day}/">{day} 日报</a>'])
    ssr_block = (
        f'<!-- ssr-snapshot:start -->\n<section id="ssrDigest" class="ssr-digest" aria-label="本期静态摘要">\n'
        f'<p>版次：{escape(eid)} · 更新时间：{escape(_bj_str(gen))}（北京时间）</p>\n<nav aria-label="结构化数据专题">{nav_html}</nav>\n'
        f'<h2>今日世界十大要闻</h2><ol>{story_li}</ol>\n<h2>核心事件主线</h2><ul>{thread_li}</ul>\n'
        f'<h2>结构化市场与全球数据</h2>{note_html}\n</section>\n<!-- ssr-snapshot:end -->'
    )
    out = re.sub(r"<title>.*?</title>", f"<title>{BRAND} — {escape(day)} 全球要闻、A股复盘、美股日程与航运数据</title>",
                 template_html, count=1, flags=re.S)
    if "<!-- seo-head:start -->" in out:
        out = re.sub(r"<!-- seo-head:start -->[\s\S]*?<!-- seo-head:end -->", lambda _: head_block, out, count=1)
    else:
        out = out.replace("</head>", head_block + "\n</head>", 1)
    out = re.sub(r'<h1 class="headline" id="headline">[\s\S]*?</h1>',
                 lambda _: f'<h1 class="headline" id="headline">{escape(headline)}</h1>', out, count=1)
    if "<!-- ssr-snapshot:start -->" in out:
        out = re.sub(r"<!-- ssr-snapshot:start -->[\s\S]*?<!-- ssr-snapshot:end -->", lambda _: ssr_block, out, count=1)
    else:
        out = out.replace("</main>", ssr_block + "\n</main>", 1)
    return out


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _pick_daily_editions(out_dir: Path, current: dict, limit: int = DAILY_RETENTION) -> list[tuple[str, str, Path | None]]:
    cur_day = _edition_date(current)
    best: dict[str, tuple[tuple[str, int], str, Path | None]] = {
        cur_day: (_edition_sort_key(str(current.get("id") or "")), str(current.get("generated") or ""), None)
    }
    ed_dir = out_dir / "editions"
    if ed_dir.is_dir():
        for p in ed_dir.glob("*.json"):
            m = re.match(r"^(\d{4}-\d{2}-\d{2})", p.stem)
            if not m or m.group(1) == cur_day:
                continue
            day, sk = m.group(1), _edition_sort_key(p.stem)
            if day not in best or sk > best[day][0]:
                best[day] = (sk, "", p)
    return [(day, gen, p) for day, (_, gen, p) in sorted(best.items(), key=lambda kv: kv[0], reverse=True)[:limit]]


def write_seo_site(out_dir: str | Path, edition: dict, *, site_url: str = DEFAULT_SITE_URL) -> dict:
    """原子写出 `<out_dir>/seo/` 下的全部静态页与发现文件，返回生成统计。"""
    out_dir, site = Path(out_dir), _site(site_url)
    seo_dir, gen, cur_day = out_dir / "seo", str(edition.get("generated") or ""), _edition_date(edition)
    urls: list[tuple[str, str, str, str]] = [(f"{site}/", gen, "hourly", "1.0")]
    written = 0
    for rel, html in (
        ("data/shipping/index.html", render_shipping_page(edition, site)),
        ("data/fed/index.html", render_fed_page(edition, site)),
        ("data/calendar/index.html", render_calendar_page(edition, site)),
        ("data/ashare/index.html", render_ashare_page(edition, site)),
    ):
        _atomic_write(seo_dir / rel, html)
        urls.append((f"{site}/{rel[:-len('index.html')]}", gen, "hourly", "0.9"))
        written += 1
    for th in edition.get("threads") or []:
        tid = re.sub(r"[^a-zA-Z0-9_-]", "", str(th.get("id") or "")) if isinstance(th, dict) else ""
        if not tid:
            continue
        _atomic_write(seo_dir / "topics" / tid / "index.html", render_topic_page(edition, th, site))
        urls.append((f"{site}/topics/{tid}/", gen, "daily", "0.8"))
        written += 1
    daily_rows = _pick_daily_editions(out_dir, edition)
    keep_days = {day for day, _, _ in daily_rows}
    for day, lastmod, json_path in daily_rows:
        target = seo_dir / "editions" / day / "index.html"
        if day == cur_day:
            _atomic_write(target, render_daily_edition_page(edition, day, site))
            written += 1
        elif json_path is not None:
            doc = _read_json(json_path)
            if isinstance(doc, dict):
                lastmod = str(doc.get("generated") or "")
                if not target.exists():
                    _atomic_write(target, render_daily_edition_page(doc, day, site))
                    written += 1
        if target.exists():
            urls.append((f"{site}/editions/{day}/", lastmod or gen, "daily" if day == cur_day else "never", "0.6"))
    ed_seo_dir = seo_dir / "editions"
    if ed_seo_dir.is_dir():
        for child in ed_seo_dir.iterdir():
            if child.is_dir() and child.name not in keep_days:
                shutil.rmtree(child, ignore_errors=True)
    _atomic_write(seo_dir / "robots.txt", build_robots_txt(site))
    _atomic_write(seo_dir / "sitemap.xml", build_sitemap_xml(urls))
    _atomic_write(seo_dir / "llms.txt", build_root_llms_txt(edition, site))
    return {"seo_dir": str(seo_dir), "written": written + 3, "sitemap_urls": len(urls)}


def inject_home_file(template_path: str | Path, edition_path: str | Path, out_path: str | Path,
                     *, site_url: str = DEFAULT_SITE_URL) -> Path:
    ed = _read_json(Path(edition_path))
    if not isinstance(ed, dict):
        raise ValueError(f"无法解析版次 JSON：{edition_path}")
    target = Path(out_path)
    _atomic_write(target, inject_homepage(Path(template_path).read_text(encoding="utf-8"), ed, site_url=site_url))
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="今日世界静态 SEO 页面生成与首页注入")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("build", help="生成 <out>/seo/ 全套静态页与发现文件")
    p_b.add_argument("--out", required=True)
    p_b.add_argument("--edition")
    p_b.add_argument("--site-url", default=DEFAULT_SITE_URL)
    p_b.add_argument("--template")
    p_b.add_argument("--home-out")
    p_i = sub.add_parser("inject-home", help="将版次摘要幂等注入首页 HTML 模板")
    p_i.add_argument("--template", required=True)
    p_i.add_argument("--edition", required=True)
    p_i.add_argument("--out", required=True)
    p_i.add_argument("--site-url", default=DEFAULT_SITE_URL)
    args = ap.parse_args(argv)
    if args.cmd == "inject-home":
        inject_home_file(args.template, args.edition, args.out, site_url=args.site_url)
        return 0
    out_dir = Path(args.out)
    ed_path = Path(args.edition) if args.edition else out_dir / "latest.json"
    ed = _read_json(ed_path)
    if not isinstance(ed, dict):
        raise SystemExit(f"找不到有效版次 JSON：{ed_path}")
    info = write_seo_site(out_dir, ed, site_url=args.site_url)
    if args.template and args.home_out and Path(args.template).is_file():
        inject_home_file(args.template, ed_path, args.home_out, site_url=args.site_url)
    print(f"seo ok: written={info['written']} sitemap_urls={info['sitemap_urls']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
