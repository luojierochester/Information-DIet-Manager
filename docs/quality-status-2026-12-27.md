# 2026-12-27 质量状态与迭代记录

> 本文取代历史快照 [2026-11-26 质量状态](quality-status-2026-11-26.md)，记录截至 **`44dd311`**（及后续治理/资产整理）的当前仓库状态。各项检查按**证据边界**严格分开陈述，不将合成回归与真实模型质量混为一谈。

## 当前依赖审计状态

- **前端 npm 审计策略**：`scripts/npm-audit-allowlist.json` 已清空（`allowed: []`），`frontend/package.json` 已升级至 **`vite 8.4.1`**、`vue ^3.5.46`、`echarts 6.1.0`、`@vitejs/plugin-vue 6.1.1`。2026-11-26 快照中的 8 个 npm Advisory 豁免条目与 `vite 8.3.2` 描述已正式过期。
- **扩展 npm 审计**：`chrome-extension/` 继续执行无允许列表的严格 `npm audit` 门禁，当前扩展版本为 **`0.5.0`**（`manifest.json` 与 `package.json` / `package-lock.json` 保持一致）。
- **Python 依赖锁定**：`requirements/locks/` 继续维持 Windows CPython 3.12 AMD64 全量 SHA-256 哈希锁（`installer.txt`、`runtime-windows-py312.txt`、`test-windows-py312.txt`、`toolchain-windows-py312.txt`），与 `pip-audit` 和 `scripts/verify_python_dependencies.py` 配合执行。

## 已合入的关键里程碑

| 提交 | 内容摘要 |
| --- | --- |
| `7e4d8f7` | **Round 1 安全、统计与体验加固（64 文件）**：收紧导入/解析边界、备份 URL 往返安全、AI 营养师（`llm_nutrition.py`）流程、ONNX 导出/推理检查、桌面启动器配对与演示沙盒，修正 npm 审计策略测试到期日与真实 Chromium E2E 回归 |
| `44dd311` | **Round 2 Route B 论文管线、CWS 0.5.0 合规与检索提速（55 文件）**：新增纯标准库三层自适应置信路由（`src/hyh/adaptive_routing.py`）、温度缩放/帕累托校准（`scripts/paper_calibration.py`）、配对统计检验（`scripts/paper_stats.py`）、阅读深度+策展加权 RRF 评估（`scripts/paper_retrieval_eval.py`）、标注/分组划分 CLI（`scripts/paper_annotation_tools.py`）与带 `SYNTHETIC_SMOKE_ONLY` 标记的实验运行器（`scripts/run_paper_experiments.py`）；`src/hyh/schema.sql` 新增覆盖部分索引 `idx_embeddings_state`，将合成 10,000 篇语义检索 P95 从 `45.26 ms` / `29.00 ms` 降至 `5.24 ms`、混合检索 P95 从 `48.21 ms` 降至 `7.14 ms`；完成 Chrome 扩展 CWS `0.5.0` 合规加固与可复现 16 文件打包器 `scripts/build_extension_cws.py`；新增 `docs/ENGINEERING_PLAYBOOK.md` |

## 证据边界与验证清单

| 检查维度 | 当前口径 / 边界 |
| --- | --- |
| **仓库卫生与静态治理** | 由 `scripts/check_repository_hygiene.py` 检查 Git 索引，确保无个人数据库、凭证、本地模型、缓存或构建产物；历史 `docs/audit-2026-09-24/` 仍不进入提交 |
| **Python 单元测试与脚本测试** | `python -m pytest src/hyh/tests src/lsj/tests scripts/tests -q`（仅基于合成数据与临时库，不代表真实语料准确率） |
| **Chrome 扩展单测与 CWS 打包** | `node --test chrome-extension/tests/*.test.cjs` 与 `scripts/build_extension_cws.py --normalize-readability-lf` 双次构建 SHA-256 一致性校验 |
| **CWS 图形资产校验** | `scripts/generate_store_assets.py` 纯标准库生成 `store-icon-128.png`（128×128 RGBA，96×96 居中图标 + 16px 透明边距）、`promo-small-440x280.png` 与 `promo-marquee-1400x560.png`（24-bit RGB 无透明通道），由 `scripts/tests/test_store_assets.py` 校验规格与确定性 |
| **桌面自检与便携布局** | `scripts/run_desktop.py --headless-check` 与 `scripts/build_portable_windows.py --layout-only` |
| **Route B 论文烟雾管线** | `scripts/run_paper_experiments.py --smoke-synthetic --out-dir <tmp>`（产出物强制加盖 `SYNTHETIC_SMOKE_ONLY`，不作为真实实验结论） |
| **前端单元 / 构建 / E2E** | `npm test`、`npm run build`、`npm run test:e2e`（需隔离 Python 解释器与 Playwright Chromium） |
| **检索与分类合成基准** | 详见 [`docs/BENCHMARKS.md`](BENCHMARKS.md)（48 篇合成回归基准，披露 12 对跨语言样本中有 2 处 URL 词段重叠；另附 10,000 篇规模延迟实测） |
| **GitHub Actions CI** | `.github/workflows/quality.yml`（Windows / Python 3.12 / Node 24）已在常规检查外新增 CWS 归档确定性、桌面无头自检、便携布局与 Route B 合成烟雾校验；具体远端通过状态以对应 commit 的 Actions 运行记录为准 |

## 仍未闭环 / 需权利人决策

- **顶层开源许可证 (`LICENSE`)**：仓库尚未添加第一方代码的顶层 `LICENSE` 文件，需权利人确认后补齐（扩展包内仅含 Mozilla Readability 的 Apache-2.0 许可与 `NOTICE`）。
- **隐私政策公开 URL 与 CWS 上架**：需将 `chrome-extension/PRIVACY.md` 托管至公开 `https://` 地址并在 Chrome Web Store 后台填写；商店截图仍待用演示沙盒合成内容截取。
- **治理联系邮箱**：`SECURITY.md` 与 `CODE_OF_CONDUCT.md` 留有 `[OWNER-TO-FILL]` 占位，待权利人填入专用联系邮箱。
- **真实模型评测与独立人工标注**：分类、情感、语义检索与三层自适应路由尚缺独立人工双标冻结数据集与隔离 ML 环境实测（`torch`/`onnxruntime`/Ollama）；当前基准仍属合成回归性质。
- **隔离推理预算与遗留 `pickle`**：可选实验模型执行仍缺可强杀独立子进程与硬内存预算；legacy `pickle` 兼容层仅作显式本机信任边界保留，正式发行前应完成向安全格式的迁移。
