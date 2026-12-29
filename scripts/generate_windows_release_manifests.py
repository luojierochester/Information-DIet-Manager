"""Deterministic generator and validator for Windows release packaging manifests.

Renders and validates:
- ``AppxManifest.xml`` (Windows 11 MSIX manifest)
- ``idm-installer.iss`` (Inno Setup 6 per-user installer script)
- ``winget-manifest.yaml`` (Winget 1.6+ singleton manifest)

Pure standard library; supports ``--validate-only`` for zero-write CI checks.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Mapping, Sequence
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATES_DIR = PROJECT_ROOT / "packaging" / "windows"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "build" / "windows-manifests"

DEFAULT_PUBLISHER = "CN=Information Diet Manager Contributors"
DEFAULT_DISPLAY_NAME = "Information Diet Manager"
DEFAULT_PACKAGE_IDENTITY_NAME = "InformationDietManager.Desktop"
DEFAULT_PACKAGE_IDENTIFIER = "InformationDietManager.InformationDietManager"
DEFAULT_APP_ID = "InformationDietManager.Desktop"
DEFAULT_PROJECT_URL = "https://github.com/luojierochester/Information-DIet-Manager"
DEFAULT_STAGING_DIR = r"..\..\build\portable\staging"
DEFAULT_INSTALLER_OUTPUT_SUBDIR = r"..\..\build\installer"
DEFAULT_LICENSE = "See repository NOTICE (first-party license pending)"
DEFAULT_SHORT_DESCRIPTION = "Manage the information you take in every day just like your diet."
DEFAULT_LONG_DESCRIPTION = (
    "Local-first desktop workbench for understanding daily information nutrition, "
    "reading depth, and digestion rhythm without cloud tracking."
)
PLACEHOLDER_SHA256 = "0" * 64

_APPX_NS = {
    "pkg": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
    "uap11": "http://schemas.microsoft.com/appx/manifest/uap/windows10/11",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    "desktop": "http://schemas.microsoft.com/appx/manifest/desktop/windows10",
}

_SEMVER_3_RE = re.compile(r"^(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})$")
_MSIX_4_RE = re.compile(r"^(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_UNEXPANDED_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
_STRAY_DOUBLE_BRACE_RE = re.compile(r"\{\{|\}\}")
_CN_EXTRACT_RE = re.compile(r"(?:^|,\s*)CN=([^,]+)")
_SAFE_URL_RE = re.compile(r"^https://[A-Za-z0-9._~:/?#\[\]@!$&()*+,=%-]+$")
_SAFE_RELATIVE_PATH_RE = re.compile(r"^[A-Za-z0-9._\\/-]+$")
_INNO_FORBIDDEN_CHARS = frozenset({'"', "'", ";", "{", "}"})
_YAML_SPECIAL_LITERALS = frozenset({"~", "null", "true", "false", "yes", "no", "on", "off", "y", "n"})
_YAML_SPECIAL_FLOAT_RE = re.compile(r"^[+-]?\.(?:inf|nan)$", re.IGNORECASE)
_YAML_NUMERIC_RE = re.compile(
    r"^[+-]?(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|"
    r"[0-9][0-9_]*(?:\.[0-9_]*)?(?:[eE][+-]?[0-9_]+)?|"
    r"\.[0-9][0-9_]*(?:[eE][+-]?[0-9_]+)?|"
    r"[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?)$"
)
_YAML_ISO_DATE_RE = re.compile(
    r"^\d{4}-\d{1,2}-\d{1,2}(?:[Tt\s]\d{1,2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{1,2}(?::?\d{2})?)?)?$"
)
_EXPECTED_INNO_SECTION_COUNTS: Mapping[str, int] = {
    "[Setup]": 22,
    "[Languages]": 1,
    "[Tasks]": 3,
    "[Files]": 1,
    "[Icons]": 4,
    "[Registry]": 1,
    "[Run]": 1,
    "[UninstallDelete]": 11,
}

FORBIDDEN_PERSONAL_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_drive_path", re.compile(r"(?:^|[\s'\"=;,(])([A-Za-z]:[\\/])")),
    ("posix_home_path", re.compile(r"(?:^|[\s'\"=;,(])(/(?:Users|home)/[^\s'\"]+)", re.IGNORECASE)),
    ("unc_network_path", re.compile(r"(?:^|[\s'\"=;,(])(\\\\[A-Za-z0-9_.-]+\\)")),
)

FORBIDDEN_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("azure_account_key", re.compile(r"\bAccountKey=[A-Za-z0-9+/=]{16,}", re.IGNORECASE)),
    ("idm_env_token", re.compile(r"\bIDM_(?:ADMIN|COLLECTOR)_TOKEN\s*=", re.IGNORECASE)),
    ("capability_token_field", re.compile(r"\b(?:admin_token|collector_token)\b", re.IGNORECASE)),
    ("runtime_secret_file", re.compile(r"(?:credentials\.json|desktop\.instance\.json)", re.IGNORECASE)),
)

TEMPLATE_OUTPUT_MAP: tuple[tuple[str, str, str], ...] = (
    ("AppxManifest.template.xml", "AppxManifest.xml", "xml"),
    ("idm-installer.iss.template", "idm-installer.iss", "iss"),
    ("winget-manifest.template.yaml", "winget-manifest.yaml", "yaml"),
)


class ManifestValidationError(ValueError):
    """Raised when input arguments, templates, or rendered manifests fail validation."""


@dataclass(frozen=True)
class RenderedManifests:
    app_version: str
    msix_version: str
    publisher_dn: str
    publisher_display_name: str
    installer_sha256: str
    installer_sha256_is_placeholder: bool
    files: dict[str, str]
    sha256_digests: dict[str, str]


def parse_and_validate_versions(
    version: str,
    *,
    msix_version_override: str | None = None,
) -> tuple[str, str]:
    """Validate release version and MSIX ``X.Y.Z.0`` quad (each component in 0..65535)."""
    raw = (version or "").strip()
    if not raw:
        raise ManifestValidationError("--version must not be empty.")

    m3 = _SEMVER_3_RE.fullmatch(raw)
    m4 = _MSIX_4_RE.fullmatch(raw)
    if m3:
        parts = tuple(int(g) for g in m3.groups())
        if any(p > 65535 for p in parts):
            raise ManifestValidationError(f"Version components must be <= 65535: {raw!r}")
        app_version = f"{parts[0]}.{parts[1]}.{parts[2]}"
        derived_msix = f"{parts[0]}.{parts[1]}.{parts[2]}.0"
    elif m4:
        parts = tuple(int(g) for g in m4.groups())
        if any(p > 65535 for p in parts):
            raise ManifestValidationError(f"Version components must be <= 65535: {raw!r}")
        if parts[3] != 0:
            raise ManifestValidationError(
                f"Invalid MSIX version {raw!r}: MSIX requires X.Y.Z.0 (fourth quad must be 0)."
            )
        app_version = f"{parts[0]}.{parts[1]}.{parts[2]}"
        derived_msix = f"{parts[0]}.{parts[1]}.{parts[2]}.0"
    else:
        raise ManifestValidationError(
            f"Invalid version {raw!r}: expected X.Y.Z or MSIX X.Y.Z.0 with numeric components in 0..65535."
        )

    final_msix = derived_msix if msix_version_override is None else msix_version_override.strip()
    validate_msix_version(final_msix)
    return app_version, final_msix


def validate_msix_version(msix_version: str) -> str:
    """Strictly validate an MSIX ``X.Y.Z.0`` version string."""
    m4 = _MSIX_4_RE.fullmatch((msix_version or "").strip())
    if not m4:
        raise ManifestValidationError(
            f"Invalid MSIX version {msix_version!r}: must match X.Y.Z.0 with components in 0..65535."
        )
    parts = tuple(int(g) for g in m4.groups())
    if any(p > 65535 for p in parts):
        raise ManifestValidationError(
            f"Invalid MSIX version {msix_version!r}: each numeric component must be <= 65535."
        )
    if parts[3] != 0:
        raise ManifestValidationError(
            f"Invalid MSIX version {msix_version!r}: fourth component must be 0 (X.Y.Z.0)."
        )
    return f"{parts[0]}.{parts[1]}.{parts[2]}.0"


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _validate_inno_bound_text(label: str, value: str) -> None:
    if _has_control_chars(value):
        raise ManifestValidationError(f"{label} contains forbidden C0/DEL control characters.")
    bad = sorted(ch for ch in _INNO_FORBIDDEN_CHARS if ch in value)
    if bad:
        raise ManifestValidationError(
            f"{label} contains forbidden Inno Setup character(s): {', '.join(repr(c) for c in bad)}"
        )


def _validate_safe_relative_path(label: str, raw_value: str) -> str:
    if not isinstance(raw_value, str) or _has_control_chars(raw_value):
        raise ManifestValidationError(f"{label} contains forbidden C0/DEL control characters.")
    cleaned = raw_value.strip()
    if not cleaned:
        raise ManifestValidationError(f"{label} must not be empty.")
    _check_no_forbidden_content(f"input:{label}", cleaned)
    _validate_inno_bound_text(label, cleaned)
    if cleaned.startswith(("/", "\\")):
        raise ManifestValidationError(f"{label} must be a relative path (not rooted): {cleaned!r}")
    if not _SAFE_RELATIVE_PATH_RE.fullmatch(cleaned):
        raise ManifestValidationError(
            f"{label} contains unsupported path characters (allowed: [A-Za-z0-9._\\\\/-]): {cleaned!r}"
        )
    return cleaned


def _validate_https_url(label: str, raw_value: str, *, strip_trailing_slash: bool = False) -> str:
    if not isinstance(raw_value, str) or _has_control_chars(raw_value):
        raise ManifestValidationError(f"Invalid {label}: control characters are forbidden.")
    cleaned = raw_value.strip()
    if strip_trailing_slash:
        cleaned = cleaned.rstrip("/")
    if not cleaned:
        raise ManifestValidationError(f"{label} must not be empty.")
    if cleaned.endswith(":"):
        raise ManifestValidationError(f"Invalid {label}: trailing ':' is forbidden: {cleaned!r}")
    if not _SAFE_URL_RE.fullmatch(cleaned):
        raise ManifestValidationError(f"Invalid {label} (safe HTTPS URL required): {raw_value!r}")
    parsed = urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ManifestValidationError(f"Invalid {label} (HTTPS URL with host required): {raw_value!r}")
    _check_no_forbidden_content(f"input:{label}", cleaned)
    return cleaned


def normalize_publisher(
    publisher: str,
    *,
    publisher_display_name: str | None = None,
) -> tuple[str, str]:
    """Normalize publisher into ``(publisher_dn, publisher_display_name)``."""
    if not isinstance(publisher, str) or _has_control_chars(publisher):
        raise ManifestValidationError("--publisher contains forbidden C0/DEL control characters.")
    raw = publisher.strip()
    if not raw:
        raise ManifestValidationError("--publisher must not be empty.")
    if any(ch in raw for ch in ("<", ">")):
        raise ManifestValidationError("--publisher contains forbidden markup characters.")
    _validate_inno_bound_text("--publisher", raw)

    if publisher_display_name is not None:
        if not isinstance(publisher_display_name, str) or _has_control_chars(publisher_display_name):
            raise ManifestValidationError(
                "--publisher-display-name contains forbidden C0/DEL control characters."
            )

    if "=" in raw:
        if not raw.startswith("CN="):
            raise ManifestValidationError(
                f"MSIX Publisher Distinguished Name must start with 'CN=': {raw!r}"
            )
        match = _CN_EXTRACT_RE.search(raw)
        cn_val = match.group(1).strip() if match else ""
        if not cn_val:
            raise ManifestValidationError(f"MSIX Publisher CN= value must not be empty: {raw!r}")
        publisher_dn = raw
        display = cn_val if publisher_display_name is None else publisher_display_name.strip()
    else:
        publisher_dn = f"CN={raw}"
        display = raw if publisher_display_name is None else publisher_display_name.strip()

    if not display:
        raise ManifestValidationError("Publisher display name must not be empty.")
    if any(ch in display for ch in ("<", ">")):
        raise ManifestValidationError("Publisher display name contains forbidden markup characters.")
    _validate_inno_bound_text("publisher_display_name", display)
    return publisher_dn, display


def validate_installer_sha256(installer_sha256: str | None) -> tuple[str, bool]:
    """Validate optional SHA-256 hex digest (returns uppercase digest and placeholder flag)."""
    if installer_sha256 is None:
        return PLACEHOLDER_SHA256, True
    cleaned = installer_sha256.strip()
    if not _SHA256_RE.fullmatch(cleaned):
        raise ManifestValidationError(
            f"--installer-sha256 must be a 64-character hexadecimal SHA-256 digest, got {installer_sha256!r}."
        )
    upper = cleaned.upper()
    return upper, upper == PLACEHOLDER_SHA256


def _check_no_forbidden_content(label: str, text: str) -> None:
    for rule_name, pattern in FORBIDDEN_PERSONAL_PATH_PATTERNS:
        match = pattern.search(text)
        if match:
            raise ManifestValidationError(
                f"Forbidden personal/local path ({rule_name}) detected in {label}: {match.group(1)!r}"
            )
    for rule_name, pattern in FORBIDDEN_SECRET_PATTERNS:
        if pattern.search(text):
            raise ManifestValidationError(f"Forbidden secret pattern ({rule_name}) detected in {label}.")


def _format_yaml_scalar(value: str) -> str:
    if _has_control_chars(value):
        raise ManifestValidationError("YAML scalar values must not contain control characters.")
    # Quote whenever YAML 1.1/1.2 could misinterpret punctuation, null/boolean,
    # numeric, special float (.inf/.nan), or ISO date literals as non-strings.
    needs_quote = (
        not value
        or value != value.strip()
        or value[0] in "-?:,[]{}#&*!|>'\"%@`"
        or ": " in value
        or " #" in value
        or value.endswith(":")
        or value.lower() in _YAML_SPECIAL_LITERALS
        or bool(_YAML_SPECIAL_FLOAT_RE.fullmatch(value))
        or bool(_YAML_NUMERIC_RE.fullmatch(value))
        or bool(_YAML_ISO_DATE_RE.fullmatch(value))
    )
    if needs_quote:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _render_template(template_text: str, context: Mapping[str, str], *, kind: str, name: str) -> str:
    for key, val in context.items():
        if not isinstance(val, str) or not val.strip():
            raise ManifestValidationError(f"Template variable {key!r} must be a non-empty string.")
        if "{{" in val or "}}" in val:
            raise ManifestValidationError(f"Template variable {key!r} must not contain '{{{{' or '}}}}'.")

    def _encode_value(val: str) -> str:
        if kind == "xml":
            return xml_escape(val, {'"': "&quot;", "'": "&apos;"})
        if kind == "yaml":
            return _format_yaml_scalar(val)
        return val

    rendered = template_text.replace("\r\n", "\n").replace("\r", "\n")
    for key, val in context.items():
        rendered = rendered.replace("{{" + key + "}}", _encode_value(val))

    unexpanded = _UNEXPANDED_PLACEHOLDER_RE.findall(rendered)
    if unexpanded:
        raise ManifestValidationError(
            f"Unexpanded placeholder(s) remaining in {name}: {', '.join(sorted(set(unexpanded)))}"
        )
    if _STRAY_DOUBLE_BRACE_RE.search(rendered):
        raise ManifestValidationError(f"Stray '{{{{' or '}}}}' template delimiter detected in {name}.")
    if not rendered.endswith("\n"):
        rendered += "\n"
    _check_no_forbidden_content(name, rendered)
    return rendered


def _validate_appx_manifest_xml(rendered_xml: str, *, expected_msix_version: str) -> None:
    try:
        root = ET.fromstring(rendered_xml)
    except ET.ParseError as exc:
        raise ManifestValidationError(f"AppxManifest.xml is not valid XML: {exc}") from exc

    expected_root = f"{{{_APPX_NS['pkg']}}}Package"
    if root.tag != expected_root:
        raise ManifestValidationError(f"AppxManifest.xml root tag must be {expected_root!r}, got {root.tag!r}.")

    identity = root.find("pkg:Identity", _APPX_NS)
    if identity is None:
        raise ManifestValidationError("AppxManifest.xml is missing <Identity>.")
    msix_ver = identity.attrib.get("Version", "")
    validate_msix_version(msix_ver)
    if msix_ver != expected_msix_version:
        raise ManifestValidationError(
            f"AppxManifest.xml Identity/@Version {msix_ver!r} != expected {expected_msix_version!r}."
        )
    if not identity.attrib.get("Publisher", "").startswith("CN="):
        raise ManifestValidationError("AppxManifest.xml Identity/@Publisher must start with 'CN='.")
    if identity.attrib.get("ProcessorArchitecture") != "x64":
        raise ManifestValidationError("AppxManifest.xml Identity/@ProcessorArchitecture must be 'x64'.")

    tdf = root.find("pkg:Dependencies/pkg:TargetDeviceFamily", _APPX_NS)
    if tdf is None or tdf.attrib.get("Name") != "Windows.Desktop":
        raise ManifestValidationError("AppxManifest.xml must declare TargetDeviceFamily Windows.Desktop.")
    if tdf.attrib.get("MinVersion") != "10.0.19041.0":
        raise ManifestValidationError("AppxManifest.xml TargetDeviceFamily MinVersion must be 10.0.19041.0.")

    full_trust = root.find("pkg:Capabilities/rescap:Capability[@Name='runFullTrust']", _APPX_NS)
    if full_trust is None:
        raise ManifestValidationError("AppxManifest.xml must declare rescap:Capability runFullTrust.")

    ignorable = root.attrib.get("IgnorableNamespaces", "").split()
    if "uap11" not in ignorable:
        raise ManifestValidationError("AppxManifest.xml IgnorableNamespaces must include 'uap11'.")

    app_node = root.find("pkg:Applications/pkg:Application", _APPX_NS)
    if app_node is None:
        raise ManifestValidationError("AppxManifest.xml must declare <Application>.")
    uap11_cwd = f"{{{_APPX_NS['uap11']}}}CurrentDirectoryPath"
    uap10_params = f"{{{_APPX_NS['uap10']}}}Parameters"
    if app_node.attrib.get(uap11_cwd) != "$(package.effectivePath)":
        raise ManifestValidationError(
            "AppxManifest.xml <Application> must set uap11:CurrentDirectoryPath='$(package.effectivePath)'."
        )

    visual = app_node.find("uap:VisualElements", _APPX_NS)
    if visual is None:
        raise ManifestValidationError("AppxManifest.xml must declare uap:VisualElements.")

    startup_ext = app_node.find(
        "pkg:Extensions/desktop:Extension[@Category='windows.startupTask']",
        _APPX_NS,
    )
    if startup_ext is None:
        raise ManifestValidationError("AppxManifest.xml must declare desktop:Extension windows.startupTask.")
    if startup_ext.attrib.get(uap10_params) != r"scripts\run_desktop.py --no-open":
        raise ManifestValidationError(
            "AppxManifest.xml startupTask extension must set uap10:Parameters='scripts\\run_desktop.py --no-open'."
        )
    if startup_ext.attrib.get(uap11_cwd) != "$(package.effectivePath)":
        raise ManifestValidationError(
            "AppxManifest.xml startupTask extension must set uap11:CurrentDirectoryPath='$(package.effectivePath)'."
        )

    startup_task = startup_ext.find("desktop:StartupTask", _APPX_NS)
    if startup_task is None:
        raise ManifestValidationError("AppxManifest.xml must declare desktop:StartupTask.")
    if startup_task.attrib.get("Enabled") != "false":
        raise ManifestValidationError("AppxManifest.xml desktop:StartupTask must default to Enabled='false' (opt-in).")


def _validate_inno_setup_script(rendered_iss: str) -> None:
    sections: dict[str, list[str]] = {}
    current_section: str | None = None
    for line_no, raw_line in enumerate(rendered_iss.splitlines(), start=1):
        if _has_control_chars(raw_line):
            raise ManifestValidationError(
                f"idm-installer.iss line {line_no} contains forbidden control characters."
            )
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped in sections:
                raise ManifestValidationError(
                    f"idm-installer.iss contains duplicate section {stripped} at line {line_no}."
                )
            sections[stripped] = []
            current_section = stripped
            continue
        if current_section is None:
            raise ManifestValidationError(
                f"idm-installer.iss line {line_no} appears outside any [Section]."
            )
        if stripped.count('"') % 2 != 0:
            raise ManifestValidationError(
                f"idm-installer.iss line {line_no} has unbalanced double quotes."
            )
        if stripped.count("{") != stripped.count("}"):
            raise ManifestValidationError(
                f"idm-installer.iss line {line_no} has unbalanced braces."
            )
        sections[current_section].append(stripped)

    if set(sections.keys()) != set(_EXPECTED_INNO_SECTION_COUNTS.keys()):
        raise ManifestValidationError(
            f"idm-installer.iss sections mismatch: got {sorted(sections.keys())}, "
            f"expected {sorted(_EXPECTED_INNO_SECTION_COUNTS.keys())}."
        )
    for section_name, expected_count in _EXPECTED_INNO_SECTION_COUNTS.items():
        actual_count = len(sections[section_name])
        if actual_count != expected_count:
            raise ManifestValidationError(
                f"idm-installer.iss section {section_name} has {actual_count} entries, expected {expected_count}."
            )

    for line in sections["[Setup]"]:
        if "=" not in line or any(ch in line for ch in ('"', "'", ";")):
            raise ManifestValidationError(f"idm-installer.iss [Setup] contains invalid directive: {line!r}")
    if "PrivilegesRequired=lowest" not in sections["[Setup]"]:
        raise ManifestValidationError("idm-installer.iss must enforce PrivilegesRequired=lowest (per-user install).")
    if not any(line.startswith("SetupIconFile=") for line in sections["[Setup]"]):
        raise ManifestValidationError("idm-installer.iss [Setup] is missing SetupIconFile.")

    for section_name in ("[Icons]", "[Registry]", "[Run]"):
        for line in sections[section_name]:
            if "pythonw.exe" in line.lower() and " -b " not in line.lower() and '"-b ' not in line.lower():
                raise ManifestValidationError(
                    f"idm-installer.iss {section_name} must pass -B to pythonw.exe: {line!r}"
                )

    # Ensure [UninstallDelete] never deletes user data under %LOCALAPPDATA%\InformationDietManager
    for line in sections["[UninstallDelete]"]:
        lowered = line.lower()
        if "localappdata" in lowered or "informationdietmanager" in lowered:
            raise ManifestValidationError(
                "idm-installer.iss [UninstallDelete] must preserve %LOCALAPPDATA%\\InformationDietManager user data."
            )


def _validate_winget_manifest(rendered_yaml: str, *, expected_version: str, expected_sha256: str) -> None:
    lines = rendered_yaml.splitlines()
    formatted_sha = _format_yaml_scalar(expected_sha256)
    required_prefixes = (
        "PackageIdentifier:",
        f"PackageVersion: {_format_yaml_scalar(expected_version)}",
        "Publisher:",
        "PublisherSupportUrl: https://",
        "ShortDescription:",
        "ReleaseNotesUrl: https://",
        "Scope: user",
        "Installers:",
        f"    InstallerSha256: {formatted_sha}",
        "ManifestType: singleton",
        "ManifestVersion: 1.6.0",
    )
    for prefix in required_prefixes:
        if not any(line.startswith(prefix) for line in lines):
            raise ManifestValidationError(f"winget-manifest.yaml is missing required entry starting with {prefix!r}.")
    url_lines = [line.strip() for line in lines if line.strip().startswith("InstallerUrl:")]
    if len(url_lines) != 1 or not url_lines[0].startswith("InstallerUrl: https://"):
        raise ManifestValidationError("winget-manifest.yaml must declare exactly one HTTPS InstallerUrl.")


def render_windows_release_manifests(
    *,
    version: str,
    publisher: str = DEFAULT_PUBLISHER,
    publisher_display_name: str | None = None,
    installer_sha256: str | None = None,
    templates_dir: Path = DEFAULT_TEMPLATES_DIR,
    msix_version_override: str | None = None,
    project_url: str = DEFAULT_PROJECT_URL,
    installer_url: str | None = None,
    staging_dir: str = DEFAULT_STAGING_DIR,
    output_subdir: str = DEFAULT_INSTALLER_OUTPUT_SUBDIR,
    setup_icon_file: str | None = None,
    license_text: str = DEFAULT_LICENSE,
) -> RenderedManifests:
    """Render and validate all 3 Windows release manifests deterministically in memory."""
    app_version, msix_version = parse_and_validate_versions(
        version,
        msix_version_override=msix_version_override,
    )
    publisher_dn, pub_display = normalize_publisher(
        publisher,
        publisher_display_name=publisher_display_name,
    )
    resolved_sha256, is_placeholder = validate_installer_sha256(installer_sha256)

    clean_project_url = _validate_https_url("--project-url", project_url, strip_trailing_slash=True)
    publisher_support_url = _validate_https_url("publisher_support_url", f"{clean_project_url}/issues")
    project_updates_url = _validate_https_url("project_updates_url", f"{clean_project_url}/releases")
    release_notes_url = _validate_https_url(
        "release_notes_url", f"{clean_project_url}/releases/tag/v{app_version}"
    )
    resolved_installer_url = _validate_https_url(
        "--installer-url",
        (
            f"{clean_project_url}/releases/download/v{app_version}/"
            f"InformationDietManager-{app_version}-Windows-x64-Setup.exe"
            if installer_url is None
            else installer_url
        ),
    )

    clean_staging_dir = _validate_safe_relative_path("staging_dir", staging_dir)
    clean_output_subdir = _validate_safe_relative_path("output_subdir", output_subdir)
    default_icon_path = f"{clean_staging_dir.rstrip(chr(92) + '/')}\\assets\\idm-app.ico"
    clean_setup_icon_file = _validate_safe_relative_path(
        "setup_icon_file",
        default_icon_path if setup_icon_file is None else setup_icon_file,
    )

    if not isinstance(license_text, str) or _has_control_chars(license_text):
        raise ManifestValidationError("license contains forbidden control characters.")
    clean_license = license_text.strip()
    for field_name, field_value in (
        ("license", clean_license),
        ("publisher_dn", publisher_dn),
        ("publisher_display_name", pub_display),
    ):
        if not field_value:
            raise ManifestValidationError(f"{field_name} must not be empty.")
        _check_no_forbidden_content(f"input:{field_name}", field_value)

    context: dict[str, str] = {
        "APP_ID": DEFAULT_APP_ID,
        "APP_VERSION": app_version,
        "MSIX_VERSION": msix_version,
        "PACKAGE_IDENTITY_NAME": DEFAULT_PACKAGE_IDENTITY_NAME,
        "PACKAGE_IDENTIFIER": DEFAULT_PACKAGE_IDENTIFIER,
        "DISPLAY_NAME": DEFAULT_DISPLAY_NAME,
        "PUBLISHER_DN": publisher_dn,
        "PUBLISHER_DISPLAY_NAME": pub_display,
        "PROJECT_URL": clean_project_url,
        "PUBLISHER_SUPPORT_URL": publisher_support_url,
        "PROJECT_UPDATES_URL": project_updates_url,
        "RELEASE_NOTES_URL": release_notes_url,
        "INSTALLER_URL": resolved_installer_url,
        "INSTALLER_SHA256": resolved_sha256,
        "STAGING_DIR": clean_staging_dir,
        "OUTPUT_SUBDIR": clean_output_subdir,
        "SETUP_ICON_FILE": clean_setup_icon_file,
        "LICENSE": clean_license,
        "SHORT_DESCRIPTION": DEFAULT_SHORT_DESCRIPTION,
        "LONG_DESCRIPTION": DEFAULT_LONG_DESCRIPTION,
    }

    rendered_files: dict[str, str] = {}
    digests: dict[str, str] = {}
    for template_name, output_name, kind in TEMPLATE_OUTPUT_MAP:
        template_path = Path(templates_dir) / template_name
        if not template_path.is_file():
            raise ManifestValidationError(f"Missing Windows manifest template: {template_path}")
        raw_template = template_path.read_text(encoding="utf-8")
        rendered = _render_template(raw_template, context, kind=kind, name=output_name)
        rendered_files[output_name] = rendered
        digests[output_name] = hashlib.sha256(rendered.encode("utf-8")).hexdigest()

    _validate_appx_manifest_xml(
        rendered_files["AppxManifest.xml"],
        expected_msix_version=msix_version,
    )
    _validate_inno_setup_script(rendered_files["idm-installer.iss"])
    _validate_winget_manifest(
        rendered_files["winget-manifest.yaml"],
        expected_version=app_version,
        expected_sha256=resolved_sha256,
    )

    return RenderedManifests(
        app_version=app_version,
        msix_version=msix_version,
        publisher_dn=publisher_dn,
        publisher_display_name=pub_display,
        installer_sha256=resolved_sha256,
        installer_sha256_is_placeholder=is_placeholder,
        files=rendered_files,
        sha256_digests=digests,
    )


def write_rendered_manifests(rendered: RenderedManifests, output_dir: Path) -> dict[str, Path]:
    """Atomically write all rendered manifest files with deterministic UTF-8 LF encoding."""
    target_dir = Path(output_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for filename, content in sorted(rendered.files.items()):
        dest = target_dir / filename
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{filename}.",
                suffix=".tmp",
                dir=target_dir,
                delete=False,
            ) as fh:
                tmp_path = Path(fh.name)
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, dest)
            tmp_path = None
            written[filename] = dest
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
    return written


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render and validate deterministic Windows MSIX, Inno Setup, and Winget release manifests."
    )
    parser.add_argument(
        "--version",
        required=True,
        help="Release version (X.Y.Z or MSIX X.Y.Z.0, e.g. 0.6.0)",
    )
    parser.add_argument(
        "--publisher",
        default=DEFAULT_PUBLISHER,
        help="Publisher Distinguished Name (CN=...) or display name",
    )
    parser.add_argument(
        "--publisher-display-name",
        default=None,
        help="Optional explicit publisher display name override",
    )
    parser.add_argument(
        "--installer-sha256",
        default=None,
        help="64-hex SHA-256 checksum of the Windows installer (defaults to 64 zeros for preview validation)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory for rendered manifests (default: build/windows-manifests)",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Render and validate all manifests in memory without writing files",
    )
    parser.add_argument(
        "--templates-dir",
        type=Path,
        default=DEFAULT_TEMPLATES_DIR,
        help="Directory containing Windows manifest templates",
    )
    parser.add_argument(
        "--msix-version",
        default=None,
        help="Optional explicit MSIX X.Y.Z.0 version override",
    )
    parser.add_argument(
        "--project-url",
        default=DEFAULT_PROJECT_URL,
        help="HTTPS project repository URL",
    )
    parser.add_argument(
        "--installer-url",
        default=None,
        help="Optional explicit HTTPS installer download URL",
    )
    parser.add_argument(
        "--staging-dir",
        default=DEFAULT_STAGING_DIR,
        help="Relative portable staging directory path for Inno Setup",
    )
    parser.add_argument(
        "--output-subdir",
        default=DEFAULT_INSTALLER_OUTPUT_SUBDIR,
        help="Relative installer output directory path for Inno Setup",
    )
    parser.add_argument(
        "--setup-icon-file",
        default=None,
        help="Relative .ico path for Inno Setup SetupIconFile (default: <staging_dir>\\assets\\idm-app.ico)",
    )
    parser.add_argument(
        "--license",
        dest="license_text",
        default=DEFAULT_LICENSE,
        help="License string for Winget manifest",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        rendered = render_windows_release_manifests(
            version=args.version,
            publisher=args.publisher,
            publisher_display_name=args.publisher_display_name,
            installer_sha256=args.installer_sha256,
            templates_dir=args.templates_dir,
            msix_version_override=args.msix_version,
            project_url=args.project_url,
            installer_url=args.installer_url,
            staging_dir=args.staging_dir,
            output_subdir=args.output_subdir,
            setup_icon_file=args.setup_icon_file,
            license_text=args.license_text,
        )
        written_paths: dict[str, str] = {}
        if not args.validate_only:
            written = write_rendered_manifests(rendered, args.output_dir)
            written_paths = {k: str(v) for k, v in written.items()}
    except ManifestValidationError as exc:
        print(f"[IDM manifests] Validation failed: {exc}", file=sys.stderr)
        return 1

    report: dict[str, object] = {
        "status": "ok",
        "mode": "validate_only" if args.validate_only else "rendered",
        "app_version": rendered.app_version,
        "msix_version": rendered.msix_version,
        "publisher_dn": rendered.publisher_dn,
        "publisher_display_name": rendered.publisher_display_name,
        "installer_sha256": rendered.installer_sha256,
        "installer_sha256_is_placeholder": rendered.installer_sha256_is_placeholder,
        "artifacts": sorted(rendered.files.keys()),
        "sha256": rendered.sha256_digests,
    }
    if written_paths:
        report["output_dir"] = str(Path(args.output_dir).resolve())
        report["written_files"] = written_paths
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
