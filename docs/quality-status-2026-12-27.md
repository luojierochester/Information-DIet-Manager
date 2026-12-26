# 2026-12-27 质量状态与迭代记录

> 本文取代历史快照 [2026-11-26 质量状态](quality-status-2026-11-26.md)，记录截至 **`12fe42e`**（Round 1–5 全部已推送里程碑及本轮 R6-2 基准/打包/审计复核）的当前仓库状态。各项检查按**证据边界**严格分开陈述，不将合成回归、静态校验或本地构建与真实语料模型效果或远端 CI 状态混为一谈。

## 当前依赖审计状态

- **前端 npm 审计**：`scripts/npm-audit-allowlist.json` 已清空（`allowed: []`），`frontend/package.json` 依赖为 **`vite 8.4.1`**、`vue ^3.5.46`、`echarts 6.1.0`、`@vitejs/plugin-vue 6.1.1`。2026-11-26 快照中的 8 个 npm Advisory 豁免条目与 `vite 8.3.2` 描述已正式过期。
- **本轮只读 `npm audit` 实测（2026-12-27，基于 `12fe42e` 锁文件）**：使用 `npm audit --registry=https://registry.npmjs.org --package-lock-only --include=dev --include=optional --include=peer --audit-level=low` 实测：
  - `frontend/`：**`found 0 vulnerabilities`**（退出码 `0`）
  - `chrome-extension/`：**`found 0 vulnerabilities`**（退出码 `0`；扩展版本 **`0.5.0`**，无允许列表）
  - *镜像说明*：本机默认 npm 镜像 `registry.npmmirror.com` 对 `/-/npm/v1/security/advisories/bulk` 返回 `404 [NOT_IMPLEMENTED]`，审计需显式指向官方 `https://registry.npmjs.org`。
- **Python 依赖锁定**：`requirements/locks/` 继续维持 Windows CPython 3.12 AMD64 全量 SHA-256 哈希锁（`installer.txt`、`runtime-windows-py312.txt`、`test-windows-py312.txt`、`toolchain-windows-py312.txt`），与 `pip-audit` 和 `scripts/verify_python_dependencies.py` 配合执行。

## 已推送的关键里程碑（5 个 Round）

| 提交 | 变更规模 | 内容摘要 |
| --- | :---: | --- |
| `7e4d8f7` | `64` 文件 | **Round 1 安全、统计与体验加固**：收紧导入/解析边界、备份 URL 往返安全、AI 营养师（`llm_nutrition.py`）双阶段流程与 NTFS ACL、ONNX 导出/推理检查、桌面启动器配对与演示沙盒，修正 npm 审计策略测试到期日与真实 Chromium E2E 回归 |
| `44dd311` | `55` 文件 | **Round 2 Route B 论文管线、CWS 0.5.0 合规与检索提速**：新增纯标准库三层自适应置信路由（`src/hyh/adaptive_routing.py`）、温度缩放/帕累托校准（`scripts/paper_calibration.py`）、配对统计检验（`scripts/paper_stats.py`）、阅读深度+策展加权 RRF 评估（`scripts/paper_retrieval_eval.py`）、标注/分组划分 CLI（`scripts/paper_annotation_tools.py`）与加盖 `SYNTHETIC_SMOKE_ONLY` 的实验运行器（`scripts/run_paper_experiments.py`）；`src/hyh/schema.sql` 新增覆盖部分索引 `idx_embeddings_state`，将合成 10,000 篇语义 P95 从 `45.26 ms` / `29.00 ms` 降至 `5.24 ms`、混合 P95 从 `48.21 ms` 降至 `7.14 ms`；完成 Chrome 扩展 CWS `0.5.0` 合规加固与可复现打包器 `scripts/build_extension_cws.py`（当时 16 文件）；新增 `docs/ENGINEERING_PLAYBOOK.md` |
| `7aa569f` | `89` 文件 | **Round 3 Route B 保形校准与图表、Liquid Glass 大改版、CWS 资产与 OSS CI**：扩展能量门控与 `RoutingCalibrationConfig v2`、多校准器 / CRC / LTT / 精确 DP Wilcoxon / Okabe-Ito SVG+PGFPlots 图表生成器（`scripts/paper_figures.py`）、`46` 条核验 `references.bib` 与 `8` 个零网络本地数据集加载器；补齐 `privacy.html` 并将 CWS 允许列表扩至 **17 文件**，新增纯标准库 `scripts/generate_store_assets.py`；完成前端 Apple Liquid Glass WCAG AA / 动效 / 焦点管理大改版与 FDA 风格营养标签；在 `.github/workflows/quality.yml` 补充 CWS 确定性、桌面无头自检、便携布局与论文烟雾步骤，并补齐 `CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`CHANGELOG.md`、`pyproject.toml`、`README.en.md` |
| `812591e` | `28` 文件 | **Round 4 CWS `1280×800` RGB 截图、README 展示图、LNCS 论文初稿与加固**：新增 `scripts/png_to_rgb.py` 与 `scripts/capture_showcase_and_store_screenshots.cjs`，产出 `5` 张全出血 `1280×800` 24-bit RGB 无透明通道 CWS 截图并刷新全部 `5` 张 README 展示图；新增双盲 Springer LNCS 论文初稿骨架 `docs/research/paper_draft/main_lncs.tex` 与静态校验器 `scripts/verify_paper_draft.py`；将 `cognitive_metabolism.py` 临时写改为 `O_EXCL 0o600`，补齐 `/embeddings/reindex` 的 `model_changed` 计数，完善弹窗未加载前控件禁用与禁用采集时清理 `tabUrlHistory` |
| `12fe42e` | `40` 文件 | **Round 5 安全/`pickle`/恢复加固、真实指标、`forced-colors` 与移动端抛光**：`write_new_credentials` 改用唯一 `O_EXCL 0o600` 临时文件并 `fsync`；`taste_curation` / `llm_nutrition` 侧库绑定主库 `database_id`（替换恢复或清空后自动轮换并在并发轮换时返回 `409`），`_VECTOR_CACHE` LRU 上限 `4`；`src/lsj/src/algorithms/sentiment.py` 全部 `pickle.load` 默认禁用（需显式 `allow_unsafe_pickle=False→True` 才放行并抛 `DeprecationWarning`）；拒绝 bool/负情绪计数、溢出返回 `None`、6 处评估器丢弃 `Inf/-Inf`、空多样性返回 `None`、`save_portable_model` 原子 `0o600` 写入及 `load_portable_model` 拒绝 `NaN/Inf`（新增 `src/lsj/tests/test_r5_2_hardening.py`）；统一 Receipt/Constellation 跨主题桥接计数，补齐 `forced-colors` / `prefers-contrast: more` 与 `390×844` 移动端布局；刷新全部 `5` 张 README 展示图及截图 1–4；解决 `references.bib` 8 项 TODO 中的 6 项 |
| `ac75081` | `14` 文件 | **Round 6 论文端到端接缝测试、就绪门禁与收尾硬化**：新增零 mock 论文全链路集成测试（`test_paper_e2e_dryrun.py`）与 `check_annotation_readiness.py` 门禁，修复 4 处接缝缺陷；`classifier.py` 原子 `0o600` 写映射 JSON，`SimilarityAnalyzer.load_model` 对齐 `allow_unsafe_pickle=False`，`export_io.py` 消除 N+1 改 `256`-ID 分块读取；刷新 `12fe42e` 基准与审计文档 |
| `bc1116f` | `13` 文件 | **Round 7 双语 CWS `_locales`、RFC、ML 基线与 CIKM 指南**：新增 `zh_CN`/`en` 扩展 `_locales`（打包器扩至 19 文件并校验重复键与 UTF-16 长度）、`OPTIONAL_HOST_PERMISSIONS_MIGRATION.md`、`paper_ml_baseline_runner.py` 与 `CIKM_2027_PORTING_GUIDE.md` |
| `5347f09` | `46` 文件 | **Round 8–9 启动器/ONNX 加固 + Quiet Tech Observatory v2 & Liquid Glass v2.1 + 顶刊写作蓝图**：修复 `.bat`/`.ps1` 解析期 `%ERRORLEVEL%`、`requirements.txt` UTF-8 LF、`.gitattributes`、ONNX 导出/池化、FastAPI 版本标题与 `seed_demo_showcase` `AND` 安全门禁；完成 Calm Graphite / Warm Alabaster 全站与 MV3 弹窗极简重构、ECharts 6.1 `preserveAspect: 'contain'` 正圆星图、`RecordsDrawer` 画廊零残留悬停胶囊、亮色 WCAG AA 对比度微调，以及 `oklch()` / `squircle` / `View Transitions` / Chromium SVG `feDisplacementMap` 折射与 Raycast/Stripe/Linear 级命令栏与顶栏搜索药丸；输出 `TOP_VENUE_WRITING_BLUEPRINT.md`（未改动 `main_lncs.tex`） |
| `b06fe37` | `28` 文件 | **Round 10 QA 审查清零（9 P1 + 高价值 P2）+ Route B 标量指标 + Fig 1 概念矢量图**：修复画廊不可见按钮可点击、Spotlight 隐藏 `<select>` Tab 序、`forced-colors` 选中框、暗色键帽/占位符 AA 对比度、静止 `.curtain-glass-bg` 玻璃层、`highlightSegments`、`startViewTransition` 兜底、`SystemRoot` 守卫、`--headless-check`/`--help`、ONNX 临时暂存原子切换、`last_token` `mask > 0` 与重复 `id2label` 拒绝；新增 `normalize_tmm`/`fuse_cc_tmm`/`fusion_tax_pct`/`performance_gap_recovered`/`apgr`/`cpt`/`delta_ibc` 与独立 `fig1_teaser_concept.svg` |
| `3d50e57` | `20` 文件 | **Round 11 核心模块深度审计清零 + `hurt_query_rate` + `Algorithm 1` + README 同步**：修复 `_CJK_NEGATION_PREFIX_RE`“没有”极性翻转、情感 ONNX 文本消毒、JSONL `\u2028/\u2029/\u0085` 转义、CSV 触发符、symlink/junction 保护、空白 `custom_tags`、`dashboard-data.js` `__proto__` 原型污染与媒体 URL 协议白名单、`local-api.js` 大小写重复 `Authorization` 头、`paper_figures.py` `calibrators=None` 崩溃；新增 `hurt_query_rate` 与独立 `algorithm1_gated_intake.tex`（TeX Live 2025 双遍 `0` 错误）；对齐 `manifest.json`/`STORE_LISTING.md`/`README*.md` |
| `f91c975` | `22` 文件 | **Round 12 安全/并发/隐私深度加固 + 指标接入统一运行器 + 14 篇待补文献核验**：`llm_nutrition.py` `_PinnedHTTPSConnection` DNS 钉死防重绑定 SSRF 与 `read1()` 墙钟超时、`pairing.py` 单来源限流、`db.py` 主库 ACL/`trusted_schema = OFF`、侧库逐出回滚与 WAL checkpoint 校验、`security.py` `Host`/版本/`/collect/visit` 上限；`privacy.html` 与中英文 `PRIVACY.md` 补齐 `chrome.storage.session` / `idm_pending_pairing_v1`、`collector-core.js`/`popup.js` 拦截 `[::]`、流式 `4096B` 上限与 `openStudioBtn` 回环校验；`run_paper_experiments.py` 接入 `cc_tmm`/`fusion_tax_pct`/`hurt_query_rate`/`apgr`/`cpt`/`delta_ibc`；新增独立 `missing_refs_verified_candidates.bib`（`9` 篇核实正式刊物 + `5` 篇核实预印本，`0` 重复） |
| `b23111c` | `20` 文件 | **Round 13 Win32 原生句柄 ACL 提速（37.7×）+ 剩余 4 组件 13 项 P1 A11y/对比度清零 + 论文操作文档修复**：`security.py` 纯标准库 `ctypes` 句柄级 `SetSecurityInfo` 保持 2 主体严格策略（`init_db()` `708.3 ms → 18.78 ms`、全量 `pytest` `10m33s → 4m31s`）；修复 PNG 分享卡/错误横幅/浅色 `--accent-ink`/`is-awaiting`/`mode-pill` WCAG AA 对比度、色板 `aria`/`forced-colors`、移动端滚动标签栏与全宽三环条、漫游 `tabindex`/方向键与 24h 键盘可访问、`AmbientParticleField` RAF 节流；修复 `ANNOTATION_MANUAL.md`/`PAPER_PROTOCOL.md`/`ARTIFACT_EVALUATION.md` `python -m` 加载命令与 `--id-map` 并重采全套 10 张截图（含 `screenshot-5`） |
| `480958f` | `17` 文件 | **Round 14 快照隔离/`/import` 上限/代谢科学正确性清零 + `b23111c` 基准与全量依赖审计 + VS Code 合入清单**：`export_lsj_training` 复用单连接 `BEGIN` 快照、`/import` `10,000` 条与 `10 MiB` 早停限流、`curation_sig`/`onnx_sig` 竞态防缓存投毒、`diet_mode.json` 绑定 `database_id` 与写前 ACL、`perspective_entropy` 频道归一化与严格窗口过滤、`adaptive_routing` 边界加固；刷新 `BENCHMARKS.md`（冷 FTS5 `506.06 ms`），双 npm 锁与 4 份 Python 哈希锁全部 `0` 漏洞；新增 `PHASE1_MERGE_CHECKLIST.md` |
| `9e8d621` | `16` 文件 | **Round 15 印刷级 `fig1_teaser_print.svg` + `training_export`/隐私过滤 + `src/lsj` 去 `metadata.pkl`/确定性/严格标签 + CI/治理文档核验**：新增 `12.2 cm` 纸宽 `6.34–7.49 pt` 可读版 `fig1_teaser_print.svg`；扩展 `_AUTH_QUERY_KEY_RE`/`_PRIVATE_QUERY_PARAM_RE`/OAuth fragment/matrix param/4 遍解码与 7 类 `attention_metrics` 分类；`sentiment_train.py` 停写 `metadata.pkl`、剔除 `NaN`/`None` 与冲突重复行，`classifier_train.py` 局部随机种子确定性与原子 `0o600` JSON 写，`classifier.py` 严格 `_parse_id2label_json`；同步 `RELATED_WORK_AND_CITATIONS.md` 并核实 `quality.yml` 等全部治理文件无过期项 |
| *(Round 16)* | *本轮* | **全仓收尾审计清零（扩展 `background`/`content` + ML 基线运行器 + 数据集公共库 + LNCS 表 1–5 预览）**：修复 `settingsEpoch` 竞态复活、nudge URL/暂停守卫、SPA 切换前冲刷停留遥测与灵动岛无障碍；修复 Ollama `3xx` 重定向/DNS 钉死、MNB `centered_log_joint` 消除能量反转、证书与 `gold_sha256` fail-closed、ONNX `default_id2label=None`、symlink 逃逸与截断对齐；修复 `url: None`、`zero_division=0` 与 `allow_remote_api is True`；新增零 `\resizebox` 的 `tables_booktabs_preview.tex`（TeX Live 2025 双遍 `0` 错误 `0` 溢出） |

## 已验证证据边界（Round 16 本地复核）

| 检查维度 | 结果 / 口径 |
| --- | --- |
| **Python 单元测试与脚本测试** | `python -m pytest src/hyh/tests src/lsj/tests scripts/tests -q`：**`2,265 passed, 195 subtests passed, 0 failed`**（**`4m36s`**；仅 `1` 条 `test_r5_2_hardening.py` 故意触发的 NumPy `overflow` 警告）。仅基于合成数据与临时库，不代表真实语料准确率 |
| **前端单元 / 构建 / E2E / 多语言** | `b23111c` / `480958f` 基线（本轮未改前端）：单测 **`47/47`**、构建 **`399ms / 0 warnings`**、实机 Chromium E2E **`36/36`**、ZH/EN 叶子键对称性 **`352/352`** |
| **Chrome 扩展单测 / E2E / 打包** | 本轮单元测试 **`67/67`**、实机 Chromium E2E **`17/17`**、确定性打包 **`19 files, 115,392 bytes, 7a16d61c5dd6ebf5bb4c592dd398ffaab5201886fb72f5b63464ca813b5c4063`** |
| **10k 基准与全量依赖审计** | `b23111c`：冷 FTS5 **`506.06 ms`**、`21,625.4 items/s`、`cursor_page_50` P95 **`0.162 ms`**、`fts5_bm25` **`3.479 ms`**、`semantic_256d` **`5.501 ms`**、`hybrid_rrf` **`7.724 ms`**；官方源 `npm audit` 双锁 **`0` 漏洞**；4 份 Python 哈希锁 `pip-audit --strict --require-hashes` 全部 **`0` 漏洞、`0` 跳过** |
| **CWS 图形资产、README 展示图与多视口溢出** | 重采 `5 × 1280×800` 24-bit RGB 无透明通道商店截图与 `5 × 1280×800` README 展示图（`test_cws_screenshots.py` **`4/4`**）；`1440×900`、`1280×720`、`390×844` 明暗 6 个视口 **`0` 横向溢出**，`forced-colors` 与 `prefers-reduced-transparency` 已人工逐张复核 |
| **LNCS 论文初稿与 BibTeX** | TeX Live 2025 编译 `15` 页 Springer LNCS PDF（`0` errors、`0` BibTeX warnings、`0` Overfull hboxes），`46/46` BibTeX 引用核验，`scripts/verify_paper_draft.py` 返回 `ok: true`（正文采用显式 `\TBD{}` 占位，零伪造实验数字） |
| **合成检索、分类与 10k 规模基准（本轮实测复核）** | 在 `12fe42eced87c4e52b60f2e760c665485ae01134` 上重跑 `scripts/run_benchmarks.py --scale 10000 --iterations 50 --json`（已追踪工作树干净；原始 JSON 因本地未追踪旧目录 `docs/audit-2026-09-24/` 记录 `git_dirty=true`）：`48` 篇黄金回归与此前一致（披露 `2` 处 URL 词段重叠、`hybrid MRR@10=0.8854`）；10k 语义 P95 **`5.58 ms`**、混合 P95 **`7.43 ms`**、冷 FTS5 构建 **`805.60 ms`**、磁盘 **`53.00 MiB`**。详见 [`docs/BENCHMARKS.md`](BENCHMARKS.md) |
| **依赖安全审计（本轮实测复核）** | 官方源 `npm audit --registry=https://registry.npmjs.org --package-lock-only --include=dev --include=optional --include=peer --audit-level=low`：`frontend/` **`0 vulnerabilities`**，`chrome-extension/` **`0 vulnerabilities`** |
| **仓库卫生与静态治理** | 历史 `docs/audit-2026-09-24/` 保持未追踪且不进入提交；`output/cws/` 受 `.gitignore` 忽略，仅作本地发行包验证 |

## 未验证边界与仍未闭环项

以下内容**尚未**在当前环境中验证或完成，不作为已通过结论：

- **真实 ML / ONNX / Ollama 推理**：未在隔离 ML 环境中对真实 `torch`、`onnxruntime` 或 Ollama 服务执行端到端推理与性能评测。
- **真实独立人工双标语料**：分类、情感、语义检索与三层自适应路由尚缺冻结的真实人工双标评测集；当前基准与论文烟雾输出（`SYNTHETIC_SMOKE_ONLY`）均为合成回归用途。
- **远端 GitHub Actions CI 运行状态**：本地未直接核验远端 GitHub Actions 对各提交的运行结果，实际通过状态以仓库 Actions 页面为准。
- **Chrome Web Store 人工审核与公开隐私 URL**：尚未提交 CWS 人工审核；需将 `chrome-extension/PRIVACY.md` 托管至公开 `https://` 地址并在商店后台填写。
- **顶层开源许可证（`LICENSE`）与联系邮箱**：仓库根目录尚未添加第一方代码顶层 `LICENSE` 文件；`SECURITY.md` 与 `CODE_OF_CONDUCT.md` 仍保留 `[OWNER-TO-FILL]` 邮箱占位，待权利人补齐。
- **隔离推理预算与遗留 `pickle` 迁移**：可选实验模型执行仍缺可强杀独立子进程与硬内存预算；`sentiment.py` legacy `pickle` 路径虽已默认关闭并加盖 `DeprecationWarning`，正式发行前仍需完成向安全格式的彻底迁移。
