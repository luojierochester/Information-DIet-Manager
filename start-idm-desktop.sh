#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$SCRIPT_DIR"

export PYTHONNOUSERSITE=1
unset PYTHONPATH

CHECK_ONLY=0
EXPECT_PORT_VAL=0
CHECK_PORT_ARGS=()
FORWARD_ARGS=()

for arg; do
  if [[ "$EXPECT_PORT_VAL" -eq 1 ]]; then
    CHECK_PORT_ARGS+=(--port "$arg")
    FORWARD_ARGS+=("$arg")
    EXPECT_PORT_VAL=0
    continue
  fi
  case "$arg" in
    -h|--help)
      cat <<'EOF'
Usage: ./start-idm-desktop.sh [--check-only] [--demo] [--port <N>] [--no-open] [--headless-check] [--autostart {on,off,status}]

Options:
  --check-only             Bootstrap .venv + frontend assets and run --headless-check without opening UI
  --demo                   Launch in an isolated ephemeral demo sandbox (never touches personal data)
  --port <N>               Preferred loopback port (1-65535; defaults to 8000, or 8010 for --demo)
  --no-open                Start local desktop service without opening a browser window
  --headless-check         Run automated loopback + PKCE self-check and exit
  --autostart <action>     Manage login autostart (on, off, status) and exit
  -h, --help               Show this help message and exit
EOF
      exit 0
      ;;
    --check-only)
      CHECK_ONLY=1
      ;;
    --port)
      EXPECT_PORT_VAL=1
      FORWARD_ARGS+=("$arg")
      ;;
    --port=*)
      CHECK_PORT_ARGS+=("$arg")
      FORWARD_ARGS+=("$arg")
      ;;
    *)
      FORWARD_ARGS+=("$arg")
      ;;
  esac
done

py_supports_min_version() {
  local py_bin="$1"
  "$py_bin" -s -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

py_is_cpython_312() {
  local py_bin="$1"
  "$py_bin" -s -c 'import platform, sys; ok = (platform.python_implementation().lower() == "cpython" and sys.version_info[:2] == (3, 12)); raise SystemExit(0 if ok else 1)' >/dev/null 2>&1
}

find_base_python() {
  local cand=""
  local resolved=""
  for cand in \
    python3.12 \
    /opt/homebrew/bin/python3.12 \
    /usr/local/bin/python3.12 \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12; do
    if [[ "$cand" == /* ]]; then
      if [[ -x "$cand" ]] && py_is_cpython_312 "$cand"; then
        printf '%s\n' "$cand"
        return 0
      fi
    else
      resolved="$(command -v "$cand" 2>/dev/null || true)"
      if [[ -n "$resolved" ]] && py_is_cpython_312 "$resolved"; then
        printf '%s\n' "$resolved"
        return 0
      fi
    fi
  done

  for cand in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if [[ "$cand" == /* ]]; then
      if [[ -x "$cand" ]] && py_supports_min_version "$cand"; then
        printf '%s\n' "$cand"
        return 0
      fi
    else
      resolved="$(command -v "$cand" 2>/dev/null || true)"
      if [[ -n "$resolved" ]] && py_supports_min_version "$resolved"; then
        printf '%s\n' "$resolved"
        return 0
      fi
    fi
  done

  return 1
}

VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"

if [[ -x "$VENV_PY" ]]; then
  if ! py_supports_min_version "$VENV_PY"; then
    echo "[IDM] Existing $VENV_PY is older than Python 3.11. Remove .venv and re-run this launcher." >&2
    exit 1
  fi
elif [[ -f "$VENV_DIR/Scripts/python.exe" ]]; then
  echo "[IDM] Existing $VENV_DIR appears to be a Windows virtual environment ($VENV_DIR/Scripts/python.exe)." >&2
  echo "[IDM] Remove or separate .venv before running the POSIX/WSL launcher to avoid overwriting it." >&2
  exit 1
else
  BASE_PY="$(find_base_python || true)"
  if [[ -z "$BASE_PY" ]]; then
    echo "[IDM] Python 3.11+ (CPython 3.12 recommended for SHA-256 hash-locked installs) was not found." >&2
    echo "[IDM] macOS: brew install python@3.12" >&2
    echo "[IDM] Ubuntu/Debian: sudo apt install python3.12 python3.12-venv" >&2
    exit 1
  fi
  echo "[IDM] Creating isolated virtual environment at $VENV_DIR using $BASE_PY ..."
  if ! "$BASE_PY" -s -m venv "$VENV_DIR"; then
    rm -rf -- "$VENV_DIR"
    echo "[IDM] Failed to create virtual environment at $VENV_DIR (removed incomplete .venv)." >&2
    echo "[IDM] Ubuntu/Debian: sudo apt install python3.12-venv" >&2
    exit 1
  fi
  if ! "$VENV_PY" -s -m pip --version >/dev/null 2>&1; then
    rm -rf -- "$VENV_DIR"
    echo "[IDM] Newly created virtual environment at $VENV_DIR is missing pip (removed incomplete .venv)." >&2
    echo "[IDM] Ubuntu/Debian: sudo apt install python3.12-venv" >&2
    exit 1
  fi
fi

if ! "$VENV_PY" -s -c "import fastapi, uvicorn, pydantic, python_multipart" >/dev/null 2>&1; then
  if ! "$VENV_PY" -s -m pip --version >/dev/null 2>&1; then
    echo "[IDM] Virtual environment at $VENV_DIR is missing pip (incomplete .venv)." >&2
    echo "[IDM] Ubuntu/Debian: sudo apt install python3.12-venv" >&2
    echo "[IDM] Remove the broken environment (rm -rf \"$VENV_DIR\") and re-run this launcher." >&2
    exit 1
  fi
  if py_is_cpython_312 "$VENV_PY"; then
    echo "[IDM] Installing minimal runtime dependencies from SHA-256 hash locks (CPython 3.12)..."
    PIP_CONFIG_FILE=/dev/null "$VENV_PY" -s -m pip --isolated install \
      --no-input --disable-pip-version-check \
      --index-url https://pypi.org/simple \
      --only-binary=:all: --require-hashes \
      -r "$SCRIPT_DIR/requirements/locks/installer.txt"
    PIP_CONFIG_FILE=/dev/null "$VENV_PY" -s -m pip --isolated install \
      --no-input --disable-pip-version-check \
      --index-url https://pypi.org/simple \
      --only-binary=:all: --require-hashes \
      -r "$SCRIPT_DIR/requirements/locks/runtime-windows-py312.txt"
  else
    PY_VER="$("$VENV_PY" -s -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    echo "[IDM] Notice: detected Python $PY_VER (SHA-256 lock files target CPython 3.12)." >&2
    echo "[IDM] Installing pinned requirements-runtime.txt with --only-binary=:all: ..." >&2
    PIP_CONFIG_FILE=/dev/null "$VENV_PY" -s -m pip --isolated install \
      --no-input --disable-pip-version-check \
      --index-url https://pypi.org/simple \
      --only-binary=:all: \
      -r "$SCRIPT_DIR/requirements-runtime.txt"
  fi
fi

DIST_DIR="${IDM_FRONTEND_DIST:-$SCRIPT_DIR/frontend/dist}"
if [[ ! -f "$DIST_DIR/index.html" ]]; then
  if [[ -n "${IDM_FRONTEND_DIST:-}" ]]; then
    echo "[IDM] IDM_FRONTEND_DIST is set to '$DIST_DIR', but index.html is missing." >&2
    exit 1
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "[IDM] frontend/dist/index.html is missing and npm was not found on PATH." >&2
    echo "[IDM] Install Node.js 20+ (LTS) and run: npm --prefix frontend ci && npm --prefix frontend run build" >&2
    exit 1
  fi
  echo "[IDM] Building frontend static workspace bundle..."
  if [[ ! -d "$SCRIPT_DIR/frontend/node_modules" ]]; then
    npm --prefix "$SCRIPT_DIR/frontend" ci
  fi
  npm --prefix "$SCRIPT_DIR/frontend" run build
fi

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  exec "$VENV_PY" -s "$SCRIPT_DIR/scripts/run_desktop.py" --headless-check ${CHECK_PORT_ARGS[@]+"${CHECK_PORT_ARGS[@]}"}
fi

exec "$VENV_PY" -s "$SCRIPT_DIR/scripts/run_desktop.py" ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}
