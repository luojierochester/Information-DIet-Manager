"""Tests for Windows zero-friction portable bundle assembly & hygiene gate."""
from __future__ import annotations

from pathlib import Path
import shutil
from unittest.mock import MagicMock, patch
import zipfile

import pytest

from scripts.build_portable_windows import (
    DEFAULT_EMBED_PYTHON_URL,
    assemble_portable_layout,
    audit_portable_staging_tree,
    configure_embedded_pth,
    create_portable_zip,
    provision_embedded_python,
    sha256_file,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_synthetic_dist(root: Path) -> Path:
    dist = root / "synth_frontend_dist"
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text(
        '<!doctype html><html><head><title>IDM</title></head><body><div id="app"></div></body></html>',
        encoding="utf-8",
    )
    (dist / "assets" / "index.js").write_text("console.log('idm');\n", encoding="utf-8")
    (dist / "assets" / "index.css").write_text("body{margin:0}\n", encoding="utf-8")
    return dist


def test_portable_layout_bundles_clean_app_and_strips_dev_tests_and_secrets(tmp_path: Path):
    synth_dist = _make_synthetic_dist(tmp_path)
    staging = tmp_path / "staging"
    assemble_portable_layout(
        PROJECT_ROOT,
        staging,
        auto_build_frontend=False,
        dist_override=synth_dist,
    )

    # Required user-facing runtime assets exist
    assert (staging / "Start-IDM-Desktop.bat").is_file()
    assert (staging / "Start-IDM-Demo.bat").is_file()
    assert (staging / "快速上手指南.txt").is_file()
    assert b"\r\n" not in (staging / "快速上手指南.txt").read_bytes()
    assert (staging / "assets" / "idm-app.ico").is_file()
    assert (staging / "assets" / "idm-app.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
    assert (staging / "frontend" / "dist" / "index.html").is_file()
    assert (staging / "frontend" / "dist" / "assets" / "index.js").is_file()
    assert (staging / "chrome-extension" / "manifest.json").is_file()
    assert (staging / "chrome-extension" / "_locales" / "en" / "messages.json").is_file()
    assert (staging / "chrome-extension" / "_locales" / "zh_CN" / "messages.json").is_file()
    assert (staging / "chrome-extension" / "collector-core.js").is_file()
    assert (staging / "chrome-extension" / "popup.html").is_file()
    assert (staging / "chrome-extension" / "NOTICE").is_file()
    assert (staging / "chrome-extension" / "THIRD_PARTY_LICENSES" / "Readability-Apache-2.0.txt").is_file()
    assert (staging / "chrome-extension" / "PRIVACY.md").is_file()
    assert (staging / "chrome-extension" / "privacy.html").is_file()
    assert (staging / "chrome-extension" / "icons" / "icon-16.png").is_file()
    assert (staging / "chrome-extension" / "icons" / "icon-128.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert (staging / "scripts" / "run_desktop.py").is_file()
    assert (staging / "scripts" / "windows_bootstrap.ps1").is_file()
    assert (staging / "src" / "hyh" / "llm_nutrition.py").is_file()
    assert (staging / "src" / "hyh" / "taste_curation.py").is_file()

    # Dev-only directories and test suites are strictly excluded
    assert not (staging / "chrome-extension" / "node_modules").exists()
    assert not (staging / "chrome-extension" / "tests").exists()
    assert not (staging / "chrome-extension" / "package.json").exists()
    assert not (staging / "src" / "hyh" / "tests").exists()
    assert not (staging / "src" / "lsj" / "tests").exists()
    assert audit_portable_staging_tree(staging) == []

    # Injecting a personal database or credential file is caught by hygiene gate
    rogue_db = staging / "personal.sqlite3"
    rogue_db.write_bytes(b"sqlite")
    violations = audit_portable_staging_tree(staging)
    assert any("personal.sqlite3" in v for v in violations)
    with pytest.raises(RuntimeError):
        create_portable_zip(staging, tmp_path / "bad.zip")

    rogue_db.unlink()
    zip_out = tmp_path / "InformationDietManager-Portable.zip"
    digest = create_portable_zip(staging, zip_out)
    assert len(digest) == 64
    assert zip_out.is_file()
    assert Path(str(zip_out) + ".sha256").is_file()
    with zipfile.ZipFile(zip_out, "r") as zf:
        names = set(zf.namelist())
        assert "InformationDietManager/Start-IDM-Desktop.bat" in names
        assert "InformationDietManager/chrome-extension/manifest.json" in names
        assert "InformationDietManager/chrome-extension/_locales/en/messages.json" in names
        assert "InformationDietManager/chrome-extension/_locales/zh_CN/messages.json" in names
        assert "InformationDietManager/frontend/dist/index.html" in names


def test_configure_embedded_pth_enables_site_packages_and_bundle_root(tmp_path: Path):
    embed_dir = tmp_path / "runtime" / "python"
    embed_dir.mkdir(parents=True)
    (embed_dir / "python312.zip").write_bytes(b"PK")
    (embed_dir / "python312._pth").write_text("python312.zip\n.\n#import site\n", encoding="utf-8")

    pth = configure_embedded_pth(embed_dir)
    lines = pth.read_text(encoding="utf-8").splitlines()
    assert "python312.zip" in lines
    assert "Lib/site-packages" in lines
    assert "../.." in lines
    assert "import site" in lines


def test_audit_catches_rotated_credentials_lock_diet_mode_and_exempts_site_packages_only(tmp_path: Path):
    synth_dist = _make_synthetic_dist(tmp_path)
    staging = tmp_path / "staging"
    assemble_portable_layout(PROJECT_ROOT, staging, auto_build_frontend=False, dist_override=synth_dist)

    # Exempted source-dir names under runtime/python/Lib/site-packages only
    for sub in ("tests", "models", "output", "build"):
        p = staging / "runtime" / "python" / "Lib" / "site-packages" / "pkg" / sub / "ok.py"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# ok\n", encoding="utf-8")
    assert audit_portable_staging_tree(staging) == []

    # __pycache__ inside site-packages is still forbidden
    bad_cache = staging / "runtime" / "python" / "Lib" / "site-packages" / "pkg" / "__pycache__" / "x.py"
    bad_cache.parent.mkdir(parents=True, exist_ok=True)
    bad_cache.write_text("x\n", encoding="utf-8")
    assert any("__pycache__" in v for v in audit_portable_staging_tree(staging))
    bad_cache.unlink()
    bad_cache.parent.rmdir()

    # Rotated credentials, *.lock, and diet_mode sidecars (including temp files) are caught
    for bad_rel in (
        "idm.credentials.json.deadbeef1234.new",
        "credentials.json.a1b2c3.new",
        "idm.lock",
        "custom.lock",
        "idm.sqlite3.diet_mode.json",
        "idm.sqlite3.diet_mode.json.deadbeef1234.tmp",
        ".env",
        ".env.local",
        "staging.env",
        "rogue_weights.pth",
    ):
        target = staging / bad_rel
        target.write_text("secret", encoding="utf-8")
        violations = audit_portable_staging_tree(staging)
        assert any(bad_rel in v for v in violations), f"{bad_rel} not flagged: {violations}"
        target.unlink()

    # Source files named env.py / env.js / env.json and site-packages .pth files MUST NOT be falsely blocked
    allowed_files = [
        staging / "src" / "hyh" / "env.py",
        staging / "frontend" / "dist" / "assets" / "env.js",
        staging / "frontend" / "dist" / "env.json",
        staging / "runtime" / "python" / "Lib" / "site-packages" / "editable_pkg.pth",
    ]
    for ok_file in allowed_files:
        ok_file.parent.mkdir(parents=True, exist_ok=True)
        ok_file.write_text("# allowed\n", encoding="utf-8")
    assert audit_portable_staging_tree(staging) == []
    for ok_file in allowed_files:
        ok_file.unlink()

    # Removing Start-IDM-Demo.bat is caught as a missing required asset
    demo_bat = staging / "Start-IDM-Demo.bat"
    demo_bytes = demo_bat.read_bytes()
    demo_bat.unlink()
    assert any("Start-IDM-Demo.bat" in v for v in audit_portable_staging_tree(staging))
    demo_bat.write_bytes(demo_bytes)

    # .env.example is allowed by both copy and audit
    env_example = staging / ".env.example"
    env_example.write_text("KEY=\n", encoding="utf-8")
    assert audit_portable_staging_tree(staging) == []


def test_deterministic_portable_zip_and_rmtree_guards(tmp_path: Path):
    synth_dist = _make_synthetic_dist(tmp_path)
    staging = tmp_path / "staging"
    assemble_portable_layout(PROJECT_ROOT, staging, auto_build_frontend=False, dist_override=synth_dist)

    zip1 = tmp_path / "out1" / "bundle.zip"
    zip2 = tmp_path / "out2" / "bundle.zip"
    assert create_portable_zip(staging, zip1) == create_portable_zip(staging, zip2)
    assert zip1.read_bytes() == zip2.read_bytes()

    with pytest.raises(RuntimeError, match="dist_override"):
        nested_dist = staging / "nested_dist"
        nested_dist.mkdir(parents=True, exist_ok=True)
        (nested_dist / "index.html").write_text("<html></html>", encoding="utf-8")
        assemble_portable_layout(PROJECT_ROOT, staging, auto_build_frontend=False, dist_override=nested_dist)

    with pytest.raises(RuntimeError, match="source_root"):
        assemble_portable_layout(staging, tmp_path, auto_build_frontend=False, dist_override=synth_dist)

    # Missing required runtime script must fail closed
    fake_root = tmp_path / "fake_root"
    (fake_root / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT_ROOT / "scripts" / "run_desktop.py", fake_root / "scripts" / "run_desktop.py")
    with pytest.raises(FileNotFoundError, match="Missing required runtime script"):
        assemble_portable_layout(fake_root, tmp_path / "fake_staging", auto_build_frontend=False, dist_override=synth_dist)


def test_provision_embedded_python_validates_url_sha256_redirect_and_abi(tmp_path: Path):
    staging = tmp_path / "staging"
    staging.mkdir(parents=True, exist_ok=True)

    with pytest.raises(ValueError, match=r"\.zip archive"):
        provision_embedded_python(PROJECT_ROOT, staging, embed_url="https://example.org/python/")

    with pytest.raises(ValueError, match="expected_sha256 is required"):
        provision_embedded_python(PROJECT_ROOT, staging, embed_url="https://example.org/custom.zip")

    # Non-HTTPS redirect rejected before writing cache zip
    fake_resp = MagicMock()
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.__exit__.return_value = False
    fake_resp.geturl.return_value = "http://insecure.example/python.zip"
    with patch("scripts.build_portable_windows.urllib.request.urlopen", return_value=fake_resp):
        with pytest.raises(RuntimeError, match="non-HTTPS redirect"):
            provision_embedded_python(
                PROJECT_ROOT,
                staging,
                embed_url="https://example.org/python.zip",
                expected_sha256="a" * 64,
            )
    assert not (tmp_path / ".cache" / "python.zip").exists()

    # SHA-256 mismatch on cached zip rejected before extraction
    good_zip = tmp_path / "embed.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("python312._pth", "python312.zip\n.\n")
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        provision_embedded_python(PROJECT_ROOT, staging, embed_zip=good_zip, expected_sha256="b" * 64)

    # Valid zip passes explicit target ABI flags to pip
    actual_sha = sha256_file(good_zip)
    with patch("scripts.build_portable_windows.subprocess.check_call") as mock_call:
        provision_embedded_python(PROJECT_ROOT, staging, embed_zip=good_zip, expected_sha256=actual_sha)
    pip_cmd = mock_call.call_args_list[0].args[0]
    for flag, val in (
        ("--python-version", "3.12"),
        ("--platform", "win_amd64"),
        ("--implementation", "cp"),
        ("--abi", "cp312"),
    ):
        idx = pip_cmd.index(flag)
        assert pip_cmd[idx + 1] == val
    assert DEFAULT_EMBED_PYTHON_URL.endswith(".zip")
