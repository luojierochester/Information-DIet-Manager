# 系统架构说明

## 1. 总体拓扑

Information Diet Manager 采用严格的**本机回环优先（Loopback-First）多层架构**。默认状态下所有采集、存储、向量索引、代谢统计与可视化 100% 在用户本机闭环运行：

```text
┌──────────────────────────────────────────────────────────────────┐
│ Chrome Manifest V3 随身信息饮食表扩展 v0.6.0 (chrome-extension/)  │
│ - 按需 optional_host_permissions + 动态 scripting 注入与撤权注销  │
│ - 净菜噪音门禁 (smartFilter) + Readability 正文与多信号标签提纯   │
│ - 可见停留时长与滚动完读率 30s 增量心跳遥测                       │
│ - 当前站点一键免录 + 四档食谱快切 + 纯节律 Shadow DOM 胶囊        │
└───────────────┬──────────────────────────────┬───────────────────┘
                │ POST /collect(/visit|/feed)  │ GET /diet/pulse
                ▼ (collector_token 只写隔离)    ▼ (脱敏节律阈值)
┌──────────────────────────────────────────────────────────────────┐
│ FastAPI 模块化本机核心服务 (src/hyh/app.py + 7×routers/ · 127.0.0.1)│
│ - LocalAccessMiddleware (回环 IP / Host / Origin / 请求体限流)    │
│ - 7 领域路由: enterprise/ingestion/items/analysis/pairing/        │
│   nutrition/exports + model_manager.py + diagnostics.py          │
│ - PKCE S256 配对协调器 & 桌面 45s 一次性免密启动票据兑换器         │
│ - 统一认知代谢 / 24h 节律光谱 / 256d PCA 星图与跨主题桥 / 旧文唤醒 │
├──────────────────────────┬───────────────────────────────────────┤
│ SQLite WAL 主库与派生旁路 │ 推理与营养精析运行层                   │
│ - idm.sqlite3 (主关系库) │ - 可选本地量化推理: ONNX Runtime INT8  │
│ - <db>.fts5 (全文+向量)  │ - 默认零依赖引擎: 256d 平衡概念嵌入     │
│ - <db>.curation.sqlite3  │ - 可选异步增强: AI 信息营养师 (本机     │
│ - <db>.nutrition.sqlite3 │   Ollama 一键探测/实测 或 兼容接口 BYOK)│
│ - <db>.diet_mode.json    │                                       │
│ - <db>.llm_config.json   │                                       │
│ - <db>.credentials.json  │                                       │
└──────────────────────────┴───────────────────┬───────────────────┘
                                               │ 同源托管 / Bearer admin_token
                                               ▼
┌──────────────────────────────────────────────────────────────────┐
│ Spatial Liquid Glass 工作台 & 跨平台自举/Win32 单实例宿主          │
│ - frontend/src/ (11 组合式函数 · 统一主舞台 · 3 篇续读架 · 四图)  │
│ - scripts/run_desktop.py + windows_bootstrap.ps1 + start-idm-*.sh │
└──────────────────────────────────────────────────────────────────┘
```

## 2. 核心子系统设计

### 2.1 零信任本机权限与无感配对
- **双角色最小权限**：`collector_token` 仅允许写入页面/访问/瀑布流遥测及读取脱敏食谱节律阈值（`GET /diet/pulse`，仅含模式名与快刷/瀑布流节律阈值，`restricted_channels: []` 仅作向后兼容占位），严禁读取、导出或删除任何历史记录，亦无权触发、测试或读取 AI 营养师配置、模型状态或脱敏诊断包；`admin_token` 拥有完整管理、诊断与分析权限，仅驻留前端会话内存。
- **扩展 PKCE S256 握手**：扩展通过 Web Crypto 生成随机 `code_verifier` 与 SHA-256 `code_challenge`，经用户在设置中心或 Windows 原生弹窗核对校验码批准后，单次原子兑换 `collector_token`。
- **桌面一次性启动票据**：`run_desktop.py` 生成 45 秒有效、绑定精确回环 `Origin` 的 256-bit 启动票据，通过 `#idm-bootstrap` URL 片段传递并在前端首帧擦除地址栏、单次兑换内存会话。

### 2.2 主库纯净性与派生旁路（Sidecar）架构
- **主库 `idm.sqlite3` 严格保持历史兼容与便携性**：仅存储原始归档记录（`items`）、单调快照修订号（`items_revision`）、256 维嵌入（`embeddings`）、真实停留遥测（`page_visits`）及基础分析历史。`/items` 采用 HMAC 签名快照游标，并发新采集不干扰翻页，删改或恢复时自动递增修订号并以 `409 items_snapshot_expired` 触发干净重读。
- **派生检索旁路 `<db>.fts5`（`search_engine.py`）**：存储碰撞隔离词法索引与向量镜像，采用**得分感知凸组合混合检索**（`0.72` 语义余弦 + `0.28` 凹函数 BM25 饱和归一化，并在 `OR` 降级路径剔除停用词），单条删除执行 `O(1)` 同步驱逐。
- **派生策展旁路 `<db>.curation.sqlite3`**：独立保存用户对分类、星标与标签的人工纠偏覆盖，绑定主库 `database_id`，随单删、清空与替换恢复同步清理或轮换，绝不污染主库便携备份契约。
- **派生食谱状态旁路 `<db>.diet_mode.json`**：持久化当前所选随身信息食谱档位（绑定主库 `database_id`），写前应用私有 ACL，并在清空或替换恢复后自动重置。
- **派生营养精析旁路 `<db>.nutrition.sqlite3`（`llm_nutrition.py`）**：独立存储可选 AI 信息营养师生成的结构化「信息营养成分表」（按 `item_id` 与 `content_hash` 绑定缓存），随记录单删、清空与替换恢复同步清理，绝不污染主库便携备份契约；接口密钥单独存放于 NTFS 私有 DACL 保护的 `<db>.llm_config.json`，且读取接口永不回传明文密钥。

### 2.3 本地推理与信息营养运行层
> **与研究路由分类对齐说明**：以下运行层按部署依赖与调用时机命名，避免与 `src/hyh/adaptive_routing.py` 中纯标准库自适应分类路由的 **Tier 0 / Tier 1 / Tier 2** 概念冲突（后者指 Tier 0 确定性规则门禁 → Tier 1 紧凑本地分类器 → 校准拒答或可选 Tier 2 兜底升级）。

1. **可选本地量化推理（ONNX Runtime INT8）**：检测到 `<数据目录>/models/` 下的 `.onnx` 模型且已安装 `onnxruntime` 时，调用 C++ `CPUExecutionProvider` 与零 PyTorch `LightweightTokenizer` 执行毫秒级嵌入与分类（对应研究路由分类中的 Tier 1 本地紧凑模型层）。
2. **默认零外部依赖引擎（256d 双语概念嵌入）**：默认启用 256 维中英双语概念嵌入器（`hybrid-concept-v2`）与本地实验统计管线（`local_analysis_pipeline.py`），无需下载模型即可支撑全部四张 Bento 图表、256D 星图聚焦与跨语言检索（配合规则门禁对齐 Tier 0/基础离线路径）。
3. **可选异步增强层（AI 信息营养师 `llm_nutrition.py` + `model_manager.py`）**：默认关闭；支持经统一 DNS 钉死回环探测自动发现**本机离线 Ollama**（`127.0.0.1:11434`，自动过滤向量模型、零云端外发），并通过独立 `nutrition_lock` 的 `POST /nutrition/ollama/test`（绕过主库 `operation_lock`、单次 DNS 钉死、禁重定向、`<=10s` 严格超时与结构化 JSON Schema 约束）完成连接实测而不阻塞采集与浏览；亦支持经用户显式勾选外发知情开关后连接自定义 HTTPS OpenAI 兼容接口（并阻断非回环明文 HTTP 与内网私网 SSRF 地址），对深读/待续读文章输出食材成色、情绪盐分、一句话精粹与消化建议（与 Tier 2 可选重推理升级语义对齐）。

### 2.4 跨平台自举、Win32 单实例宿主与原生分发体系
- **一键自举启动（`Start-IDM-Desktop.bat` + `scripts/windows_bootstrap.ps1` / `start-idm-desktop.sh`）**：自动按优先级探测便携内置 Python（`runtime/python`）、项目虚拟环境（`.venv`）或系统 Python 3.12，首次运行自动完成哈希锁依赖安装、前端产物校验与本机健康自检；Windows 桌面宿主具备按库隔离的 Win32 命名互斥锁单实例防重、无感 `WM_APP` 窗口交接与可选 `HKCU` 开机自启。
- **独立便携包与 Windows 原生清单构建（`scripts/build_portable_windows.py`、`scripts/generate_windows_release_manifests.py`、`scripts/build_extension_cws.py`）**：一键组装内嵌官方 Windows AMD64 Embeddable Python 3.12 的免安装 `.zip` 发行包、渲染并校验 MSIX / Inno Setup 6 / Winget 1.6 原生分发清单，并执行跨 OS 位一致的 `19` 文件 Chrome Web Store `v0.6.0` 合规打包。

## 3. 分层验证体系

- **仓库卫生门禁**：`python scripts/check_repository_hygiene.py`
- **Python 契约、算法与脚本回归**：`python -m pytest src/hyh/tests src/lsj/tests scripts/tests -q`
- **桌面一体化无头自检**：`python scripts/run_desktop.py --headless-check`
- **扩展单元与真实 Chromium MV3 E2E**：`node --test chrome-extension/tests/*.test.cjs` 与 `npm --prefix chrome-extension run test:e2e`
- **前端单元、生产构建与真实 Chromium 生命周期 E2E**：`npm --prefix frontend test`、`npm --prefix frontend run build`、`npm --prefix frontend run test:e2e`
