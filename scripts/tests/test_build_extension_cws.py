"""Tests for the reproducible Chrome Web Store extension packager."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import pytest

from scripts.build_extension_cws import (
    CWS_ALLOWLIST,
    PROJECT_ROOT,
    BuildGateError,
    build_cws_package,
)


def _copy_extension(dst: Path) -> Path:
    src = PROJECT_ROOT / "chrome-extension"
    dst.mkdir(parents=True, exist_ok=True)
    for rel in (*CWS_ALLOWLIST, "package.json"):
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, target)
    return dst


def test_reproducible_allowlist_zip_and_sidecar(tmp_path: Path) -> None:
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    res1 = build_cws_package(output_dir=out1)
    res2 = build_cws_package(output_dir=out2)

    assert res1.sha256 == res2.sha256
    assert res1.zip_path.read_bytes() == res2.zip_path.read_bytes()
    assert len(CWS_ALLOWLIST) == 19
    assert "_locales/en/messages.json" in CWS_ALLOWLIST
    assert "_locales/zh_CN/messages.json" in CWS_ALLOWLIST
    assert "privacy.html" in CWS_ALLOWLIST
    assert res1.file_count == len(CWS_ALLOWLIST)
    assert res1.sha256_path.read_text(encoding="utf-8") == f"{res1.sha256}  {res1.zip_path.name}\n"
    assert any("16px" in w and "store-icon-128.png" in w for w in res1.warnings)

    with zipfile.ZipFile(res1.zip_path, "r") as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert names == sorted(CWS_ALLOWLIST)
        assert set(names) == set(CWS_ALLOWLIST)
        assert "package.json" not in names
        assert "STORE_LISTING.md" not in names
        assert not any(name.startswith("tests/") or "node_modules/" in name for name in names)
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["manifest_version"] == 3
        assert manifest["version"] == res1.version
        assert manifest["default_locale"] == "zh_CN"
        assert manifest["name"] == "__MSG_extName__"
        assert manifest["description"] == "__MSG_extDescription__"
        zh_msgs = json.loads(zf.read("_locales/zh_CN/messages.json").decode("utf-8"))
        en_msgs = json.loads(zf.read("_locales/en/messages.json").decode("utf-8"))
        assert set(zh_msgs) == set(en_msgs) == {"extName", "extDescription"}
        for msgs in (zh_msgs, en_msgs):
            assert 1 <= len(msgs["extName"]["message"]) <= 75
            assert 1 <= len(msgs["extDescription"]["message"]) <= 132


def test_normalize_readability_lf_is_deterministic_and_verified(tmp_path: Path) -> None:
    out_lf_1 = tmp_path / "lf1"
    out_lf_2 = tmp_path / "lf2"
    res1 = build_cws_package(output_dir=out_lf_1, normalize_readability_lf=True)
    res2 = build_cws_package(output_dir=out_lf_2, normalize_readability_lf=True)

    assert res1.sha256 == res2.sha256
    with zipfile.ZipFile(res1.zip_path, "r") as zf:
        readability_bytes = zf.read("readability.js")
        prov = json.loads(zf.read("readability.provenance.json").decode("utf-8"))
    assert b"\r\n" not in readability_bytes
    assert hashlib.sha256(readability_bytes).hexdigest() == prov["files"]["lf"]["sha256"]


def test_rejects_output_dir_inside_source(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    with pytest.raises(BuildGateError, match="must NOT be inside"):
        build_cws_package(source_dir=ext, output_dir=ext / "dist")


def test_fails_on_version_mismatch(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    pkg_path = ext / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    pkg["version"] = "0.4.0"
    pkg_path.write_text(json.dumps(pkg), encoding="utf-8")

    with pytest.raises(BuildGateError, match="version mismatch"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_missing_notice(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    (ext / "NOTICE").unlink()
    with pytest.raises(BuildGateError, match="missing allowlisted file: NOTICE"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_tampered_readability(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    readability = ext / "readability.js"
    readability.write_bytes(readability.read_bytes() + b"\n// tampered\n")
    with pytest.raises(BuildGateError, match="readability.js"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_bad_png_header(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    (ext / "icons" / "icon-16.png").write_bytes(b"not a png at all")
    with pytest.raises(BuildGateError, match="invalid PNG signature"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_unsafe_csp_and_dangerous_permission(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["permissions"].append("cookies")
    manifest["content_security_policy"]["extension_pages"] = (
        "script-src 'self' 'unsafe-eval'; object-src 'none'; base-uri 'none'; "
        "form-action 'none'; connect-src https://evil.example:*;"
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "cookies" in msg
    assert "script-src" in msg
    assert "non-loopback" in msg


def test_fails_on_missing_loopback_exclude_matches(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["content_scripts"][0]["exclude_matches"] = ["http://localhost/*"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BuildGateError, match="missing loopback exclude_matches"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_secret_and_dynamic_eval(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    popup_js = ext / "popup.js"
    fake_token = "t" * 45
    popup_js.write_text(
        popup_js.read_text(encoding="utf-8")
        + f'\nconst apiToken = "{fake_token}";\neval("1+1");\n',
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "hardcoded_collector_token" in msg
    assert "eval_call" in msg


def test_fails_on_script_in_privacy_html(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    privacy_html = ext / "privacy.html"
    privacy_html.write_text(
        privacy_html.read_text(encoding="utf-8") + "\n<script>console.log(1)</script>\n",
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError, match="privacy.html"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_missing_locale_file(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    (ext / "_locales" / "en" / "messages.json").unlink()
    with pytest.raises(BuildGateError, match="_locales/en/messages.json"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_locale_key_mismatch(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    en_path = ext / "_locales" / "en" / "messages.json"
    en_msgs = json.loads(en_path.read_text(encoding="utf-8"))
    en_msgs["extraKey"] = {"message": "Extra"}
    en_path.write_text(json.dumps(en_msgs), encoding="utf-8")
    with pytest.raises(BuildGateError, match="_locales key mismatch"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_locale_message_length_limits_and_duplicate_keys(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    en_path = ext / "_locales" / "en" / "messages.json"
    en_msgs = json.loads(en_path.read_text(encoding="utf-8"))
    en_msgs["extName"]["message"] = "A" * 76
    en_msgs["extDescription"]["message"] = "B" * 133
    en_path.write_text(json.dumps(en_msgs), encoding="utf-8")
    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "exceeds CWS limit 75" in msg
    assert "exceeds CWS limit 132" in msg

    en_path.write_text(
        '{"extName":{"message":"One"},"extName":{"message":"Two"},"extDescription":{"message":"Ok"}}',
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError, match="duplicate JSON key"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_missing_default_locale_or_unknown_msg_key(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["default_locale"]
    manifest["name"] = "__MSG_missingName__"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "default_locale" in msg
    assert "missingName" in msg
