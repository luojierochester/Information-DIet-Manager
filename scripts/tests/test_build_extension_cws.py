"""Tests for the reproducible Chrome Web Store extension packager."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import struct
import zipfile
import zlib

import pytest

from scripts.build_extension_cws import (
    CWS_ALLOWLIST,
    PROJECT_ROOT,
    BuildGateError,
    _measure_png_transparent_margin,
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
        assert manifest["version"] == res1.version == "0.6.0"
        assert manifest["default_locale"] == "zh_CN"
        assert manifest["name"] == "__MSG_extName__"
        assert manifest["description"] == "__MSG_extDescription__"
        assert set(manifest["permissions"]) == {"storage", "alarms", "scripting", "activeTab"}
        assert "content_scripts" not in manifest
        assert set(manifest["optional_host_permissions"]) == {"http://*/*", "https://*/*"}
        assert all(
            any(host in pattern for host in ("127.0.0.1", "localhost", "[::1]"))
            for pattern in manifest["host_permissions"]
        )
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


def test_normalize_text_lf_produces_identical_digest_across_crlf_and_lf_checkouts(tmp_path: Path) -> None:
    ext_lf = _copy_extension(tmp_path / "ext_lf")
    ext_crlf = _copy_extension(tmp_path / "ext_crlf")
    for rel in CWS_ALLOWLIST:
        if rel.endswith(".png"):
            continue
        p_lf = ext_lf / rel
        p_crlf = ext_crlf / rel
        raw_lf = p_lf.read_bytes().replace(b"\r\n", b"\n")
        p_lf.write_bytes(raw_lf)
        p_crlf.write_bytes(raw_lf.replace(b"\n", b"\r\n"))

    res_lf = build_cws_package(source_dir=ext_lf, output_dir=tmp_path / "out_lf", normalize_text_lf=True)
    res_crlf = build_cws_package(source_dir=ext_crlf, output_dir=tmp_path / "out_crlf", normalize_text_lf=True)
    assert res_lf.normalized_text_lf is True
    assert res_crlf.normalized_text_lf is True
    assert res_lf.sha256 == res_crlf.sha256
    assert res_lf.zip_path.read_bytes() == res_crlf.zip_path.read_bytes()
    with zipfile.ZipFile(res_crlf.zip_path, "r") as zf:
        for rel in CWS_ALLOWLIST:
            if rel.endswith(".png"):
                assert zf.read(rel)[:8] == b"\x89PNG\r\n\x1a\n"
            else:
                assert b"\r\n" not in zf.read(rel)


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


def test_fails_on_non_loopback_host_permissions_and_bad_optional_hosts(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["host_permissions"].append("https://*/*")
    manifest["optional_host_permissions"] = ["<all_urls>", "file:///*"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "non-loopback host_permissions forbidden" in msg
    assert "disallowed optional_host_permissions pattern: '<all_urls>'" in msg
    assert "disallowed optional_host_permissions pattern: 'file:///*'" in msg


def test_fails_on_static_content_scripts_in_stage_b(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["content_scripts"] = [{"matches": ["https://*/*"], "js": ["readability.js", "content.js"]}]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BuildGateError, match="static content_scripts must be absent or empty"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")


def test_fails_on_missing_background_dynamic_registration_and_loopback_excludes(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    bg_path = ext / "background.js"
    original = bg_path.read_text(encoding="utf-8")
    tampered = (
        original
        .replace("'http://[::1]/*',", "")
        .replace("js: ['readability.js', 'content.js'],", "js: ['content.js'],")
        .replace("allFrames: false,", "allFrames: true,")
    )
    bg_path.write_text(tampered, encoding="utf-8")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "LOOPBACK_EXCLUDES missing loopback patterns" in msg
    assert "http://[::1]/*" in msg
    assert "js: ['readability.js', 'content.js']" in msg
    assert "allFrames: false" in msg


def test_fails_when_loopback_exclude_is_commented_out_and_allows_optional_semicolon(tmp_path: Path) -> None:
    # 1) Single-line comment disabling 'http://[::1]/*' must fail the CWS security gate
    ext_line_comment = _copy_extension(tmp_path / "ext_line_comment")
    bg_path = ext_line_comment / "background.js"
    original = bg_path.read_text(encoding="utf-8")
    bg_path.write_text(
        original.replace("'http://[::1]/*',", "// 'http://[::1]/*',"),
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext_line_comment, output_dir=tmp_path / "out_line")
    msg = str(exc_info.value)
    assert "LOOPBACK_EXCLUDES missing loopback patterns" in msg
    assert "http://[::1]/*" in msg

    # 2) Block comment disabling 'http://[::1]/*' must also fail the CWS security gate
    ext_block_comment = _copy_extension(tmp_path / "ext_block_comment")
    bg_block = ext_block_comment / "background.js"
    bg_block.write_text(
        original.replace("'http://[::1]/*',", "/* 'http://[::1]/*', */"),
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError) as exc_block:
        build_cws_package(source_dir=ext_block_comment, output_dir=tmp_path / "out_block")
    assert "http://[::1]/*" in str(exc_block.value)

    # 3) Commenting out registerContentScripts call must fail even if the text stays in a comment
    ext_reg_comment = _copy_extension(tmp_path / "ext_reg_comment")
    bg_reg = ext_reg_comment / "background.js"
    bg_reg.write_text(
        original.replace(
            "await chrome.scripting.registerContentScripts([spec]);",
            "// await chrome.scripting.registerContentScripts([spec]);",
        ),
        encoding="utf-8",
    )
    with pytest.raises(BuildGateError, match="registerContentScripts"):
        build_cws_package(source_dir=ext_reg_comment, output_dir=tmp_path / "out_reg")

    # 4) Omitting the trailing semicolon on LOOPBACK_EXCLUDES still passes cleanly
    ext_no_semi = _copy_extension(tmp_path / "ext_no_semi")
    bg_no_semi = ext_no_semi / "background.js"
    bg_no_semi.write_text(
        original.replace("'https://0.0.0.0/*',", "'https://0.0.0.0/*',").replace("]);\nconst tabUrlHistory", "])\nconst tabUrlHistory"),
        encoding="utf-8",
    )
    res = build_cws_package(source_dir=ext_no_semi, output_dir=tmp_path / "out_no_semi")
    assert res.zip_path.is_file()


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


def test_fails_on_duplicate_csp_optional_perms_sandbox_and_malformed_manifest(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    manifest_path = ext / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["optional_permissions"] = ["cookies"]
    manifest["sandbox"] = {"pages": ["sandbox.html"]}
    manifest["externally_connectable"] = {"matches": ["https://evil.example/*"]}
    manifest["content_security_policy"]["extension_pages"] = (
        "script-src 'self'; script-src 'unsafe-eval'; object-src 'none'; "
        "base-uri 'none'; form-action 'none'; connect-src http://127.0.0.1:*;"
    )
    manifest["content_scripts"] = ["not-a-dict"]
    manifest["icons"]["16"] = ["unhashable"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "duplicate CSP directive" in msg
    assert "dangerous optional_permissions forbidden: cookies" in msg
    assert "sandbox" in msg
    assert "externally_connectable" in msg
    assert "static content_scripts must be absent or empty" in msg
    assert "path must be a string" in msg


def test_fails_on_duplicate_keys_in_manifest_package_and_provenance(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    (ext / "manifest.json").write_text('{"manifest_version":3,"manifest_version":3}', encoding="utf-8")
    (ext / "package.json").write_text('{"version":"0.6.0","version":"0.6.0"}', encoding="utf-8")
    (ext / "readability.provenance.json").write_text('{"files":{},"files":{}}', encoding="utf-8")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    assert "manifest.json: invalid JSON (duplicate JSON key" in msg
    assert "readability.provenance.json: invalid JSON (duplicate JSON key" in msg


def test_fails_on_remote_api_patterns_and_invalid_utf8(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    popup = ext / "popup.js"
    popup.write_text(
        popup.read_text(encoding="utf-8")
        + "\nfetch(`https://evil.example/a`);\n"
        + "new XMLHttpRequest();\n"
        + "new WebSocket('wss://evil.example');\n"
        + "new EventSource('https://evil.example');\n"
        + "navigator.sendBeacon('https://evil.example', 'x');\n"
        + "el.insertAdjacentHTML('beforeend', '<b>x</b>');\n",
        encoding="utf-8",
    )
    (ext / "NOTICE").write_bytes(b"Readability Apache \xff\xfe")

    with pytest.raises(BuildGateError) as exc_info:
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")
    msg = str(exc_info.value)
    for label in (
        "hardcoded_remote_fetch",
        "xml_http_request",
        "websocket",
        "event_source",
        "send_beacon",
        "insert_adjacent_html",
        "NOTICE: invalid UTF-8",
    ):
        assert label in msg


def test_fails_on_corrupt_png_crc_and_interlaced_margin_probe(tmp_path: Path) -> None:
    ext = _copy_extension(tmp_path / "ext")
    icon_path = ext / "icons" / "icon-16.png"
    raw = bytearray(icon_path.read_bytes())
    raw[-1] ^= 0xFF
    icon_path.write_bytes(bytes(raw))
    with pytest.raises(BuildGateError, match="CRC mismatch"):
        build_cws_package(source_dir=ext, output_dir=tmp_path / "out")

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 1)  # interlaced=1
    interlaced_png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(b"\x00" * 18))
        + _chunk(b"IEND", b"")
    )
    assert _measure_png_transparent_margin(interlaced_png) is None
