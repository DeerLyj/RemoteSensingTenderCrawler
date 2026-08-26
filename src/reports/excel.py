"""Generate the first human-reviewable Excel report."""

from __future__ import annotations

from pathlib import Path
import os
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from domain.models import Project


MISSING = "未找到"
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")


def _text(value: Any) -> Any:
    return MISSING if value in (None, "") else value


def _field(project: Project, name: str, default: Any = None) -> Any:
    return project.extracted_fields.get(name, default)


def _missing_core_fields(project: Project) -> list[str]:
    fields = (
        ("project_name", "项目名称"),
        ("purchaser", "招标单位/甲方"),
        ("winner", "中标单位/乙方"),
        ("budget_amount", "预算金额"),
        ("final_amount", "中标/合同金额"),
        ("service_period", "服务期限"),
        ("field_tags", "领域标签"),
        ("project_summary", "项目内容摘要"),
    )
    return [label for name, label in fields if not _field(project, name, getattr(project, name, None))]


def _summary_source_path(
    project: Project,
    output_path: Path,
    projects_root: str | None,
) -> str | None:
    evidence_paths = [
        str(item.get("source_path", ""))
        for item in project.field_evidence
        if item.get("field_name") == "project_summary"
    ]
    candidates = [
        Path(item) for item in evidence_paths
        if item and not item.startswith(("ai://", "http://", "https://", "source_metadata"))
    ]
    root = Path(projects_root) if projects_root else output_path.parent.parent / "projects"
    year = project.sources[0].published_at[:4] if project.sources and project.sources[0].published_at else "unknown"
    project_dir = root / project.province / year / project.project_id
    candidates.extend(
        project_dir / item.local_path
        for item in project.files
        if item.local_path and item.status == "downloaded"
    )
    for candidate in candidates:
        if candidate.exists():
            return Path(os.path.relpath(candidate, output_path.parent)).as_posix()
    return None


def _write_sheet(workbook: Workbook, name: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
    sheet = workbook.create_sheet(name)
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
    for row in rows:
        sheet.append([_text(row.get(header)) for header in headers])
    for row_number, row in enumerate(rows, start=2):
        for header, target in row.get("_hyperlinks", {}).items():
            cell = sheet.cell(row=row_number, column=headers.index(header) + 1)
            cell.hyperlink = target
            cell.style = "Hyperlink"
    sheet.row_dimensions[1].height = 34
    for row_number in range(2, sheet.max_row + 1):
        sheet.row_dimensions[row_number].height = 60
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.showGridLines = False
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for column in sheet.columns:
        width = min(max(max(len(str(cell.value or "")) for cell in column) + 2, 12), 36)
        sheet.column_dimensions[column[0].column_letter].width = width


def write_report(
    projects: Iterable[Project],
    output_path: Path,
    *,
    run_info: dict[str, Any] | None = None,
    keyword_hits: Iterable[dict[str, Any]] | None = None,
) -> Path:
    """Write one Chinese, one-row-per-project workbook."""
    projects = list(projects)
    workbook = Workbook()
    workbook.remove(workbook.active)
    def join(values: Iterable[Any]) -> str | None:
        values = [str(value) for value in values if value not in (None, "")]
        return "；".join(dict.fromkeys(values)) or None

    hit_map: dict[str, list[str]] = {}
    for hit in keyword_hits or []:
        if hit.get("project_id") and hit.get("keyword"):
            hit_map.setdefault(hit["project_id"], []).append(hit["keyword"])

    run_info = run_info or {}
    headers = [
        "项目标识", "项目名称", "项目编号", "省份", "城市", "区县", "地区核验状态", "地区核验证据", "发布单位", "招标单位/甲方", "代理机构",
        "预算金额", "最高限价", "发布日期", "投标截止时间", "开标时间", "开标地址", "甲方地址", "乙方地址", "服务期限", "履行地点", "中标单位/乙方", "评分表第一名", "中标判定依据", "中标排名", "中标总分", "中标报价", "中标置信度", "中标识别冲突", "中标/合同金额",
        "中标/成交日期", "卫星/遥感数据", "软件平台", "算法要求", "硬件要求", "领域标签", "林业遥感相关性", "项目内容摘要", "摘要原文件", "实施状态", "实施说明",
        "数据质量", "缺失核心字段数", "缺失核心字段", "未找到原因", "审核状态", "来源网站", "来源类型", "来源网址", "发布日期(来源)", "原始文件名", "文件类型", "文件网址",
        "本地原文件路径", "文件状态", "解析状态", "文字识别文本路径", "解析结果路径", "关键词命中", "字段证据数", "采集关键词", "是否启用文字识别",
        "智能识别模型", "智能识别输入令牌数", "智能识别输出令牌数", "智能识别总令牌数",
    ]
    rows = []
    projects_root = run_info.get("projects_root")
    for project in projects:
        source = project.sources[0] if project.sources else None
        summary_source = _summary_source_path(project, output_path, projects_root)
        rows.append(
            {
                "项目标识": project.project_id,
                "项目名称": project.project_name,
                "项目编号": project.project_code,
                "省份": project.province,
                "城市": _field(project, "city", project.city),
                "区县": _field(project, "district", project.district),
                "地区核验状态": _field(project, "region_status"),
                "地区核验证据": _field(project, "region_evidence"),
                "发布单位": _field(project, "publisher"),
                "招标单位/甲方": _field(project, "purchaser"),
                "代理机构": _field(project, "agency"),
                "预算金额": _field(project, "budget_amount"),
                "最高限价": _field(project, "maximum_limit"),
                "发布日期": _field(project, "publish_date"),
                "投标截止时间": _field(project, "bid_deadline"),
                "开标时间": _field(project, "opening_date"),
                "开标地址": _field(project, "opening_address"),
                "甲方地址": _field(project, "purchaser_address"),
                "乙方地址": _field(project, "winner_address"),
                "服务期限": _field(project, "service_period"),
                "履行地点": _field(project, "delivery_location"),
                "中标单位/乙方": _field(project, "winner"),
                "评分表第一名": _field(project, "score_summary_winner"),
                "中标判定依据": _field(project, "winner_selection_method"),
                "中标排名": _field(project, "winner_rank"),
                "中标总分": _field(project, "winner_total_score"),
                "中标报价": _field(project, "winner_quote_amount"),
                "中标置信度": _field(project, "winner_confidence"),
                "中标识别冲突": _field(project, "winner_conflict"),
                "中标/合同金额": _field(project, "final_amount_yuan", _field(project, "final_amount")),
                "中标/成交日期": _field(project, "result_date"),
                "卫星/遥感数据": _field(project, "satellite_data"),
                "软件平台": _field(project, "software_platform"),
                "算法要求": _field(project, "algorithm_requirement"),
                "硬件要求": _field(project, "hardware_requirement"),
                "领域标签": _field(project, "field_tags"),
                "林业遥感相关性": _field(project, "forestry_remote_sensing"),
                "项目内容摘要": _field(project, "project_summary"),
                "摘要原文件": summary_source,
                "实施状态": _field(project, "implementation_status"),
                "实施说明": _field(project, "implementation_notes"),
                "数据质量": project.data_quality,
                "缺失核心字段数": len(_missing_core_fields(project)),
                "缺失核心字段": "、".join(_missing_core_fields(project)) or "无",
                "未找到原因": join(
                    f"{name}: {reason}" for name, reason in project.missing_reasons.items()
                ),
                "审核状态": project.review_status,
                "来源网站": join(item.site for item in project.sources),
                "来源类型": join(item.page_type for item in project.sources),
                "来源网址": join(item.url for item in project.sources),
                "发布日期(来源)": join(item.published_at for item in project.sources),
                "原始文件名": join(item.file_name for item in project.files),
                "文件类型": join(item.file_type for item in project.files),
                "文件网址": join(item.url for item in project.files),
                "本地原文件路径": join(item.local_path for item in project.files),
                "文件状态": join(item.status for item in project.files),
                "解析状态": join(item.parse_status for item in project.files),
                "文字识别文本路径": join(item.ocr_path for item in project.files),
                "解析结果路径": join(item.parsed_path for item in project.files),
                "关键词命中": join(hit_map.get(project.project_id, [])),
                "字段证据数": len(project.field_evidence),
                "采集关键词": run_info.get("keyword") or run_info.get("keywords"),
                "是否启用文字识别": run_info.get("ocr_enabled"),
                "智能识别模型": _field(project, "ai_model"),
                "智能识别输入令牌数": _field(project, "ai_prompt_tokens"),
                "智能识别输出令牌数": _field(project, "ai_completion_tokens"),
                "智能识别总令牌数": _field(project, "ai_total_tokens"),
                "_hyperlinks": {"摘要原文件": summary_source} if summary_source else {},
            }
        )
    _write_sheet(workbook, "项目汇总", headers, rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path
