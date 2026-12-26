# 文件导入格式 (CSV / JSON / JSONL)

目标：让导入文件与 `IngestItem` 一一对应，字段命名保持一致，避免二次映射。所有导入文件均通过 `POST /import`（`multipart/form-data`，UTF-8 编码，兼容 UTF-8 BOM）上传，单次请求体上限 **10 MiB**。

## JSON
支持以下三种 UTF-8 JSON 结构：
1. **顶层数组**（推荐）：`[{...}, {...}]`
2. **包装对象**：`{"items": [{...}, {...}]}`
3. **单条对象**：`{...}`

禁止 `NaN` / `Infinity` / `-Infinity` 等非有限 JSON 常量。

**示例（数组格式）：**
```json
[
  {"url":"https://example.com/a","title":"A","text":"...","ts":1708243200000,"source":"import","channel":"news"},
  {"url":"https://example.com/b","title":"B","ts":1708243500000,"source":"import","tags":["ai","policy"]}
]
```

## JSONL
每行一个 JSON 对象（支持 `\r\n` / `\n` / `\r` 换行，自动跳过空行），必须包含 `url` / `title` / `ts` / `source`。

**示例：**
```json
{"url":"https://example.com/a","title":"A","text":"...","ts":1708243200000,"source":"import","channel":"news"}
{"url":"https://example.com/b","title":"B","ts":1708243500000,"source":"import","tags":["ai","policy"]}
```

## CSV
编码：UTF-8（兼容 BOM）  
首行表头：字段名与 `IngestItem` 一致（小写、下划线）  
推荐分隔符：`,`  
空单元格会自动视作 `null`。

**推荐字段（最少 4 个）：**
`url,title,text,ts,source`

**可选字段：**
`lang,channel,author,tags,meta`

**tags 规则：**
1. 允许使用 JSON 数组字符串，如 `["ai","policy"]`
2. 或使用 `|` 分隔，如 `ai|policy`

**meta 规则：**
1. 允许 JSON 对象字符串，如 `{"platform":"bilibili","duration":95}`
2. 若为空，留空即可

**示例：**
```csv
url,title,text,ts,source,channel,tags,meta
https://example.com/a,AI政策更新,摘要...,1708243200000,import,news,"ai|policy","{""platform"":""weibo""}"
```

## 规范 `channel` 取值
统计聚合会将 `channel` 归一化到以下 5 个规范桶（大小写不敏感；未识别或缺失值归入 `other`）：
- `edu`（别名：`learning`、`学习`）
- `ent`（别名：`entertainment`、`娱乐`）
- `news`（别名：`新闻`）
- `soc`（别名：`social`、`社交`）
- `other`

（注意：策展/分类输出可细分 `shopping`、`tools` 等类别；`IngestItem.channel` 本身只校验最大长度 32 字符。）

## 字段校验边界
- `url`：必填，合法 HTTP/HTTPS URL，长度 `<= 2048` 字符
- `title`：必填，去首尾空白后长度 `1..300` 字符
- `ts`：必填，Unix 纪元毫秒整数，范围 `0..253402300799999`（导入解析器兼容纯数字字符串，如 `"1708243200000"`，拒绝布尔值与浮点数）
- `source`：必填，`plugin` 或 `import`
- `text`：可选，长度 `<= 2000` 字符（为空时回退到 `title`；入库时截断至前 `1000` 字符）
- `lang` / `channel` / `author`：可选字符串，最大长度分别为 `16` / `32` / `120` 字符
- `tags`：可选数组，最多 `10` 项，每项 `<= 40` 字符
- `meta`：可选 JSON 对象，仅允许有限数值与字符串键，嵌套层数 `<= 8`（根对象计第 1 层），节点数 `<= 4096`，紧凑 UTF-8 JSON 字节数 `<= 8192`
- 所有字符串禁止空字节 `\x00` 与孤立 UTF-16 代理项（有效 emoji 等代理对正常支持）

## URL 净化与事务回滚语义
- **URL 净化**：服务端入库前统一剥离 `userinfo`、fragment (`#...`) 及常见凭证查询参数（如 `access_token`、`auth_token`、`sig`、`state`、`nonce`、`jwt`、`otp` 等），其余查询参数保留以维持页面唯一性。
- **单条失败与原子回滚**：导入解析阶段单条字段校验失败的记录计入响应 `failed` 字段；进入数据库写入阶段时，所有有效记录及其向量在同一 SQLite 事务中原子写入。若中途发生存储错误，整个批次及对应向量会**完整回滚**，不会返回部分成功确认。
- **响应格式**：`{"inserted": n, "duplicates": m, "failed": k}`。请求体超过 `10 MiB` 返回 `413`；不支持的文件扩展名或损坏的 CSV/JSON/JSONL 返回 `400`。

