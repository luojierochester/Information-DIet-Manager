"""Pure-stdlib static verifier for LaTeX research paper drafts.

Checks:
  1. Every \\cite / \\citep / \\citet (and common variants) key exists verbatim in
     docs/research/references.bib.
  2. Every \\ref / \\eqref / \\pageref / \\autoref / \\cref / \\Cref target matches
     a defined \\label{...} (with duplicate-label detection).
  3. Balanced \\begin{env} / \\end{env} pairs (skipping verbatim-like bodies).
  4. Balanced { / } braces (escape-aware, comment-stripped, skipping verbatim-like
     bodies and \\verb delimiters).
  5. Zero SYNTHETIC_SMOKE_ONLY leaks and zero double-blind leaks (configurable
     forbidden tokens + non-placeholder email heuristic) across RAW lines,
     including LaTeX % comments.

Emits a structured JSON report to stdout and exits non-zero on failure.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEX = ROOT / "docs" / "research" / "paper_draft" / "main_lncs.tex"
DEFAULT_BIB = ROOT / "docs" / "research" / "references.bib"

DEFAULT_FORBIDDEN_TOKENS: Tuple[str, ...] = (
    "SYNTHETIC_SMOKE_ONLY",
    "luojierochester",
    "lkjing2021345",
    "C:\\Users\\",
    "C:/Users/",
)
_DEFAULT_FORBIDDEN_REGEXES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("d:\\", re.compile(r"(?<![A-Za-z0-9])d:[\\/]", re.IGNORECASE)),
)

VERBATIM_ENVS: frozenset[str] = frozenset({"verbatim", "verbatim*", "lstlisting", "minted"})

_BIB_ENTRY_RE = re.compile(r"@\s*([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,")
_NON_REF_BIB_TYPES: frozenset[str] = frozenset({"comment", "string", "preamble"})

_CITE_CMD_RE = re.compile(
    r"\\(?P<cmd>cite|citep|citet|citealt|citealp|citeauthor|citeyear|Cite|Citep|Citet)\*?"
    r"(?:\s*\[[^\]]*\])*\s*\{(?P<keys>[^}]*)\}"
)
_LABEL_RE = re.compile(r"\\label\s*\{(?P<key>[^}]+)\}")
_REF_CMD_RE = re.compile(
    r"\\(?P<cmd>ref|eqref|pageref|autoref|cref|Cref|nameref)\s*\{(?P<keys>[^}]*)\}"
)
_ENV_TOKEN_RE = re.compile(r"\\(?P<kind>begin|end)\s*\{(?P<env>[^}]+)\}")
_TBD_RE = re.compile(r"\\TBD\s*\{")
_ACTIVE_INPUT_RE = re.compile(r"\\input\s*\{(?P<path>[^}]+)\}")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ALLOWED_EMAIL_DOMAINS: frozenset[str] = frozenset(
    {"example.com", "example.org", "example.net", "anonymous.org", "anonymous.edu", "invalid"}
)


@dataclass(frozen=True)
class VerifierFinding:
    kind: str
    detail: str
    line: int
    column: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "kind": self.kind,
            "detail": self.detail,
            "line": self.line,
        }
        if self.column is not None:
            out["column"] = self.column
        return out


def _is_escaped(text: str, idx: int) -> bool:
    """Return True iff text[idx] is preceded by an odd number of backslashes."""
    n_bs = 0
    pos = idx - 1
    while pos >= 0 and text[pos] == "\\":
        n_bs += 1
        pos -= 1
    return (n_bs % 2) == 1


def _strip_comment_from_line(line: str) -> str:
    """Strip unescaped % comments while preserving \\% and \\\\% semantics."""
    for i, ch in enumerate(line):
        if ch == "%" and not _is_escaped(line, i):
            return line[:i]
    return line


def _blank_verb_and_verbatim(lines: Sequence[str]) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Return comment-stripped lines with verbatim bodies and \\verb payloads masked.

    Uses a left-to-right state machine (verbatim env -> \\verb -> % comment) so
    delimiters never interfere across contexts while keeping line/column indices exact.
    Also reports unclosed verbatim environments and stray \\end{<verbatim>}.
    """
    cleaned: List[str] = []
    verbatim_errors: List[Dict[str, Any]] = []
    in_verbatim: Optional[Tuple[str, int]] = None

    for line_no, raw_line in enumerate(lines, start=1):
        out_chars = list(raw_line)
        n = len(raw_line)
        pos = 0
        while pos < n:
            if in_verbatim is not None:
                env_name, _start_line = in_verbatim
                end_pat = re.compile(r"\\end\s*\{" + re.escape(env_name) + r"\}")
                m_end = end_pat.search(raw_line, pos)
                if m_end is None:
                    for j in range(pos, n):
                        out_chars[j] = " "
                    pos = n
                else:
                    for j in range(pos, m_end.start()):
                        out_chars[j] = " "
                    pos = m_end.end()
                    in_verbatim = None
                continue

            # Normal mode: find earliest unescaped '%', '\verb', or '\begin|\end{verbatim-like}'
            next_pct = -1
            for i in range(pos, n):
                if raw_line[i] == "%" and not _is_escaped(raw_line, i):
                    next_pct = i
                    break

            next_verb = -1
            search_pos = pos
            while search_pos < n:
                idx = raw_line.find("\\verb", search_pos)
                if idx == -1:
                    break
                after = idx + 5
                if after < n and raw_line[after] == "*":
                    after += 1
                if after < n and not raw_line[after].isalpha() and not _is_escaped(raw_line, idx):
                    next_verb = idx
                    break
                search_pos = idx + 5

            next_env: Optional[re.Match[str]] = None
            env_search = pos
            while env_search < n:
                m_env = _ENV_TOKEN_RE.search(raw_line, env_search)
                if m_env is None:
                    break
                if (
                    m_env.group("env").strip() in VERBATIM_ENVS
                    and not _is_escaped(raw_line, m_env.start())
                ):
                    next_env = m_env
                    break
                env_search = m_env.end()

            candidates: List[Tuple[int, str]] = []
            if next_pct != -1:
                candidates.append((next_pct, "pct"))
            if next_verb != -1:
                candidates.append((next_verb, "verb"))
            if next_env is not None:
                candidates.append((next_env.start(), "env"))
            if not candidates:
                break

            earliest_pos, kind = min(candidates, key=lambda item: item[0])
            if kind == "pct":
                for j in range(earliest_pos, n):
                    out_chars[j] = " "
                pos = n
            elif kind == "verb":
                after = earliest_pos + 5
                if after < n and raw_line[after] == "*":
                    after += 1
                delim = raw_line[after]
                close_idx = raw_line.find(delim, after + 1)
                if close_idx != -1:
                    for j in range(after + 1, close_idx):
                        out_chars[j] = " "
                    pos = close_idx + 1
                else:
                    pos = after + 1
            else:
                assert next_env is not None
                env_name = next_env.group("env").strip()
                if next_env.group("kind") == "begin":
                    in_verbatim = (env_name, line_no)
                else:
                    verbatim_errors.append(
                        VerifierFinding(
                            "unexpected_end_env",
                            f"Unexpected \\end{{{env_name}}} with no matching \\begin",
                            line_no,
                            next_env.start() + 1,
                        ).to_dict()
                    )
                pos = next_env.end()

        cleaned.append("".join(out_chars))

    if in_verbatim is not None:
        env_name, start_line = in_verbatim
        verbatim_errors.append(
            VerifierFinding("unclosed_env", f"Unclosed \\begin{{{env_name}}}", start_line).to_dict()
        )
    return cleaned, verbatim_errors


def extract_bib_keys(bib_text: str) -> Set[str]:
    """Extract entry citation keys from BibTeX content (ignoring % comment lines)."""
    keys: Set[str] = set()
    for line in bib_text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("%"):
            continue
        for match in _BIB_ENTRY_RE.finditer(line):
            entry_type = match.group(1).strip().lower()
            if entry_type in _NON_REF_BIB_TYPES:
                continue
            key = match.group(2).strip()
            if key:
                keys.add(key)
    return keys


def _load_forbidden_tokens(
    extra_tokens: Sequence[str],
    tokens_file: Optional[Path],
) -> List[str]:
    seen: Set[str] = set()
    tokens: List[str] = []

    def _add(tok: str) -> None:
        clean = tok.strip()
        if not clean:
            return
        low = clean.lower()
        if low not in seen:
            seen.add(low)
            tokens.append(clean)

    for tok in DEFAULT_FORBIDDEN_TOKENS:
        _add(tok)
    for tok in extra_tokens:
        _add(tok)
    if tokens_file is not None:
        for raw_line in tokens_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                _add(line)
    return tokens


def verify_paper_draft(
    tex_path: Path,
    bib_path: Path,
    *,
    extra_forbidden_tokens: Sequence[str] = (),
    forbidden_tokens_file: Optional[Path] = None,
    check_emails: bool = True,
    fail_on_tbd: bool = False,
) -> Dict[str, Any]:
    """Run all static integrity checks against a LaTeX draft and BibTeX file."""
    tex_text = tex_path.read_text(encoding="utf-8")
    bib_text = bib_path.read_text(encoding="utf-8")
    raw_lines = tex_text.splitlines()

    bib_keys = extract_bib_keys(bib_text)
    cleaned_lines, verbatim_errors = _blank_verb_and_verbatim(raw_lines)
    forbidden_tokens = _load_forbidden_tokens(extra_forbidden_tokens, forbidden_tokens_file)

    missing_citations: List[Dict[str, Any]] = []
    dangling_refs: List[Dict[str, Any]] = []
    duplicate_labels: List[Dict[str, Any]] = []
    env_errors: List[Dict[str, Any]] = list(verbatim_errors)
    brace_errors: List[Dict[str, Any]] = []
    forbidden_leaks: List[Dict[str, Any]] = []
    email_leaks: List[Dict[str, Any]] = []
    tbd_findings: List[Dict[str, Any]] = []

    defined_labels: Dict[str, int] = {}
    used_refs: List[Tuple[str, str, int]] = []
    cited_keys_ordered: List[str] = []
    unique_citations: Set[str] = set()
    active_inputs: List[Dict[str, Any]] = []
    env_stack: List[Tuple[str, int]] = []
    env_count = 0

    # 1. Scan RAW lines (including % comments) for smoke stamps & double-blind leaks.
    for line_no, raw_line in enumerate(raw_lines, start=1):
        low_line = raw_line.lower()
        for tok in forbidden_tokens:
            if tok.lower() in low_line:
                forbidden_leaks.append(
                    VerifierFinding(
                        "forbidden_token",
                        f"Forbidden token matched: {tok}",
                        line_no,
                    ).to_dict()
                )
        for _label, pat in _DEFAULT_FORBIDDEN_REGEXES:
            for match in pat.finditer(raw_line):
                forbidden_leaks.append(
                    VerifierFinding(
                        "forbidden_token",
                        f"Forbidden token matched: {match.group(0)}",
                        line_no,
                        match.start() + 1,
                    ).to_dict()
                )
        if check_emails:
            for em in _EMAIL_RE.finditer(raw_line):
                addr = em.group(0)
                domain = addr.rsplit("@", 1)[-1].lower()
                if domain not in _ALLOWED_EMAIL_DOMAINS:
                    email_leaks.append(
                        VerifierFinding(
                            "email_leak",
                            f"Potential non-placeholder email address: {addr}",
                            line_no,
                            em.start() + 1,
                        ).to_dict()
                    )

    # 2. Scan comment-stripped & verbatim-masked lines for LaTeX semantics & structure.
    brace_stack: List[Tuple[int, int]] = []
    for line_no, line in enumerate(cleaned_lines, start=1):
        # Citations
        for m in _CITE_CMD_RE.finditer(line):
            cmd = m.group("cmd")
            for raw_key in m.group("keys").split(","):
                key = raw_key.strip()
                if not key:
                    continue
                cited_keys_ordered.append(key)
                unique_citations.add(key)
                if key not in bib_keys:
                    missing_citations.append(
                        VerifierFinding(
                            "missing_citation",
                            f"\\{cmd}{{{key}}} not found in {bib_path.name}",
                            line_no,
                            m.start() + 1,
                        ).to_dict()
                    )

        # Labels
        for m in _LABEL_RE.finditer(line):
            lbl = m.group("key").strip()
            if lbl in defined_labels:
                duplicate_labels.append(
                    VerifierFinding(
                        "duplicate_label",
                        f"Duplicate \\label{{{lbl}}} (first defined on line {defined_labels[lbl]})",
                        line_no,
                        m.start() + 1,
                    ).to_dict()
                )
            else:
                defined_labels[lbl] = line_no

        # Refs
        for m in _REF_CMD_RE.finditer(line):
            cmd = m.group("cmd")
            for raw_ref in m.group("keys").split(","):
                rkey = raw_ref.strip()
                if rkey:
                    used_refs.append((rkey, cmd, line_no))

        # TBD placeholders
        for m in _TBD_RE.finditer(line):
            tbd_findings.append(
                VerifierFinding("tbd_placeholder", "\\TBD{...} placeholder", line_no, m.start() + 1).to_dict()
            )

        # Active \input{...}
        for m in _ACTIVE_INPUT_RE.finditer(line):
            active_inputs.append({"path": m.group("path").strip(), "line": line_no})

        # Environments
        for m in _ENV_TOKEN_RE.finditer(line):
            kind = m.group("kind")
            env_name = m.group("env").strip()
            if kind == "begin":
                env_count += 1
                if env_name not in VERBATIM_ENVS:
                    env_stack.append((env_name, line_no))
            else:
                if env_name in VERBATIM_ENVS:
                    # Matching verbatim close handled cleanly during masking.
                    continue
                if not env_stack:
                    env_errors.append(
                        VerifierFinding(
                            "unexpected_end_env",
                            f"Unexpected \\end{{{env_name}}} with no matching \\begin",
                            line_no,
                            m.start() + 1,
                        ).to_dict()
                    )
                else:
                    top_env, top_line = env_stack.pop()
                    if top_env != env_name:
                        env_errors.append(
                            VerifierFinding(
                                "mismatched_env",
                                f"\\end{{{env_name}}} does not match \\begin{{{top_env}}} from line {top_line}",
                                line_no,
                                m.start() + 1,
                            ).to_dict()
                        )

        # Escape-aware brace balance
        for col_0, ch in enumerate(line):
            if ch == "{" and not _is_escaped(line, col_0):
                brace_stack.append((line_no, col_0 + 1))
            elif ch == "}" and not _is_escaped(line, col_0):
                if not brace_stack:
                    brace_errors.append(
                        VerifierFinding("unmatched_close_brace", "Unmatched '}'", line_no, col_0 + 1).to_dict()
                    )
                else:
                    brace_stack.pop()

    for env_name, open_line in env_stack:
        env_errors.append(
            VerifierFinding("unclosed_env", f"Unclosed \\begin{{{env_name}}}", open_line).to_dict()
        )
    for open_line, open_col in brace_stack:
        brace_errors.append(
            VerifierFinding("unclosed_open_brace", "Unclosed '{'", open_line, open_col).to_dict()
        )

    # Resolve refs against labels
    used_ref_keys: Set[str] = set()
    for rkey, cmd, line_no in used_refs:
        used_ref_keys.add(rkey)
        if rkey not in defined_labels:
            dangling_refs.append(
                VerifierFinding(
                    "dangling_ref",
                    f"\\{cmd}{{{rkey}}} has no matching \\label{{{rkey}}}",
                    line_no,
                ).to_dict()
            )

    unused_labels = sorted(lbl for lbl in defined_labels if lbl not in used_ref_keys)

    errors_by_category: Dict[str, List[Dict[str, Any]]] = {
        "missing_citations": missing_citations,
        "dangling_refs": dangling_refs,
        "duplicate_labels": duplicate_labels,
        "env_errors": env_errors,
        "brace_errors": brace_errors,
        "forbidden_leaks": forbidden_leaks,
        "email_leaks": email_leaks,
    }
    if fail_on_tbd:
        errors_by_category["tbd_placeholders"] = tbd_findings

    error_count = sum(len(items) for items in errors_by_category.values())
    ok = error_count == 0

    return {
        "ok": ok,
        "tex_path": str(tex_path),
        "bib_path": str(bib_path),
        "stats": {
            "line_count": len(raw_lines),
            "bib_entry_count": len(bib_keys),
            "citation_count": len(cited_keys_ordered),
            "unique_citations": len(unique_citations),
            "label_count": len(defined_labels),
            "ref_count": len(used_refs),
            "env_count": env_count,
            "tbd_count": len(tbd_findings),
            "active_inputs": active_inputs,
        },
        "error_count": error_count,
        "errors": errors_by_category,
        "warnings": {
            "unused_labels": unused_labels,
        },
        "forbidden_tokens_checked": [*forbidden_tokens, *(pat.pattern for _lbl, pat in _DEFAULT_FORBIDDEN_REGEXES)],
        "fail_on_tbd": bool(fail_on_tbd),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Static integrity verifier for Information Diet Manager LaTeX paper drafts"
    )
    parser.add_argument("--tex", type=Path, default=DEFAULT_TEX, help="Path to main LaTeX file")
    parser.add_argument("--bib", type=Path, default=DEFAULT_BIB, help="Path to BibTeX references file")
    parser.add_argument(
        "--forbidden-token",
        action="append",
        default=[],
        help="Additional case-insensitive forbidden substring (repeatable)",
    )
    parser.add_argument(
        "--forbidden-tokens-file",
        type=Path,
        default=None,
        help="Optional newline-delimited file of additional forbidden tokens (# comments allowed)",
    )
    parser.add_argument(
        "--no-email-check",
        action="store_true",
        help="Disable non-placeholder email address leak detection",
    )
    parser.add_argument(
        "--fail-on-tbd",
        action="store_true",
        help="Treat any remaining \\TBD{...} placeholder as an error (final submission gate)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.tex.is_file():
        print(json.dumps({"ok": False, "error": f"TeX file not found: {args.tex}"}))
        return 2
    if not args.bib.is_file():
        print(json.dumps({"ok": False, "error": f"BibTeX file not found: {args.bib}"}))
        return 2
    if args.forbidden_tokens_file is not None and not args.forbidden_tokens_file.is_file():
        print(json.dumps({"ok": False, "error": f"Forbidden tokens file not found: {args.forbidden_tokens_file}"}))
        return 2

    report = verify_paper_draft(
        args.tex,
        args.bib,
        extra_forbidden_tokens=args.forbidden_token,
        forbidden_tokens_file=args.forbidden_tokens_file,
        check_emails=not args.no_email_check,
        fail_on_tbd=args.fail_on_tbd,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
