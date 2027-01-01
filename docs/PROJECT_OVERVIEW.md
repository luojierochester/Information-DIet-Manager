# Information Diet Manager 项目概览

> ***“Manage the information you take in every day just like you manage your diet.”***  
> **（像管理日常饮食一样管理你每天摄入的信息。）**

## 一句话定位

Information Diet Manager 是一款**本地优先（Local-First）、默认零云端上传的个人认知代谢与信息饮食管理软件**，首要支持 Windows 10/11 桌面端与 Chrome 浏览器，同时提供 macOS 与 Linux 本地桌面启动器与跨平台标准目录支持。它不以“是否在学习/工作”评判用户，而是根据**信息营养质量与消化节律**，帮助你在日常阅读、观影、兴趣探索与资讯浏览中看清吃进大脑的是“细嚼慢咽的原切全食”，还是“超加工碎片零食与情绪高钠垃圾”。

系统由 **Chrome Manifest V3 随身信息饮食表扩展**、**FastAPI + SQLite WAL/FTS5 本地数据与混合检索引擎**、**端侧 ONNX / 256 维双语概念推理与可选 AI 信息营养师引擎**、**Spatial Liquid Glass（空间液态玻璃）前端工作台**，以及 **Windows 64 位高分屏系统托盘 / macOS 与 Linux 一键自举本地宿主**组成。

## 核心能力矩阵

1. **按需最小权限净菜采集、多信号标签提纯与随身饮食表（Chrome MV3 `0.6.0`）**
   - **按需授权与动态注入（`optional_host_permissions`）**：安装时默认关闭且仅申请本机回环连接权限，绝不预先请求所有网站权限；由用户按需点击「仅授权当前站点」或「授权所有网页」后，通过 `chrome.scripting.registerContentScripts` 动态注册采集脚本并在撤权时即时注销与清理历史。
   - **净菜自动门禁（`smartFilter`）**：默认跳过主流搜索引擎结果页、登录/结算路径与纯推荐流门户首页，自动剥离密码页（含开放与封闭 Shadow DOM）、表单、可编辑区与敏感令牌参数，仅将真正打开阅读的内容写入本地离线退避队列。
   - **多信号标签与细嚼遥测**：在本地毫秒级提取页面语义标签与作者信息，独立追踪可见阅读停留时长（`active_dwell_ms`）、最大滚动完读深度（`max_scroll_pct`）与 30 秒增量心跳。
   - **随身饮食表弹窗与纯节律胶囊**：弹窗实时诊断当前站点状态并支持**一键免录/恢复当前站点**、**四档随身食谱快切**（`均衡` / `深读` / `漫游` / `清淡`，对应 `balanced` / `deep_work` / `exploration` / `detox`，另有扩展端 `sync` 跟随联动，双端短标签 100% 统一）与**一键直达本地工作台**。四档模式仅校准**消化节律阈值**（`<15s` 连续快刷次数与门户信息流久刷时长/滚动脉冲），已彻底废除按站点/频道盲目提醒的 `diet_drift`——打开 B 站科普、豆瓣影评、知乎专栏或深度资讯绝不触发偏见提醒，仅在真实快刷或久刷瀑布流时以 Shadow DOM 浮现温和节律胶囊（支持一键静默 25 分钟）。
2. **模块化回环后端、得分感知混合检索、认知代谢引擎与可选 AI 营养师（FastAPI + SQLite + Sidecars）**
   - 将后端解耦为 7 个领域 `APIRouter`（`enterprise`、`ingestion`、`items`、`analysis`、`pairing`、`nutrition`、`exports`），配套纯标准库本地模型中心（`GET /models/status`）与零隐私泄漏脱敏诊断包（`GET /diagnostics/bundle`）。
   - 派生 `<db>.fts5` 词法/二元组索引与 256 维中英双语概念向量（`hybrid-concept-v2` / 可选 INT8 `.onnx`）**得分感知凸组合混合检索**（结合凹函数 BM25 饱和归一化与停用词净化），支持高准确度跨语言语义召回与 `O(1)` 单条物理索引擦除；分类管线在粗域名兜底前优先执行子路径与内容意图识别（如豆瓣影/书评、知乎专栏、B 站/YouTube 科普与 GitHub Discussions），保留 Priority 0 人工品味策展覆盖。
   - 实时计算**统一认知代谢舞台**（三环 `深层精读 / 浏览节奏 / 题材跨度` + 独特第 4 维 `持续回看`）、**逐小时可悬停读数的 24 小时阅读节律光谱**、**256 维 PCA 语义共鸣星图（显式计算 `cross_topic_bridges` 跨主题桥接）**、**信息饮食简报回执**与**旧文共鸣唤醒**。
   - 支持**可选异步 AI 信息营养师旁路精析**：默认完全关闭（100% 纯本地确定性运行）；偏好设置内置**一键探测与连接本机离线 Ollama**（DNS 钉死回环验证、自动过滤向量模型、下拉选模与独立 `nutrition_lock` 实测接口 `POST /nutrition/ollama/test`，零数据上云）或显式授权的自备兼容接口（BYOK），为深读与待续读文章生成结构化「信息营养成分表」。
3. **空间液态玻璃工作台、原生桌面宿主与分发流水线**
   - 模块化 Vue 3.5（`11` 个组合式函数）架构：去重统一认知代谢主舞台（零重复指标）、信息饮食简报回执（支持高清分享签与防链接注入的 Obsidian Markdown 导出）、**反囤积 3 篇待续读架**（单源过滤购物与工具页，与回执/抽屉计数 100% 对齐，支持轻点 `×` 暂不续读而不伪造深读）、精修四维 Bento 图表、居中 Spotlight 命令面板（`Ctrl+K` / `⌘K` 实时混合检索）、`480px/840px` 双模阅读消化抽屉与日常/「进阶与诊断」分层偏好设置中心，支持深空黑曜与晨光浅色双主题。
   - Windows 64 位原生托盘宿主支持高分屏（Per-Monitor V2 DPI）、Win32 单实例 `WM_APP` 无感窗口唤醒、可选 `HKCU` 开机自启、首次运行自动环境自举、桌面窗口一次性免密解锁与托盘右键快切四档食谱；提供独立免安装便携包构建器（`scripts/build_portable_windows.py`）、MSIX / Inno Setup / Winget 原生清单生成器（`scripts/generate_windows_release_manifests.py`）与 Chrome Web Store `v0.6.0` 合规打包工具（`scripts/build_extension_cws.py`，附 `NOTICE`、Readability Apache-2.0 全文、`PRIVACY.md`、`privacy.html` 与 `STORE_LISTING.md`；**尚未提交上架商店**）。
4. **Route B 学术评测与零泄漏实验工具链（研究基础设施）**
   - 提供标准库盲标工具（`scripts/paper_annotation_tools.py`：双盲导出、一致性统计、冻结 SHA-256 `gold.jsonl`、零泄漏分组切分）、实验运行器（`scripts/run_paper_experiments.py`：合成烟雾验证强制标记 `SYNTHETIC_SMOKE_ONLY`，输出 `provenance.json` 与 CSV/LaTeX `booktabs` 表），以及标注手册与实验协议（`docs/research/ANNOTATION_MANUAL.md`、`docs/research/PAPER_PROTOCOL.md`）。

## 实验性边界与诚实披露

- 页面主表按规范化 URL 去重，访问次数与停留时长由 `page_visits` 独立记录；未发生实测停留或某天无记录时严格留白，绝不插值伪造 `0%`。
- 文本分类、情绪光谱、相邻同质度、语义视野熵与 AI 营养成分精析均明确标记为**实验性统计（Experimental）**，仅供个人阅读消化回顾与自我觉察，不构成临床、医疗或心理学诊断。
- 当前仓库不包含已完成真实语料训练或端到端精度验证的 ML/ONNX 模型权重；内部基准（`scripts/run_benchmarks.py`）与 Route B 实验工具链（`--smoke-synthetic`）均仅基于合成回归数据验证流程，不代表真实世界准确率。
- Chrome 扩展 `v0.6.0` 已完成 `optional_host_permissions` 按需逐站/全站授权、动态 `chrome.scripting.registerContentScripts` 注入、确定性 `19` 文件打包门禁、隐私/上架文档及全部 `8` 份商店图形资产准备（已生成于 `chrome-extension/store-assets/`），但尚未提交 Chrome Web Store 发布（仓库根目录第一方代码 `LICENSE` 选定、联系邮箱补齐、公开 HTTPS 隐私政策托管地址与开发者后台上传审核仍待权利人完成）。
- 本地 SQLite 数据库、派生旁路库与导出的明文 JSON 备份依赖操作系统当前用户目录 NTFS 私有 DACL 保护，暂未内置静态透明加密，亦不防御同机同用户权限恶意进程。

## 组件目录速览

```text
chrome-extension/     Chrome MV3 扩展（净菜过滤、标签提纯、随身饮食表弹窗、注意力遥测、节律胶囊）
frontend/             Vue 3.5 + Vite 8 + ECharts 6 空间液态玻璃工作台
src/hyh/              FastAPI 编排、双权安全边界、FTS5+向量混合检索、认知代谢与可选 AI 营养师引擎
src/lsj/              兼容词典/TF-IDF 与离线模型训练评估工具链
scripts/              Windows 64 位系统托盘宿主、一键环境自举、便携包与 CWS 扩展打包器、Route B 评测工具链、ONNX 导出与供应链门禁
docs/                 系统架构、演进路线图、研究协议与标注手册（research/）、安全恢复契约与历史质量归档
```

进一步细节请参阅 [系统架构](ARCHITECTURE.md)、[演进路线图](ROADMAP.md) 与 [API 契约](../src/hyh/CONTRACT.md)。
