"""路径、模型、并发、超时等配置；全部可用环境变量覆盖。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
PIPELINE_DIR = PKG_DIR.parent
REPO_DIR = PIPELINE_DIR.parent

FEEDS_PATH = Path(os.environ.get("JW_FEEDS", str(PIPELINE_DIR / "feeds.json")))
COUNTRIES_PATH = Path(
    os.environ.get("JW_COUNTRIES", str(REPO_DIR / "web" / "data" / "countries.json"))
)
CACHE_DIR = Path(os.environ.get("JW_CACHE", str(PIPELINE_DIR / ".cache" / "llm")))
JEV_CACHE_DIR = Path(os.environ.get("JW_JEV_CACHE", str(PIPELINE_DIR / ".cache" / "jev")))
CARD_CACHE_DIR = Path(os.environ.get("JW_CARD_CACHE", str(PIPELINE_DIR / ".cache" / "cards")))
CACHE_TTL_DAYS = float(os.environ.get("JW_CACHE_TTL_DAYS", "7"))  # 缓存文件保留天数，过期自动清理
CARD_CACHE_TTL_HOURS = float(os.environ.get("JW_CARD_CACHE_HOURS", "18"))  # C 步快讯卡片缓存
CARD_CACHE_DEEP_TTL_HOURS = float(os.environ.get("JW_CARD_CACHE_DEEP_HOURS", "6"))  # deep 卡片市场解读更新更快

OPENROUTER_API_KEY_ENV = "OPENROUTER_API_KEY"
JEV_BASE_URL = os.environ.get("JW_JEV_BASE", "https://openrouter.ai/api/alpha/decisions")
JEV_MODEL = os.environ.get("JW_JEV_MODEL", "typesafe/jev-1.14")
JEV_CONCURRENCY = int(os.environ.get("JW_JEV_CONCURRENCY", "10"))
JEV_TIMEOUT = float(os.environ.get("JW_JEV_TIMEOUT", "30"))
JEV_MERGE_CAP = int(os.environ.get("JW_JEV_MERGE_CAP", "100"))  # 聚类灰区仲裁上限
JEV_SCORE_POOL = int(os.environ.get("JW_JEV_SCORE_POOL", "260"))  # 送 Jev 打分的候选簇池
JEV_DEDUP_CAP = int(os.environ.get("JW_JEV_DEDUP_CAP", "60"))  # C 步后语义去重仲裁上限
JEV_PAIR_CAP = int(os.environ.get("JW_JEV_PAIR_CAP", "18"))  # Top 10 成对校准的最大对数
JEV_LENS = os.environ.get("JW_JEV_LENS", "global").strip().lower()  # investor = 中国投资者视角（正式站与灰度运行脚本开启）；china = 中国大陆普通读者视角
EMBED_MODEL = os.environ.get("JW_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

OPENCODE_DEFAULT_BASE = "https://opencode.ai/zen/go/v1"
OPENCODE_MODEL = "deepseek-v4.1-flash"  # 直连不带 opencode-go/ 前缀
MAGPIE_BASE_URL = "http://100.75.5.101:3425/v1/chat/completions"
MAGPIE_MODEL = "opencode-go/deepseek-v4.1-flash"


def _normalize_llm_base(base: str) -> str:
    """OPENCODE_BASE_URL 允许只给到 /v1，自动补 /chat/completions。"""
    base = (base or "").strip().rstrip("/")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def resolve_llm_target() -> dict:
    """选 LLM 端点：默认直连 OpenCode Go，缺 OPENCODE_API_KEY 时回退 Magpie。

    JW_LLM_PROVIDER=magpie/opencode 可强制指定；JW_LLM_BASE、JW_MODEL 最高优先级覆盖。
    返回 {provider, base_url, model, api_key_env}；两边都没 key 抛 SystemExit。
    """
    provider = (os.environ.get("JW_LLM_PROVIDER") or "").strip().lower()
    opencode_key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    magpie_key = (os.environ.get("MAGPIE_API_KEY") or "").strip()
    base_override = (os.environ.get("JW_LLM_BASE") or "").strip()
    model_override = (os.environ.get("JW_MODEL") or "").strip()

    if provider == "magpie" or (provider != "opencode" and not opencode_key and magpie_key):
        if not magpie_key:
            raise SystemExit("JW_LLM_PROVIDER=magpie 但缺少环境变量 MAGPIE_API_KEY")
        return {
            "provider": "magpie",
            "base_url": base_override or MAGPIE_BASE_URL,
            "model": model_override or MAGPIE_MODEL,
            "api_key_env": "MAGPIE_API_KEY",
        }
    if provider == "opencode" and not opencode_key:
        raise SystemExit("JW_LLM_PROVIDER=opencode 但缺少环境变量 OPENCODE_API_KEY")
    if not opencode_key:
        raise SystemExit(
            "缺少环境变量 OPENCODE_API_KEY（OpenCode Go 直连 key）；"
            "也可设置 MAGPIE_API_KEY 回退 Magpie 网关"
        )
    return {
        "provider": "opencode",
        "base_url": base_override
        or _normalize_llm_base(os.environ.get("OPENCODE_BASE_URL") or OPENCODE_DEFAULT_BASE),
        "model": model_override or OPENCODE_MODEL,
        "api_key_env": "OPENCODE_API_KEY",
    }


MODEL = os.environ.get("JW_MODEL", OPENCODE_MODEL)
LLM_BASE_URL = os.environ.get(
    "JW_LLM_BASE", _normalize_llm_base(os.environ.get("OPENCODE_BASE_URL") or OPENCODE_DEFAULT_BASE)
)
API_KEY_ENV = "OPENCODE_API_KEY"

# 这个模型先思考，max_tokens 给小了正文会是空的。
MAX_TOKENS = int(os.environ.get("JW_MAX_TOKENS", "32000"))
LLM_CONCURRENCY = int(os.environ.get("JW_CONCURRENCY", "4"))
LLM_TIMEOUT = float(os.environ.get("JW_LLM_TIMEOUT", "300"))
LLM_BACKOFF = (10, 30, 60, 120)  # 429/5xx/连接失败/空正文的等待秒数

PANEL_BASE_URL = os.environ.get("JW_PANEL_BASE", "https://panel.kangupiao.cn")
PANEL_TIMEOUT = float(os.environ.get("JW_PANEL_TIMEOUT", "15"))

NEWS_HOURS = int(os.environ.get("JW_NEWS_HOURS", "24"))
WORLD_FEED_GRACE_HOURS = float(os.environ.get("JW_WORLD_FEED_GRACE_HOURS", "2"))  # world-feed 时间窗 = NEWS_HOURS + 缓冲
NEWS_TIMEOUT = float(os.environ.get("JW_NEWS_TIMEOUT", "20"))
NEWS_WORKERS = int(os.environ.get("JW_NEWS_WORKERS", "24"))

BATCH_C = int(os.environ.get("JW_BATCH_C", "8"))  # C 步每批事件数（快讯）
BATCH_C_DEEP = int(os.environ.get("JW_BATCH_C_DEEP", "4"))  # C 步深度要闻单独成批，批更小
MIN_SPLIT = 14  # 拆批到这么小还失败就跳过
STORY_MIN = 24
STORY_MAX = 36
DEEP_STORIES = int(os.environ.get("JW_DEEP_STORIES", "10"))
# 五件大事的国内大事保底席：本站读者是国内家庭，前五一件国内（iso3=CHN）事件都没有、而最强国内事件重要度 ≥ 此值时，替换第五名
DOMESTIC_SLOT_MIN = float(os.environ.get("JW_DOMESTIC_SLOT_MIN", "75"))
THREAD_LEAD_IMP_GAP = float(os.environ.get("JW_THREAD_LEAD_IMP_GAP", "5"))  # 同主线重要度领先 ≥ 此值的事件直接当代表

INDEX_MAX = 210  # index.json 最多保留版次（30 天 × 每天 7 版）
RETENTION_DAYS = 45  # editions/ 保留天数
HISTORY_MAX = 6  # 主线 history 最多条数

BEIJING = timezone(timedelta(hours=8))
EDITION_SLOTS = (0, 6, 9, 12, 15, 18, 21)  # 每天 7 个版次档位（北京时间小时）
REGIONS = ("asia", "europe", "mideast", "africa", "americas", "oceania", "global")
CATS = ("conflict", "politics", "economy", "tech", "disaster", "society", "science")
LINK_KINDS = ("cause", "same_thread", "market", "response")


def api_key() -> str:
    """优先 OPENCODE_API_KEY（直连），回退 MAGPIE_API_KEY（网关）。"""
    key = os.environ.get("OPENCODE_API_KEY", "").strip() or os.environ.get(
        "MAGPIE_API_KEY", ""
    ).strip()
    if not key:
        raise SystemExit(
            f"缺少环境变量 {API_KEY_ENV}（OpenCode Go 直连）或 MAGPIE_API_KEY（Magpie 网关回退）"
        )
    return key


def edition_id(now: datetime | None = None) -> str:
    """北京时间当前小时向下对齐到最近的 EDITION_SLOTS 档位，输出 YYYY-MM-DD-HH。"""
    now = (now or datetime.now(timezone.utc)).astimezone(BEIJING)
    slot = max((s for s in EDITION_SLOTS if s <= now.hour), default=EDITION_SLOTS[0])
    return f"{now.date().isoformat()}-{slot:02d}"


def edition_kind(edition: str | None) -> str:
    """版次 id → "am"/"pm"：兼容 -am/-pm 旧格式与 -HH 新格式（HH < 12 为 am）。"""
    suffix = str(edition or "").rsplit("-", 1)[-1].lower()
    if suffix in ("am", "pm"):
        return suffix
    try:
        return "am" if int(suffix) < 12 else "pm"
    except ValueError:
        return "am"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def edition_date(edition: str) -> str | None:
    """从版次 id 取日期部分。"""
    try:
        return datetime.strptime(edition[:10], "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return None
