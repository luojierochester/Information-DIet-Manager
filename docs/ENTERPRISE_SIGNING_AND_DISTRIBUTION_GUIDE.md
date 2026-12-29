# Information Diet Manager · 企业级签名、商店上架与分发申请全手册（2025–2026 核验版）

> **定位**：面向项目所有者的中文手把手操作指南，直接回答 **「这些签名包、证书、微软商店、Chrome 商店和 Winget 到底需要我怎么申请？」**
> **时效与核验基准**：所有费用、地区门槛与微软 SmartScreen 策略均按 **2025–2026 最新官方政策**核验，刻意剔除过时网传误区（例如「Microsoft Store 个人要交 `$19`」或「买了 EV 证书就能立刻跳过 SmartScreen 蓝屏」）。
> **项目初心对齐**：*“像管理日常饮食一样管理你每天摄入的信息。”*（[`AGENTS.md`](../AGENTS.md)）所有分发渠道均坚持 **100% 本地优先、零云端上传、显式开启授权** 的透明说明，严禁将密钥、个人数据库或临时调试产物打入发布包或仓库。

---

## 0. 开篇必读：2025–2026 必须破除的两个过时误区

在掏钱买任何证书前，请先确认这两条已经发生根本变化的事实：

1. **误区 1：“Microsoft Store 个人开发者注册要交 `$19` 一次性费用。” → 已彻底取消！**
   - 微软已面向全球近 200 个市场正式取消个人开发者注册费，现为 **`$0` 免费注册且无需绑定信用卡**，改以 **政府身份证件 + 手机自拍活体核验** 替代付费门槛。
   - **避坑关键**：必须从新入口 **`https://storedeveloper.microsoft.com`** 选择 *Individual developer (free)* 注册；切勿直接点搜索引擎里的旧版 Partner Center 链接，否则可能仍被引导到旧付费表单。
2. **误区 2：“买一张 EV 代码签名证书就能立刻绕过 Windows SmartScreen 蓝屏警告。” → 早已失效！**
   - 微软现行 SmartScreen 策略对 **EV 与标准/OV 代码签名证书一视同仁**：无论哪种独立 `.exe`/`.msi` 证书，每一个新版本二进制（新的 SHA-256 哈希）都从零信誉起步，必须通过真实安装量积累并配合 **WDSI（Microsoft Security Intelligence）开发者提报** 加速放行。
   - 目前**唯一能开箱零 SmartScreen 浏览器拦截**的分发渠道是 **Microsoft Store MSIX**（审核通过后由微软自动使用商店证书重签，直接继承微软商店原生信誉）。

---

## 1. 四大签名与分发路线对比总表（2025–2026 核验）

| 路线 | 面向对象与分发形态 | 2025–2026 费用 | 签名与 SmartScreen 表现 | 地区 / 主体门槛 | 推荐优先级 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **1. Microsoft Store（MSIX）** | Windows 桌面端完整发行（最省心） | **个人免费 `$0`**（免信用卡） | **微软审核后自动重签**；绕过浏览器下载与安装期 SmartScreen 拦截，自带系统级自动更新 | 全球近 200 市场个人可用（需政府证件 + 自拍核验） | **首选（零成本主力）** |
| **2. Azure Artifact Signing** *(原 Azure Trusted Signing)* | 独立 `.exe` / `.msi` / CI 全自动签名 | Basic **`$9.99/月`**（含 5,000 次签名/月）；Premium `$99.99/月`（10 万次）；超额 `$0.005/次` | FIPS 140-3 Level 3 云 HSM，无物理 U 盾，原生对接 GitHub Actions；**新哈希仍需积累 SmartScreen 信誉** | **个人开发者公开信任证书目前仅限美国与加拿大居民**；其他地区需满足条件的企业/组织主体（通常需成立满 3 年等验证） | 美/加个人或企业主体首选 |
| **3. Certum Open Source Code Signing** | 独立开源 `.exe` / `.msi`（非商业项目） | 实体卡方案续费约 **`~€25–€39/年`**（首年含卡/读卡器及邮费）；**SimplySign 云端虚拟卡**免硬件约 **`€49/年`**（5,000 次/月） | 微软 Authenticode 原生信任，证书标注 *Open Source Developer*；**需积累信誉 + WDSI 提报**，且**严禁用于商业收费软件** | 全球独立开源开发者均可申请（需公开仓库 + 护照 + 英文地址账单）；SimplySign 需手机 App 动态码 | **中国大陆独立开源 `.exe` 现实首选** |
| **4. Chrome Web Store（CWS）** | Chrome / Edge 伴侣浏览器扩展 | **`$5` 一次性注册费** | 谷歌商店统一打包签名、自动更新；`v0.6.0` 改用 `optional_host_permissions` 可显著缩短审核时间 | 个人 Google 账号 + 支持国际支付的银行卡 + 公开 HTTPS 隐私政策页 | **扩展必选（与桌面端配合）** |

> **最务实的组合策略（适合个人开源作者）**：
> - **零/低成本起步（总花费仅 `$5`）**：桌面端走 **Microsoft Store MSIX（`$0`）** + GitHub Releases 发布开源便携版 ZIP（由 [`scripts/build_portable_windows.py`](../scripts/build_portable_windows.py) 生成）+ **Winget（`$0`）** + **Chrome Web Store（`$5`）**。
> - **需要给 GitHub Releases 独立 `.exe` 签名的进阶阶段**：若身处中国大陆且无海外公司主体，选 **Certum Open Source + SimplySign**；若具备美/加个人身份或合规企业主体，选 **Azure Artifact Signing** 直接接入 GitHub Actions OIDC 无值守签名。

---

## 2. 手把手申请流程 1：Microsoft Store 个人开发者账号 + MSIX 上架（零成本首选）

### 第 1 步：通过免费个人入口注册 Partner Center
1. 打开 **`https://storedeveloper.microsoft.com`**（确认地址无误，勿走旧付费入口）。
2. 选择 **Individual developer (free)**，使用你的个人 Microsoft Account（MSA）登录。
3. 选择所在国家/地区，填写法定姓名（建议与护照/身份证件一致）和联系邮箱。

### 第 2 步：完成政府证件 + 自拍活体核验
1. 页面会生成一次性二维码，用手机扫码进入微软身份核验流程。
2. 拍摄有效政府身份证件（护照或身份证正反面）并完成实时自拍活体比对。
3. 提交后通常数分钟至 1–2 个工作日完成审核；通过后自动解锁 **Partner Center → Apps and games** 面板。

### 第 3 步：预留应用名称并记录关键身份字段
1. 进入 Partner Center → **Apps and games** → **New product** → **MSIX or PWA app**。
2. 输入并预留应用名称（例如 `Information Diet Manager`）。
3. 进入左侧 **Product management → Product Identity**，抄录以下三个字段（后续打包必须**逐字一致**，否则提审直接拒包）：
   - `Package/Identity/Name`（形如 `<PublisherPrefix>.InformationDietManager`）
   - `Package/Identity/Publisher`（形如 `CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`）
   - `Package/Properties/PublisherDisplayName`（你在 Partner Center 登记的发布者显示名）

### 第 4 步：使用 `AppxManifest.template.xml` + `MakeAppx` 构建 MSIX
1. 先准备**完整独立便携运行时**（自动嵌入官方 Windows CPython 3.12 `runtime\python\pythonw.exe` 与 SHA-256 锁定依赖，并自动剥离 `.db`、密钥、测试与缓存，严禁混入个人数据）：
   ```powershell
   .\.venv\Scripts\python.exe scripts/build_portable_windows.py
   ```
   > **注意**：`--layout-only` 仅用于 CI 无下载干跑校验，不会嵌入 `runtime\python\pythonw.exe`，**不可**直接用于正式 MSIX 或 Inno Setup 打包。
2. 使用仓库内置渲染器 [`scripts/generate_windows_release_manifests.py`](../scripts/generate_windows_release_manifests.py) 从 [`packaging/windows/AppxManifest.template.xml`](../packaging/windows/AppxManifest.template.xml)（同步渲染 Inno Setup 与 Winget 模板）生成正式 `AppxManifest.xml`：
   ```powershell
   .\.venv\Scripts\python.exe scripts/generate_windows_release_manifests.py `
     --version 0.6.0 `
     --publisher "CN=<你在Partner Center抄录的Publisher GUID>" `
     --publisher-display-name "<你的发布者显示名>" `
     --license "MIT" `
     --output-dir build\windows-manifests
   ```
   核对生成的 `AppxManifest.xml` 中四项关键配置：
   - `<Identity Name="..." Publisher="CN=..." Version="0.6.0.0" ProcessorArchitecture="x64" />`（注意 MSIX 版本号必须为四段 `X.Y.Z.0`，且 `Name` 与 `Publisher` 需与 Partner Center 分配值逐字一致；如 Partner Center 分配的 `Identity Name` 与默认值不同，请同步核对）；
   - `<Properties><PublisherDisplayName>...</PublisherDisplayName></Properties>` 与 3 张必需 MSIX 视觉资产：`Assets\StoreLogo.png`（`50×50`）、`Assets\Square44x44Logo.png`（`44×44`）、`Assets\Square150x150Logo.png`（`150×150`，均由 [`scripts/generate_brand_icons.py`](../scripts/generate_brand_icons.py) 确定性生成于 `packaging\windows\Assets\`）；
   - `<Capabilities><rescap:Capability Name="runFullTrust" /></Capabilities>`（桌面桥完整信任能力，允许本机启动嵌入式 `runtime\python\pythonw.exe` 运行 `scripts\run_desktop.py` 回环服务与系统托盘）；
   - `<Application Id="InformationDietManager" Executable="runtime\python\pythonw.exe" EntryPoint="Windows.FullTrustApplication" uap10:Parameters="scripts\run_desktop.py" uap11:CurrentDirectoryPath="$(package.effectivePath)">` 与可选开机启动扩展 `windows.startupTask`（默认 `Enabled="false"`，显式设置 `uap10:Parameters="scripts\run_desktop.py --no-open"` 与 `uap11:CurrentDirectoryPath="$(package.effectivePath)"`）。
3. 将完整便携运行时、渲染后的 `AppxManifest.xml` 与 `packaging\windows\Assets\*.png` 合并装配到 `build\msix-staging`：
   ```powershell
   if (Test-Path build\msix-staging) { Remove-Item -Recurse -Force build\msix-staging }
   New-Item -ItemType Directory -Force -Path build\msix-staging\Assets | Out-Null
   Copy-Item -Recurse -Force build\portable\staging\* build\msix-staging\
   Copy-Item -Force build\windows-manifests\AppxManifest.xml build\msix-staging\AppxManifest.xml
   Copy-Item -Force packaging\windows\Assets\*.png build\msix-staging\Assets\
   ```
4. 使用 Windows 10/11 SDK 自带的 **`MakeAppx.exe`** 打包（通常位于 `C:\Program Files (x86)\Windows Kits\10\bin\<SDK版本>\x64\MakeAppx.exe`）：
   ```powershell
   MakeAppx.exe pack /d build\msix-staging /p build\InformationDietManager-x64.msix /o
   ```
5. **本地侧载自测（可选，但强烈建议）**：
   - 使用 `New-SelfSignedCertificate` 生成一张**仅用于本机测试**的自签名证书（Subject 与 `Publisher` 一致），导入本机 `Trusted People` 并用 `SignTool.exe sign /fd SHA256 ...` 签名后双击安装，确认桌面托盘、本地工作台与首次引导正常。
   - **提审上传到 Partner Center 时，直接上传未商用签名的 `.msix` 即可**（切勿把自签名测试证书私下发给外部用户）。

### 第 5 步：提交审核与微软自动签名
1. 在 Partner Center 新建 Submission：
   - **Pricing and availability**：选择免费（`$0`）与目标发行市场；
   - **Properties**：分类选 *Productivity* / *Utilities & tools*，如实声明使用 `runFullTrust`（本地运行单用户 SQLite 信息饮食工作台，无云端账号）；
   - **Age ratings**：填写 IARC 问卷（通用工具，全年龄）；
   - **Packages**：上传 `InformationDietManager-x64.msix`；
   - **Store listings**：填写中英文简介、上传合成演示截图、填入公开可访问的 **HTTPS 隐私政策链接**（与流程 4 托管的 `PRIVACY.md` 共用即可）。
2. 提交审核（一般 1–3 个工作日）。**审核通过后，微软会在服务器端自动用 Microsoft Store 官方证书重签你的 MSIX**，用户经商店下载安装零 SmartScreen 警告。

---

## 3. 手把手申请流程 2：Azure Artifact Signing / Certum 独立 `.exe` 代码签名与 CI 配置

当你除了商店版外，还希望在 GitHub Releases 分发带真实发布者签名的独立 `.exe` / `.msi` 安装包时，按自身主体条件二选一：

### 路线 2A：Azure Artifact Signing（原 Azure Trusted Signing）
> **准入门槛先自检（2025–2026 官方限制）**：
> - **个人开发者公开信任证书（Public Trust）**：目前**仅支持美国与加拿大居民**，通过 Microsoft Authenticator + **Entra Verified ID** 核验政府带照片证件与自拍；
> - **企业 / 组织主体**：覆盖更多国家与地区，但需完成企业工商与存续年限验证（通常要求成立满 3 年以上且工商信息可公开核验）。
> - **若你是中国大陆个人独立开发者且无合资格公司主体**，当前无法直接签发 Azure 个人 Public Trust 证书，请直接跳至 **路线 2B（Certum Open Source）**。

若符合资格，申请与接入步骤：
1. 在 Azure Portal 搜索 **Artifact Signing**，创建 **Artifact Signing Account**（选择 Basic 档 `$9.99/月`，含 5,000 次签名/月；密钥托管于微软 FIPS 140-3 Level 3 云 HSM，无需买硬件 U 盾）。
2. 在账户内创建 **Identity Validation**（个人走 Entra Verified ID；企业提交 DUNS/工商证照审核）。
3. 身份核验通过后，创建 **Certificate Profile**（类型选 **Public Trust**）。
4. 在 Azure Entra ID 为 GitHub 仓库配置 **Workload Identity Federation（OIDC）**，并赋予该应用在 Artifact Signing 账户上的 **`Artifact Signing Certificate Profile Signer`** 角色（零长期密码、比静态 Client Secret 更安全）。

### 路线 2B：Certum Open Source Code Signing（中国大陆独立开源开发者首选）
> **合规红线**：Certum 开源证书仅限**非商业、公开源代码**的自由开源项目，签发主体强制标注 *Open Source Developer*，**严禁用于闭源商业或收费软件**。

1. **前置材料准备清单（提前备齐可一次性通过）**：
   - **公开开源仓库证明**：本项目 GitHub 公开仓库地址，务必先补齐仓库根目录 **`LICENSE`**（MIT 或 Apache-2.0，见流程 5）、清晰 README 与真实提交历史；
   - **个人身份证明**：**护照**（最推荐，原生英文姓名，避免翻译扯皮）；若仅用国内身份证，通常需附清晰英文翻译或辅助证件；
   - **英文地址账单（近 3 个月内）**：带本人英文姓名与居住地址的信用卡英文对账单 / 银行英文地址证明 / 水电账单（地址拼写须与下单表完全一致）。
2. **形态选择与下单**：
   - **推荐（免邮寄）**：**Certum Open Source Code Signing in the Cloud（SimplySign）**，约 **`€49/年`**（含 5,000 次/月公平使用额），无需等待波兰寄送实体加密卡与读卡器，手机安装 **SimplySign App** 作为虚拟云端智能卡；
   - **备选（硬件卡续费更低）**：实体加密卡 + 读卡器套装（首年含硬件及国际快递费，次年续费约 **`~€25–€39/年`**，通过 `proCertum CardManager` 管理）。
   - *注：受 2025–2026 CA/Browser Forum 有效期上限规则约束，单张代码签名证书最长约 397–459 天；若购买 2–3 年套餐，到期前在 `panel.certum.pl` 免费续签（Reissue）即可。*
3. **验证与签发**：
   - 下单后登录 `panel.certum.pl` → 按邮件指引上传开源项目链接、护照与英文地址账单；
   - 审核通过后绑定 SimplySign 手机令牌（或将证书写入加密卡）；
   - 本地安装 **SimplySign Desktop** 后，即可用 Windows SDK `SignTool.exe` 对发布产物签名并加盖 RFC 3161 时间戳（推荐 `http://time.certum.pl`）：
     ```powershell
     signtool.exe sign /tr http://time.certum.pl /td sha256 /fd sha256 /n "Open Source Developer, <Your Name>" build\InformationDietManager-Setup.exe
     signtool.exe verify /pa /v build\InformationDietManager-Setup.exe
     ```
   - *CI 实操提示*：SimplySign 依赖手机端动态 TOTP 登录，更适合**本地发版机签名 + 生成 `.sha256` 后上传 GitHub Release**；切勿把 SimplySign 登录凭据硬编码进公开脚本或云端日志。

### 2C. GitHub Actions `.github/workflows/release-windows.yml` Secrets / Variables 配置表

本仓库已内置 [`.github/workflows/release-windows.yml`](../.github/workflows/release-windows.yml)（与 [`.github/workflows/quality.yml`](../.github/workflows/quality.yml)、[`scripts/build_portable_windows.py`](../scripts/build_portable_windows.py) 及 [`scripts/generate_windows_release_manifests.py`](../scripts/generate_windows_release_manifests.py) 配套）。工作流支持打 `v*.*.*` Tag 自动触发或手动 `workflow_dispatch`（输入 `version` 如 `0.6.0`，`signing_mode` 可选 `unsigned_preview` / `azure_artifact_signing`）。请前往 GitHub 仓库 **`Settings → Secrets and variables → Actions`** 按下表配置（**严禁把私钥、能力密钥或个人令牌写入仓库、日志、URL 或前端构建变量**）：

| 配置位置 | 名称 | 用途与填法 | 适用路线 |
| :--- | :--- | :--- | :--- |
| **Variables** *(工作流直接读取)* | `AZURE_ARTIFACT_SIGNING_ENDPOINT` | Azure Artifact Signing 区域端点（例如 `https://eus.codesigning.azure.net/`）；未配置时 Tag 发布自动降级为 `unsigned_preview` | Azure |
| **Variables** *(工作流直接读取)* | `AZURE_ARTIFACT_SIGNING_ACCOUNT` | Artifact Signing Account 名称（与 Endpoint 搭配为必填） | Azure |
| **Variables** *(工作流直接读取)* | `AZURE_ARTIFACT_SIGNING_PROFILE` | Certificate Profile 名称（Public Trust，与 Endpoint 搭配为必填） | Azure |
| **Variables** *(扩展签名步骤可选)* | `TIMESTAMP_URL` | RFC 3161 时间戳地址（Azure 用 `http://timestamp.acs.microsoft.com`；Certum 用 `http://time.certum.pl`） | 通用 |
| **Secrets** *(接入实际 PE/MSIX 签名时)* | `AZURE_CLIENT_ID` | Entra ID 联邦应用（App Registration）Client ID（**推荐 OIDC，免静态密码**） | Azure |
| **Secrets** *(接入实际 PE/MSIX 签名时)* | `AZURE_TENANT_ID` | Azure Tenant ID | Azure |
| **Secrets** *(接入实际 PE/MSIX 签名时)* | `AZURE_SUBSCRIPTION_ID` | Azure Subscription ID | Azure |
| **Secrets** *(仅非 OIDC 场景)* | `AZURE_CLIENT_SECRET` | 仅当未使用 GitHub OIDC 联邦凭证时填写；启用 OIDC 后**留空不配** | Azure |
| **Secrets** *(自托管 Runner / 本地卡)* | `SIGNING_CERT_THUMBPRINT` | 自托管受控 Runner 连接 Certum 加密卡或云 HSM 时指定证书 SHA-1 指纹，避免明文 PFX 落地 | Certum / 本地 HSM |

> **说明**：当前 [`.github/workflows/release-windows.yml`](../.github/workflows/release-windows.yml) 的 `Optional Azure Artifact Signing gate` 步骤会在配置了上述三个 `AZURE_ARTIFACT_SIGNING_*` Variables 后校验配置并输出不含密钥的 `azure-artifact-signing-config.json` 与 `SHA256SUMS.txt`；当你完成 Azure 身份核验并产出了可签名的 Inno Setup `.exe`（[`packaging/windows/idm-installer.iss.template`](../packaging/windows/idm-installer.iss.template)）或 `.msix` 后，在同一 Gate 接入 `azure/artifact-signing-action` + OIDC 即可全自动签名。

---

## 4. 手把手流程 3：Microsoft Defender WDSI 误报与 SmartScreen 信誉加速提报

> **为什么每个独立正式版本发布后都要立刻做？**
> 1. 即使经过 Azure Artifact Signing 或 Certum 合法签名，**新版本的文件 SHA-256 哈希会重置 SmartScreen 初始信誉**；
> 2. 包含嵌入式 Python 或独立打包器的开源桌面工具在下载量较低时，容易被 Microsoft Defender 云启发式模型误判（常见如 `Wacatac.B!ml`、`Wacapew.C!ml`、`Sabsik`）。

### 发布后 10 分钟内必做的 6 步提报操作
1. 打开微软安全情报官方提交页：**`https://www.microsoft.com/en-us/wdsi/filesubmission`**。
2. 登录 Microsoft 账号，身份严格选择 **Software developer（软件开发者）**（不要选普通家庭用户，开发者通道允许填写官方下载源与证书信息）。
3. **选择检测产品类别**：
   - 若被浏览器下载拦截或双击弹出蓝屏 *“Windows 已保护你的电脑”* → 选 **Microsoft Defender SmartScreen**；
   - 若被系统杀毒误隔离/报毒 → 选 **Microsoft Defender Antivirus**（如同时触发可分别提报）。
4. **上传文件或提交哈希**：
   - 上传最终发版的 `.exe` / `.msi` / `.zip`（若安装包超过表单单文件体积上限，上传主可执行入口并在说明中附上完整压缩包的 SHA-256 与 GitHub Releases 官方直链）。
5. **填写高通过率开发者说明模板（英文）**：
   ```text
   Software: Information Diet Manager (open-source local-first reading nutrition workbench)
   Repository: https://github.com/<owner>/<repo>
   Official Release URL: https://github.com/<owner>/<repo>/releases/tag/v<version>
   SHA-256: <exact-sha256-of-submitted-artifact>
   Code Signing: <Signed with Azure Artifact Signing / Certum Open Source, Thumbprint: <thumbprint> | or Unsigned OSS portable release>
   Behavior Summary: Starts a local-only loopback (127.0.0.1) FastAPI + SQLite WAL workbench for the current Windows user. Zero cloud telemetry, zero credential harvesting, zero background persistence unless explicitly enabled by the user. Full source code and reproducible build scripts are publicly auditable in the repository above.
   ```
6. 提交后记下 **Submission ID**，在 *Submission history* 追踪结果（通常数小时至数天内云端定义会更新清除误报）。长期来看，坚持**固定签名证书主体 + 固定 RFC 3161 时间戳 + 固定 GitHub Releases 下载源**可让后续版本的 SmartScreen 信誉继承速度明显提升。

---

## 5. 手把手流程 4：Chrome Web Store `v0.6.0` 上架与审核通过指南

> **与本仓库现有资产的对应关系**：
> - 商店文案与基础核查清单：[`chrome-extension/STORE_LISTING.md`](../chrome-extension/STORE_LISTING.md)
> - 双语隐私政策原文：[`chrome-extension/PRIVACY.md`](../chrome-extension/PRIVACY.md) 与扩展内置格式化页 [`chrome-extension/privacy.html`](../chrome-extension/privacy.html)
> - `v0.5.0`（Stage A）→ `v0.6.0`（Stage B `optional_host_permissions`）完整迁移设计：[`chrome-extension/OPTIONAL_HOST_PERMISSIONS_MIGRATION.md`](../chrome-extension/OPTIONAL_HOST_PERMISSIONS_MIGRATION.md)
> - 确定性 19 文件打包与安全门禁脚本：[`scripts/build_extension_cws.py`](../scripts/build_extension_cws.py)

### 第 1 步：注册 Chrome Web Store 开发者账号
1. 访问 **`https://chrome.google.com/webstore/devconsole`**，登录准备长期维护项目的 Google 账号（开启 2FA 两步验证）。
2. 支付 **`$5` 一次性注册费**（需 Visa / Mastercard 等支持美元外币扣款的银行卡）。
3. 在 **Account** 页面填写并验证公开联系邮箱（审核拒信与用户反馈都会发到此邮箱）。

### 第 2 步：公开 HTTPS 托管 `PRIVACY.md`（或 `privacy.html`）
Chrome Web Store 强制要求填写**无需登录即可公网访问的 `https://` 隐私政策页面**（仓库内相对链接不可直接填入 Dashboard）：
- **方案 A：GitHub Pages（最省事，免费 HTTPS）**
  1. 在仓库开启 GitHub Pages（如从 `docs/` 或独立 `gh-pages` 分支发布，把 `chrome-extension/privacy.html` 复制为站点静态页，例如 `privacy.html`）。
  2. 验证 `https://<owner>.github.io/<repo>/privacy.html` 返回 HTTP 200，中英文内容与扩展包内 `privacy.html` 完全一致。
- **方案 B：Cloudflare Pages（国内访问更稳，免费 HTTPS）**
  1. 登录 Cloudflare Dashboard → **Workers & Pages** → **Create application** → **Pages**，连接 GitHub 仓库或直接上传含 `privacy.html` 的静态目录。
  2. 获得 `https://<project>.pages.dev/privacy.html`（可绑定自有域名），填入 CWS Dashboard 的 **Privacy policy URL** 栏位。

### 第 3 步：确定性构建 `19` 文件 Allowlist Zip
运行仓库内置门禁打包脚本（会自动校验 MV3 清单、双语 `_locales` 长度、CSP 仅限回环、PNG 合法性、Readability SHA-256 溯源、零硬编码密钥及零 `eval`/`innerHTML`；附加 `--normalize-text-lf` 可与 [`.github/workflows/release-windows.yml`](../.github/workflows/release-windows.yml) 保持完全一致的跨平台确定性换行）：
```powershell
.\.venv\Scripts\python.exe scripts/build_extension_cws.py --normalize-readability-lf --normalize-text-lf
```
确认控制台通过全部门禁并产出：
- `output/cws/information-diet-manager-0.6.0.zip`（严格仅包含白名单 **19 个文件**：`manifest.json`、`_locales/{en,zh_CN}/messages.json`、`background.js`、`collector-core.js`、`content.js`、`popup.{html,css,js}`、`readability.js`、`readability.provenance.json`、`NOTICE`、`THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt`、`PRIVACY.md`、`privacy.html`、`icons/icon-{16,32,48,128}.png`）
- `output/cws/information-diet-manager-0.6.0.zip.sha256`（连续构建两次哈希应完全一致）

### 第 4 步：Dashboard 独立上传全部 8 张商店视觉资产
在 CWS Developer Dashboard → **Store listing** 上传 `chrome-extension/store-assets/` 中已备好的全部合成演示图（**切记区分 zip 内图标与商店封面图标**）：
1. **Store icon（单独上传，勿与 zip 内 `icons/icon-128.png` 混淆）**：`chrome-extension/store-assets/store-icon-128.png`（`128×128` PNG，自带 **`16px` 透明留白**，符合 CWS 图标视觉规范）；
2. **2 张宣传图（均为 24-bit RGB 无 Alpha 通道）**：
   - Small promo tile：`chrome-extension/store-assets/promo-small-440x280.png`（`440×280`）
   - Marquee promo tile：`chrome-extension/store-assets/promo-marquee-1400x560.png`（`1400×560`）
3. **5 张 24-bit RGB 无 Alpha 合成演示截图（`1280×800`，零真实个人数据）**：
   - `screenshot-1-workbench-dark-1280x800.png`
   - `screenshot-2-workbench-light-1280x800.png`
   - `screenshot-3-nutrition-drawer-1280x800.png`
   - `screenshot-4-spotlight-search-1280x800.png`
   - `screenshot-5-extension-popup-1280x800.png`

### 第 5 步：`v0.6.0`（`optional_host_permissions`）英文答辩模板（直接复制粘贴）

> **版本状态核对**：[`chrome-extension/manifest.json`](../chrome-extension/manifest.json) 已升级至 **`v0.6.0` Stage B**（最小权限 `optional_host_permissions` + `scripting` + `activeTab` + 仅回环 `host_permissions`，详见 [`chrome-extension/OPTIONAL_HOST_PERMISSIONS_MIGRATION.md`](../chrome-extension/OPTIONAL_HOST_PERMISSIONS_MIGRATION.md)），相较旧版静态全网权限显著降低 Trust & Safety 人工复核周期。以下为可直接复制粘贴到 CWS Developer Dashboard 的 `v0.6.0` 英文答辩模板：

#### Single Purpose Statement（单一用途声明）
```text
Measure everyday reading nutrition and digestion rhythm solely for web pages explicitly authorized by the user, sending sanitized article excerpts, active reading dwell/scroll telemetry, and origin-only portal feed rhythm exclusively to the user's own local loopback Information Diet Manager workbench after explicit opt-in.
```

#### Permission Justification（权限逐项答辩）

| CWS 表单栏位 | 可直接粘贴的英文答辩 |
| :--- | :--- |
| **`storage`** | Persist the user's opt-in toggle, loopback workbench endpoint, write-only pairing token (`collector_token`), blocked domains, and bounded retry queue in `TRUSTED_CONTEXTS`-restricted `chrome.storage.local`; store ephemeral session state (nudge snooze deadline, 10-minute URL-free recent visits, cached diet pulse, temporary PKCE S256 pairing state, bounded visit/feed retry queues, and `tabUrlHistory` LRU) in `TRUSTED_CONTEXTS`-restricted `chrome.storage.session`. |
| **`alarms`** | Schedule periodic background flush retries (1–30 minutes, user-configurable) for locally queued reading records when the user's companion loopback workbench is temporarily offline. |
| **`scripting`** | Dynamically register and update (`chrome.scripting.registerContentScripts` with `persistAcrossSessions: true`, `allFrames: false`) the bundled `readability.js` and `content.js` extractors strictly for HTTP/HTTPS origins explicitly granted by the user via `optional_host_permissions`, while enforcing full loopback `excludeMatches`. Also performs a single `chrome.scripting.executeScript` call on the active non-loopback tab immediately after the user clicks grant in the popup so the open page captures without a reload. |
| **`activeTab`** | Inspect the currently active tab's origin solely when the user clicks the extension popup to render accurate site status (`not granted` / `capturing` / `portal rhythm` / `loopback excluded`) and build a least-privilege single-origin grant request (`Grant current site only`) without requesting broad persistent `tabs` permission. |
| **`host_permissions` *(loopback only)*** | Restricted strictly to local loopback companion origins (`http://127.0.0.1/*`, `http://localhost/*`, `http://[::1]/*`, and their HTTPS loopback equivalents) so the popup and service worker can complete local PKCE S256 pairing (`/pair/request`, `/pair/claim`), read local diet mode pulse (`/diet/pulse`), and sync sanitized records (`/collect`, `/collect/visit`, `/collect/feed`) exclusively to the user's own computer. No external website access is requested at install time. |
| **`optional_host_permissions` (`http://*/*`, `https://*/*`)** | Never granted at install time. Only when the user explicitly clicks either "Grant current site only" or "Grant all websites" inside the popup's First-Run Opt-In Disclosure banner does Chrome prompt for runtime host permission. Granted origins receive sanitized Readability extraction and foreground dwell/scroll measurement, with layered exclusions blocking incognito windows (`not_allowed`), password/OTP pages (including Shadow DOM fail-closed check), browser internal pages, RFC1918/link-local/mDNS intranets, and all loopback hosts. Network egress remains hard-locked by MV3 CSP `connect-src` to loopback addresses only. |
| **Are you using remote code?** | **No — I am not using remote code.** All JavaScript (including vendored Mozilla Readability v0.6.0, Apache-2.0) is bundled locally inside the zip, enforced by `script-src 'self'` with zero `eval`, zero `new Function`, zero inline `<script>`, and zero `innerHTML`. |

#### Privacy Practices 必核清单
- **Data Usage 勾选**：仅勾选 `Web history`（脱敏规范化 URL）、`User activity`（前台可见停留与滚动深度/脉冲）、`Website content`（Readability 净菜标题与 ≤1,000 字摘录，表单与密码页全剥离）；其余 PII、健康、财务、认证信息、通信与位置**全部不勾选**。
- **Limited Use 三项认证**：全部勾选（不出售/转让第三方、不用于单一用途外场景、不用于信贷评估）。
- **审核员测试说明**：直接复用 [`chrome-extension/STORE_LISTING.md`](../chrome-extension/STORE_LISTING.md) 的 *Reviewer Instructions*（强调默认关闭、无需云端账号、提供回环本地工作台或 E2E 验证说明）。

---

## 6. 手把手流程 5：Winget 发版与开源根 `LICENSE`（MIT vs Apache-2.0）选型速查表

### 5A. Winget（Windows Package Manager）官方社区源提交流程
将项目发布到 **`microsoft/winget-pkgs`** 后，全球 Windows 10/11 用户只需一条 `winget install <你的PackageId>` 即可安装与升级（全程 **`$0` 免费**）：

1. **先决条件**：已在 GitHub Releases 发布公开可直链下载的稳定版本包（支持 `.msix`、`.exe`/`.msi` 安装器或便携 `.zip`），且建议先完成流程 3 的 WDSI 提报避免自动安全扫描误拦。本仓库也已内置 [`packaging/windows/winget-manifest.template.yaml`](../packaging/windows/winget-manifest.template.yaml)，可通过 [`scripts/generate_windows_release_manifests.py`](../scripts/generate_windows_release_manifests.py) 预渲染并自动校验 SHA-256 与合法性。
2. **安装官方清单工具 `wingetcreate`**：
   ```powershell
   winget install wingetcreate
   ```
3. **首次生成多文件 YAML 清单**：
   ```powershell
   wingetcreate new https://github.com/<owner>/<repo>/releases/download/v<version>/<artifact>
   ```
   按交互提示填写 `PackageIdentifier`（推荐格式 `<Publisher>.InformationDietManager`）、版本号、开源协议（`MIT` 或 `Apache-2.0`）、简介与安装类型。
   *(后续版本升级只需一句：`wingetcreate update <PackageIdentifier> -v <NewVersion> -u <NewReleaseURL>`。)*
4. **本地严格校验与试装**：
   ```powershell
   winget validate .\manifests\<first-letter>\<Publisher>\InformationDietManager\<version>
   # 可选本地真机试装验证：
   winget settings --enable LocalManifestFiles
   winget install -m .\manifests\<first-letter>\<Publisher>\InformationDietManager\<version>
   ```
5. **自动发起 PR 到 `microsoft/winget-pkgs`**：
   ```powershell
   wingetcreate submit .\manifests\<first-letter>\<Publisher>\InformationDietManager\<version>
   ```
   - 首次提交需提供具备 `repo` 权限的 GitHub PAT（工具会自动 Fork 并创建 PR）；
   - 首次向微软开源仓库提 PR 时，评论区会出现 **CLA Bot**，回复 `@microsoft-github-policy-service agree` 签署贡献协议；
   - 自动化流水线会校验 YAML Schema、安装/卸载沙盒与恶意软件扫描，通过并经社区维护者合并后即可全球生效。

### 5B. 开源根 `LICENSE` 选型速查表（MIT vs Apache-2.0）

> **前置核查**：目前仓库根目录尚未添加第一方 `LICENSE` 文件（已在 [`chrome-extension/STORE_LISTING.md`](../chrome-extension/STORE_LISTING.md) 与 [`chrome-extension/PRIVACY.md`](../chrome-extension/PRIVACY.md) 标为发布前阻塞项）。扩展包内已规范随附 **Mozilla Readability (`v0.6.0`)** 的 Apache-2.0 原文（[`chrome-extension/THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt`](../chrome-extension/THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt)）与归属声明（[`chrome-extension/NOTICE`](../chrome-extension/NOTICE)）。

| 对比维度 | **MIT License** | **Apache License 2.0** |
| :--- | :--- | :--- |
| **条文长度与易读性** | 极简（约 170 词），个人与社区一眼看懂 | 较完整严谨（标准企业级条款） |
| **显式专利授权（Patent Grant）** | 无明文专利授权条款（仅隐含） | **明确授予贡献者专利许可**，并附带专利诉讼自动终止（Patent Retaliation）保护 |
| **商标免授权条款** | 未单独明文限定 | 明确不授予项目名称/Logo 商标使用权 |
| **修改说明与 `NOTICE` 义务** | 仅要求保留版权与许可声明 | 需保留原 `LICENSE` 与 `NOTICE`，修改过的文件需注明改动 |
| **下游商用 / 闭源友好度** | 极高（宽松型） | 极高（宽松型，大厂法务审查通过最快） |
| **与内置 Mozilla Readability（Apache-2.0）兼容性** | **100% 完全兼容**（MIT 仓库打包分发时保留 Readability 的 Apache-2.0 与 `NOTICE` 即可） | **100% 完全兼容**（主项目与第三方组件协议完全统一，法务心智负担最低） |
| **对 Certum Open Source / Winget / CWS 资质要求** | 完全满足 OSI 认证开源协议要求 | 完全满足 OSI 认证开源协议要求 |

#### 选型建议一句话总结
- 想要 **最轻量、最符合个人开源惯例** → 在仓库根目录新增 **`LICENSE`（MIT）**，并继续保留 `chrome-extension/NOTICE` 与 `THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt`；
- 想要 **主项目与 Readability 协议完全统一 + 企业/高校专利条款零隐患** → 在仓库根目录新增 **`LICENSE`（Apache-2.0）**（同时在根目录放一份简明 `NOTICE`）。
- 选定并提交根 `LICENSE` 后，同步更新 `frontend/package.json`、`chrome-extension/package.json`、`chrome-extension/STORE_LISTING.md` 与 Winget 清单中的 `License` 字段，即可彻底解除发布前协议阻塞。
