"""Unit tests for scripts/verify_v2.py (stdlib-only v2 verification harness)."""

from __future__ import annotations

import ast
import importlib.util
import json
import plistlib
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "verify_v2.py"


def _load_verify_mod():
    spec = importlib.util.spec_from_file_location("verify_v2_test_mod", str(SCRIPT_PATH))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


v2 = _load_verify_mod()


def _results_by_name(results):
    return {r.name: r for r in results}


def _write_file(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def _make_passing_pipeline(root: Path) -> None:
    _write_file(
        root / "pipeline" / "jworld" / "config.py",
        "INDEX_MAX = 120\nEDITION_SLOTS = (8, 12, 16, 21)\n",
    )
    _write_file(
        root / "pipeline" / "jworld" / "layers" / "runner.py",
        "LAYERS = [\n"
        "    LayerSpec('quakes', quakes, 'list'),\n"
        "    LayerSpec('chokepoints', chokepoints, 'list'),\n"
        "]\n",
    )
    _write_file(
        root / "pipeline" / "jworld" / "images.py",
        "def prune_images(out_dir):\n    return 0\n",
    )


def _make_passing_deploy(root: Path) -> None:
    for rel in v2.DEPLOY_SHELL_SCRIPTS:
        _write_file(root / rel, "#!/usr/bin/env bash\nset -euo pipefail\necho ok\n")
    plist_data = {
        "Label": "com.jimmy.jimmy-world",
        "StartCalendarInterval": [{"Hour": h, "Minute": 0} for h in (8, 12, 16, 21)],
    }
    _write_file(root / "deploy" / "com.jimmy.jimmy-world.plist", plistlib.dumps(plist_data))
    _write_file(
        root / "deploy" / "world.caddy",
        """
world.acity.me {
    # removed /data/shipping old note
    # rate_limit { zone foo }
    @healthz path /healthz
    handle @healthz {
        respond "ok" 200
    }
    @sync path /world-sync /world-sync/*
    handle @sync {
        respond "forbidden" 403
    }
    @immutable path /assets/*
    header @immutable Cache-Control "public, max-age=31536000, immutable"
}
""",
    )


def _make_stub_web_repo(
    root: Path,
    *,
    include_favicon: bool = True,
    include_xmas: bool = False,
    include_umami: bool = True,
    include_disasters: bool = False,
    extra_script_ref: str = "",
) -> Path:
    _write_file(root / "web" / "placeholder.txt", "ok")
    script_tag = (
        '<script defer src="https://analytics.kangupiao.cn/script.js" data-website-id="test-id"></script>'
        if include_umami
        else ""
    )
    xmas_js = 'const season = "xmas";\n' if include_xmas else ""
    disasters_js = "const d = data.disasters || [];\n" if include_disasters else ""
    extra_tag = f'<script src="{extra_script_ref}"></script>' if extra_script_ref else ""
    build_script = f"""#!/usr/bin/env python3
import argparse
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--src", type=Path, required=True)
ap.add_argument("--out", type=Path, required=True)
ap.add_argument("--no-bundle", action="store_true")
args = ap.parse_args()

out = args.out
(out / "assets").mkdir(parents=True, exist_ok=True)
(out / "assets" / "app.12345678.css").write_text("body{{margin:0;}}", encoding="utf-8")
(out / "assets" / "app.87654321.js").write_text({(xmas_js + disasters_js + "console.log(1);")!r}, encoding="utf-8")
(out / "assets" / "countries.aaaabbbb.json").write_text('{{"type":"FeatureCollection","features":[]}}', encoding="utf-8")
if {include_favicon!r}:
    (out / "favicon.ico").write_bytes(b"ICO")
html = '''<!doctype html>
<html lang="zh-CN" data-countries-src="assets/countries.aaaabbbb.json">
<head>
<link rel="stylesheet" href="assets/app.12345678.css">
<link rel="modulepreload" href="assets/app.87654321.js">
</head>
<body>
<script type="module" src="assets/app.87654321.js"></script>
{extra_tag}
{script_tag}
</body>
</html>'''
(out / "index.html").write_text(html, encoding="utf-8")
print("build_web done: version=deadbeef bundled=True")
"""
    _write_file(root / "deploy" / "build_web.py", build_script)

    sample_dir = root / "sample"
    for name in ("latest.json", "market-live.json", "calendar-live.json", "index.json"):
        _write_file(sample_dir / name, json.dumps({"ok": True, "name": name}))
    return sample_dir


def test_script_is_stdlib_only():
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"), filename=str(SCRIPT_PATH))
    stdlib = set(sys.stdlib_module_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root in stdlib, f"non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import not allowed"
            root = (node.module or "").split(".")[0]
            assert root in stdlib, f"non-stdlib import: {node.module}"


def test_pipeline_checks_pass(tmp_path: Path):
    _make_passing_pipeline(tmp_path)
    res = _results_by_name(v2.check_pipeline(tmp_path))
    assert all(r.status == "PASS" for r in res.values()), res
    assert set(res) == {
        "edition_slots",
        "index_max",
        "layers_no_disasters",
        "seo_pages_deleted",
        "images_prune_images",
    }


def test_pipeline_checks_detect_pre_v2_deltas(tmp_path: Path):
    _write_file(
        tmp_path / "pipeline" / "jworld" / "config.py",
        "INDEX_MAX = 210\nEDITION_SLOTS = (0, 6, 9, 12, 15, 18, 21)\n",
    )
    _write_file(
        tmp_path / "pipeline" / "jworld" / "layers" / "runner.py",
        "LAYERS = [LayerSpec('quakes', quakes, 'list'), LayerSpec('disasters', disasters, 'list')]\n",
    )
    _write_file(tmp_path / "pipeline" / "jworld" / "seo_pages.py", "# old\n")
    _write_file(tmp_path / "pipeline" / "jworld" / "images.py", "def attach(): pass\n")

    res = _results_by_name(v2.check_pipeline(tmp_path))
    assert res["edition_slots"].status == "FAIL"
    assert res["index_max"].status == "FAIL"
    assert res["layers_no_disasters"].status == "FAIL"
    assert res["seo_pages_deleted"].status == "FAIL"
    assert res["images_prune_images"].status == "FAIL"


def test_pipeline_live_calendar_check(tmp_path: Path):
    _make_passing_pipeline(tmp_path)
    _write_file(
        tmp_path / "pipeline" / "jworld" / "calendar_live.py",
        "def build():\n    return ({'schema': 1, 'economic': [{'id': '1'}], 'earnings': []}, 1800)\n",
    )
    res = _results_by_name(v2.check_pipeline(tmp_path, live_calendar=True))
    assert res["live_calendar"].status == "PASS"
    assert res["live_calendar"].data["schema"] == 1
    assert res["live_calendar"].data["economic_count"] == 1

    # Bad schema fails
    _write_file(
        tmp_path / "pipeline" / "jworld" / "calendar_live.py",
        "def build():\n    return ({'schema': 2, 'economic': [], 'earnings': []}, 10)\n",
    )
    res2 = _results_by_name(v2.check_pipeline(tmp_path, live_calendar=True))
    assert res2["live_calendar"].status == "FAIL"
    assert "schema=" in res2["live_calendar"].detail

    # Slow build fails timing assertion
    _write_file(
        tmp_path / "pipeline" / "jworld" / "calendar_live.py",
        "import time\ndef build():\n    time.sleep(0.05)\n    return ({'schema': 1, 'economic': [], 'earnings': []}, 10)\n",
    )
    res3 = _results_by_name(v2.check_pipeline(tmp_path, live_calendar=True, live_calendar_timeout_s=0.01))
    assert res3["live_calendar"].status == "FAIL"
    assert "elapsed" in res3["live_calendar"].detail


def test_deploy_checks_pass(tmp_path: Path):
    _make_passing_deploy(tmp_path)
    res = _results_by_name(v2.check_deploy(tmp_path))
    assert all(r.status == "PASS" for r in res.values()), res


def test_deploy_checks_fail_on_regressions(tmp_path: Path):
    _make_passing_deploy(tmp_path)
    _write_file(tmp_path / "deploy" / "publish.sh", "#!/usr/bin/env bash\nif true; then\n")
    bad_plist = {"StartCalendarInterval": [{"Hour": h, "Minute": 0} for h in (0, 6, 9, 12, 15, 18, 21)]}
    _write_file(tmp_path / "deploy" / "com.jimmy.jimmy-world.plist", plistlib.dumps(bad_plist))
    _write_file(
        tmp_path / "deploy" / "world.caddy",
        """
world.acity.me {
    rate_limit {
        zone global { key {remote_host} }
    }
    @seo path /data/shipping /data/shipping/*
    handle @seo {
        file_server
    }
}
""",
    )
    res = _results_by_name(v2.check_deploy(tmp_path))
    assert res["bash_n:publish.sh"].status == "FAIL"
    assert res["bash_n:lib.sh"].status == "PASS"
    assert res["plist_intervals"].status == "FAIL"
    assert res["caddy_block_world_sync"].status == "FAIL"
    assert res["caddy_no_shipping_seo"].status == "FAIL"
    assert res["caddy_healthz"].status == "FAIL"
    assert res["caddy_assets_immutable"].status == "FAIL"
    assert res["caddy_no_rate_limit"].status == "FAIL"


def test_web_checks_pass_and_serve(tmp_path: Path):
    sample_dir = _make_stub_web_repo(tmp_path)
    res = _results_by_name(v2.check_web(tmp_path, sample_dir=sample_dir, serve=True))
    assert all(r.status == "PASS" for r in res.values()), res
    payload = res["payload_size"].data
    assert payload["total"]["raw_bytes"] > 0
    assert payload["total"]["gzip_bytes"] > 0
    for cat in ("html", "js", "css", "geo"):
        assert payload["breakdown"][cat]["raw_bytes"] > 0
    assert res["http_smoke"].data["checked_count"] >= 6


def test_web_checks_detect_issues_and_404(tmp_path: Path):
    sample_dir = _make_stub_web_repo(
        tmp_path,
        include_favicon=False,
        include_xmas=True,
        include_umami=False,
        include_disasters=True,
        extra_script_ref="assets/missing.00000000.js",
    )
    res = _results_by_name(v2.check_web(tmp_path, sample_dir=sample_dir, serve=True))
    assert res["favicon_exists"].status == "FAIL"
    assert res["no_xmas"].status == "FAIL"
    assert res["umami_present"].status == "FAIL"
    assert res["no_disasters"].status == "FAIL"
    assert res["http_smoke"].status == "FAIL"
    assert any("missing.00000000.js" in f for f in res["http_smoke"].data["failures"])


def test_cli_json_and_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _make_passing_pipeline(tmp_path)
    _make_passing_deploy(tmp_path)
    sample_dir = _make_stub_web_repo(tmp_path)
    json_out = tmp_path / "out" / "report.json"

    rc = v2.main([
        "--repo-root", str(tmp_path),
        "--all",
        "--serve",
        "--sample-dir", str(sample_dir),
        "--json",
        "--json-out", str(json_out),
    ])
    assert rc == 0
    stdout_doc = json.loads(capsys.readouterr().out)
    assert stdout_doc["ok"] is True
    assert stdout_doc["summary"]["FAIL"] == 0
    assert json_out.is_file()
    assert json.loads(json_out.read_text(encoding="utf-8")) == stdout_doc


def test_cli_table_and_nonzero_on_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _make_passing_pipeline(tmp_path)
    _write_file(tmp_path / "pipeline" / "jworld" / "seo_pages.py", "# still here\n")
    rc = v2.main(["--repo-root", str(tmp_path), "--check-pipeline"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "SECTION" in out
    assert "seo_pages_deleted" in out
    assert "FAIL" in out
