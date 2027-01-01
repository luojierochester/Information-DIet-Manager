"""Regression tests for v0.6.1 NLP intelligence quality, search calibration, and ReDoS safety.

Covers:
1. Multi-purpose platform subpath & content-intent classification (Douban, Zhihu, Bilibili,
   YouTube, GitHub discussions, e-commerce domains, news portals, Priority-0 curation).
2. Calibrated `hybrid-concept-v2` (256-d) unit norm, collision guards, and cross-topic/bilingual bridges.
3. Score-aware hybrid search fusion (stopword immunity in OR fallback, cross-lingual MRR@10 parity).
4. Nuanced bilingual sentiment (concessive irony, English contractions, clickbait/outrage,
   strict neutrality on technical documentation, and linear-time adversarial input bounds).
"""
from __future__ import annotations

import math
import time
from pathlib import Path

import pytest

from src.hyh import app as api, db, local_analysis_pipeline, local_inference, search_engine, taste_curation
from src.hyh.models import IngestItem

BASE_TS = 1_796_000_000_000


def _decode_json_noop(raw):
    return raw


# ---------------------------------------------------------------------------
# 1. Subpath & Multi-Purpose Platform Content-Intent Classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "title", "body", "expected"),
    [
        # Douban subdomains & subpaths (resolved without relying on title keywords)
        (
            "https://movie.douban.com/subject/35267208/",
            "沙丘2 声场与极简几何构图拆解",
            "IMAX 画幅下的低频配器与空间调度观察。",
            "Entertainment",
        ),
        (
            "https://music.douban.com/subject/36011223/",
            "Kind of Blue 专辑听感",
            "经典爵士黑胶版声场录音细节记录。",
            "Entertainment",
        ),
        (
            "https://book.douban.com/review/16003344/",
            "重读《看不见的城市》：卡尔维诺如何用轻盈结构承载记忆重量",
            "五十五座虚构城市的排列宛如精密的晶体结构。",
            "Learning",
        ),
        (
            "https://www.douban.com/group/topic/29910022/",
            "周末美术馆看展约伴贴",
            "记录秋日画廊布光与展陈动线。",
            "Social",
        ),
        # Zhihu column intent refinement vs Q&A fallback
        (
            "https://zhuanlan.zhihu.com/p/690112233",
            "为什么现代操作系统需要 Per-Monitor V2 高分屏缩放协议",
            "从 Win32 GDI 位图拉伸讲起，解析多显示器 DPI 非客户区重绘与系统架构。",
            "Learning",
        ),
        (
            "https://zhuanlan.zhihu.com/p/77889900",
            "年度独立游戏与电影原声配乐私藏盘点",
            "梳理十部令人难忘的影视原声与游戏叙事体验。",
            "Entertainment",
        ),
        (
            "https://zhuanlan.zhihu.com/p/11223344",
            "搬到新城市后的第三十天碎碎念",
            "午后阳台阳光很好，记录一些琐碎日常。",
            "Social",
        ),
        (
            "https://www.zhihu.com/question/66001122",
            "如何评价卡尔维诺小说中的空间叙事？",
            "网友分享各自的阅读体验与观点讨论。",
            "Social",
        ),
        # Video platforms: strong science/tutorial intent -> Learning; film/game/lifestyle -> Entertainment
        (
            "https://www.bilibili.com/video/BV1demoAstro01/",
            "【天文科普】韦伯望远镜是如何看穿星际尘埃拍到创生之柱的？",
            "用近红外与中红外波段对比讲解星云尘埃散射原理。",
            "Learning",
        ),
        (
            "https://www.youtube.com/watch?v=mit6824lec01",
            "MIT 6.824 Distributed Systems Lecture 1: Introduction & Course Overview",
            "University computer science lecture covering Raft consensus and MapReduce.",
            "Learning",
        ),
        (
            "https://www.bilibili.com/video/BV1xx411c7mD",
            "小红书穿搭合集",
            "秋季通勤日常分享。",
            "Entertainment",
        ),
        (
            "https://www.bilibili.com/video/BV1gameShader09",
            "独立游戏光线追踪着色器与关卡叙事设计深度拆解",
            "流畅出色的实时渲染管线与世界观设定视频解析。",
            "Entertainment",
        ),
        (
            "https://www.youtube.com/watch?v=demoSoundEssay9",
            "How Studio Ghibli Uses Silence and Ambient Wind to Build Ma",
            "An analytical video essay examining quiet breathing room in Miyazaki's films.",
            "Entertainment",
        ),
        (
            "https://www.youtube.com/watch?v=docuNatureBotany",
            "Botanical Wildlife Documentary: Alpine Forests and Ocean Biodiversity",
            "A calm nature documentary filming seasonal plant ecology.",
            "Entertainment",
        ),
        # GitHub discussions vs code repository
        (
            "https://github.com/org/project/discussions/992",
            "Maintainer Burnout Thread: Unpaid Support Demands",
            "Community discussion on setting boundaries.",
            "Social",
        ),
        (
            "https://github.com/ggml-org/llama.cpp",
            "ggml-org/llama.cpp: LLM inference in C/C++",
            "Quantized local inference implementation.",
            "Learning",
        ),
        # E-commerce & news portals & social platforms must not be hijacked by bare text keywords
        (
            "https://item.jd.com/1000889911.html",
            "27英寸 4K 硬件低蓝光显示器护眼参数与色准对比页",
            "对比 IPS Black 面板对比度与出厂校色报告。",
            "Shopping",
        ),
        (
            "https://www.thepaper.cn/newsDetail_forward_291001",
            "全球海运供应链季度观察：港口自动化与运价回归理性",
            "亚欧航线准班率持续修复。",
            "News",
        ),
        (
            "https://www.xiaohongshu.com/explore/66trailhikeguide",
            "川西秋季徒步轻量化装备复盘：三层穿衣法与失温预防清单",
            "结合高海拔多变天气实测整理克重配比。",
            "Social",
        ),
        (
            "https://36kr.com/p/299887766",
            "端侧小模型实用化观察：从跑分竞赛走向克制的垂直场景助手",
            "将本地量化模型用于隐私文档归类正成为桌面软件的务实方向。",
            "News",
        ),
        # Unlisted domain multi-hit voting: 5 Tools keywords beat 1 Learning keyword ("文档")
        (
            "https://tools.example.org/pdf-format-converter",
            "离线 PDF 格式转换、双语截图翻译与批量文档压缩工具",
            "记录桌面端快捷键配置与文件批量重命名步骤。",
            "Tools",
        ),
    ],
)
def test_subpath_and_content_intent_classification(url: str, title: str, body: str, expected: str):
    assert local_analysis_pipeline._classify_by_rules(url, title, body) == expected


def test_priority0_curation_overrides_new_subpath_rules(tmp_path: Path):
    db_file = tmp_path / "curation-prio0.sqlite3"
    prev_db = db.DB_PATH
    db.DB_PATH = db_file
    try:
        db.init_db(api._schema_path())
        api.insert_items(
            [
                IngestItem(
                    url="https://book.douban.com/review/16003344/",
                    title="重读《看不见的城市》",
                    text="卡尔维诺的轻盈叙事结构。",
                    ts=BASE_TS,
                    source="plugin",
                    channel="soc",
                )
            ]
        )
        with db.get_conn() as conn:
            row = dict(conn.execute("SELECT id, url, title, text, channel, ts FROM items").fetchone())
            assert local_analysis_pipeline.classify_items_categories([row], db_path=db_file) == ["learning"]
            taste_curation.upsert_item_curation(
                conn,
                db_file,
                item_id=int(row["id"]),
                custom_category="Entertainment",
                now_ms=BASE_TS,
            )
            assert local_analysis_pipeline.classify_items_categories([row], db_path=db_file) == ["entertainment"]
    finally:
        taste_curation.remove_curation_sidecar(db_file)
        search_engine.remove_search_index(db_file)
        db.DB_PATH = prev_db


# ---------------------------------------------------------------------------
# 2. Hybrid Concept-v2 Calibration, Collision Guards & Cross-Topic Bridges
# ---------------------------------------------------------------------------


def _dot(a: list[float], b: list[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b))


def test_hybrid_concept_v2_unit_norm_and_collision_guards():
    assert local_inference.DEFAULT_CONCEPT_EMBEDDING_MODEL == "hybrid-concept-v2"
    assert local_inference.DEFAULT_CONCEPT_EMBEDDING_DIM == 256

    for sample in (
        "INT8 Quantization and KV Cache Compression",
        "川西秋季徒步轻量化装备复盘：三层穿衣法",
        "Mixed 中英文 SQLite WAL storage engine 事务隔离",
        "x" * 50_000,
    ):
        vec = local_inference.compute_concept_embedding(sample)
        assert len(vec) == 256
        assert all(math.isfinite(v) for v in vec)
        assert math.sqrt(_dot(vec, vec)) == pytest.approx(1.0, abs=1e-6)

    assert local_inference.compute_concept_embedding("") == [0.0] * 256

    # Substring collision guards:
    # 1. "轻量化" (ultralight hiking gear) must NOT trigger dim 2 (model quantization)
    v_hiking = local_inference.compute_concept_embedding("川西秋季徒步轻量化装备复盘：三层穿衣法与失温预防清单")
    assert v_hiking[2] == 0.0
    assert v_hiking[38] > 0.0

    # 2. Transformer "attention block" / "self-attention" must NOT trigger dim 23 (human focus/attention)
    v_attn_nn = local_inference.compute_concept_embedding(
        "Sub-Quadratic Context Compression with attention block pruning and multi-head self-attention layers"
    )
    assert v_attn_nn[0] > 0.0
    assert v_attn_nn[23] == 0.0

    # 3. "新能源汽车" must hit dim 53 (EV) without polluting dim 44 (ecology/solar)
    v_ev = local_inference.compute_concept_embedding("新能源汽车动力电池与底盘风阻")
    assert v_ev[53] > 0.0
    assert v_ev[44] == 0.0

    # 4. "算法快餐" must hit dim 63 (information diet) without polluting dim 11 (LeetCode algorithms)
    v_diet = local_inference.compute_concept_embedding("信息过载时代的饮食隐喻：远离令人疲惫的算法快餐")
    assert v_diet[63] > 0.0
    assert v_diet[11] == 0.0


def test_hybrid_concept_v2_authentic_cross_domain_and_bilingual_bridges():
    # Genuine cross-lingual & cross-domain pairs should reach >= 0.28 cosine
    v_llama = local_inference.compute_concept_embedding(
        "ggml-org/llama.cpp: LLM inference in C/C++. Pure C/C++ quantized inference implementation across desktop hardware."
    )
    v_36kr = local_inference.compute_concept_embedding(
        "端侧小模型实用化观察：将 2B-7B 级本地量化模型用于结构化信息提纯与离线辅助正成为桌面软件的务实方向。"
    )
    assert _dot(v_llama, v_36kr) >= 0.30

    v_dune = local_inference.compute_concept_embedding(
        "《沙丘2》低频声场设计与沙漠视觉构图深度影评：逐幕拆解 IMAX 画幅下的空间调度。"
    )
    v_ghibli = local_inference.compute_concept_embedding(
        "How Studio Ghibli Uses Silence and Ambient Wind to Build Ma: An analytical video essay examining framing and sound design in Miyazaki's films."
    )
    assert _dot(v_dune, v_ghibli) >= 0.28

    v_dpi = local_inference.compute_concept_embedding(
        "为什么现代操作系统需要 Per-Monitor V2 高分屏缩放协议：多显示器不同 DPI 混排重绘。"
    )
    v_monitor = local_inference.compute_concept_embedding(
        "27英寸 4K 硬件低蓝光显示器护眼参数与色准对比页：对比 IPS Black 面板与校色报告。"
    )
    assert _dot(v_dpi, v_monitor) >= 0.28

    # Unrelated pairs must stay cleanly separated (< 0.22)
    v_hiking = local_inference.compute_concept_embedding("川西秋季徒步轻量化装备复盘：三层穿衣法与失温预防清单")
    v_astro = local_inference.compute_concept_embedding("【天文科普】韦伯望远镜是如何看穿星际尘埃拍到创生之柱的？")
    v_coffee = local_inference.compute_concept_embedding("从庄园处理法到手冲水温：一杯干净浅烘咖啡的风味化学")
    assert _dot(v_llama, v_hiking) < 0.15
    assert _dot(v_astro, v_coffee) < 0.20


# ---------------------------------------------------------------------------
# 3. Score-Aware Calibrated Hybrid Search Fusion
# ---------------------------------------------------------------------------


def test_hybrid_search_stopword_immunity_cross_lingual_top1_and_all_stopwords_fallback(tmp_path: Path):
    db_file = tmp_path / "hybrid-calibration.sqlite3"
    prev_db = db.DB_PATH
    db.DB_PATH = db_file
    try:
        db.init_db(api._schema_path())
        docs = [
            IngestItem(
                url="https://letterboxd.com/journal/cinema-montage-sound/",
                title="Auteur Cinematography: Long Takes, Montage, and Acoustic Score Design",
                text="An insightful film essay exploring visual framing and orchestral soundscapes in modern cinema.",
                ts=BASE_TS + 1000,
                source="import",
                channel="ent",
            ),
            IngestItem(
                url="https://cinema-club.example.org/review/ironic-masterpiece",
                title="这部电影表面完美精致、配乐优秀，实则叙事彻底崩溃烂尾令人失望",
                text="摄影构图虽然出色流畅，但后半段逻辑混乱虚假，堪称华丽的失败。",
                ts=BASE_TS + 2000,
                source="import",
                channel="ent",
            ),
            IngestItem(
                url="https://kitchen-notes.example.org/post/maillard-roast",
                title="铸铁锅低温慢煮牛排与美拉德焦化反应中心温度记录",
                text="实测五分熟出锅静置后的肌红蛋白锁水表现与黑胡椒迷迭香风味层次。",
                ts=BASE_TS + 3000,
                source="import",
                channel="other",
            ),
            IngestItem(
                url="https://www.ft.com/content/macro-inflation-bond",
                title="Central Bank Interest Rate Policy, Inflation, and Sovereign Bond Yields",
                text="Macroeconomic briefing on monetary policy adjustments and currency valuation trends.",
                ts=BASE_TS + 4000,
                source="import",
                channel="news",
            ),
            IngestItem(
                url="https://poetry.example.org/hamlet",
                title="To be or not to be",
                text="Classic soliloquy text containing only short function words.",
                ts=BASE_TS + 5000,
                source="import",
                channel="edu",
            ),
        ]
        api.insert_items(docs)

        with db.get_conn() as conn:
            # 1. Cross-lingual query: partial Chinese OR distractor must NOT beat strong EN semantic #1
            res_cinema = search_engine.search_items(
                conn,
                db_file,
                query="电影长镜头蒙太奇与配乐声学设计",
                mode="hybrid",
                limit=5,
                decode_json_fn=_decode_json_noop,
            )
            assert res_cinema["items"][0]["url"] == "https://letterboxd.com/journal/cinema-montage-sound/"

            # 2. Stopword "and" in EN cross-lingual query must NOT pull macro-rates ahead of ZH cooking note
            res_cook = search_engine.search_items(
                conn,
                db_file,
                query="slow cooking culinary recipe and fermentation",
                mode="hybrid",
                limit=5,
                decode_json_fn=_decode_json_noop,
            )
            assert res_cook["items"][0]["url"] == "https://kitchen-notes.example.org/post/maillard-roast"
            assert all(
                it["url"] != "https://www.ft.com/content/macro-inflation-bond"
                for it in res_cook["items"][:2]
            )

            # 3. All-stopwords query still falls back cleanly without crashing
            res_stop = search_engine.search_items(
                conn,
                db_file,
                query="to be or not to be",
                mode="hybrid",
                limit=5,
                decode_json_fn=_decode_json_noop,
            )
            assert any("hamlet" in it["url"] for it in res_stop["items"])
            for it in res_stop["items"]:
                assert math.isfinite(it["search_meta"]["score"])
    finally:
        search_engine.remove_search_index(db_file)
        db.DB_PATH = prev_db


# ---------------------------------------------------------------------------
# 4. Bilingual Sentiment: Neutrality, Nuance, Concession, Negation & Clickbait
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "neutral_doc",
    [
        "Write-Ahead Logging in SQLite enables concurrent readers alongside writers by appending transactions sequentially.",
        "AbortSignal.any combines multiple cancellation signals such as user disconnect controllers and request timeouts.",
        "Tasks in Tokio are lightweight non-blocking units scheduled cooperatively across worker threads.",
        "Global Semiconductor Foundry EUV Lithography and Wafer Supply Outlook. Quarterly fabrication expenditure report.",
        "Central Bank Interest Rate Policy, Inflation, and Sovereign Bond Yields. Monetary policy briefing.",
        "27英寸 4K 硬件低蓝光显示器护眼参数与色准对比页：对比 IPS Black 面板对比度与 Type-C 供电功率。",
        "普通中性文本",
    ],
)
def test_sentiment_keeps_neutral_technical_docs_strictly_neutral(neutral_doc: str):
    label, polarity, is_valid, _hits = local_analysis_pipeline._score_bilingual_sentiment_with_hits(neutral_doc)
    assert is_valid is True
    assert label == "Neutral"
    assert polarity == 0.0


def test_sentiment_nuance_concession_negation_and_clickbait(tmp_path: Path):
    # Nuanced appreciative essays / reviews
    lbl_book, pol_book, ok_book, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(
        "重读《看不见的城市》：卡尔维诺如何用轻盈结构承载记忆重量。对话提醒我们如何对抗日常感知的麻木。"
    )
    assert ok_book and lbl_book == "Positive" and pol_book is not None and pol_book > 0.12

    lbl_essay, pol_essay, ok_essay, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(
        "Local-First Personal Software and Why SQLite Sidecars Age Gracefully with decades of durability."
    )
    assert ok_essay and lbl_essay == "Positive" and pol_essay is not None and pol_essay > 0.12

    # Concessive / contrastive irony (post-pivot verdict outweighs pre-pivot praise)
    lbl_irony, pol_irony, ok_irony, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(
        "这部电影表面完美精致、配乐优秀，实则叙事彻底崩溃烂尾令人失望。摄影构图虽然出色流畅，但后半段逻辑混乱虚假，堪称华丽的失败。"
    )
    assert ok_irony and lbl_irony == "Negative" and pol_irony is not None and pol_irony < -0.12

    lbl_en_irony, pol_en_irony, _, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(
        "Although the interface looks elegant, however the implementation is disappointing and broken."
    )
    assert lbl_en_irony == "Negative" and pol_en_irony is not None and pol_en_irony < -0.12

    lbl_turnaround, pol_turnaround, _, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(
        "虽然前期配置略有混乱，但整体运行极其流畅稳定、清晰高效。"
    )
    assert lbl_turnaround == "Positive" and pol_turnaround is not None and pol_turnaround > 0.12

    # English contractions & adverb negation
    for neg_phrase in (
        "This tool is not very helpful.",
        "The driver isn't reliable under load.",
        "The patch doesn't look secure.",
        "This design is far from optimal.",
    ):
        lbl, pol, ok, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(neg_phrase)
        assert ok and lbl == "Negative" and pol is not None and pol < -0.12, f"Failed on {neg_phrase!r}"

    for flipped_pos in (
        "Deployed cleanly without crash.",
        "Verified no vulnerability in parser.",
    ):
        lbl, pol, ok, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(flipped_pos)
        assert ok and lbl == "Positive" and pol is not None and pol > 0.12, f"Failed on {flipped_pos!r}"

    # Clickbait & outrage threads register strong Negative
    for rage_text in (
        "震惊！评论区彻底吵翻，双方互相指责参数虚标与营销翻车，焦虑情绪迅速蔓延！！",
        "Outrage Thread: Why Every Framework You Use Is Dead Next Month!! Shocking clickbait drama.",
        "Maintainer Burnout Thread: Endless Unpaid Support Demands when issue trackers turn hostile.",
    ):
        lbl, pol, ok, _ = local_analysis_pipeline._score_bilingual_sentiment_with_hits(rage_text)
        assert ok and lbl == "Negative" and pol is not None and pol < -0.35, f"Failed on {rage_text!r}"

    # Pipeline lexicon path includes title cues (when body is terse/neutral)
    rows = [
        {
            "id": 1,
            "ts": BASE_TS,
            "title": "震惊！深夜标题党谣言引发全网怒了！！",
            "text": "多张截图在社交平台传播。",
            "url": "https://weibo.com/hot/998877",
            "channel": "soc",
        }
    ]
    out = local_analysis_pipeline.execute_local_lightweight_pipeline(rows, db_path=tmp_path / "sent-title.sqlite3")
    rec = out["df3"].to_dict("records")[0]
    assert rec["sentiment"] == "Negative"
    assert rec["polarity"] is not None and rec["polarity"] < -0.35


def test_nlp_regex_and_embedder_redos_linear_time_safety():
    adversarial = ("not very " * 5_000) + ("震惊！" * 3_000) + ("虽然表面但是" * 3_000) + ("a" * 20_000)
    t0 = time.perf_counter()
    vec = local_inference.compute_concept_embedding(adversarial)
    cat = local_analysis_pipeline._classify_by_rules("https://zhuanlan.zhihu.com/p/1", adversarial, adversarial)
    lbl, pol, valid, _hits = local_analysis_pipeline._score_bilingual_sentiment_with_hits(adversarial)
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0, f"Pathological input took {elapsed:.3f}s (possible ReDoS)"
    assert len(vec) == 256 and all(math.isfinite(x) for x in vec)
    assert cat is not None
    assert valid is True and lbl in {"Positive", "Neutral", "Negative"} and pol is not None and math.isfinite(pol)

    # Anti-DoS guard: many tiny clauses must NEVER cause O(clauses x terms) Cartesian blowup.
    for payload in ("a," * 16_000, "test, " * 5_333, "优秀," * 10_000, "虽然优秀，但是崩溃。" * 3_000):
        t_start = time.perf_counter()
        s_lbl, s_pol, s_valid, _s_hits = local_analysis_pipeline._score_bilingual_sentiment_with_hits(payload)
        dt_ms = (time.perf_counter() - t_start) * 1000.0
        assert dt_ms < 200.0, f"High-clause sentiment scan took {dt_ms:.1f} ms (limit 200 ms)"
        assert s_valid is True and s_lbl in {"Positive", "Neutral", "Negative"}
        assert s_pol is not None and math.isfinite(s_pol)
