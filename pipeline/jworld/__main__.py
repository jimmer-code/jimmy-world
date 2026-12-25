"""命令行入口：python -m jworld run|validate。"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import inspect
import time
from collections import Counter
from pathlib import Path

from . import config, edition as edition_mod, images, layers, news, news_store, stories, validate
from .geo import Geo
from .jev import JevClient
from .kit import log
from .llm import LLMClient, prune_cache_dir


def cmd_run(args: argparse.Namespace) -> int:
    started = time.time()
    out_dir = Path(args.out)
    edition_id = args.edition or config.edition_id()
    generated = config.utc_now_iso()
    # 过期缓存自动清理（LLM/Jev/卡片/embed/layers），异常静默不阻断主流程
    for cache_path in (
        config.CACHE_DIR,
        config.JEV_CACHE_DIR,
        config.CARD_CACHE_DIR,
        config.PIPELINE_DIR / ".cache" / "embed",
        config.PIPELINE_DIR / ".cache" / "layers",
        config.PIPELINE_DIR / ".cache" / "img",
    ):
        try:
            pruned = prune_cache_dir(cache_path, config.CACHE_TTL_DAYS)
        except Exception:
            pruned = 0
        if pruned:
            log(f"清理过期缓存 {cache_path.name}/：{pruned} 个文件")
    target = config.resolve_llm_target()
    log(f"开始：edition={edition_id} out={out_dir} model={target['model']}（{target['provider']}）")

    geo = Geo()
    prev = edition_mod.load_previous(out_dir)
    log(f"上一版：{prev.get('id') if prev else '无'}")

    # 新闻和数据层互不依赖，并发抓
    keep_terms = news_store.extract_keep_terms(prev)
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        news_future = pool.submit(news.fetch_all, keep_terms=keep_terms)
        layer_future = pool.submit(layers.fetch_layers, prev_data=(prev or {}).get("data"))
        news_result = news_future.result()
        layer_data = layer_future.result()

    items = news_result["items"]
    rss_images = {it["url"]: it["image"] for it in items if it.get("image")}
    log(f"news: 标题 {len(items)} 条，源 {news_result['feeds_ok']}/{news_result['feeds_total']}")
    if not items:
        log("没有抓到任何标题，终止（不覆盖 latest.json）")
        return 2
    ok_feeds = sorted({str(it.get("source") or "").strip() for it in items if it.get("source")})
    for name, value in layer_data.items():
        log(f"layers: {name} = {'null' if value is None else 'ok'}")

    client = LLMClient()
    q_zh = stories.translate_hazards(client, layer_data.get("quakes") or [])
    if layer_data.get("quakes") is not None:
        layer_data["quakes"] = q_zh
    if layer_data.get("calendar") is not None:
        layer_data["calendar"] = stories.translate_calendar(client, layer_data["calendar"])

    try:
        result = stories.build(client, geo, items, layer_data, prev, edition_id, generated)
    except Exception as exc:
        log(f"生成事件失败：{type(exc).__name__}: {exc}")
        return 3

    post_jev = JevClient()
    edition_mod.apply_first_seen(result["stories"], prev, result["prev_map"], generated)
    if not all(s.get("status") for s in result["stories"]):
        edition_mod.apply_story_status(result["stories"], prev, result["prev_map"], jev=post_jev)
    edition_mod.apply_heat_trend(result["stories"], prev, result["prev_map"], ok_feeds)
    edition_mod.apply_thread_history(
        result["threads"], prev, edition_id, generated,
        load_edition=lambda eid: edition_mod.load_edition(out_dir, eid),
    )

    stats = {
        "headlines": len(items),
        "feeds": news_result["feeds_ok"],
        "stories": len(result["stories"]),
        "links": len(result["links"]),
        "clusters": result.get("clusters", 0),
        "jev_calls": result.get("jev_calls", 0),
        "deep_stories": result.get("deep_stories", 0),
        "ok_feeds": ok_feeds,
    }
    stats["delta"] = {
        "new": sum(1 for s in result["stories"] if s.get("status") == "new"),
        "developing": sum(1 for s in result["stories"] if s.get("status") == "developing"),
        "ongoing": sum(1 for s in result["stories"] if s.get("status") == "ongoing"),
    }
    doc = edition_mod.build_edition(
        edition=edition_id,
        generated=generated,
        headline=result["headline"],
        top=result["top"],
        hot=result.get("hot"),
        top_world=result.get("top_world"),
        top_china=result.get("top_china"),
        headline_china=result.get("headline_china"),
        stories=result["stories"],
        links=result["links"],
        threads=result["threads"],
        data={
            **{spec.name: layer_data.get(spec.name) for spec in layers.LAYERS},
            "derived_facts": layer_data.get("derived_facts"),
            "sources_used": layer_data.get("sources_used"),
        },
        data_notes=result["data_notes"],
        stats=stats,
        model=client.model,
    )

    # 语义事实闸门：确定性检查 → 局部重写 → 删句降级，计数进 stats.gate_*
    validate.apply_fact_gate(doc, client=client, jev=post_jev)

    try:
        img_kwargs = {"jev": post_jev} if "jev" in inspect.signature(images.attach).parameters else {}
        doc["stats"].update(images.attach(doc["stories"], rss_images, out_dir, **img_kwargs))
    except Exception as exc:
        for story in doc.get("stories") or []:
            story.pop("img", None)
        log(f"配图失败：{type(exc).__name__}: {exc}（本版不放图）")

    doc["stats"]["jev_calls"] = int(doc["stats"].get("jev_calls") or 0) + int(getattr(post_jev, "calls", 0) or 0)

    warnings: list[str] = []
    errors = validate.validate_edition(doc, geo=geo, warnings=warnings)
    for warning in warnings:
        log(f"校验提醒：{warning}")
    if errors:
        for error in errors[:40]:
            log(f"校验错误：{error}")
        log(f"校验未通过（{len(errors)} 个错误），不写文件")
        return 4

    paths = edition_mod.save(out_dir, doc)
    removed = edition_mod.prune_editions(out_dir)
    if removed:
        log(f"清理旧版次 {len(removed)} 个")
    pruned_imgs = images.prune_images(out_dir)
    if pruned_imgs:
        log(f"清理孤立配图 {pruned_imgs} 个")

    regions = Counter(s["region"] for s in result["stories"])
    log("各地区事件数：" + "、".join(f"{k} {v}" for k, v in sorted(regions.items())))
    log("主线：" + "、".join(f"{t['id']}({len(t['story_ids'])})" for t in result["threads"]))
    elapsed = time.time() - started
    log(f"LLM：调用 {client.stats['calls']} 次，缓存命中 {client.stats['cache_hits']} 次，"
        f"重试 {client.stats['retries']} 次，失败 {client.stats['failures']} 次")
    log(f"摘要 edition={edition_id} 标题={len(items)} 源={news_result['feeds_ok']}/{news_result['feeds_total']} "
        f"聚类={result.get('clusters', 0)} Jev={doc['stats'].get('jev_calls', 0)} "
        f"事件={len(result['stories'])}(深度{result.get('deep_stories', 0)}) "
        f"闸门={doc['stats'].get('gate_violations', 0)}/{doc['stats'].get('gate_fixed', 0)} "
        f"配图={doc['stats'].get('img_ok', 0)} "
        f"关联={len(result['links'])} 主线={len(result['threads'])} "
        f"数据层={sum(1 for v in layer_data.values() if v is not None)}/{len(layer_data)} "
        f"总耗时={elapsed / 60:.1f}分钟 | {paths['latest']}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    errors, warnings = validate.validate_file(args.file)
    for warning in warnings:
        print(f"提醒：{warning}")
    if not errors:
        print(f"通过：{args.file}")
        return 0
    for error in errors:
        print(f"错误：{error}")
    print(f"未通过：{len(errors)} 个错误")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jworld", description="今日世界数据流水线")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="跑完整一轮，写版次 JSON")
    run.add_argument("--out", required=True, help="输出目录（写 latest.json / editions/ / index.json）")
    run.add_argument("--edition", help="手动指定版次 id（默认按北京时间 align 到 4 档）")
    run.set_defaults(func=cmd_run)

    val = sub.add_parser("validate", help="校验一份版次 JSON")
    val.add_argument("file")
    val.set_defaults(func=cmd_validate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
