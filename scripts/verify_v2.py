#!/usr/bin/env python3
"""Reusable stdlib-only verification harness for the jimmy-world v2 refactor.

Works identically on macOS and Linux (Debian 13 InstaBox) using Python 3.10+ stdlib only.
"""

from __future__ import annotations

import argparse
import ast
import functools
import gzip
import http.server
import importlib.util
import json
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

EXPECTED_EDITION_SLOTS = (8, 12, 16, 21)
MAX_INDEX_MAX = 120
DEPLOY_SHELL_SCRIPTS = (
    "deploy/publish.sh",
    "deploy/lib.sh",
    "deploy/run-remote.sh",
    "deploy/run-beta.sh",
)
REQUIRED_HTTP_PATHS = (
    "/",
    "/favicon.ico",
    "/data/latest.json",
    "/data/market-live.json",
    "/data/calendar-live.json",
    "/data/index.json",
)
LIVE_CALENDAR_TIMEOUT_S = 15.0
DEFAULT_SAMPLE_DIR = Path("/tmp/jworld-live-sample")
TEXT_SCAN_EXTS = {".html", ".css", ".js"}
GEO_ATTRS = ("data-countries-src", "data-cities-src", "data-bathy-src")


@dataclass
class CheckResult:
    section: str
    name: str
    status: str  # "PASS", "FAIL", "SKIP"
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


def _pass(section: str, name: str, detail: str, data: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(section, name, "PASS", detail, data or {})


def _fail(section: str, name: str, detail: str, data: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(section, name, "FAIL", detail, data or {})


def _skip(section: str, name: str, detail: str, data: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(section, name, "SKIP", detail, data or {})


def _parse_python(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _extract_module_constant(tree: ast.Module, name: str) -> tuple[bool, Any]:
    """Return (found, value) for a top-level literal assignment."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return True, ast.literal_eval(node.value)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == name and node.value is not None:
                return True, ast.literal_eval(node.value)
    return False, None


def _extract_layer_names(tree: ast.Module) -> tuple[bool, list[str]]:
    """Extract registered layer names from top-level LAYERS in layers/runner.py."""
    for node in tree.body:
        value = None
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "LAYERS" for t in node.targets):
                value = node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "LAYERS":
                value = node.value
        if value is None:
            continue
        if not isinstance(value, (ast.List, ast.Tuple)):
            return False, []
        names: list[str] = []
        for elt in value.elts:
            if isinstance(elt, ast.Call) and elt.args:
                arg0 = elt.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    names.append(arg0.value)
            elif isinstance(elt, (ast.Tuple, ast.List)) and elt.elts:
                arg0 = elt.elts[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    names.append(arg0.value)
        return True, names
    return False, []


def _find_pytest_cmd(repo_root: Path) -> list[str] | None:
    venv_pytest = repo_root / "pipeline" / ".venv" / "bin" / "pytest"
    if venv_pytest.is_file():
        return [str(venv_pytest)]
    exe = shutil.which("pytest")
    if exe:
        return [exe]
    try:
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            return [sys.executable, "-m", "pytest"]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _load_module_from_path(mod_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module spec from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(mod_name, None)
        raise
    return module


def check_pipeline(
    repo_root: Path,
    *,
    run_pytest: bool = False,
    live_calendar: bool = False,
    live_calendar_timeout_s: float = LIVE_CALENDAR_TIMEOUT_S,
) -> list[CheckResult]:
    section = "pipeline"
    results: list[CheckResult] = []
    jworld = repo_root / "pipeline" / "jworld"

    config_path = jworld / "config.py"
    if not config_path.is_file():
        results.append(_fail(section, "config_exists", f"missing {config_path}"))
    else:
        try:
            tree = _parse_python(config_path)
        except (OSError, SyntaxError) as exc:
            results.append(_fail(section, "config_parse", f"failed to parse config.py: {exc}"))
        else:
            found, slots = _extract_module_constant(tree, "EDITION_SLOTS")
            if not found:
                results.append(_fail(section, "edition_slots", "EDITION_SLOTS not found in config.py"))
            elif isinstance(slots, (tuple, list)) and tuple(slots) == EXPECTED_EDITION_SLOTS:
                results.append(_pass(section, "edition_slots", f"EDITION_SLOTS={tuple(slots)}", {"slots": list(slots)}))
            else:
                results.append(
                    _fail(
                        section,
                        "edition_slots",
                        f"expected {EXPECTED_EDITION_SLOTS}, got {slots!r}",
                        {"expected": list(EXPECTED_EDITION_SLOTS), "actual": slots},
                    )
                )

            found, index_max = _extract_module_constant(tree, "INDEX_MAX")
            if not found:
                results.append(_fail(section, "index_max", "INDEX_MAX not found in config.py"))
            elif isinstance(index_max, int) and not isinstance(index_max, bool) and index_max <= MAX_INDEX_MAX:
                results.append(_pass(section, "index_max", f"INDEX_MAX={index_max} (<= {MAX_INDEX_MAX})", {"index_max": index_max}))
            else:
                results.append(
                    _fail(
                        section,
                        "index_max",
                        f"expected int <= {MAX_INDEX_MAX}, got {index_max!r}",
                        {"max_allowed": MAX_INDEX_MAX, "actual": index_max},
                    )
                )

    runner_path = jworld / "layers" / "runner.py"
    if not runner_path.is_file():
        results.append(_fail(section, "layers_no_disasters", f"missing {runner_path}"))
    else:
        try:
            tree = _parse_python(runner_path)
            found, layer_names = _extract_layer_names(tree)
        except (OSError, SyntaxError) as exc:
            results.append(_fail(section, "layers_no_disasters", f"failed to parse runner.py: {exc}"))
        else:
            if not found:
                results.append(_fail(section, "layers_no_disasters", "LAYERS not found in layers/runner.py"))
            elif "disasters" in layer_names:
                results.append(
                    _fail(
                        section,
                        "layers_no_disasters",
                        "disasters is still registered in layers.LAYERS",
                        {"layers": layer_names},
                    )
                )
            else:
                results.append(
                    _pass(
                        section,
                        "layers_no_disasters",
                        f"disasters absent ({len(layer_names)} layers)",
                        {"layers": layer_names},
                    )
                )

    seo_path = jworld / "seo_pages.py"
    if seo_path.exists():
        results.append(_fail(section, "seo_pages_deleted", "pipeline/jworld/seo_pages.py still exists"))
    else:
        results.append(_pass(section, "seo_pages_deleted", "pipeline/jworld/seo_pages.py deleted"))

    images_path = jworld / "images.py"
    if not images_path.is_file():
        results.append(_fail(section, "images_prune_images", f"missing {images_path}"))
    else:
        try:
            tree = _parse_python(images_path)
        except (OSError, SyntaxError) as exc:
            results.append(_fail(section, "images_prune_images", f"failed to parse images.py: {exc}"))
        else:
            has_prune = any(
                isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "prune_images"
                for n in tree.body
            )
            if has_prune:
                results.append(_pass(section, "images_prune_images", "prune_images() found in images.py"))
            else:
                results.append(_fail(section, "images_prune_images", "prune_images() missing from images.py"))

    if run_pytest:
        cmd = _find_pytest_cmd(repo_root)
        if cmd is None:
            results.append(_fail(section, "pytest", "pytest not found (checked pipeline/.venv, PATH, python -m pytest)"))
        else:
            started = time.monotonic()
            res = subprocess.run(
                [*cmd, "-q"],
                cwd=str(repo_root / "pipeline"),
                capture_output=True,
                text=True,
                timeout=300,
            )
            elapsed = round(time.monotonic() - started, 2)
            output_lines = [line.strip() for line in (res.stdout + "\n" + res.stderr).splitlines() if line.strip()]
            tail = output_lines[-1] if output_lines else "(no output)"
            data = {"cmd": cmd, "returncode": res.returncode, "elapsed_s": elapsed, "summary": tail}
            if res.returncode == 0:
                results.append(_pass(section, "pytest", f"{tail} ({elapsed}s)", data))
            else:
                results.append(_fail(section, "pytest", f"exit {res.returncode}: {tail} ({elapsed}s)", data))

    if live_calendar:
        cal_path = jworld / "calendar_live.py"
        if not cal_path.is_file():
            results.append(_fail(section, "live_calendar", f"missing {cal_path}"))
        else:
            started = time.monotonic()
            try:
                mod = _load_module_from_path("_jworld_verify_calendar_live", cal_path)
                out = mod.build()
                elapsed = time.monotonic() - started
                if not (isinstance(out, tuple) and len(out) == 2):
                    results.append(_fail(section, "live_calendar", f"build() returned {type(out).__name__}, expected (doc, sleep)"))
                else:
                    doc, sleep_s = out
                    problems: list[str] = []
                    if elapsed >= live_calendar_timeout_s:
                        problems.append(f"elapsed {elapsed:.2f}s >= {live_calendar_timeout_s:.1f}s")
                    if not isinstance(doc, dict):
                        problems.append(f"doc is {type(doc).__name__}, expected dict")
                    else:
                        if doc.get("schema") != 1:
                            problems.append(f"schema={doc.get('schema')!r}, expected 1")
                        for key in ("economic", "earnings"):
                            val = doc.get(key)
                            if not isinstance(val, list):
                                problems.append(f"{key} is {type(val).__name__}, expected list")
                            elif not all(isinstance(item, dict) for item in val):
                                problems.append(f"{key} contains non-dict entries")
                    data = {
                        "elapsed_s": round(elapsed, 2),
                        "sleep_s": sleep_s,
                        "schema": doc.get("schema") if isinstance(doc, dict) else None,
                        "economic_count": len(doc["economic"]) if isinstance(doc, dict) and isinstance(doc.get("economic"), list) else None,
                        "earnings_count": len(doc["earnings"]) if isinstance(doc, dict) and isinstance(doc.get("earnings"), list) else None,
                        "sources": doc.get("sources") if isinstance(doc, dict) else None,
                    }
                    if problems:
                        results.append(_fail(section, "live_calendar", "; ".join(problems), data))
                    else:
                        results.append(
                            _pass(
                                section,
                                "live_calendar",
                                f"schema=1 economic={data['economic_count']} earnings={data['earnings_count']} ({elapsed:.2f}s)",
                                data,
                            )
                        )
            except Exception as exc:  # noqa: BLE001
                elapsed = time.monotonic() - started
                results.append(
                    _fail(
                        section,
                        "live_calendar",
                        f"{type(exc).__name__}: {exc} ({elapsed:.2f}s)",
                        {"elapsed_s": round(elapsed, 2)},
                    )
                )
            finally:
                sys.modules.pop("_jworld_verify_calendar_live", None)

    return results


def _strip_caddy_comments(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        lines.append(line)
    return "\n".join(lines)


def _caddy_blocks_world_sync(active_text: str) -> bool:
    """Return True if active Caddy config matches world-sync and rejects it."""
    if "world-sync" not in active_text:
        return False
    lines = active_text.splitlines()
    for i, line in enumerate(lines):
        if "world-sync" not in line:
            continue
        if re.search(r"\b(respond\b.*\b(403|404|410|451)\b|abort\b)", line):
            return True
        matcher = re.match(r"^\s*(@[\w-]+)\b", line)
        if matcher:
            name = re.escape(matcher.group(1))
            window = "\n".join(lines[i : i + 12])
            if re.search(rf"\b(?:handle|respond|abort)\s+{name}\b", window) and re.search(
                r"\b(respond\b.*\b(403|404|410|451)\b|abort\b)", window
            ):
                return True
            if re.search(rf"\b(?:handle|route)\s+{name}\b", active_text):
                for m in re.finditer(rf"\b(?:handle|route)\s+{name}\s*\{{([^}}]*)\}}", active_text, re.S):
                    if re.search(r"\b(respond\b.*\b(403|404|410|451)\b|abort\b)", m.group(1)):
                        return True
        else:
            window = "\n".join(lines[max(0, i - 1) : i + 6])
            if re.search(r"\b(respond\b.*\b(403|404|410|451)\b|abort\b)", window):
                return True
    return False


def _caddy_has_healthz(active_text: str) -> bool:
    return bool(
        re.search(r"path\s+/healthz\b", active_text)
        and re.search(r"\brespond\b.*\b200\b", active_text)
    )


def _caddy_has_immutable_assets(active_text: str) -> bool:
    has_matcher = bool(re.search(r"path\s+/assets/\*", active_text))
    has_immutable = bool(
        re.search(r"Cache-Control\s+\"[^\"]*immutable[^\"]*\"", active_text)
        or re.search(r"@immutable\b.*Cache-Control\s+\"[^\"]*immutable", active_text)
    )
    return has_matcher and has_immutable


def check_deploy(repo_root: Path) -> list[CheckResult]:
    section = "deploy"
    results: list[CheckResult] = []

    for rel in DEPLOY_SHELL_SCRIPTS:
        path = repo_root / rel
        name = f"bash_n:{Path(rel).name}"
        if not path.is_file():
            results.append(_fail(section, name, f"missing {rel}"))
            continue
        res = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            results.append(_pass(section, name, f"{rel} syntax ok"))
        else:
            err = (res.stderr or res.stdout).strip().splitlines()
            results.append(_fail(section, name, err[0] if err else f"bash -n exit {res.returncode}"))

    plist_path = repo_root / "deploy" / "com.jimmy.jimmy-world.plist"
    if not plist_path.is_file():
        results.append(_fail(section, "plist_intervals", f"missing {plist_path}"))
    else:
        try:
            plist = plistlib.loads(plist_path.read_bytes())
        except Exception as exc:  # noqa: BLE001
            results.append(_fail(section, "plist_intervals", f"plistlib parse error: {exc}"))
        else:
            raw_intervals = plist.get("StartCalendarInterval")
            if isinstance(raw_intervals, dict):
                intervals = [raw_intervals]
            elif isinstance(raw_intervals, list):
                intervals = raw_intervals
            else:
                intervals = []
            hours = [
                item.get("Hour")
                for item in intervals
                if isinstance(item, dict)
            ]
            valid_ints = all(isinstance(h, int) and not isinstance(h, bool) for h in hours)
            if valid_ints and len(hours) == 4 and tuple(sorted(hours)) == EXPECTED_EDITION_SLOTS:
                results.append(
                    _pass(
                        section,
                        "plist_intervals",
                        f"4 StartCalendarInterval hours: {tuple(hours)}",
                        {"hours": hours},
                    )
                )
            else:
                results.append(
                    _fail(
                        section,
                        "plist_intervals",
                        f"expected 4 hours {EXPECTED_EDITION_SLOTS}, got {hours!r}",
                        {"expected": list(EXPECTED_EDITION_SLOTS), "actual": hours},
                    )
                )

    caddy_path = repo_root / "deploy" / "world.caddy"
    if not caddy_path.is_file():
        results.append(_fail(section, "caddy_exists", f"missing {caddy_path}"))
        return results

    active_text = _strip_caddy_comments(caddy_path.read_text(encoding="utf-8"))

    if _caddy_blocks_world_sync(active_text):
        results.append(_pass(section, "caddy_block_world_sync", "world-sync is explicitly blocked"))
    else:
        results.append(_fail(section, "caddy_block_world_sync", "world-sync is not blocked in deploy/world.caddy"))

    if "/data/shipping" in active_text:
        results.append(_fail(section, "caddy_no_shipping_seo", "/data/shipping SEO handler still present"))
    else:
        results.append(_pass(section, "caddy_no_shipping_seo", "/data/shipping SEO handler removed"))

    if _caddy_has_healthz(active_text):
        results.append(_pass(section, "caddy_healthz", "/healthz respond 200 present"))
    else:
        results.append(_fail(section, "caddy_healthz", "/healthz handler missing"))

    if _caddy_has_immutable_assets(active_text):
        results.append(_pass(section, "caddy_assets_immutable", "/assets/* immutable Cache-Control present"))
    else:
        results.append(_fail(section, "caddy_assets_immutable", "/assets/* immutable Cache-Control missing"))

    rate_limit_hits = [
        line.strip()
        for line in active_text.splitlines()
        if re.search(r"\brate_limit\b", line)
    ]
    if rate_limit_hits:
        results.append(
            _fail(
                section,
                "caddy_no_rate_limit",
                f"unbundled rate_limit directive found ({len(rate_limit_hits)} hit(s))",
                {"hits": rate_limit_hits},
            )
        )
    else:
        results.append(_pass(section, "caddy_no_rate_limit", "no unbundled rate_limit directives"))

    return results


class _IndexHTMLParser(HTMLParser):
    """Extract asset refs, geo data attrs, and analytics script tags from index.html."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.geo_srcs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        row = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "html":
            for attr in GEO_ATTRS:
                if row.get(attr):
                    self.geo_srcs.append(row[attr])
        elif t == "script":
            self.scripts.append(row)
        elif t == "link":
            self.links.append(row)


def _is_local_ref(ref: str) -> bool:
    ref = (ref or "").strip()
    if not ref:
        return False
    lower = ref.lower()
    if lower.startswith(("http://", "https://", "//", "data:", "mailto:", "javascript:", "#")):
        return False
    return True


def _normalize_url_path(ref: str) -> str:
    parsed = urllib.parse.urlsplit(ref.strip())
    path = parsed.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    return path


def _url_to_local_file(out_dir: Path, url_path: str) -> Path | None:
    rel = url_path.lstrip("/")
    if not rel:
        return out_dir / "index.html"
    candidate = (out_dir / rel).resolve()
    try:
        candidate.relative_to(out_dir.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _brotli_size(raw: bytes, sidecar_br: Path, has_br: bool) -> int | None:
    if sidecar_br.is_file():
        return sidecar_br.stat().st_size
    if not has_br:
        return None
    try:
        res = subprocess.run(["brotli", "-q", "11", "-c"], input=raw, capture_output=True, timeout=30)
        if res.returncode == 0 and res.stdout:
            return len(res.stdout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def _gzip_size(raw: bytes, sidecar_gz: Path) -> int:
    if sidecar_gz.is_file():
        return sidecar_gz.stat().st_size
    return len(gzip.compress(raw, compresslevel=9, mtime=0))


def _measure_initial_payload(out_dir: Path, parsed: _IndexHTMLParser) -> dict[str, Any]:
    buckets: dict[str, set[Path]] = {"html": set(), "js": set(), "css": set(), "geo": set()}
    index_file = (out_dir / "index.html").resolve()
    if index_file.is_file():
        buckets["html"].add(index_file)

    for s in parsed.scripts:
        src = s.get("src", "")
        if _is_local_ref(src):
            fp = _url_to_local_file(out_dir, _normalize_url_path(src))
            if fp:
                buckets["js"].add(fp)

    for link in parsed.links:
        href = link.get("href", "")
        rel = link.get("rel", "").lower().split()
        if not _is_local_ref(href):
            continue
        fp = _url_to_local_file(out_dir, _normalize_url_path(href))
        if not fp:
            continue
        if "stylesheet" in rel:
            buckets["css"].add(fp)
        elif "modulepreload" in rel or (link.get("as", "").lower() == "script"):
            buckets["js"].add(fp)
        elif "preload" in rel and fp.suffix == ".json" and "latest" not in fp.name:
            buckets["geo"].add(fp)

    for ref in parsed.geo_srcs:
        if _is_local_ref(ref):
            fp = _url_to_local_file(out_dir, _normalize_url_path(ref))
            if fp:
                buckets["geo"].add(fp)

    has_br = shutil.which("brotli") is not None
    file_sizes: dict[Path, tuple[int, int, int | None]] = {}
    all_files = set().union(*buckets.values()) if buckets else set()
    for fp in sorted(all_files):
        raw = fp.read_bytes()
        gz = _gzip_size(raw, fp.with_name(fp.name + ".gz"))
        br = _brotli_size(raw, fp.with_name(fp.name + ".br"), has_br)
        file_sizes[fp] = (len(raw), gz, br)

    breakdown: dict[str, dict[str, Any]] = {}
    for cat, files in buckets.items():
        raw_sum = sum(file_sizes[f][0] for f in files)
        gz_sum = sum(file_sizes[f][1] for f in files)
        br_vals = [file_sizes[f][2] for f in files]
        br_sum = sum(v for v in br_vals if v is not None) if files and all(v is not None for v in br_vals) else None
        breakdown[cat] = {
            "files": [f.relative_to(out_dir.resolve()).as_posix() for f in sorted(files)],
            "raw_bytes": raw_sum,
            "gzip_bytes": gz_sum,
            "brotli_bytes": br_sum,
        }

    total_raw = sum(v[0] for v in file_sizes.values())
    total_gz = sum(v[1] for v in file_sizes.values())
    all_br = [v[2] for v in file_sizes.values()]
    total_br = sum(v for v in all_br if v is not None) if file_sizes and all(v is not None for v in all_br) else None
    return {
        "total": {"raw_bytes": total_raw, "gzip_bytes": total_gz, "brotli_bytes": total_br},
        "breakdown": breakdown,
    }


def _scan_text_hits(out_dir: Path, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for fp in sorted(out_dir.rglob("*")):
        if not fp.is_file() or fp.suffix.lower() not in TEXT_SCAN_EXTS:
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        matches = pattern.findall(text)
        if matches:
            hits.append({"file": fp.relative_to(out_dir).as_posix(), "count": len(matches)})
    return hits


def _has_umami_script(parsed: _IndexHTMLParser) -> tuple[bool, str]:
    for s in parsed.scripts:
        src = s.get("src", "")
        website_id = s.get("data-website-id", "")
        if website_id and ("analytics" in src.lower() or "umami" in src.lower()):
            return True, src
    return False, ""


def _collect_http_assets(parsed: _IndexHTMLParser) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()

    def add(ref: str) -> None:
        if not _is_local_ref(ref):
            return
        norm = _normalize_url_path(ref)
        if norm not in seen:
            seen.add(norm)
            paths.append(norm)

    for s in parsed.scripts:
        add(s.get("src", ""))
    for link in parsed.links:
        rel = link.get("rel", "").lower().split()
        if any(r in rel for r in ("stylesheet", "modulepreload", "preload", "icon", "apple-touch-icon")):
            add(link.get("href", ""))
    for ref in parsed.geo_srcs:
        add(ref)
    return paths


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _verify_http_server(out_dir: Path, sample_dir: Path, asset_paths: list[str]) -> tuple[bool, str, dict[str, Any]]:
    if not sample_dir.is_dir():
        return False, f"sample dir missing: {sample_dir}", {"sample_dir": str(sample_dir)}

    sample_files = sorted(sample_dir.glob("*.json"))
    if not sample_files:
        return False, f"no *.json files in {sample_dir}", {"sample_dir": str(sample_dir)}

    data_dir = out_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for src in sample_files:
        shutil.copy2(src, data_dir / src.name)
        copied.append(src.name)

    targets: list[str] = []
    for p in (*REQUIRED_HTTP_PATHS, *asset_paths):
        if p not in targets:
            targets.append(p)

    handler = functools.partial(_QuietHandler, directory=str(out_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    statuses: dict[str, int] = {}
    failures: list[str] = []
    try:
        for path in targets:
            url = f"http://127.0.0.1:{port}{path}"
            try:
                with urllib.request.urlopen(url, timeout=5) as resp:
                    code = int(resp.status)
                    resp.read(1)
            except urllib.error.HTTPError as exc:
                code = int(exc.code)
            except Exception as exc:  # noqa: BLE001
                statuses[path] = 0
                failures.append(f"{path}: {type(exc).__name__}")
                continue
            statuses[path] = code
            if code != 200:
                failures.append(f"{path}: HTTP {code}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    data = {"copied_json": copied, "checked_count": len(targets), "failures": failures, "statuses": statuses}
    if failures:
        return False, f"{len(failures)}/{len(targets)} failed: " + ", ".join(failures[:5]), data
    return True, f"{len(targets)}/{len(targets)} returned HTTP 200", data


def _fmt_kb(num: int | None) -> str:
    if num is None:
        return "n/a"
    return f"{num / 1024:.1f} KiB"


def check_web(
    repo_root: Path,
    *,
    sample_dir: Path = DEFAULT_SAMPLE_DIR,
    serve: bool = False,
    no_bundle: bool = False,
) -> list[CheckResult]:
    section = "web"
    results: list[CheckResult] = []

    build_script = repo_root / "deploy" / "build_web.py"
    web_src = repo_root / "web"
    if not build_script.is_file() or not web_src.is_dir():
        return [_fail(section, "build_web", f"missing {build_script} or {web_src}")]

    with tempfile.TemporaryDirectory(prefix="jworld-verify-web-") as tmp:
        out_dir = Path(tmp)
        cmd = [sys.executable, str(build_script), "--src", str(web_src), "--out", str(out_dir)]
        if no_bundle:
            cmd.append("--no-bundle")
        res = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=180)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip().splitlines()
            return [
                _fail(
                    section,
                    "build_web",
                    f"build_web.py exit {res.returncode}: {err[-1] if err else '(no output)'}",
                    {"stderr": res.stderr[-1000:]},
                )
            ]

        index_path = out_dir / "index.html"
        favicon_path = out_dir / "favicon.ico"
        first_line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else "ok"
        results.append(_pass(section, "build_web", first_line))

        if index_path.is_file() and index_path.stat().st_size > 0:
            results.append(_pass(section, "index_exists", f"index.html ({index_path.stat().st_size} B)"))
        else:
            results.append(_fail(section, "index_exists", "built index.html missing or empty"))
            return results

        if favicon_path.is_file() and favicon_path.stat().st_size > 0:
            results.append(_pass(section, "favicon_exists", f"favicon.ico ({favicon_path.stat().st_size} B)"))
        else:
            results.append(_fail(section, "favicon_exists", "built favicon.ico missing or empty"))

        parsed = _IndexHTMLParser()
        parsed.feed(index_path.read_text(encoding="utf-8", errors="replace"))

        payload = _measure_initial_payload(out_dir, parsed)
        tot = payload["total"]
        parts = [
            f"raw={_fmt_kb(tot['raw_bytes'])}",
            f"gz={_fmt_kb(tot['gzip_bytes'])}",
            f"br={_fmt_kb(tot['brotli_bytes'])}",
        ]
        cats = []
        for cat in ("html", "js", "css", "geo"):
            c = payload["breakdown"][cat]
            cats.append(f"{cat}={_fmt_kb(c['raw_bytes'])}")
        results.append(_pass(section, "payload_size", f"total {' '.join(parts)} ({', '.join(cats)})", payload))

        xmas_hits = _scan_text_hits(out_dir, re.compile(r"xmas", re.I))
        if xmas_hits:
            summary = ", ".join(f"{h['file']}({h['count']})" for h in xmas_hits[:5])
            results.append(_fail(section, "no_xmas", f"xmas refs found in {len(xmas_hits)} file(s): {summary}", {"hits": xmas_hits}))
        else:
            results.append(_pass(section, "no_xmas", "no xmas references in built HTML/CSS/JS"))

        has_umami, umami_src = _has_umami_script(parsed)
        if has_umami:
            results.append(_pass(section, "umami_present", f"analytics tag present: {umami_src}", {"src": umami_src}))
        else:
            results.append(_fail(section, "umami_present", "Umami analytics <script data-website-id=...> missing"))

        disasters_hits = _scan_text_hits(out_dir, re.compile(r"\bdisasters\b"))
        if disasters_hits:
            summary = ", ".join(f"{h['file']}({h['count']})" for h in disasters_hits[:5])
            results.append(
                _fail(
                    section,
                    "no_disasters",
                    f"disasters refs found in {len(disasters_hits)} file(s): {summary}",
                    {"hits": disasters_hits},
                )
            )
        else:
            results.append(_pass(section, "no_disasters", "no disasters references in built HTML/CSS/JS"))

        if serve:
            assets = _collect_http_assets(parsed)
            ok, detail, data = _verify_http_server(out_dir, sample_dir, assets)
            results.append(_pass(section, "http_smoke", detail, data) if ok else _fail(section, "http_smoke", detail, data))

    return results


def build_report(results: list[CheckResult]) -> dict[str, Any]:
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    return {
        "ok": counts["FAIL"] == 0,
        "summary": counts,
        "checks": [asdict(r) for r in results],
    }


def format_table(results: list[CheckResult]) -> str:
    if not results:
        return "No checks executed."
    sec_w = max(len("SECTION"), *(len(r.section) for r in results))
    name_w = max(len("CHECK"), *(len(r.name) for r in results))
    stat_w = 6
    lines = [
        f"{'SECTION':<{sec_w}}  {'CHECK':<{name_w}}  {'STATUS':<{stat_w}}  DETAIL",
        f"{'-' * sec_w}  {'-' * name_w}  {'-' * stat_w}  {'-' * 40}",
    ]
    for r in results:
        lines.append(f"{r.section:<{sec_w}}  {r.name:<{name_w}}  {r.status:<{stat_w}}  {r.detail}")
    counts = build_report(results)["summary"]
    lines.append("")
    lines.append(f"Summary: {counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(
        description="Verify jimmy-world v2 refactor invariants across pipeline, deploy, and web.",
    )
    ap.add_argument("--repo-root", type=Path, default=default_root, help="Repository root path")
    ap.add_argument("--check-pipeline", action="store_true", help="Run pipeline static checks")
    ap.add_argument("--run-pytest", action="store_true", help="Run pipeline pytest suite (with --check-pipeline)")
    ap.add_argument("--live-calendar", action="store_true", help="Run live calendar_live.build() timing & schema check")
    ap.add_argument("--check-deploy", action="store_true", help="Run deploy script, plist, and Caddy checks")
    ap.add_argument("--check-web", action="store_true", help="Build web bundle and run static/payload checks")
    ap.add_argument("--sample-dir", type=Path, default=DEFAULT_SAMPLE_DIR, help=f"Sample JSON directory (default: {DEFAULT_SAMPLE_DIR})")
    ap.add_argument("--serve", action="store_true", help="Serve built web + sample JSON locally and verify HTTP 200")
    ap.add_argument("--no-bundle", action="store_true", help="Pass --no-bundle to deploy/build_web.py")
    ap.add_argument("--all", action="store_true", help="Run all three check groups (default when none specified)")
    ap.add_argument("--json", action="store_true", help="Print JSON report only to stdout")
    ap.add_argument("--format", choices=("table", "json", "both"), default="table", help="Output format")
    ap.add_argument("--json-out", type=Path, default=None, help="Write JSON report to this file path")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = args.repo_root.resolve()

    run_pipeline = args.check_pipeline or args.run_pytest or args.live_calendar
    run_deploy = args.check_deploy
    run_web = args.check_web or args.serve

    if args.all or not (run_pipeline or run_deploy or run_web):
        run_pipeline = True
        run_deploy = True
        run_web = True

    results: list[CheckResult] = []
    if run_pipeline:
        results.extend(
            check_pipeline(
                repo_root,
                run_pytest=args.run_pytest,
                live_calendar=args.live_calendar,
            )
        )
    if run_deploy:
        results.extend(check_deploy(repo_root))
    if run_web:
        results.extend(
            check_web(
                repo_root,
                sample_dir=args.sample_dir,
                serve=args.serve,
                no_bundle=args.no_bundle,
            )
        )

    report = build_report(results)
    json_text = json.dumps(report, ensure_ascii=False, indent=2)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json_text + "\n", encoding="utf-8")

    fmt = "json" if args.json else args.format
    if fmt == "json":
        print(json_text)
    elif fmt == "both":
        print(format_table(results))
        print()
        print(json_text)
    else:
        print(format_table(results))

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
