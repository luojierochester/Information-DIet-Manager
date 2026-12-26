# Module Note

`src/lsj` is the **active analysis implementation** directory (pipeline modules in `src/lsj/src/main.py`, optional experimental ML/NLP requirements in `src/lsj/requirements.txt`, and tests in `src/lsj/tests/`).

- Semantic entrypoint shim: `src/analysis_engine/main.py` (re-exports `cli_main` and `main` from `src.lsj.src.main`)
- Recommended CLI command: `python scripts/run_analysis.py ...` (or `python -m src.analysis_engine.main ...`)

This file retains its historical filename (`README_LEGACY.md`) for link compatibility; despite the filename, active analysis code lives here rather than in the `src/analysis_engine` shim.
