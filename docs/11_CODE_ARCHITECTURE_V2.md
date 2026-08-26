# 项目代码架构与模块分区 V2

## 1. 目的

当前代码已经可以完成浙江站点的检索、详情读取、项目归档和初版报告。此前站点访问、字段解析、区划映射和项目组装集中在 `zhejiang.py`，目录管理和附件下载集中在 `storage.py`，本阶段已完成低风险拆分。

本方案先冻结模块边界，再继续增加功能。后续代码以本文件为准，`docs/06_CODE_STRUCTURE_v1.md` 作为早期总体设想保留。

## 2. 设计原则

1. 领域模型不依赖网站、HTTP、Excel 或 OCR；
2. 网站差异只进入 `sources/`；
3. 文件下载、归档和文档解析不进入网站适配器；
4. 报告生成只读取结构化对象，不反向调用网站；
5. 人工触发由 `cli.py` 负责，业务流程由 `pipeline/` 负责；
6. 先按实际功能拆分，暂不创建没有第二个实现的抽象工厂、插件注册器或任务调度框架。

## 3. 目标目录

```text
src/
├── cli.py                         # 命令行参数和人工入口，不放业务逻辑
├── common/                         # 通用配置和基础设施
│   ├── __init__.py
│   └── config.py                   # YAML 任务配置读取和校验
├── domain/                         # 稳定业务对象和跨网站规则
│   ├── __init__.py
│   ├── models.py                   # Project、SourceRecord、FileRecord
│   └── merge.py                    # 同一项目的候选合并和来源追加
├── sources/                        # 网站适配层
│   ├── __init__.py
│   └── zhejiang/
│       ├── __init__.py
│       ├── client.py               # 浙江接口 HTTP 请求
│       ├── parser.py               # 搜索/详情/附件返回值解析
│       └── districts.py            # 浙江区划树和名称到代码映射
├── pipeline/                       # 一次人工任务的流程编排
│   ├── __init__.py
│   └── collect.py                  # 搜索、详情、归档、报告的顺序控制
├── storage/                        # 本地数据生命周期
│   ├── __init__.py
│   ├── project_store.py            # 项目目录和 metadata.json
│   └── downloader.py              # 文件下载、临时文件、哈希和状态
├── documents/                      # 文件内容处理（文档解析阶段创建）
│   ├── __init__.py
│   ├── text.py                     # PDF/Word/Excel 文本读取入口
│   └── ocr.py                      # OCR 可选依赖和处理状态
├── extraction/                     # 从文本和公告字段提取业务字段
│   ├── __init__.py
│   └── fields.py                   # 金额、日期、单位、技术需求等
└── reports/                        # 输出层
    ├── __init__.py
    └── excel.py                    # Excel 工作簿和辅助 sheet
```

## 4. 模块职责

### 4.1 `domain`

只保存项目本身的含义：项目 ID、项目名称、来源、文件、审核状态和数据质量。这里不能导入 `requests`、`openpyxl`、具体网站配置或 OCR 库。

`merge.py` 负责：

- 根据项目编号、项目名称、公告时间等生成候选匹配；
- 把同一项目的多个来源追加到 `sources`；
- 保留不同来源 URL，不直接覆盖原记录；
- 对不确定的匹配返回“待人工确认”，不强制合并。

### 4.2 `sources`

一个网站一个子目录。浙江站点拆为三部分：

- `client.py`：只处理 URL、请求参数、HTTP 响应和接口错误；
- `parser.py`：只把接口 JSON 转换成领域对象或中间结果；
- `districts.py`：只处理区划树读取和名称/代码转换。

这里不负责下载文件、不生成 Excel、不写项目目录。

### 4.3 `pipeline`

编排一次手工运行：

```text
TaskConfig
  → 站点搜索
  → 候选项目
  → 人工确认入口
  → 详情读取
  → 项目合并
  → 附件归档
  → 文档解析/字段提取
  → Excel 报告
```

当前 `--search` 对应发现阶段，`--collect` 对应采集和归档阶段。后续新增 OCR 或提取，只在流程中增加步骤，不改站点代码。

### 4.4 `storage`

负责本地持久化，不理解“遥感项目”业务：

- 创建项目目录；
- 保存原始文件、元数据和处理状态；
- 下载文件到 `.part` 临时路径，完成后再改名；
- 计算哈希并记录失败原因；
- 不负责 OCR 和字段提取。

### 4.5 `documents` 与 `extraction`

`documents` 把文件转换为带来源和页码的文本；`extraction` 把文本转换为业务字段和证据。两者都允许字段为空，解析失败只记录状态，不丢弃项目。

OCR 是可选依赖，只有扫描 PDF 或文本提取为空时才进入 OCR 分支。

### 4.6 `reports`

只读取 `Project`、来源、文件、字段和审核状态，生成 Excel。报告模块不能调用爬虫或下载器。

## 5. 依赖方向

```text
cli
 ↓
pipeline ─────→ sources
  │              ↓
  ├──────────→ domain
  ├──────────→ storage
  ├──────────→ documents ─→ extraction
  └──────────→ reports
```

约束：

- `domain` 不依赖其他业务模块；
- `sources` 可以依赖 `domain` 和配置，但不能依赖 `reports`、`documents`；
- `storage` 不依赖 `sources`；
- `reports` 不依赖 `sources`；
- `cli` 是唯一面向用户的入口。

## 6. 现有文件迁移表

| 当前文件 | 目标位置 | 迁移方式 |
|---|---|---|
| `models.py` | `domain/models.py` | 先移动，保持公开类名不变 |
| `zhejiang.py` | `sources/zhejiang/client.py`、`parser.py`、`districts.py` | 按职责拆分，不改变接口行为 |
| `storage.py` | `storage/project_store.py`、`storage/downloader.py` | 项目目录和下载逻辑分离 |
| `report.py` | `reports/excel.py` | 只保留工作簿输出逻辑 |
| `config.py` | `common/config.py` | 配置读取归入通用模块 |
| `cli.py` | 根目录 `cli.py` | 保留为唯一人工入口 |

迁移期间允许保留兼容导入文件，但兼容文件只做转发，不新增业务逻辑。

## 7. 测试分区

```text
tests/
├── domain/                 # ID、合并和缺失字段规则
├── sources/zhejiang/       # 模拟接口响应和字段解析
├── storage/                # 临时目录、下载、哈希和断点状态
├── documents/              # 文本型文件、扫描文件和 OCR 状态
├── reports/                # Sheet、表头和缺失值
└── test_cli.py             # 命令行参数和人工入口
```

每个模块先有最小单元测试，再接入整体流程。真实网站只做少量人工验收，不放入默认测试，避免测试依赖网络和站点实时状态。

## 8. 分阶段实施顺序

### 阶段 A：冻结边界

- 保存本架构文档；
- 不增加新的业务功能；
- 确认当前代码仍通过测试。

### 阶段 B：低风险迁移（已完成）

- 已创建 `domain`、`sources/zhejiang`、`pipeline`、`storage` 和 `reports` 包；
- 已移动模型、浙江站点、存储和报告代码；
- CLI 已改为调用 `pipeline.collect`；
- 9 个测试全部通过。

### 阶段 C：流程编排（下一步）

- 把 `cli.py` 中的搜索、详情、归档和报告顺序移到 `pipeline/collect.py`；
- `cli.py` 只解析参数、调用流程、打印摘要；
- 增加人工确认状态入口。

### 阶段 D：文档处理

- 增加文本 PDF、Word、Excel 解析；
- 增加 OCR 可选分支；
- 增加字段提取和证据记录；
- 每个处理器都不反向依赖网站适配器。

## 9. 本次架构阶段验收标准

- 新增一个网站时，只需新增 `sources/<site>/`，不修改下载、存储、报告核心逻辑；
- 更换 Excel 输出格式时，不修改站点访问和项目合并逻辑；
- OCR 未安装时，搜索、详情、归档和报告仍可运行；
- 单个文件下载或解析失败不会导致整批项目丢失；
- `cli.py` 不再包含业务流程细节；
- 当前 8 个测试在迁移后全部通过。

## 10. GitHub 更新规则

本项目继续保留本地 Git 版本管理，但不再每次修改后自动推送 GitHub：

- 小修改：只在本地工作区和本地提交中保存；
- 阶段目标完成：先向用户汇报变更、测试和风险；
- 只有用户明确同意或主动提出时，才 push 到 GitHub；
- 阶段标签也在用户确认上传后再推送。
