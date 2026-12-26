"""Fixture tests for pure-stdlib local-path public dataset loaders."""
from __future__ import annotations

import ast
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.paper_datasets import (  # noqa: E402
    CANONICAL_7_LABELS,
    apply_truncation,
    print_provenance_notice,
    truncate_chars,
)
from scripts.paper_datasets.common import (  # noqa: E402
    build_dataset_manifest,
    build_record,
    collect_source_files,
    infer_split_from_name,
    read_text_with_fallback,
    write_json,
    write_jsonl,
)
from scripts.paper_datasets.load_20newsgroups import load_20newsgroups, main as main_20ng  # noqa: E402
from scripts.paper_datasets.load_ag_news import load_ag_news, main as main_ag  # noqa: E402
from scripts.paper_datasets.load_bbc_news import load_bbc_news  # noqa: E402
from scripts.paper_datasets.load_chnsenticorp import load_chnsenticorp  # noqa: E402
from scripts.paper_datasets.load_mind_proxy import (  # noqa: E402
    PROXY_WARNING as MIND_PROXY_WARNING,
    load_mind_proxy,
    main as main_mind,
)
from scripts.paper_datasets.load_tenrec_proxy import (  # noqa: E402
    PROXY_WARNING as TENREC_PROXY_WARNING,
    load_tenrec_proxy,
    main as main_tenrec,
)
from scripts.paper_datasets.load_thucnews import load_thucnews  # noqa: E402
from scripts.paper_datasets.load_tnews import load_tnews  # noqa: E402

_FORBIDDEN_IMPORTS = {
    "urllib",
    "http",
    "socket",
    "requests",
    "httpx",
    "aiohttp",
    "datasets",
    "huggingface_hub",
    "numpy",
    "pandas",
    "scipy",
    "torch",
}


class PaperDatasetLoadersTests(unittest.TestCase):
    def test_loaders_are_pure_stdlib_without_network_imports(self) -> None:
        pkg_dir = _REPO_ROOT / "scripts" / "paper_datasets"
        py_files = sorted(pkg_dir.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 10)
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        self.assertNotIn(top, _FORBIDDEN_IMPORTS, f"{path.name} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".", 1)[0]
                    self.assertNotIn(top, _FORBIDDEN_IMPORTS, f"{path.name} imports {node.module}")

    def test_truncate_chars_and_validation(self) -> None:
        short = "hello"
        self.assertEqual(truncate_chars(short, max_chars=1000), "hello")
        long_text = "x" * 1250
        truncated = truncate_chars(long_text, max_chars=1000)
        self.assertEqual(len(truncated), 1000)
        out_text, flag = apply_truncation(long_text, max_chars=1000)
        self.assertTrue(flag)
        self.assertEqual(len(out_text), 1000)
        full_text, no_flag = apply_truncation(long_text, max_chars=None)
        self.assertFalse(no_flag)
        self.assertEqual(len(full_text), 1250)
        with self.assertRaises(ValueError):
            truncate_chars("abc", max_chars=0)
        with self.assertRaises(ValueError):
            truncate_chars("abc", max_chars=True)  # type: ignore[arg-type]

    def test_thucnews_folders_dual_labels_and_determinism(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "thucnews"
            (root / "财经").mkdir(parents=True)
            (root / "科技").mkdir(parents=True)
            (root / "教育").mkdir(parents=True)
            (root / "财经" / "001.txt").write_text("宏观经济简报\n" + "财经内容" * 400, encoding="utf-8")
            (root / "科技" / "002.txt").write_text("芯片制程进展\n短文正文", encoding="utf-8")
            (root / "教育" / "003.txt").write_text("课程笔记\n系统学习方法", encoding="utf-8")

            records_a, manifest_a = load_thucnews(root, max_chars=1000)
            records_b, manifest_b = load_thucnews(root, max_chars=1000)

            self.assertEqual(len(records_a), 3)
            self.assertEqual(manifest_a["manifest_sha256"], manifest_b["manifest_sha256"])
            self.assertTrue(manifest_a["no_network_download"])
            self.assertEqual(manifest_a["citation_key"], "sun2016thuctc")

            by_native = {r.native_label: r for r in records_a}
            self.assertEqual(by_native["财经"].mapped_7_label, "News")
            self.assertTrue(by_native["财经"].truncated)
            self.assertEqual(len(by_native["财经"].truncated_text), 1000)
            self.assertIsNone(by_native["科技"].mapped_7_label)
            self.assertEqual(by_native["教育"].mapped_7_label, "Learning")
            self.assertEqual(manifest_a["mapped_7_label_counts"]["__unmapped__"], 1)

            # Mutating one byte must change the manifest SHA-256.
            (root / "科技" / "002.txt").write_text("芯片制程进展\n短文正文!", encoding="utf-8")
            _, manifest_c = load_thucnews(root, max_chars=1000)
            self.assertNotEqual(manifest_a["manifest_sha256"], manifest_c["manifest_sha256"])

    def test_tnews_jsonl_dual_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dev.json"
            rows = [
                {"sentence": "央行发布最新货币政策报告", "label": "104", "label_desc": "news_finance"},
                {"sentence": "新算法在图像分割任务上取得进展", "label": "109"},
                {"sentence": "高校暑期公开课上线", "label": "108", "label_desc": "news_edu"},
                {"sentence": "长篇连载小说新章节发布", "label": "100", "label_desc": "news_story"},
            ]
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")

            records, manifest = load_tnews(path)
            self.assertEqual(len(records), 4)
            self.assertEqual(records[0].native_label, "news_finance")
            self.assertEqual(records[0].mapped_7_label, "News")
            self.assertEqual(records[1].native_label, "news_tech")
            self.assertIsNone(records[1].mapped_7_label)
            self.assertEqual(records[2].mapped_7_label, "Learning")
            self.assertIsNone(records[3].mapped_7_label)
            self.assertEqual(records[0].split, "dev")
            self.assertEqual(manifest["citation_key"], "xu2020clue")

    def test_ag_news_csv_truncation_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "test.csv"
            long_desc = "word " * 300
            csv_path.write_text(
                "Class Index,Title,Description\n"
                f'1,"Global Summit","Leaders met to discuss trade."\n'
                f'2,"Championship Match","{long_desc}"\n'
                '3,"Quarterly Earnings","Markets reacted to revenue news."\n'
                '4,"New Kernel Release","Developers shipped a runtime update."\n',
                encoding="utf-8",
            )

            records, manifest = load_ag_news(csv_path, max_chars=1000)
            self.assertEqual(len(records), 4)
            self.assertEqual([r.native_label for r in records], ["World", "Sports", "Business", "Sci/Tech"])
            self.assertEqual([r.mapped_7_label for r in records], ["News", "Entertainment", "News", None])
            self.assertTrue(records[1].truncated)
            self.assertEqual(len(records[1].truncated_text), 1000)
            self.assertEqual(manifest["truncated_count"], 1)

            out_jsonl = Path(tmp) / "out.jsonl"
            out_manifest = Path(tmp) / "manifest.json"
            stderr_buf = io.StringIO()
            stdout_buf = io.StringIO()
            old_err, old_out = sys.stderr, sys.stdout
            try:
                sys.stderr, sys.stdout = stderr_buf, stdout_buf
                rc = main_ag(
                    [
                        "--input-path", str(csv_path),
                        "--max-chars", "1000",
                        "--out", str(out_jsonl),
                        "--manifest-out", str(out_manifest),
                    ]
                )
            finally:
                sys.stderr, sys.stdout = old_err, old_out
            self.assertEqual(rc, 0)
            self.assertIn("LICENSE:", stderr_buf.getvalue())
            loaded_manifest = json.loads(out_manifest.read_text(encoding="utf-8"))
            self.assertEqual(loaded_manifest["manifest_sha256"], manifest["manifest_sha256"])
            self.assertEqual(len(out_jsonl.read_text(encoding="utf-8").splitlines()), 4)

    def test_bbc_news_folders_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bbc"
            (root / "business").mkdir(parents=True)
            (root / "tech").mkdir(parents=True)
            (root / "sport").mkdir(parents=True)
            (root / "business" / "001.txt").write_text("Rates Hold Steady\nCentral bank held rates.", encoding="utf-8")
            (root / "tech" / "002.txt").write_text("Chip Architecture\nNew low-power design.", encoding="utf-8")
            (root / "sport" / "003.txt").write_text("Cup Final\nTeam won in extra time.", encoding="utf-8")

            records, manifest = load_bbc_news(root)
            by_cat = {r.native_label: r.mapped_7_label for r in records}
            self.assertEqual(by_cat, {"business": "News", "sport": "Entertainment", "tech": None})
            self.assertEqual(manifest["citation_key"], "greene2006bbc")

            csv_path = Path(tmp) / "bbc_train.csv"
            csv_path.write_text(
                "ArticleId,Text,Category\n"
                '101,"Election Debate\\nVoters watched.",politics\n'
                '102,"Film Festival\\nNew documentary won.",entertainment\n',
                encoding="utf-8",
            )
            csv_records, _ = load_bbc_news(csv_path)
            self.assertEqual([r.mapped_7_label for r in csv_records], ["News", "Entertainment"])

    def test_20newsgroups_header_stripping_and_unmapped_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "20news-bydate-train"
            (root / "misc.forsale").mkdir(parents=True)
            (root / "sci.space").mkdir(parents=True)
            (root / "rec.sport.hockey").mkdir(parents=True)
            (root / "misc.forsale" / "10").write_text(
                "From: alice@example.com\nSubject: Selling Mechanical Keyboard\n\nLightly used keyboard for sale.",
                encoding="latin-1",
            )
            (root / "sci.space" / "11").write_text(
                "From: bob@example.com\nSubject: Orbital Maneuvers\n\nQuestion about Hohmann transfers.",
                encoding="latin-1",
            )
            (root / "rec.sport.hockey" / "12").write_text(
                "From: carol@example.com\nSubject: Playoff Recap\n\nGreat overtime finish.",
                encoding="latin-1",
            )

            records, manifest = load_20newsgroups(root)
            by_native = {r.native_label: r for r in records}
            self.assertEqual(by_native["misc.forsale"].title, "Selling Mechanical Keyboard")
            self.assertEqual(by_native["misc.forsale"].mapped_7_label, "Shopping")
            self.assertNotIn("From:", by_native["misc.forsale"].text)
            self.assertIsNone(by_native["sci.space"].mapped_7_label)
            self.assertEqual(by_native["rec.sport.hockey"].mapped_7_label, "Entertainment")
            self.assertEqual(manifest["citation_key"], "lang1995newsweeder")

            # Ensure CLI runs cleanly.
            old_err, old_out = sys.stderr, sys.stdout
            try:
                sys.stderr, sys.stdout = io.StringIO(), io.StringIO()
                self.assertEqual(main_20ng(["--input-path", str(root)]), 0)
            finally:
                sys.stderr, sys.stdout = old_err, old_out

    def test_chnsenticorp_sentiment_stays_unmapped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tsv_path = Path(tmp) / "train.tsv"
            tsv_path.write_text(
                "label\ttext_a\n"
                "1\t这家店的服务非常好，房间很干净。\n"
                "0\t隔音太差，体验很不满意。\n",
                encoding="utf-8",
            )
            records, manifest = load_chnsenticorp(tsv_path)
            self.assertEqual(len(records), 2)
            self.assertEqual([r.native_label for r in records], ["Positive", "Negative"])
            self.assertTrue(all(r.mapped_7_label is None for r in records))
            self.assertTrue(all(r.task_type == "sentiment" for r in records))
            self.assertEqual(manifest["citation_key"], "tan2008chnsenticorp")

    def test_tenrec_proxy_warns_not_browser_dwell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "tenrec_sample.csv"
            csv_path.write_text(
                "user_id,item_id,click,like,share,follow,video_category,title\n"
                "u1,i10,1,1,0,0,knowledge,Intro to Acoustics\n"
                "u1,i11,0,0,0,0,,Short Clip\n",
                encoding="utf-8",
            )
            records, manifest = load_tenrec_proxy(csv_path)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0].task_type, "engagement_proxy")
            self.assertEqual(records[0].native_label, "knowledge")
            self.assertEqual(records[1].native_label, "click_0")
            self.assertTrue(all(r.mapped_7_label is None for r in records))
            self.assertIsNone(records[0].metadata["browser_dwell_ms"])
            self.assertIsNone(records[0].metadata["browser_scroll_pct"])
            self.assertIsNone(records[0].metadata["read_percentage"])
            self.assertEqual(records[0].metadata["like"], 1)
            self.assertEqual(manifest["proxy_warning"], TENREC_PROXY_WARNING)
            self.assertIn("NOT browser", manifest["proxy_warning"])

            notice_buf = io.StringIO()
            print_provenance_notice(manifest, stream=notice_buf)
            self.assertIn("PROXY WARNING:", notice_buf.getvalue())
            self.assertIn("NOT browser", notice_buf.getvalue())

            old_err, old_out = sys.stderr, sys.stdout
            stderr_buf = io.StringIO()
            try:
                sys.stderr, sys.stdout = stderr_buf, io.StringIO()
                self.assertEqual(main_tenrec(["--input-path", str(csv_path)]), 0)
            finally:
                sys.stderr, sys.stdout = old_err, old_out
            self.assertIn("ENGAGEMENT PROXY", stderr_buf.getvalue())

    def test_mind_proxy_warns_click_only_no_dwell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "MINDsmall_dev"
            root.mkdir()
            (root / "news.tsv").write_text(
                "N100\tnews\tnewsworld\tGlobal Accord Signed\tDiplomats finalized the text.\thttps://example.org/1\t[]\t[]\n"
                "N200\tlifestyle\tlifestylebuzz\tWeekend Garden Notes\tSoil tips for spring.\thttps://example.org/2\t[]\t[]\n"
                "N300\tsports\tfootball\tDerby Draw\tMatch ended 1-1.\thttps://example.org/3\t[]\t[]\n",
                encoding="utf-8",
            )
            (root / "behaviors.tsv").write_text(
                "1\tU42\t11/15/2019 8:55:22 AM\tN100\tN200-0 N300-1\n",
                encoding="utf-8",
            )
            records, manifest = load_mind_proxy(root)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0].native_label, "lifestyle")
            self.assertIsNone(records[0].mapped_7_label)
            self.assertFalse(records[0].metadata["clicked"])
            self.assertIsNone(records[0].metadata["dwell_ms"])
            self.assertIsNone(records[0].metadata["scroll_pct"])
            self.assertEqual(records[0].metadata["proxy_type"], "click_only_no_dwell")
            self.assertEqual(records[1].native_label, "sports")
            self.assertEqual(records[1].mapped_7_label, "Entertainment")
            self.assertTrue(records[1].metadata["clicked"])
            self.assertEqual(records[1].split, "dev")
            self.assertEqual(manifest["proxy_warning"], MIND_PROXY_WARNING)
            self.assertIn("CLICK-ONLY", manifest["proxy_warning"])
            self.assertIn("NO dwell time", manifest["proxy_warning"])

            for rec in records:
                if rec.mapped_7_label is not None:
                    self.assertIn(rec.mapped_7_label, CANONICAL_7_LABELS)

            old_err, old_out = sys.stderr, sys.stdout
            stderr_buf = io.StringIO()
            try:
                sys.stderr, sys.stdout = stderr_buf, io.StringIO()
                self.assertEqual(main_mind(["--input-path", str(root)]), 0)
            finally:
                sys.stderr, sys.stdout = old_err, old_out
            self.assertIn("CLICK-ONLY", stderr_buf.getvalue())
            self.assertIn("NO dwell time", stderr_buf.getvalue())

    def test_collect_source_files_rejects_symlinks_and_escapes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dataset"
            root.mkdir()
            good = root / "a.txt"
            good.write_text("ok", encoding="utf-8")
            outside = Path(tmp) / "secret.txt"
            outside.write_text("secret", encoding="utf-8")

            # Sanity: regular directory succeeds.
            self.assertEqual(collect_source_files(root), [good.resolve()])

            # Reject symlinks deterministically (even on Windows without symlink privileges).
            with mock.patch.object(Path, "is_symlink", lambda self: self.name == "a.txt"):
                with self.assertRaises(ValueError):
                    collect_source_files(root)

            # Reject any path whose resolved target escapes the input directory root.
            real_resolve = Path.resolve

            def _escape_resolve(self: Path, strict: bool = False) -> Path:
                if self.name == "a.txt":
                    return real_resolve(outside, strict=strict)
                return real_resolve(self, strict=strict)

            with mock.patch.object(Path, "resolve", _escape_resolve):
                with self.assertRaises(ValueError):
                    collect_source_files(root)

    def test_build_record_readability_parity_and_sanitization(self) -> None:
        dirty_title = "  Hello\x00\ud800\t\n  World   " + ("😀" * 350)
        dirty_text = "  Alpha\x00\udfff\n\n  Beta\tGamma  " + ("x" * 1200)
        rec = build_record(
            dataset="test",
            record_id="r1",
            lang="en",
            title=dirty_title,
            text=dirty_text,
            native_label="news",
            mapped_7_label="News",
            task_type="topic",
            max_chars=1000,
        )
        self.assertNotIn("\x00", rec.title)
        self.assertNotIn("\ud800", rec.title)
        self.assertTrue(rec.title.startswith("Hello World "))
        self.assertEqual(len(rec.title), 300)
        self.assertNotIn("\x00", rec.text)
        self.assertNotIn("\udfff", rec.text)
        self.assertTrue(rec.text.startswith("Alpha Beta Gamma "))
        self.assertTrue(rec.truncated)
        self.assertEqual(len(rec.truncated_text), 1000)

        # With max_chars=None, sanitization still runs but title/text are not truncated.
        uncapped = build_record(
            dataset="test",
            record_id="r2",
            lang="en",
            title=dirty_title,
            text=dirty_text,
            native_label="news",
            mapped_7_label="News",
            task_type="topic",
            max_chars=None,
        )
        self.assertGreater(len(uncapped.title), 300)
        self.assertFalse(uncapped.truncated)
        self.assertEqual(uncapped.truncated_text, uncapped.text)

    def test_bom_stripping_and_strict_json_serialization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bom_file = Path(tmp) / "bom.txt"
            bom_file.write_bytes(b"\xef\xbb\xbfHello BOM")
            self.assertEqual(read_text_with_fallback(bom_file), "Hello BOM")

            # write_jsonl sorts keys and rejects NaN/Infinity; write_json rejects NaN/Infinity.
            rec_ok = build_record(
                dataset="test",
                record_id="1",
                lang="en",
                title="Title",
                text="Body",
                native_label="news",
                mapped_7_label="News",
                task_type="topic",
            )
            out_jsonl = Path(tmp) / "out.jsonl"
            write_jsonl([rec_ok], out_jsonl)
            raw_line = out_jsonl.read_text(encoding="utf-8").strip()
            parsed = json.loads(raw_line)
            self.assertEqual(list(parsed.keys()), sorted(parsed.keys()))

            rec_nan = build_record(
                dataset="test",
                record_id="2",
                lang="en",
                title="Title",
                text="Body",
                native_label="news",
                mapped_7_label="News",
                task_type="topic",
                metadata={"bad": float("nan")},
            )
            with self.assertRaises(ValueError):
                write_jsonl([rec_nan], Path(tmp) / "nan.jsonl")
            with self.assertRaises(ValueError):
                write_json({"bad": float("inf")}, Path(tmp) / "nan.json")

            # build_dataset_manifest rejects NaN in label_mapping or metadata paths cleanly via allow_nan=False.
            with mock.patch("scripts.paper_datasets.common.sha256_file", return_value="0" * 64):
                with self.assertRaises(ValueError):
                    build_dataset_manifest(
                        "test",
                        bom_file,
                        [rec_ok],
                        license_note="MIT",
                        citation_key="k",
                        label_mapping={"a": float("nan")},  # type: ignore[dict-item]
                    )

    def test_infer_split_from_name_uses_word_boundaries(self) -> None:
        for false_name in (
            "contest_winner.txt",
            "festival.json",
            "news.tsv",
            "devices.jsonl",
            "retrain.csv",
            "interval.csv",
        ):
            self.assertIsNone(infer_split_from_name(false_name), false_name)
        self.assertEqual(infer_split_from_name("train.tsv"), "train")
        self.assertEqual(infer_split_from_name("MINDsmall_dev"), "dev")
        self.assertEqual(infer_split_from_name("bbc_train.csv"), "train")
        self.assertEqual(infer_split_from_name("val.json"), "dev")
        self.assertEqual(infer_split_from_name("validation_set.csv"), "dev")
        self.assertEqual(infer_split_from_name("20news-bydate-test/sci.space/1"), "test")

    def test_20newsgroups_r18_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "20news-bydate-train"
            (root / "sci.space").mkdir(parents=True)
            (root / "notes").mkdir(parents=True)
            (root / "README").write_text("stray top readme", encoding="utf-8")
            (root / "notes" / "README").write_text("stray subdir readme", encoding="utf-8")
            # UTF-8 non-ASCII must not suffer latin-1 mojibake.
            (root / "sci.space" / "1").write_text(
                "From: a@example.com\nSubject: Café\n\nRésumé — naïve",
                encoding="utf-8",
            )
            # Invalid UTF-8 byte falls back cleanly to latin-1.
            (root / "sci.space" / "2").write_bytes(
                b"From: b@example.com\nSubject: Caf\xe9\n\nBody \xe9"
            )
            # Header-only post lacking blank-line separator.
            (root / "sci.space" / "3").write_text(
                "From: c@example.com\nSubject: Only Headers\nNewsgroups: sci.space\nLines: 0",
                encoding="utf-8",
            )
            # Header prefix without blank-line separator.
            (root / "sci.space" / "4").write_text(
                "From: d@example.com\nSubject: No Blank\nActual body here",
                encoding="utf-8",
            )

            records, _ = load_20newsgroups(root)
            self.assertEqual(len(records), 4)
            by_id = {r.record_id.rsplit("/", 1)[-1]: r for r in records}
            self.assertEqual(by_id["1"].title, "Café")
            self.assertEqual(by_id["1"].text, "Résumé — naïve")
            self.assertEqual(by_id["2"].title, "Café")
            self.assertEqual(by_id["2"].text, "Body é")
            self.assertEqual(by_id["3"].title, "Only Headers")
            self.assertEqual(by_id["3"].text, "")
            self.assertEqual(by_id["4"].title, "No Blank")
            self.assertEqual(by_id["4"].text, "Actual body here")

            # JSONL mode keeps non-header prose like "Note: important detail\nMore context".
            jsonl_path = Path(tmp) / "test.jsonl"
            rows = [
                {"id": "j1", "newsgroup": "sci.space", "text": "Note: important detail\nMore context"},
                {
                    "id": "j2",
                    "newsgroup": "sci.space",
                    "title": "Explicit",
                    "text": "Note: important detail\nMore context",
                },
                {
                    "id": "j3",
                    "newsgroup": "sci.space",
                    "text": "From: e@example.com\nSubject: Real Header\n\nReal body",
                },
            ]
            jsonl_path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            j_records, _ = load_20newsgroups(jsonl_path, strip_headers=True)
            self.assertEqual(j_records[0].text, "Note: important detail More context")
            self.assertEqual(j_records[1].title, "Explicit")
            self.assertEqual(j_records[1].text, "Note: important detail More context")
            self.assertEqual(j_records[2].title, "Real Header")
            self.assertEqual(j_records[2].text, "Real body")

            # CLI --no-strip-headers preserves raw RFC-822 headers.
            out_jsonl = Path(tmp) / "raw.jsonl"
            old_err, old_out = sys.stderr, sys.stdout
            try:
                sys.stderr, sys.stdout = io.StringIO(), io.StringIO()
                rc = main_20ng(
                    ["--input-path", str(jsonl_path), "--no-strip-headers", "--out", str(out_jsonl)]
                )
            finally:
                sys.stderr, sys.stdout = old_err, old_out
            self.assertEqual(rc, 0)
            raw_rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines()]
            self.assertIn("From: e@example.com", raw_rows[2]["text"])
            self.assertFalse(raw_rows[2]["metadata"]["headers_stripped"])

    def test_mind_proxy_r18_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mind"
            (root / "train").mkdir(parents=True)
            (root / "dev").mkdir(parents=True)
            # Unescaped quotes must not break TSV parsing, and sibling news.tsv scopes lookup.
            (root / "train" / "news.tsv").write_text(
                'N100\tnews\tgeneral\tTrain "Quote Title\tTrain abstract.\thttps://example.org/t1\t[]\t[]\n'
                'N999\tsports\tsoccer\tTrain Only "Item\tShould not leak to dev.\thttps://example.org/t2\t[]\t[]\n',
                encoding="utf-8",
            )
            (root / "dev" / "news.tsv").write_text(
                'N100\tfinance\tmarkets\tDev "Quote Title\tDev abstract.\thttps://example.org/d1\t[]\t[]\n',
                encoding="utf-8",
            )
            # News-only multi-split directory emits both splits with distinct split labels and IDs.
            news_only_recs, _ = load_mind_proxy(root)
            self.assertEqual(len(news_only_recs), 3)
            self.assertEqual(sorted(r.split for r in news_only_recs), ["dev", "train", "train"])
            self.assertEqual(len({r.record_id for r in news_only_recs}), 3)
            self.assertTrue(any('"Quote Title' in r.title for r in news_only_recs))

            (root / "dev" / "behaviors.tsv").write_text(
                '1\tU1\t11/15/2019 8:00:00 AM\t\tN100-1 N999-0\n',
                encoding="utf-8",
            )
            beh_recs, _ = load_mind_proxy(root)
            self.assertEqual(len(beh_recs), 2)
            self.assertEqual(beh_recs[0].title, 'Dev "Quote Title')
            self.assertEqual(beh_recs[0].native_label, "finance")
            # N999 is absent from dev/news.tsv and must not leak from train/news.tsv.
            self.assertEqual(beh_recs[1].title, "")
            self.assertEqual(beh_recs[1].native_label, "click_0")

    def test_tenrec_proxy_r18_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tenrec"
            root.mkdir()
            (root / "a_train.tsv").write_text(
                "user_id\titem_id\tclick\tlike\tread_percentage\ttitle\n"
                'u1\ti10\t1\tnull\t0.5\tUnescaped "Title\n'
                "u1\ti11\t1.0\tNA\t\tNullable int\n",
                encoding="utf-8",
            )
            (root / "b_dev.tsv").write_text(
                "user_id\titem_id\tclick\tlike\tread_percentage\ttitle\n"
                "u2\ti10\t0\t\tna\tSecond file same item\n",
                encoding="utf-8",
            )
            records, _ = load_tenrec_proxy(root)
            self.assertEqual(len(records), 3)
            self.assertEqual(records[0].title, 'Unescaped "Title')
            self.assertIsNone(records[0].metadata["like"])
            self.assertEqual(records[0].metadata["read_percentage"], 0.5)
            self.assertEqual(records[1].metadata["click"], 1)
            self.assertIsNone(records[1].metadata["like"])
            self.assertIsNone(records[2].metadata["read_percentage"])
            # Global monotonic index prevents record_id collision across files.
            self.assertEqual(
                [r.record_id for r in records],
                ["tenrec_proxy:i10:0", "tenrec_proxy:i11:1", "tenrec_proxy:i10:2"],
            )

            for bad_row in (
                "user_id,item_id,click,read_percentage\nu1,i1,1,nan\n",
                "user_id,item_id,click,read_percentage\nu1,i1,1,inf\n",
                "user_id,item_id,click,read_percentage\nu1,i1,1,-inf\n",
                "user_id,item_id,click,read_percentage\nu1,i1,1.5,0.2\n",
            ):
                bad_csv = Path(tmp) / "bad.csv"
                bad_csv.write_text(bad_row, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_tenrec_proxy(bad_csv)

    def test_ag_news_rejects_zero_indexed_and_unknown_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for bad_code in ("0", "5", "Politics"):
                csv_path = Path(tmp) / "bad_ag.csv"
                csv_path.write_text(f'{bad_code},"Title","Description"\n', encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_ag_news(csv_path)

            csv_ok = Path(tmp) / "ok_ag.csv"
            csv_ok.write_text('world,"Summit","Details"\nsci/tech,"Chip","Details"\n', encoding="utf-8")
            recs, _ = load_ag_news(csv_ok)
            self.assertEqual([r.native_label for r in recs], ["World", "Sci/Tech"])
            self.assertEqual([r.mapped_7_label for r in recs], ["News", None])

    def test_bbc_news_pound_sign_utf8_and_latin1_no_gb18030_mojibake(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bbc"
            (root / "business").mkdir(parents=True)
            (root / "business" / "utf8.txt").write_text(
                "Budget £50m\nShares rose £1.2m.",
                encoding="utf-8",
            )
            # b"\xa3m" silently decodes as U+E5B3 under gb18030; latin-1 preserves "£m".
            (root / "business" / "latin1.txt").write_bytes(
                b"Budget \xa3m\nShares rose \xa3m."
            )
            records, _ = load_bbc_news(root)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0].title, "Budget £m")
            self.assertIn("£m", records[0].text)
            self.assertEqual(records[1].title, "Budget £50m")
            self.assertIn("£1.2m", records[1].text)

    def test_chnsenticorp_and_thucnews_tsv_quote_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chn_tsv = Path(tmp) / "train.tsv"
            chn_tsv.write_text(
                'label\ttext_a\n1\t房间写着"特惠\n0\t没有说明"价格\n',
                encoding="utf-8",
            )
            chn_recs, _ = load_chnsenticorp(chn_tsv)
            self.assertEqual(len(chn_recs), 2)
            self.assertEqual(chn_recs[0].text, '房间写着"特惠')

            thu_tsv = Path(tmp) / "val.tsv"
            thu_tsv.write_text(
                'label\ttext\n财经\t央行称"稳健\n科技\t芯片写着"新制程\n',
                encoding="utf-8",
            )
            thu_recs, _ = load_thucnews(thu_tsv)
            self.assertEqual(len(thu_recs), 2)
            self.assertEqual(thu_recs[0].text, '央行称"稳健')


if __name__ == "__main__":
    unittest.main()
