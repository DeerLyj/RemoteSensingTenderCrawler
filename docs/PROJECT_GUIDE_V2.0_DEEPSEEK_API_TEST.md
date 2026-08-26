# RemoteSensingTenderCrawler V2.0

## 版本信息

- 版本说明：`2.0 deepseek_api test`
- Git 标签：`2.0-deepseek_api-test`
- 目标平台：中国政府采购网 CCGP
- 当前测试范围：浙江省遥感相关中标公告
- 当前时间范围：`2025-01-01` 至 `2026-08-25`
- 当前 AI 配置：DeepSeek API，`deepseek-v4-flash`

## 1. 项目用途

本项目用于反复采集中国政府采购网中的遥感技术相关项目，并对公告及附件进行本地归档、文本提取、OCR、规则识别和 AI 字段识别。

当前重点不是只筛选林业项目，而是优先保留较多遥感、测绘、GIS、卫星影像、监测平台和软件技术项目，再通过字段识别和人工复核筛选真正相关的项目。

处理链路：

```text
CCGP 搜索
  -> 省份/地区校验
  -> 中标公告详情页
  -> 公告附件下载
  -> DOCX/PDF/XLSX/图片文本提取
  -> OCR（扫描件）
  -> 规则字段识别
  -> DeepSeek 补充识别
  -> 项目编号/名称追溯公开招标公告
  -> Excel 报告
```

## 2. 目录和主要模块

```text
config/                         任务 YAML 配置
src/cli.py                      命令行入口、分页、年度拆分、limit
src/common/config.py            YAML 任务配置加载
src/sources/ccgp/client.py     CCGP 请求、请求间隔、页面状态识别
src/sources/ccgp/parser.py     搜索页、公告页、附件、地区解析
src/sources/ccgp/tracer.py     项目编号/名称追溯关联公告
src/sources/zhejiang/           浙江省政府采购网适配器
src/documents/text.py           DOCX/PDF/XLSX/图片文本提取和 OCR
src/extraction/fields.py        规则字段识别
src/extraction/ai.py            OpenAI 兼容 API 的 AI 字段补全
src/pipeline/collect.py         下载、解析、识别和报告流程
src/storage/                    项目目录、附件和 metadata.json
src/reports/excel.py            tender_report.xlsx 输出
tests/                          自动化测试
```

## 3. DeepSeek 配置

当前宽口径配置文件：

```text
config/task.ccgp.zhejiang.remote-sensing.2025-2026.yaml
```

关键配置：

```yaml
province: 浙江
date_from: "2025-01-01"
date_to: "2026-08-25"
bid_type: 7
search_scope: fulltext
download_attachments: true
enable_ocr: true
trace_related: true
ai_enabled: true
api_key_env: DEEPSEEK_API_KEY
ai_base_url: https://api.deepseek.com
ai_model: deepseek-v4-flash
```

关键词目前包含：

```text
遥感、遥感监测、卫星遥感、卫星影像、遥感影像、卫片、InSAR、GIS、地理信息、测绘、摄影测量、正射影像、航空摄影、空间信息、生态监测、资源监测、变化监测、三维实景、数字孪生、时空大数据、地理信息系统、遥感软件、遥感平台、监测平台
```

API Key 只通过环境变量提供，不要写入 YAML、代码、README 或 Git 仓库：

```powershell
$env:DEEPSEEK_API_KEY = "新的DeepSeek API Key"
$env:PYTHONPATH = "src"
```

## 4. 命令行参数说明

| 参数 | 作用 |
|---|---|
| `--task PATH` | 指定任务 YAML |
| `--search` | 只搜索公告，不下载附件 |
| `--collect` | 读取详情、下载附件、OCR、识别并输出 Excel |
| `--keyword TEXT` | 临时使用单个关键词，覆盖 YAML 中的关键词列表 |
| `--page-size N` | 单页解析数量参数，默认 15 |
| `--max-pages N` | 每个关键词、每个时间窗口最多搜索页数 |
| `--limit N` | 搜索完成后，只处理前 N 条进入详情/附件/AI 阶段 |
| `--delay N` | 请求之间的间隔秒数 |
| `--split-by-year` | 按年度拆分 CCGP 时间窗口 |
| `--debug` | 输出 URL、状态码、响应长度、标题和页面类型 |
| `--summary-only` | 减少终端标题输出，但不影响文件和 Excel 输出 |
| `--dry-run` | 只检查配置，不访问网络、不写数据 |
| `--candidate-report PATH` | 只将搜索候选输出为 Excel，不下载附件 |

### `--limit` 的准确含义

例如：

```text
results: 120
limited_results: 50
```

表示搜索阶段找到 120 条公告记录，但只有前 50 条进入详情、附件、OCR 和 AI 识别；其余 70 条不会进入识别阶段。若要处理全部搜索结果，不要设置 `--limit`。

## 5. 时间范围和年度拆分

CCGP 单次查询时间范围不能超过 366 天。两年任务必须带上：

```powershell
--split-by-year
```

当前配置会拆分为：

```text
2025-01-01 -> 2025-12-31
2026-01-01 -> 2026-08-25
```

主搜索和项目追溯都会按年度拆分，避免追溯阶段再次提交超过 366 天的请求。

## 6. 推荐运行命令

### 6.1 配置检查

```powershell
$env:PYTHONPATH = "src"

.\.conda\tender-crawler\python.exe -m cli `
  --task config/task.ccgp.zhejiang.remote-sensing.2025-2026.yaml `
  --dry-run `
  --split-by-year
```

### 6.2 单项目测试

```powershell
$env:DEEPSEEK_API_KEY = "新的DeepSeek API Key"
$env:PYTHONPATH = "src"

.\.conda\tender-crawler\python.exe -m cli `
  --task config/task.ccgp.zhejiang.remote-sensing.2025-2026.yaml `
  --collect `
  --keyword 遥感 `
  --split-by-year `
  --limit 1 `
  --max-pages 1 `
  --delay 12 `
  --debug
```

### 6.3 小批量识别

```powershell
.\.conda\tender-crawler\python.exe -m cli `
  --task config/task.ccgp.zhejiang.remote-sensing.2025-2026.yaml `
  --collect `
  --keyword 遥感 `
  --split-by-year `
  --limit 3 `
  --max-pages 1 `
  --delay 12 `
  --debug `
  --summary-only
```

### 6.4 全量识别

不设置 `--keyword` 时，程序使用 YAML 中的全部关键词；不设置 `--limit` 时，所有搜索结果都会进入详情、附件和 AI 阶段：

```powershell
.\.conda\tender-crawler\python.exe -m cli `
  --task config/task.ccgp.zhejiang.remote-sensing.2025-2026.yaml `
  --collect `
  --split-by-year `
  --max-pages 3 `
  --delay 12 `
  --debug `
  --summary-only
```

完整任务请求数量较多，建议先小批量确认 CCGP 未被限流，再逐步扩大范围。

## 7. 输出目录和报告

当前输出目录：

```text
data/ccgp_zhejiang_remote_sensing_2025_2026/deepseek_run/
```

典型结构：

```text
projects/浙江/2025/<项目ID>/
├─ original/       原始公告附件
├─ parsed/         文本解析结果 JSON
├─ ocr/            OCR 文本
├─ evidence/       字段证据和识别记录
└─ metadata.json   项目元数据

reports/tender_report.xlsx
```

Excel 主要字段包括：项目名称、项目编号、省份、城市、区县、发布单位、招标单位/甲方、代理机构、预算金额、最高限价、发布日期、开标时间、开标地址、甲方地址、乙方地址、服务期限、中标单位/乙方、中标金额、评分表第一名、领域标签、林业遥感相关性、项目内容摘要、摘要原文件、来源网址、附件路径、字段证据、AI Token 统计和缺失原因。

## 8. 重复项目和重复运行

当前有三层去重：

1. 搜索结果按公告详情 URL 去重；
2. 多关键词命中同一公告时按 `article_id` 去重；
3. 详情解析后按稳定 `project_id` 合并项目、来源和附件。

稳定项目 ID 优先使用有效项目编号；缺少项目编号时使用省份、项目名称和发布年份生成。中标公告与公开招标公告 URL 不同，但会通过项目编号或项目名称追溯，并合并到同一项目的来源和附件列表。

重复运行时，已存在且文件名相同的附件通常不会再次下载；搜索页、详情页和追溯页仍会重新请求；OCR 和 DeepSeek 识别目前可能再次执行；`metadata.json` 和 Excel 会更新；当前没有 `--resume` 或 `--offset`，不能从第 51 条自动续跑。

## 9. CCGP 限流处理

不要使用代理轮换、验证码绕过、IP 伪造或并发请求。

当前程序会识别访问频繁、验证码、安全验证和异常访问页面。追溯阶段遇到限流后会触发熔断：停止后续追溯请求，保留当前项目已获取的结果，继续处理基础中标公告和已有附件，并在项目元数据和运行统计中记录追溯状态。

建议使用 10—12 秒请求间隔，并先用 `--limit 1` 或 `--limit 3` 测试。

## 10. 测试和当前边界

```powershell
$env:PYTHONPATH = "src"
.\.conda\tender-crawler\python.exe -m pytest -q
.\.conda\tender-crawler\python.exe -m compileall -q src
```

当前测试覆盖 CCGP 参数、地区筛选、366 天限制、年度拆分、正常/空结果/限流/验证码页面、公告附件、DOCX/PDF/XLSX/OCR、DeepSeek JSON 识别、评分表中标单位校正、关联公告追溯、追溯熔断和 Excel 输出。

当前边界：扫描质量会影响 OCR；限流时关联公开招标公告可能不完整；不同项目公告之间的模糊语义去重尚未完全实现；当前没有数据库、任务队列、自动断点续跑和并发调度；真实 API Key 不得提交到 GitHub。
