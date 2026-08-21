# RemoteSensingTenderCrawler

# 遥感领域政府招标项目采集与信息调查系统

Version: V1.0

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
\.conda\tender-crawler\python.exe -m remote_sensing_tender_crawler.cli `
  --task config/task.example.yaml --search --keyword 遥感 --page-size 15
```

默认命令只读取任务配置。只有显式使用 `--search --keyword` 才发起一次站内检索；当前不会自动下载附件或生成正式报告。具体设计、字段、归档规则和阶段流程见 `docs/00_PROJECT_IMPLEMENTATION_BLUEPRINT_v1.md`，每日进度见 `docs/progress/`。

人工确认检索结果后，可显式使用 `--collect` 读取详情、归档项目并按任务配置下载附件：

```powershell
\.conda\tender-crawler\python.exe -m remote_sensing_tender_crawler.cli `
  --task config/task.example.yaml --collect --keyword 遥感 --page-size 1
```
