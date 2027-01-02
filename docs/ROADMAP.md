# Information Diet Manager 演进路线图

本文档记录项目已完成的核心里程碑与下一阶段演进方向。所有实验性统计及可选大模型精析能力均与实测浏览遥测严格区分，不做夸大披露。

## 已交付里程碑（当前主分支基线）

- **本地零信任底座与模块化服务架构**：回环单进程文件锁、Windows NTFS 句柄级私有 DACL 与 POSIX `O_NOFOLLOW`/`fchmod` 对等加固、`admin`/`collector` 最小权限双令牌分离、7 领域 FastAPI 路由解耦（`src/hyh/routers/`）、纯标准库本地模型中心（`GET /models/status`）与零隐私泄漏脱敏诊断包（`GET /diagnostics/bundle`）、HMAC 签名快照分页游标、带 SHA-256 校验的全量/时间窗备份与事务性替换/合并恢复、物理级单条与全库擦除。
- **按需最小权限净菜采集与纯节律饮食表（Chrome MV3 `v0.6.0`）**：将 `http(s)://*/*` 迁入运行时 `optional_host_permissions` 并采用动态 `chrome.scripting.registerContentScripts` 注入（安装时仅保留本机回环权限）；默认跳过搜索结果页、登录结算页与纯流首页的净菜门禁（`smartFilter`）；毫秒级多信号页面标签与作者提纯；可见停留时长与滚动完读深度 30s 增量心跳遥测；随身弹窗支持按站/全站授权与撤销、当前站点一键免录与四档模式快切（`均衡 / 深读 / 漫游 / 清淡` 双端统一）。彻底废除频道偏见 `diet_drift` 提醒，Shadow DOM 轻提醒胶囊严格按四档模式对应的真实快刷切换与瀑布流久刷节律触发（支持 25 分钟静默）。
- **得分感知混合检索、意图分类与端侧推理底座**：派生 `.fts5` 词法索引与 256 维中英双语概念向量（`hybrid-concept-v2` 平衡投影 + 可选本地 INT8 `.onnx` 模型）的得分感知凸组合混合检索（凹函数 BM25 饱和归一化 + 停用词过滤，消除跨语言 `MRR@10` 回退），支持单条删除 `O(1)` 精准索引驱逐；子路径与内容意图优先规则分类（豆瓣影/书评、知乎专栏、B 站/YouTube 科普、GitHub Discussions）与单遍无回溯双语情绪分析，显式输出跨主题共鸣桥（`cross_topic_bridges` / `edge.cross_topic`）。
- **Spatial Liquid Glass 工作台、反囤积续读与分层设置**：模块化 12 个 Vue 3.5 组合式函数、深空黑曜/晨光浅色双主题光学玻璃界面、去重统一认知代谢主舞台（三环 `深层精读 / 浏览节奏 / 题材跨度` + 独特第 4 维 `持续回看` + 一句话均衡结语 + 24H 节律光谱）、信息饮食简报回执（含高清分享卡片与防链接注入 Obsidian Markdown 导出）、自动过滤购物/工具页的反囤积 3 篇待续读架（带轻点 `×` 暂不续读且与回执/抽屉三端计数 100% 一致）、精修四维 Bento 图表（双环结构图 / 256D 语义星图与跨主题桥 / 自适应量程回声曲线 / 光谱柱情绪图）、`Ctrl+K` / `⌘K` 居中 Spotlight 命令面板、`860px` 双列阅读消化画廊，以及日常设置与折叠「进阶与诊断」清晰分离的偏好设置中心。
- **可选 AI 信息营养师与一键本机 Ollama 连接**：默认关闭确保 100% 离线零外发；偏好设置支持一键探测本机离线 Ollama（DNS 钉死回环校验、自动过滤向量模型、下拉选模）、实时连接测试（`POST /nutrition/ollama/test`，独立 `nutrition_lock` 绝不阻塞采集与浏览），亦支持用户显式授权的 HTTPS 兼容接口（BYOK），在独立私有 ACL 保护旁路库中生成「信息营养成分表」。
- **跨平台本地自举、Windows 单实例宿主与原生分发流水线**：Windows 双击 `Start-IDM-Desktop.bat`（及 macOS/Linux `./start-idm-desktop.sh`）首次运行自动完成环境自举与健康自检；Windows 64 位高分屏系统托盘支持 Win32 单实例 `WM_APP` 无感唤醒、可选 `HKCU` 开机自启、免密窗口解锁与四档食谱快切；提供免安装便携包构建器（`scripts/build_portable_windows.py`）、MSIX / Inno Setup 6 / Winget 1.6 原生清单生成器与签名/上架实战手册（`docs/ENTERPRISE_SIGNING_AND_DISTRIBUTION_GUIDE.md`），以及跨 OS 确定性 Chrome Web Store `v0.6.0` 白名单打包器（`scripts/build_extension_cws.py`，**尚未提交商店上架**）。
- **Route B 学术标注与可复现实验工具链（合成烟雾验证）**：交付 `scripts/paper_annotation_tools.py`（盲标导出、一致性统计、冻结 SHA-256 `gold.jsonl`、零泄漏分组切分）、`scripts/run_paper_experiments.py`（输出 `provenance.json` 与 CSV/LaTeX `booktabs` 表，合成烟雾运行强制打标 `SYNTHETIC_SMOKE_ONLY`）以及 `docs/research/ANNOTATION_MANUAL.md` 与 `docs/research/PAPER_PROTOCOL.md`。**诚实边界**：当前仅通过合成数据流程校验，尚未采集真实人工标注集，也未附带或验证真实 ML/ONNX 模型权重。

## 下一阶段规划（长期演进方向）

### 阶段 1：中英双语真实评测基准与去实验化校准
- 按 `docs/research/PAPER_PROTOCOL.md` 与 `ANNOTATION_MANUAL.md` 执行真实双盲人工标注（目标 1,500–2,000 条）与零泄漏分组切分，接入真实训练/微调模型权重与公开数据集对照实验，量化对比规则词表、本地 INT8 ONNX 模型与本地/云端大模型的准确率、宏平均 F1 与校准误差，将通过验证的实验指标逐步升级为正式校准指标。

### 阶段 2：代码签名安装程序与商店正式提交上架
- 在现有免安装便携包基础上接入 Windows 代码签名证书与 Inno Setup / MSI 安装向导（支持可选开机自启注册与平滑覆盖升级）。
- 基于已就绪的 `scripts/build_extension_cws.py` 打包门禁与 `chrome-extension/store-assets/` 内已生成的全部 `8` 份商店图形资产，补齐发布前置项：选定仓库根目录 `LICENSE`、托管公开 HTTPS 版 `PRIVACY.md`、在开发者后台上传资产并推进 Chrome Web Store 审核上架以省去开发者模式手动加载步骤。

### 阶段 3：静态透明加密与百万级近似向量索引
- 在现有操作系统私有目录 ACL 与 `v0.6.0` 按需站点授权基础上，引入可选的基于 Windows DPAPI / macOS Keychain 密钥保护的数据库静态透明加密，以及独立可强杀推理子进程与硬内存预算。
- 引入嵌入式近似最近邻向量索引（如 `sqlite-vec` / `usearch` HNSW）与流式分块备份，将个人终身阅读归档上限从十万级平滑拓展至百万级页面。
