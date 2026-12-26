# Module Note

`src/hyh` is the **active backend implementation** directory (FastAPI app, SQLite storage, sidecars, security, pairing, search, and tests).

- Semantic entrypoint shim: `src/backend_api/app.py` (re-exports `src.hyh.app:app`)
- Recommended startup commands:
  - Desktop launcher: `Start-IDM-Desktop.bat` / `python scripts/run_desktop.py`
  - API server: `python scripts/run_backend.py` (single-process, no `--reload`)

This file retains its historical filename (`README_LEGACY.md`) for link compatibility; despite the filename, active backend code lives here rather than in the `src/backend_api` shim.
