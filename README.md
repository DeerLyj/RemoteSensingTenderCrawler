# RemoteSensingTenderCrawler

# 遥感领域政府招标项目采集与信息调查系统

Version: V2.0 (deepseek_api test)

当前版本说明与命令行使用指南：`docs/PROJECT_GUIDE_V2.0_DEEPSEEK_API_TEST.md`

## 1. 项目定位

本项目不是一次性网页爬虫，而是建设一个面向遥感领域政府采购项目的数据采集、文件管理和信息提取系统。

第一阶段目标：

-   项目发现
-   招标公告采集
-   招标文件下载
-   附件归档
-   文档解析
-   信息提取
-   Excel调查报告生成

长期目标：

扩展为可复用的通用网页文件采集框架。

## 2. 项目背景

用户研究方向涉及：

-   海洋遥感
-   卫星遥感
-   遥感图像处理
-   AI遥感
-   多模态遥感分析

通过政府招标数据了解：

-   国内遥感产业需求
-   硬件设备需求
-   软件平台需求
-   算法技术需求
-   应用落地方向

## 3. 当前开发目标

当前MVP：

完成浙江省2025年度遥感相关政府招标项目采集验证。

流程：

招标网站

→ 项目发现

→ 公告获取

→ 附件下载

→ 文件解析

→ 字段提取

→ Excel输出

成功后扩展：

浙江 → 江苏 → 上海 → 全国省市 → 2016-2026历史数据。

## 4. 核心原则

### 高召回原则

可以多选，但不能漏选。

允许弱相关项目进入候选库，后续筛选。

### 项目级管理原则

管理对象不是单个文件，而是完整项目。

Project_ID:

-   招标公告
-   招标文件
-   技术需求
-   中标公告
-   合同
-   验收资料

## 5. 当前不实现

暂不实现：

-   AI问答
-   RAG
-   数据库
-   知识图谱
-   自动产业分析

但架构需要预留扩展能力。

## 6. 开发环境

-   Windows
-   Python 3.11
-   Conda环境

## 7. 智能体开发要求

AI编码智能体必须：

1.  阅读项目文档
2.  理解当前阶段
3.  提出设计方案
4.  修改代码
5.  执行测试
6.  更新文档

禁止直接生成不可维护的一次性脚本。

## 8. 当前可运行切片

当前已完成浙江政府采购网主站的人工检索切片：

```powershell
$env:PYTHONPATH = "src"
\.conda\tender-crawler\python.exe -m pytest -q
\.conda\tender-crawler\python.exe -m cli `
  --task config/task.example.yaml --search --keyword 遥感 --page-size 15
```

默认命令只读取任务配置。显式使用 `--search` 才发起站内检索，使用 `--collect` 才读取详情、下载附件并生成正式报告。具体设计、字段、归档规则和阶段流程见 `docs/00_PROJECT_IMPLEMENTATION_BLUEPRINT_v1.md`，每日进度见 `docs/progress/`。

人工确认检索结果后，可显式使用 `--collect` 读取详情、归档项目并按任务配置下载附件：

```powershell
\.conda\tender-crawler\python.exe -m cli `
  --task config/task.example.yaml --collect --keyword 遥感 --page-size 1
```

`--collect` 完成下载后会自动尝试提取文本、OCR 和规则字段，并把解析状态写入项目 metadata 和 Excel。文本型 PDF 需要 `pypdf`；扫描型 PDF 还需要系统命令 `pdftoppm`、`tesseract` 及 `chi_sim` 语言包。OCR 依赖缺失时会记录 `ocr_unavailable`，不会丢弃原始文件或中断整批任务。

未传 `--keyword` 时，检索会使用任务配置中的 `keywords`；当该字段为空时，自动读取同目录 `keywords.yaml` 中对应 `keyword_mode` 的关键词。检索会按接口返回的总数自动翻页，并在采集前应用 `exclude_keywords`；`--keyword` 可用于临时覆盖配置。

详情接口或单个附件失败时会保留候选项目并记录失败状态，避免单条异常中断整批采集。

十年候选索引可按年度拆分并先输出 Excel：

```powershell
\.conda\tender-crawler\python.exe -m cli `
  --task config/task.zhejiang.2016-2025.yaml --search --keyword 遥感 `
  --page-size 500 --split-by-year --summary-only `
  --candidate-report data/ten_year_2016_2025/reports/candidates_2016_2025_remote_sensing.xlsx
```

`--limit 5` 可用于小批量验证下载、OCR 和字段识别；不建议在未筛选候选前直接对多年历史结果执行无限制 `--collect`。

中国政府采购网搜索页也已支持：

```powershell
\.conda\tender-crawler\python.exe -m cli `
  --task config/task.ccgp.zhejiang.2025-2026.yaml --search `
  --keyword 遥感 --page-size 15
```

该适配器使用公开搜索页参数，不绕过验证码或登录。`bid_type: 7` 为中标公告，`bid_type: 1` 为公开招标；`pin_mu` 可按货物/工程/服务限制品目。详情页附件会按 URL 和文件名归档，图片会在启用 OCR 时处理，XLSX 会读取单元格文本；旧 DOC/WPS/XLS 在安装 `soffice` 时转换。

字段规则仍是默认路径。若要启用 AI 兜底，在任务 YAML 中增加 `ai_enabled: true`，并用环境变量保存密钥。当前遥感宽口径 CCGP 配置使用 DeepSeek：

```powershell
$env:DEEPSEEK_API_KEY = "..."
```

可通过 `ai_base_url`、`ai_model` 切换到任意 OpenAI 兼容服务。AI 只补充规则未识别的字段；需要允许 AI 覆盖规则结果时，显式设置 `ai_overwrite: true`，并保留人工复核。模型对比和成本分析见 `docs/12_CCGP与AI识别方案.md`。
