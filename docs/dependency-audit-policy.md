# npm 依赖审计策略

CI 使用官方 npm registry 生成前端依赖审计 JSON，再由
`scripts/check_npm_audit.py` 对照 `scripts/npm-audit-allowlist.json` 检查。

允许列表只用于记录已经确认、仍待升级的漏洞。策略必须声明
`schema_version: 1`，每一项必须包含可追踪的 GitHub Advisory URL、到期日期
和非空原因。未知漏洞、没有 Advisory URL 的异常、重复或已过期条目都会使
检查失败。允许列表不会修改依赖，也不会降低本地审计报告中的严重级别。

当前 `scripts/npm-audit-allowlist.json` 已清空（`allowed: []`），此前针对
Vue 服务端渲染链路、`source-map-js` 与旧版 Vite 8.3.2 工具链的 8 条临时
Advisory 豁免已随着依赖升级（当前前端已升级至 `vite 8.4.1`）全部移除。
今后如再次出现上游暂未发布修复的新漏洞，新增允许列表条目仍须满足上述到期日
与 Advisory URL 约束，并在升级后及时清空、重新运行前端单元测试、构建与
真实浏览器 E2E。

扩展依赖继续使用严格的 `npm audit` 门禁，因为当前没有允许列表条目。Python
依赖继续使用完整哈希锁和 `pip-audit` 检查。
