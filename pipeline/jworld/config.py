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

OPENROUTER_API_KEY_ENV = "OPENROUTER_API_KEY"
JEV_BASE_URL = os.environ.get("JW_JEV_BASE", "https://openrouter.ai/api/alpha/decisions")
JEV_MODEL = os.environ.get("JW_JEV_MODEL", "typesafe/jev-1.14")
JEV_CONCURRENCY = int(os.environ.get("JW_JEV_CONCURRENCY", "10"))
JEV_TIMEOUT = float(os.environ.get("JW_JEV_TIMEOUT", "30"))
JEV_MERGE_CAP = int(os.environ.get("JW_JEV_MERGE_CAP", "100"))  # 聚类灰区仲裁上限
JEV_SCORE_POOL = int(os.environ.get("JW_JEV_SCORE_POOL", "260"))  # 送 Jev 打分的候选簇池
JEV_DEDUP_CAP = int(os.environ.get("JW_JEV_DEDUP_CAP", "30"))  # C 步后语义去重仲裁上限
JEV_PAIR_CAP = int(os.environ.get("JW_JEV_PAIR_CAP", "18"))  # Top 10 成对校准的最大对数
EMBED_MODEL = os.environ.get("JW_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

MODEL = os.environ.get("JW_MODEL", "opencode-go/deepseek-v4.1-flash")
LLM_BASE_URL = os.environ.get(
    "JW_LLM_BASE", "http://100.75.5.101:3425/v1/chat/completions"
)
API_KEY_ENV = "MAGPIE_API_KEY"

# 这个模型先思考，max_tokens 给小了正文会是空的。
MAX_TOKENS = int(os.environ.get("JW_MAX_TOKENS", "32000"))
LLM_CONCURRENCY = int(os.environ.get("JW_CONCURRENCY", "4"))
LLM_TIMEOUT = float(os.environ.get("JW_LLM_TIMEOUT", "300"))
LLM_BACKOFF = (10, 30, 60, 120)  # 429/5xx/连接失败/空正文的等待秒数

NEWS_HOURS = int(os.environ.get("JW_NEWS_HOURS", "24"))
NEWS_TIMEOUT = float(os.environ.get("JW_NEWS_TIMEOUT", "20"))
NEWS_WORKERS = int(os.environ.get("JW_NEWS_WORKERS", "24"))

BATCH_A = int(os.environ.get("JW_BATCH_A", "110"))  # A 步每批标题数
BATCH_C = int(os.environ.get("JW_BATCH_C", "8"))  # C 步每批事件数
MIN_SPLIT = 14  # 拆批到这么小还失败就跳过
CANDIDATE_CAP = 600  # B 步候选上限
STORY_MIN = 24
STORY_MAX = 36
DEEP_STORIES = int(os.environ.get("JW_DEEP_STORIES", "10"))

INDEX_MAX = 60  # index.json 最多保留版次
RETENTION_DAYS = 45  # editions/ 保留天数
HISTORY_MAX = 6  # 主线 history 最多条数

BEIJING = timezone(timedelta(hours=8))
REGIONS = ("asia", "europe", "mideast", "africa", "americas", "oceania", "global")
CATS = ("conflict", "politics", "economy", "tech", "disaster", "society", "science")
LINK_KINDS = ("cause", "same_thread", "market", "response")


def api_key() -> str:
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        raise SystemExit(f"缺少环境变量 {API_KEY_ENV}（Magpie 的 key）")
    return key


def edition_id(now: datetime | None = None) -> str:
    """北京时间日期 + am（12 点前）/ pm。"""
    now = (now or datetime.now(timezone.utc)).astimezone(BEIJING)
    return f"{now.date().isoformat()}-{'am' if now.hour < 12 else 'pm'}"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def edition_date(edition: str) -> str | None:
    """从版次 id 取日期部分。"""
    try:
        return datetime.strptime(edition[:10], "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return None
