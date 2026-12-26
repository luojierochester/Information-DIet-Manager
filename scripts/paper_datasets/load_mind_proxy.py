"""Local-path loader for Microsoft MIND news click proxy (wu2020mind).

PROXY WARNING: MIND is CLICK-ONLY (impressions + binary clicks). It contains
NO dwell time, NO scroll percentage, and NO reading-depth telemetry. Never
present MIND metrics as dwell-time validation. Zero network downloads.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .common import (
    DEFAULT_MAX_CHARS,
    DatasetRecord,
    build_dataset_manifest,
    build_record,
    infer_split_from_name,
    map_label_conservative,
    run_loader_cli,
)

DATASET_NAME = "mind_proxy"
CITATION_KEY = "wu2020mind"
LICENSE_NOTE = (
    "Microsoft MIND (wu2020mind): Microsoft Research license — academic non-commercial "
    "research use only; verify terms at https://msnews.github.io/. Never commit corpus files."
)
PROXY_WARNING = (
    "MIND is CLICK-ONLY (impressions + binary clicks) — it has NO dwell time, "
    "NO scroll percentage, and NO reading-depth signal! Do NOT report MIND as dwell validation."
)

# Conservative native category -> canonical 7-class mapping (ambiguous categories stay None).
MIND_MAP_7: Dict[str, Optional[str]] = {
    "news": "News",
    "finance": "News",
    "weather": "News",
    "entertainment": "Entertainment",
    "movies": "Entertainment",
    "tv": "Entertainment",
    "music": "Entertainment",
    "sports": "Entertainment",
    "games": "Entertainment",
    "autos": None,
    "foodanddrink": None,
    "health": None,
    "kids": None,
    "lifestyle": None,
    "middleeast": None,
    "northamerica": None,
    "travel": None,
    "video": None,
}


def _read_news_tsv(news_path: Path) -> Dict[str, Dict[str, str]]:
    """Parse standard MIND ``news.tsv`` into ``news_id -> metadata``."""
    news_map: Dict[str, Dict[str, str]] = {}
    with news_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row in reader:
            if len(row) < 5:
                continue
            news_id = row[0].strip()
            if not news_id:
                continue
            news_map[news_id] = {
                "category": row[1].strip().lower(),
                "subcategory": row[2].strip().lower(),
                "title": row[3].strip(),
                "abstract": row[4].strip(),
                "url": row[5].strip() if len(row) > 5 else "",
            }
    return news_map


def _parse_behaviors_file(
    behaviors_path: Path,
    news_map: Dict[str, Dict[str, str]],
    *,
    max_chars: Optional[int],
    remaining: Optional[int],
) -> List[DatasetRecord]:
    split = infer_split_from_name(str(behaviors_path.parent.name)) or infer_split_from_name(
        behaviors_path.name
    )
    records: List[DatasetRecord] = []
    with behaviors_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_idx, row in enumerate(reader):
            if remaining is not None and len(records) >= remaining:
                break
            if len(row) < 5:
                continue
            impression_id = row[0].strip()
            user_id = row[1].strip()
            event_time = row[2].strip()
            history_tokens = [tok for tok in row[3].strip().split() if tok]
            impressions_raw = [tok for tok in row[4].strip().split() if tok]

            for imp_idx, token in enumerate(impressions_raw):
                if remaining is not None and len(records) >= remaining:
                    break
                if "-" in token:
                    news_id, click_str = token.rsplit("-", 1)
                    if click_str not in {"0", "1"}:
                        raise ValueError(
                            f"Invalid MIND click flag {click_str!r} in {behaviors_path.name}:{row_idx + 1}"
                        )
                    clicked: Optional[bool] = click_str == "1"
                else:
                    news_id = token
                    clicked = None

                news_meta = news_map.get(news_id)
                if news_meta is not None:
                    category = news_meta["category"]
                    subcategory = news_meta["subcategory"]
                    title = news_meta["title"]
                    abstract = news_meta["abstract"]
                    native_label = category or "unknown"
                    mapped = map_label_conservative(category, MIND_MAP_7)
                    combined_text = f"{title}\n{abstract}".strip() if abstract else title
                else:
                    category = ""
                    subcategory = ""
                    title = ""
                    combined_text = ""
                    native_label = "click_1" if clicked is True else ("click_0" if clicked is False else "impression")
                    mapped = None

                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{impression_id}:{imp_idx}:{news_id}",
                        lang="en",
                        title=title,
                        text=combined_text,
                        native_label=native_label,
                        mapped_7_label=mapped,
                        task_type="click_proxy",
                        max_chars=max_chars,
                        split=split,
                        metadata={
                            "impression_id": impression_id,
                            "user_id": user_id,
                            "news_id": news_id,
                            "subcategory": subcategory or None,
                            "event_time": event_time or None,
                            "history_len": len(history_tokens),
                            "clicked": clicked,
                            "proxy_type": "click_only_no_dwell",
                            "dwell_ms": None,
                            "scroll_pct": None,
                        },
                    )
                )
    return records


def _news_only_records(
    news_path: Path,
    news_map: Dict[str, Dict[str, str]],
    *,
    max_chars: Optional[int],
    limit: Optional[int],
) -> List[DatasetRecord]:
    split = infer_split_from_name(str(news_path.parent.name)) or infer_split_from_name(
        news_path.name
    )
    out: List[DatasetRecord] = []
    for news_id, meta in sorted(news_map.items()):
        if limit is not None and len(out) >= limit:
            break
        category = meta["category"]
        title = meta["title"]
        abstract = meta["abstract"]
        combined_text = f"{title}\n{abstract}".strip() if abstract else title
        rec_id = (
            f"{DATASET_NAME}:news:{split}:{news_id}"
            if split
            else f"{DATASET_NAME}:news:{news_id}"
        )
        out.append(
            build_record(
                dataset=DATASET_NAME,
                record_id=rec_id,
                lang="en",
                title=title,
                text=combined_text,
                native_label=category or "unknown",
                mapped_7_label=map_label_conservative(category, MIND_MAP_7),
                task_type="click_proxy",
                max_chars=max_chars,
                split=split,
                metadata={
                    "news_id": news_id,
                    "subcategory": meta["subcategory"] or None,
                    "clicked": None,
                    "proxy_type": "click_only_no_dwell",
                    "dwell_ms": None,
                    "scroll_pct": None,
                },
            )
        )
    return out


def load_mind_proxy(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load Microsoft MIND ``news.tsv`` / ``behaviors.tsv`` as click-only proxy records."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"MIND input path does not exist: {resolved}")

    records: List[DatasetRecord] = []
    if resolved.is_file():
        lower_name = resolved.name.lower()
        if "news" in lower_name:
            news_map = _read_news_tsv(resolved)
            records = _news_only_records(resolved, news_map, max_chars=max_chars, limit=limit)
        elif "behavior" in lower_name:
            sibling_news = resolved.parent / "news.tsv"
            news_map = _read_news_tsv(sibling_news) if sibling_news.exists() else {}
            records = _parse_behaviors_file(
                resolved, news_map, max_chars=max_chars, remaining=limit
            )
        else:
            raise ValueError(f"Unrecognized MIND file name (expected news*.tsv or behaviors*.tsv): {resolved}")
    elif resolved.is_dir():
        news_files = sorted(resolved.rglob("news.tsv"))
        behavior_files = sorted(resolved.rglob("behaviors.tsv"))
        if not news_files and not behavior_files:
            raise ValueError(f"No news.tsv or behaviors.tsv found under {resolved}")

        news_maps: Dict[Path, Dict[str, Dict[str, str]]] = {
            nf: _read_news_tsv(nf) for nf in news_files
        }

        if behavior_files:
            fallback_news_map: Optional[Dict[str, Dict[str, str]]] = None
            for bf in behavior_files:
                rem = None if limit is None else max(0, limit - len(records))
                if rem == 0:
                    break
                sibling_news = bf.parent / "news.tsv"
                if sibling_news in news_maps:
                    scoped_news_map = news_maps[sibling_news]
                else:
                    if fallback_news_map is None:
                        fallback_news_map = {}
                        for nf in news_files:
                            fallback_news_map.update(news_maps[nf])
                    scoped_news_map = fallback_news_map
                records.extend(
                    _parse_behaviors_file(
                        bf, scoped_news_map, max_chars=max_chars, remaining=rem
                    )
                )
        else:
            for nf in news_files:
                rem = None if limit is None else max(0, limit - len(records))
                if rem == 0:
                    break
                records.extend(
                    _news_only_records(nf, news_maps[nf], max_chars=max_chars, limit=rem)
                )
    else:
        raise ValueError(f"Unsupported MIND input path: {resolved}")

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        proxy_warning=PROXY_WARNING,
        max_chars=max_chars,
        label_mapping=MIND_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description=(
            "Load locally downloaded MIND dataset as CLICK-ONLY proxy (NO dwell time; "
            "no network access)."
        ),
        load_fn=load_mind_proxy,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
