"""Generate the first human-reviewable Excel report."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .models import Project


MISSING = "未找到"
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")


def _text(value: Any) -> Any:
    return MISSING if value in (None, "") else value


def _write_sheet(workbook: Workbook, name: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
    sheet = workbook.create_sheet(name)
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
    for row in rows:
        sheet.append([_text(row.get(header)) for header in headers])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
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
    """Write eight main sheets plus two auxiliary sheets for manual review."""

    projects = list(projects)
    workbook = Workbook()
    workbook.remove(workbook.active)

    basic = [
        {
            "project_id": p.project_id,
            "project_name": p.project_name,
            "project_code": p.project_code,
            "province": p.province,
            "city": p.city,
            "district": p.district,
            "source_url": "; ".join(source.url for source in p.sources),
        }
        for p in projects
    ]
    _write_sheet(
        workbook,
        "项目基本信息",
        ["project_id", "project_name", "project_code", "province", "city", "district", "source_url"],
        basic,
    )

    _write_sheet(workbook, "招标信息", ["project_id", "publisher", "purchaser", "agency", "procurement_method", "budget_amount", "maximum_limit", "publish_date", "bid_deadline", "opening_date"], [{"project_id": p.project_id} for p in projects])
    _write_sheet(workbook, "中标信息", ["project_id", "winner", "final_amount", "result_date"], [{"project_id": p.project_id} for p in projects])
    _write_sheet(workbook, "技术需求", ["project_id", "satellite_data", "software_platform", "algorithm_requirement", "hardware_requirement"], [{"project_id": p.project_id} for p in projects])
    _write_sheet(workbook, "项目落地情况", ["project_id", "implementation_status", "implementation_notes"], [{"project_id": p.project_id} for p in projects])
    _write_sheet(
        workbook,
        "数据质量",
        ["project_id", "review_status", "data_quality", "missing_core_fields"],
        [
            {
                "project_id": p.project_id,
                "review_status": p.review_status,
                "data_quality": p.data_quality,
                "missing_core_fields": sum(value in (None, "") for value in (p.project_code, p.city, p.district)),
            }
            for p in projects
        ],
    )

    source_rows: list[dict[str, Any]] = []
    for project in projects:
        sources = project.sources or [None]
        files = project.files or [None]
        for source in sources:
            for file_record in files:
                source_rows.append(
                    {
                        "project_id": project.project_id,
                        "site": source.site if source else None,
                        "page_type": source.page_type if source else None,
                        "published_at": source.published_at if source else None,
                        "source_url": source.url if source else None,
                        "file_name": file_record.file_name if file_record else None,
                        "file_type": file_record.file_type if file_record else None,
                        "file_url": file_record.url if file_record else None,
                        "sha256": file_record.sha256 if file_record else None,
                        "local_path": file_record.local_path if file_record else None,
                        "file_status": file_record.status if file_record else None,
                    }
                )
    _write_sheet(workbook, "来源与文件记录", ["project_id", "site", "page_type", "published_at", "source_url", "file_name", "file_type", "file_url", "sha256", "local_path", "file_status"], source_rows)

    evidence_rows = []
    for project in projects:
        for field_name in ("project_name", "project_code", "province", "city", "district"):
            evidence_rows.append(
                {
                    "project_id": project.project_id,
                    "field_name": field_name,
                    "value": getattr(project, field_name),
                    "evidence_url": project.sources[0].url if project.sources else None,
                    "review_status": project.review_status,
                    "review_note": None,
                }
            )
    _write_sheet(workbook, "字段证据与审核", ["project_id", "field_name", "value", "evidence_url", "review_status", "review_note"], evidence_rows)
    _write_sheet(workbook, "关键词命中", ["project_id", "keyword", "match_type", "matched_text", "review_status"], list(keyword_hits or []))
    _write_sheet(workbook, "采集运行", ["key", "value"], [{"key": key, "value": value} for key, value in (run_info or {}).items()])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path
