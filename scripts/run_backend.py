from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _create_ephemeral_demo_dir() -> Path:
    demo_dir = Path(tempfile.mkdtemp(prefix="idm-demo-")).resolve()
    if os.name != "nt":
        os.chmod(demo_dir, 0o700)
    return demo_dir


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the single-process local IDM API")
    parser.add_argument("--port", type=int, default=None, help="Loopback port (defaults to 8010 in --demo mode, else 8000)")
    parser.add_argument("--serve-ui", action="store_true", help="Serve compiled frontend/dist from the same process")
    parser.add_argument("--demo", action="store_true", help="Use an isolated temporary synthetic showcase database")
    parser.add_argument("--reload", action="store_true", help="Unsupported with single-process DB lock (rejected)")
    args = parser.parse_args(argv)

    port = (8010 if args.demo else 8000) if args.port is None else args.port
    if not 1 <= port <= 65535:
        parser.error("port must be between 1 and 65535")
    if args.reload:
        parser.error("--reload is incompatible with the single-process database ownership lock; restart manually after code changes.")

    demo_temp_dir: Path | None = None
    try:
        if args.demo:
            demo_temp_dir = _create_ephemeral_demo_dir()
            demo_db = demo_temp_dir / "idm_demo_showcase.sqlite3"
            # Set environment BEFORE importing src.hyh.db so invalid shell IDM_DB_PATH never crashes --demo.
            os.environ["IDM_DEMO_MODE"] = "1"
            os.environ["IDM_DB_PATH"] = str(demo_db)

            from scripts.seed_demo_showcase import seed_isolated_demo_database
            from src.hyh import db
            from src.hyh.security import protect_private_directory

            protect_private_directory(demo_temp_dir)
            db.DB_PATH = demo_db
            seed_isolated_demo_database(demo_db, force_reset=True)
        else:
            os.environ["IDM_DEMO_MODE"] = "0"

        if args.serve_ui:
            os.environ["IDM_SERVE_FRONTEND"] = "1"
            custom_dist = os.environ.get("IDM_FRONTEND_DIST", "").strip()
            dist_dir = Path(custom_dist) if custom_dist else (PROJECT_ROOT / "frontend" / "dist")
            if not (dist_dir / "index.html").is_file():
                print(
                    f"Warning: --serve-ui is enabled, but {dist_dir / 'index.html'} was not found. "
                    "Run 'npm --prefix frontend run build' to compile the web UI.",
                    file=sys.stderr,
                )
            from src.hyh.security import DEFAULT_ORIGINS

            existing = os.environ.get("IDM_FRONTEND_ORIGINS", DEFAULT_ORIGINS)
            unified = f"http://127.0.0.1:{port},http://localhost:{port}"
            origins = []
            seen: set[str] = set()
            for raw in f"{existing},{unified}".split(","):
                origin = raw.strip()
                if origin and origin not in seen:
                    seen.add(origin)
                    origins.append(origin)
            os.environ["IDM_FRONTEND_ORIGINS"] = ",".join(origins)

        import uvicorn

        uvicorn.run("src.backend_api.app:app", host="127.0.0.1", port=port, reload=False, proxy_headers=False)
        return 0
    finally:
        if demo_temp_dir is not None:
            shutil.rmtree(demo_temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
