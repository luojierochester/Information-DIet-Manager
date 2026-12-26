"""Tests for scripts/verify_paper_draft.py and docs/research/paper_draft/main_lncs.tex."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import verify_paper_draft as vpd  # noqa: E402

REAL_TEX = ROOT / "docs" / "research" / "paper_draft" / "main_lncs.tex"
REAL_BIB = ROOT / "docs" / "research" / "references.bib"
SCRIPT_PATH = ROOT / "scripts" / "verify_paper_draft.py"


def _write_pair(tmp_path: Path, tex: str, bib: str | None = None) -> tuple[Path, Path]:
    tex_path = tmp_path / "draft.tex"
    bib_path = tmp_path / "refs.bib"
    tex_path.write_text(tex, encoding="utf-8")
    if bib is None:
        bib = (
            "@article{known2024,\n"
            "  author = {Doe, Jane},\n"
            "  title = {A Known Paper},\n"
            "  year = {2024}\n"
            "}\n"
        )
    bib_path.write_text(bib, encoding="utf-8")
    return tex_path, bib_path


def test_real_main_lncs_passes_verifier() -> None:
    report = vpd.verify_paper_draft(REAL_TEX, REAL_BIB)
    assert report["ok"] is True, json.dumps(report["errors"], indent=2)
    assert report["error_count"] == 0
    assert report["stats"]["unique_citations"] >= 25
    assert report["stats"]["label_count"] >= 10
    assert report["stats"]["tbd_count"] > 0
    assert report["errors"]["forbidden_leaks"] == []
    assert report["errors"]["email_leaks"] == []


def test_real_main_lncs_cli_exit_zero_and_json() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["error_count"] == 0


def test_catches_missing_cite_key(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
Valid \cite{known2024} and bad \citep[see]{missing_key_2099}.
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is False
    keys = [e["detail"] for e in report["errors"]["missing_citations"]]
    assert len(keys) == 1
    assert "missing_key_2099" in keys[0]


def test_catches_dangling_ref(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
\section{Intro}\label{sec:intro}
See Section~\ref{sec:intro} and Eq.~\eqref{eq:nonexistent}.
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is False
    dangling = report["errors"]["dangling_refs"]
    assert len(dangling) == 1
    assert "eq:nonexistent" in dangling[0]["detail"]


def test_catches_unbalanced_begin_end_and_braces(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
\begin{itemize}
  \item Broken {brace
\end{enumerate}
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is False
    assert len(report["errors"]["env_errors"]) >= 1
    assert len(report["errors"]["brace_errors"]) >= 1


def test_catches_synthetic_smoke_only_leak_including_comments(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
% Accidental comment leak: SYNTHETIC_SMOKE_ONLY
Hello world.
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is False
    leaks = report["errors"]["forbidden_leaks"]
    assert any("SYNTHETIC_SMOKE_ONLY" in item["detail"] for item in leaks)


def test_catches_author_username_and_path_leaks_cli_nonzero(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
Repo: https://github.com/luojierochester/demo
Helper: lkjing2021345
Path: C:\Users\someone\notes.txt
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--tex", str(tex_path), "--bib", str(bib_path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    details = " | ".join(item["detail"] for item in payload["errors"]["forbidden_leaks"])
    assert "luojierochester" in details
    assert "lkjing2021345" in details
    assert "C:\\Users\\" in details


def test_ignores_comments_for_cites_and_handles_escaped_percent_and_braces(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
100\% accurate \cite{known2024} with literal \{braces\}. % \cite{commented_out_key}
Line break then comment \\% \ref{commented_out_ref}
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is True, json.dumps(report["errors"], indent=2)
    assert report["stats"]["unique_citations"] == 1


def test_catches_email_leak_and_extra_forbidden_token(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
Contact: researcher@university.edu
Institution: SecretLabName
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(
        tex_path,
        bib_path,
        extra_forbidden_tokens=("SecretLabName",),
    )
    assert report["ok"] is False
    assert len(report["errors"]["email_leaks"]) == 1
    assert any("SecretLabName" in item["detail"] for item in report["errors"]["forbidden_leaks"])


def test_fail_on_tbd_flag(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\newcommand{\TBD}[1]{[TBD: #1]}
\begin{document}
Score: \TBD{pending}
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    assert vpd.verify_paper_draft(tex_path, bib_path, fail_on_tbd=False)["ok"] is True
    strict_report = vpd.verify_paper_draft(tex_path, bib_path, fail_on_tbd=True)
    assert strict_report["ok"] is False
    assert strict_report["stats"]["tbd_count"] == 1


def test_verbatim_state_machine_handles_percent_in_verb_stray_end_and_post_end(tmp_path: Path) -> None:
    tex = r"""
\documentclass{article}
\begin{document}
Safe \verb|a%b| then \cite{missing_after_verb_pct}.
Literal \verb|\end{verbatim}| is fine.
\begin{verbatim}
ignored \cite{inside_verbatim}
\end{verbatim} \cite{missing_after_end} % \cite{commented_after_end}
\end{verbatim}
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, tex)
    report = vpd.verify_paper_draft(tex_path, bib_path)
    assert report["ok"] is False
    missing = [e["detail"] for e in report["errors"]["missing_citations"]]
    assert any("missing_after_verb_pct" in m for m in missing)
    assert any("missing_after_end" in m for m in missing)
    assert not any("inside_verbatim" in m for m in missing)
    assert not any("commented_after_end" in m for m in missing)
    assert any("unexpected_end_env" == e["kind"] for e in report["errors"]["env_errors"])


def test_drive_letter_regex_avoids_false_positives_and_catches_real_paths(tmp_path: Path) -> None:
    clean_tex = r"""
\documentclass{article}
\begin{document}
Method:\\ see URL https://example.org/id:/item and word end:\text{ok}.
\end{document}
"""
    tex_path, bib_path = _write_pair(tmp_path, clean_tex)
    clean_report = vpd.verify_paper_draft(tex_path, bib_path)
    assert clean_report["errors"]["forbidden_leaks"] == []

    leak_tex = r"""
\documentclass{article}
\begin{document}
Local path d:\private\data and (D:/alt/path).
\end{document}
"""
    tex_path.write_text(leak_tex, encoding="utf-8")
    leak_report = vpd.verify_paper_draft(tex_path, bib_path)
    leaks = [item["detail"] for item in leak_report["errors"]["forbidden_leaks"]]
    assert len(leaks) == 2
    assert any("d:\\" in msg for msg in leaks)
    assert any("D:/" in msg for msg in leaks)
