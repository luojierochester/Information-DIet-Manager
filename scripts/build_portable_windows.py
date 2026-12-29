"""Build a standalone Windows x64 Portable Release Bundle for Information Diet Manager.

Produces ``InformationDietManager-Windows-x64-Portable.zip`` (+ ``.sha256``) containing:
- Pre-built Spatial Liquid Glass ``frontend/dist`` static assets
- Clean ``chrome-extension/`` unpacked folder (excluding ``node_modules`` & ``tests``)
- Application runtime source (``src/``, ``scripts/``, ``Start-IDM-Desktop.bat``)
- Optional embedded official Windows AMD64 CPython 3.12 + SHA-256 hash-locked wheels
  under ``runtime/python/`` so end users need neither Python nor Node.js installed.

Never writes into tracked paths; defaults to untracked ``build/portable/``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
from typing import Iterable, List, Optional
from urllib.parse import urlparse
import urllib.request
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_EMBED_PYTHON_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
# Official SHA-256 checksum for python-3.12.10-embed-amd64.zip from python.org.
DEFAULT_EMBED_PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FIXED_FILE_MODE = 0o100644
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

EXTENSION_RUNTIME_FILES = (
    "manifest.json",
    "_locales/en/messages.json",
    "_locales/zh_CN/messages.json",
    "background.js",
    "collector-core.js",
    "content.js",
    "popup.html",
    "popup.css",
    "popup.js",
    "readability.js",
    "readability.provenance.json",
    "NOTICE",
    "THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt",
    "PRIVACY.md",
    "privacy.html",
    "icons/icon-16.png",
    "icons/icon-32.png",
    "icons/icon-48.png",
    "icons/icon-128.png",
)

RUNTIME_SCRIPTS = (
    "run_desktop.py",
    "run_backend.py",
    "run_analysis.py",
    "rotate_local_keys.py",
    "seed_demo_showcase.py",
    "windows_bootstrap.ps1",
)

FORBIDDEN_DIR_NAMES = {
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "tests",
    ".pytest_cache",
    "output",
    "models",
    "training_data",
}
SITE_PACKAGES_EXEMPT_DIR_NAMES = frozenset({"tests", "output", "models", "build"})

FORBIDDEN_FILE_PATTERNS = (
    re.compile(r"\.(?:db|sqlite|sqlite3|fts5)(?:-(?:wal|shm|journal)|\.lock)?$", re.IGNORECASE),
    re.compile(r"\.lock$", re.IGNORECASE),
    re.compile(r"(?:^|\.)credentials\.json(?:\.(?:[0-9a-f]+\.)?new)?$", re.IGNORECASE),
    re.compile(r"(?:^|\.)diet_mode\.json(?:\.(?:[0-9a-f]+\.)?tmp)?$", re.IGNORECASE),
    re.compile(r"(?:^|\.)llm_config\.json(?:\.(?:[0-9a-f]+\.)?tmp)?$", re.IGNORECASE),
    re.compile(r"(?:^|\.)desktop\.instance\.json(?:\.(?:[0-9a-f]+\.)?tmp)?$", re.IGNORECASE),
    re.compile(r"(?:^|.*)\.env(?:\..+)?$", re.IGNORECASE),
    re.compile(r"\.(?:pyc|pyo|safetensors|onnx|pt|pth|bin)$", re.IGNORECASE),
)

QUICKSTART_TXT = """====================================================================
Information Diet Manager · Windows 免安装便携版快速上手指南
“Manage the information you take in every day just like your diet.”
（像管理日常饮食一样管理你每天摄入的信息。）
====================================================================

【第一步：一键启动工作台】
1. 将本压缩包完整解压到任意非临时文件夹（例如 D:\\Apps\\IDM）。
2. 双击目录中的 Start-IDM-Desktop.bat：
   - 右下角系统托盘会出现驻留图标，并自动打开已免密解锁的信息饮食工作台。
   - 右键点击托盘图标，可随时切换食谱模式、打开数据目录或创建桌面快捷方式。
   - 想在挂载扩展前先预览完整的多日星图、饮食回执与营养成分表效果，可双击 Start-IDM-Demo.bat
     启动临时隔离演示沙盒（不触碰你的个人数据库）。

【第二步：挂载 Chrome 随身信息饮食表扩展（仅首次需操作一次）】
1. 在 Chrome 地址栏输入 chrome://extensions/ 并回车。
2. 打开页面右上角的「开发者模式」开关。
3. 点击左上角「加载已解压的扩展程序」，选择本目录下的 chrome-extension 文件夹
   （也可以右键右下角托盘图标 -> 点击「打开浏览器扩展目录」直接定位）。
4. 点击浏览器右上角扩展图标 -> 在首次开启提示横幅中按需选择「仅授权当前站点」或「授权所有网站」
   （v0.6.0 采用按需最小权限，未授权的网站不会被读取）-> 点击「一键握手配对本机工作台」
   -> 在弹出的系统确认框点「是」，再点击右上角「开启」即可开始静默记录与净菜提纯！

【隐私说明】
你的全部浏览记录默认保存在当前 Windows 用户的 %LOCALAPPDATA%\\InformationDietManager\\
私有目录下，100% 本地运行，不向任何云端上传个人历史。
"""


def _host_is_windows() -> bool:
    return os.name == "nt"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _copy_filtered_tree(src: Path, dst: Path) -> None:
    if not src.is_dir():
        raise FileNotFoundError(f"Expected source directory missing: {src}")
    dst.mkdir(parents=True, exist_ok=True)
    for entry in sorted(src.iterdir(), key=lambda p: p.name):
        if entry.name in FORBIDDEN_DIR_NAMES or (entry.name.startswith(".") and entry.name != ".env.example"):
            continue
        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
            raise RuntimeError(f"Refusing symlink or junction in portable bundle source: {entry}")
        target = dst / entry.name
        if entry.is_dir():
            _copy_filtered_tree(entry, target)
        elif entry.is_file():
            if entry.name != ".env.example" and any(pat.search(entry.name) for pat in FORBIDDEN_FILE_PATTERNS):
                continue
            shutil.copy2(entry, target)


def configure_embedded_pth(embed_dir: Path) -> Path:
    pth_files = sorted(embed_dir.glob("python*._pth"))
    pth_path = pth_files[0] if pth_files else (embed_dir / "python312._pth")
    zip_candidates = sorted(embed_dir.glob("python*.zip"))
    stdlib_zip = zip_candidates[0].name if zip_candidates else "python312.zip"
    content = "\n".join(
        [
            stdlib_zip,
            ".",
            "Lib/site-packages",
            "../..",
            "import site",
            "",
        ]
    )
    pth_path.write_text(content, encoding="utf-8", newline="\n")
    return pth_path


def audit_portable_staging_tree(staging_dir: Path) -> List[str]:
    violations: List[str] = []
    for path in sorted(staging_dir.rglob("*")):
        rel = path.relative_to(staging_dir).as_posix()
        parts = rel.split("/")
        in_site_packages = (
            len(parts) > 4
            and tuple(p.lower() for p in parts[:4]) == ("runtime", "python", "lib", "site-packages")
        )
        blocked_dir = False
        for idx, part in enumerate(parts[:-1]):
            if part in FORBIDDEN_DIR_NAMES:
                if in_site_packages and idx >= 4 and part in SITE_PACKAGES_EXEMPT_DIR_NAMES:
                    continue
                violations.append(f"forbidden directory in bundle: {rel}")
                blocked_dir = True
                break
        if blocked_dir:
            continue
        if path.is_file() and any(pat.search(path.name) for pat in FORBIDDEN_FILE_PATTERNS):
            if path.name == ".env.example":
                continue
            # Python packages in site-packages legitimately use .pth path-configuration files.
            if in_site_packages and path.suffix.lower() == ".pth":
                continue
            violations.append(f"forbidden runtime/secret file in bundle: {rel}")
    required = (
        "Start-IDM-Desktop.bat",
        "Start-IDM-Demo.bat",
        "assets/idm-app.ico",
        "frontend/dist/index.html",
        "chrome-extension/manifest.json",
        "chrome-extension/_locales/en/messages.json",
        "chrome-extension/_locales/zh_CN/messages.json",
        "chrome-extension/popup.html",
        "chrome-extension/NOTICE",
        "chrome-extension/THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt",
        "chrome-extension/PRIVACY.md",
        "chrome-extension/privacy.html",
        "chrome-extension/icons/icon-128.png",
        "scripts/run_desktop.py",
        "src/backend_api/app.py",
        "src/hyh/schema.sql",
    )
    for req in required:
        if not (staging_dir / req).is_file():
            violations.append(f"missing required bundle asset: {req}")
    return violations


def assemble_portable_layout(
    source_root: Path,
    staging_dir: Path,
    *,
    auto_build_frontend: bool = True,
    dist_override: Optional[Path] = None,
) -> None:
    dist_dir = dist_override if dist_override is not None else (source_root / "frontend" / "dist")
    if not (dist_dir / "index.html").is_file():
        if not auto_build_frontend or dist_override is not None:
            raise RuntimeError("frontend/dist/index.html is missing; run 'npm --prefix frontend run build' first.")
        npm_exe = shutil.which("npm")
        if not npm_exe:
            raise RuntimeError("frontend/dist is missing and npm is not on PATH.")
        frontend_dir = source_root / "frontend"
        if not (frontend_dir / "node_modules").is_dir():
            subprocess.check_call([npm_exe, "--prefix", str(frontend_dir), "ci"])
        subprocess.check_call([npm_exe, "--prefix", str(frontend_dir), "run", "build"])

    if staging_dir.is_symlink() or (hasattr(staging_dir, "is_junction") and staging_dir.is_junction()):
        raise RuntimeError(f"Refusing to remove symlink or junction staging directory: {staging_dir}")
    resolved_source = source_root.resolve()
    resolved_dist = dist_dir.resolve()
    resolved_staging = staging_dir.resolve()
    if resolved_staging == resolved_staging.parent:
        raise RuntimeError(f"Refusing to use filesystem root as staging directory: {resolved_staging}")
    if resolved_source.is_relative_to(resolved_staging):
        raise RuntimeError(f"Refusing to remove staging directory containing source_root: {resolved_staging}")
    if resolved_dist.is_relative_to(resolved_staging):
        raise RuntimeError(f"Refusing to remove staging directory containing dist_override: {resolved_staging}")

    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    # 1. Runtime scripts (validated up front)
    scripts_dst = staging_dir / "scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for script_name in RUNTIME_SCRIPTS:
        script_src = source_root / "scripts" / script_name
        if not script_src.is_file():
            raise FileNotFoundError(f"Missing required runtime script: {script_src}")
        shutil.copy2(script_src, scripts_dst / script_name)

    # 2. Root launchers & docs
    required_root_files = ("Start-IDM-Desktop.bat", "Start-IDM-Demo.bat")
    optional_root_files = ("README.md", "AGENTS.md", "requirements-runtime.txt")
    for root_file in required_root_files:
        src_file = source_root / root_file
        if not src_file.is_file():
            raise FileNotFoundError(f"Missing required root file: {src_file}")
        shutil.copy2(src_file, staging_dir / root_file)
    for root_file in optional_root_files:
        src_file = source_root / root_file
        if src_file.is_file():
            shutil.copy2(src_file, staging_dir / root_file)
    (staging_dir / "快速上手指南.txt").write_text(QUICKSTART_TXT, encoding="utf-8", newline="\n")

    # 3. Hash locks (for reproducible local inspection/repair)
    locks_dst = staging_dir / "requirements" / "locks"
    locks_dst.mkdir(parents=True, exist_ok=True)
    for lock_name in ("installer.txt", "runtime-windows-py312.txt"):
        lock_src = source_root / "requirements" / "locks" / lock_name
        if lock_src.is_file():
            shutil.copy2(lock_src, locks_dst / lock_name)

    # 4. Backend & algorithm packages (tests & local artifacts stripped)
    for pkg in ("backend_api", "analysis_engine", "hyh", "lsj"):
        _copy_filtered_tree(source_root / "src" / pkg, staging_dir / "src" / pkg)

    # 5. Pre-compiled frontend static bundle + desktop icon asset
    _copy_filtered_tree(dist_dir, staging_dir / "frontend" / "dist")
    app_ico_src = source_root / "assets" / "idm-app.ico"
    if app_ico_src.is_file():
        (staging_dir / "assets").mkdir(parents=True, exist_ok=True)
        shutil.copy2(app_ico_src, staging_dir / "assets" / "idm-app.ico")

    # 6. Clean Chrome MV3 unpacked extension runtime files only
    ext_dst = staging_dir / "chrome-extension"
    ext_dst.mkdir(parents=True, exist_ok=True)
    for ext_file in EXTENSION_RUNTIME_FILES:
        src_ext = source_root / "chrome-extension" / ext_file
        if not src_ext.is_file():
            raise FileNotFoundError(f"Missing required extension file: {src_ext}")
        dst_ext = ext_dst / ext_file
        dst_ext.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_ext, dst_ext)

    violations = audit_portable_staging_tree(staging_dir)
    if violations:
        raise RuntimeError("Portable staging hygiene check failed:\n- " + "\n- ".join(violations))


def provision_embedded_python(
    source_root: Path,
    staging_dir: Path,
    *,
    embed_zip: Optional[Path] = None,
    embed_url: str = DEFAULT_EMBED_PYTHON_URL,
    expected_sha256: Optional[str] = None,
    host_python: str = sys.executable,
) -> Path:
    embed_dir = staging_dir / "runtime" / "python"
    embed_dir.mkdir(parents=True, exist_ok=True)

    cache_zip = embed_zip
    normalized_sha: Optional[str] = None
    if expected_sha256 is not None:
        normalized_sha = expected_sha256.strip().lower()
        if not _SHA256_HEX_RE.fullmatch(normalized_sha):
            raise ValueError(f"Invalid expected SHA-256 digest: {expected_sha256!r}")

    if cache_zip is None:
        parsed_url = urlparse(embed_url)
        if parsed_url.scheme != "https":
            raise ValueError("Embedded Python download URL must use HTTPS.")
        archive_name = Path(parsed_url.path).name
        if not parsed_url.path or parsed_url.path.endswith("/") or not archive_name.lower().endswith(".zip"):
            raise ValueError(f"Embedded Python download URL must point to a .zip archive: {embed_url!r}")
        if normalized_sha is None:
            if embed_url == DEFAULT_EMBED_PYTHON_URL:
                normalized_sha = DEFAULT_EMBED_PYTHON_SHA256
            else:
                raise ValueError(
                    "expected_sha256 is required when downloading embedded Python from a non-default URL."
                )
        cache_dir = staging_dir.parent / ".cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_zip = cache_dir / archive_name
        if not cache_zip.is_file():
            ctx = ssl.create_default_context()
            req = urllib.request.Request(embed_url, headers={"User-Agent": "IDM-Portable-Builder/1.0"})
            tmp_zip: Optional[Path] = None
            try:
                with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
                    if urlparse(resp.geturl()).scheme != "https":
                        raise RuntimeError(
                            f"Refusing non-HTTPS redirect for embedded Python archive: {resp.geturl()!r}"
                        )
                    with tempfile.NamedTemporaryFile(
                        mode="wb",
                        prefix=f".{cache_zip.name}.",
                        suffix=".tmp",
                        dir=cache_dir,
                        delete=False,
                    ) as out:
                        tmp_zip = Path(out.name)
                        shutil.copyfileobj(resp, out)
                actual = sha256_file(tmp_zip)
                if actual.lower() != normalized_sha:
                    raise RuntimeError(
                        f"Embedded Python SHA-256 mismatch: expected {normalized_sha}, got {actual}"
                    )
                os.replace(tmp_zip, cache_zip)
                tmp_zip = None
            finally:
                if tmp_zip is not None:
                    tmp_zip.unlink(missing_ok=True)

    if normalized_sha is not None:
        actual = sha256_file(cache_zip)
        if actual.lower() != normalized_sha:
            raise RuntimeError(f"Embedded Python SHA-256 mismatch: expected {normalized_sha}, got {actual}")

    embed_root = embed_dir.resolve()
    with zipfile.ZipFile(cache_zip, "r") as zf:
        for member in zf.infolist():
            if stat.S_ISLNK(member.external_attr >> 16):
                raise RuntimeError(f"Refusing symlink zip member in embed archive: {member.filename}")
            member_path = (embed_dir / member.filename).resolve()
            if not member_path.is_relative_to(embed_root):
                raise RuntimeError(f"Unsafe zip member path in embed archive: {member.filename}")
        zf.extractall(embed_dir)

    configure_embedded_pth(embed_dir)
    site_packages = embed_dir / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)

    lock_file = source_root / "requirements" / "locks" / "runtime-windows-py312.txt"
    subprocess.check_call(
        [
            host_python,
            "-m",
            "pip",
            "--isolated",
            "install",
            "--disable-pip-version-check",
            "--index-url",
            "https://pypi.org/simple",
            "--only-binary=:all:",
            "--require-hashes",
            "--no-deps",
            "--python-version",
            "3.12",
            "--platform",
            "win_amd64",
            "--implementation",
            "cp",
            "--abi",
            "cp312",
            "--target",
            str(site_packages),
            "-r",
            str(lock_file),
        ]
    )

    embedded_py = embed_dir / "python.exe"
    if embedded_py.is_file() and _host_is_windows():
        clean_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("IDM_")}
        subprocess.check_call(
            [str(embedded_py), "-B", "-I", str(staging_dir / "scripts" / "run_desktop.py"), "--headless-check"],
            cwd=str(staging_dir),
            env=clean_env,
        )
    # Strip __pycache__ and bytecode files across staging_dir after the check for a clean deterministic archive.
    for pycache in list(staging_dir.rglob("__pycache__")):
        shutil.rmtree(pycache, ignore_errors=True)
    for bytecode in list(staging_dir.rglob("*.pyc")) + list(staging_dir.rglob("*.pyo")):
        bytecode.unlink(missing_ok=True)
    return embedded_py


def create_portable_zip(staging_dir: Path, zip_path: Path) -> str:
    violations = audit_portable_staging_tree(staging_dir)
    if violations:
        raise RuntimeError("Refusing to archive dirty staging tree:\n- " + "\n- ".join(violations))
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    root_folder = "InformationDietManager"
    checksum_file = Path(str(zip_path) + ".sha256")
    tmp_zip: Optional[Path] = None
    tmp_sha: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{zip_path.name}.",
            suffix=".tmp",
            dir=zip_path.parent,
            delete=False,
        ) as raw_zip:
            tmp_zip = Path(raw_zip.name)
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            files = sorted(
                (p for p in staging_dir.rglob("*") if p.is_file()),
                key=lambda p: p.relative_to(staging_dir).as_posix(),
            )
            for file_path in files:
                arcname = f"{root_folder}/{file_path.relative_to(staging_dir).as_posix()}"
                info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = FIXED_FILE_MODE << 16
                zf.writestr(info, file_path.read_bytes())
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RuntimeError(f"Portable zip CRC check failed on member: {bad_member}")
        digest = sha256_file(tmp_zip)
        os.replace(tmp_zip, zip_path)
        tmp_zip = None
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=f".{checksum_file.name}.",
            suffix=".tmp",
            dir=checksum_file.parent,
            delete=False,
        ) as raw_sha:
            tmp_sha = Path(raw_sha.name)
            raw_sha.write(f"{digest}  {zip_path.name}\n")
        os.replace(tmp_sha, checksum_file)
        tmp_sha = None
        return digest
    finally:
        if tmp_zip is not None:
            tmp_zip.unlink(missing_ok=True)
        if tmp_sha is not None:
            tmp_sha.unlink(missing_ok=True)


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone Windows x64 Portable zip for IDM")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "build" / "portable",
        help="Untracked output directory (default: build/portable)",
    )
    parser.add_argument(
        "--layout-only",
        action="store_true",
        help="Assemble and verify application + frontend + extension bundle without downloading embeddable Python",
    )
    parser.add_argument("--embed-zip", type=Path, default=None, help="Local path to python-3.12.x-embed-amd64.zip")
    parser.add_argument("--embed-url", type=str, default=DEFAULT_EMBED_PYTHON_URL)
    parser.add_argument("--expected-embed-sha256", type=str, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)

    out_dir = args.output_dir.resolve()
    staging_dir = out_dir / "staging"
    zip_name = (
        "InformationDietManager-Windows-x64-AppLayout.zip"
        if args.layout_only
        else "InformationDietManager-Windows-x64-Portable.zip"
    )
    zip_path = out_dir / zip_name

    assemble_portable_layout(PROJECT_ROOT, staging_dir, auto_build_frontend=True)
    self_check_skipped_reason: Optional[str] = None
    if not args.layout_only:
        embedded_py = provision_embedded_python(
            PROJECT_ROOT,
            staging_dir,
            embed_zip=args.embed_zip,
            embed_url=args.embed_url,
            expected_sha256=args.expected_embed_sha256,
        )
        if not _host_is_windows():
            self_check_skipped_reason = (
                f"Cross-building Windows portable bundle on non-Windows host ({sys.platform}); "
                "embedded python.exe --headless-check was skipped."
            )
        elif not embedded_py.is_file():
            self_check_skipped_reason = "Embedded python.exe was not found; --headless-check was skipped."
    digest = create_portable_zip(staging_dir, zip_path)
    report: dict[str, object] = {
        "status": "ok",
        "mode": "layout_only" if args.layout_only else "standalone_portable",
        "archive": str(zip_path),
        "sha256": digest,
    }
    if self_check_skipped_reason is not None:
        report["self_check_skipped_reason"] = self_check_skipped_reason
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
