"""Orchestrate one manually triggered collection task."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable

from common.config import TaskConfig
from domain.merge import merge_projects
from domain.models import Project
from documents.text import DocumentText, extract_document_text
from extraction.fields import extract_fields
from extraction.ai import REQUIRED_OUTPUTS, enrich_fields
from reports.excel import write_report
from sources.zhejiang.client import ZhejiangProcurementClient
from sources.zhejiang.districts import resolve_district_codes
from sources.zhejiang.parser import ZhejiangSearchResult, parse_project, parse_search_results
from sources.ccgp.tracer import trace_related_announcements
from storage.downloader import download_project_files
from storage.project_store import ProjectStore


def search_candidates(
    task: TaskConfig,
    keyword: str,
    client: ZhejiangProcurementClient,
    *,
    page_size: int = 15,
) -> list[ZhejiangSearchResult]:
    if page_size < 1:
        raise ValueError("page_size 必须大于 0")
    district_codes = resolve_district_codes(client, list(task.districts or task.cities))
    results: list[ZhejiangSearchResult] = []
    page_no = 1
    while True:
        data = client.search(
            task,
            keyword,
            district_codes,
            page_no=page_no,
            page_size=page_size,
        )
        page_results = parse_search_results(data, client.base_url)
        results.extend(page_results)
        total = data.get("total")
        if not page_results or not total or len(results) >= int(total):
            break
        page_no += 1
    return list({result.article_id: result for result in results}.values())


def filter_search_results(
    results: Iterable[ZhejiangSearchResult],
    exclude_keywords: Iterable[str],
    include_keywords: Iterable[str] = (),
) -> list[ZhejiangSearchResult]:
    excluded = tuple(keyword.casefold() for keyword in exclude_keywords if keyword.strip())
    included = tuple(keyword.casefold() for keyword in include_keywords if keyword.strip())
    return [
        result
        for result in results
        if not included
        or any(
            keyword in f"{result.title} {result.project_name or ''}".casefold()
            for keyword in included
        )
        if not any(
            keyword in f"{result.title} {result.project_name or ''}".casefold()
            for keyword in excluded
        )
    ]


def _parse_project_safely(
    result: Any,
    client: Any,
    project_parser: Callable[[Any, dict | None], Project] = parse_project,
) -> Project:
    try:
        project = project_parser(result, client.detail(result.article_id))
    except Exception as exc:  # noqa: BLE001 - preserve the candidate on detail failure
        project = project_parser(result)
        for source in project.sources:
            source.status = f"failed: {type(exc).__name__}"
    return project


def collect_projects(
    task: TaskConfig,
    results: list[ZhejiangSearchResult],
    client: ZhejiangProcurementClient,
    store: ProjectStore,
    *,
    report_path: Path | None = None,
    keyword: str | None = None,
    keywords: Iterable[str] | None = None,
    project_parser: Callable[[Any, dict | None], Project] = parse_project,
) -> list[Project]:
    projects = merge_projects(
        _parse_project_safely(result, client, project_parser) for result in results
    )
    for project in projects:
        if task.source_site == "ccgp_gov_procurement" and task.extra.get("trace_related"):
            trace_related_announcements(project, client, task)
        region_status = project.extracted_fields.get("region_status", "unknown")
        strict_region = bool(task.extra.get("strict_region", False))
        region_allowed = not strict_region or region_status == "confirmed"
        if region_status in {"unknown", "unverified"} and task.extra.get("download_unknown_region"):
            region_allowed = True
        if not region_allowed:
            project.review_status = f"region_{region_status}"
        if task.download_attachments and region_allowed:
            download_project_files(project, store, session=client.session)
        else:
            store.save_metadata(project)
        documents = []
        if project.announcement_text:
            documents.append(DocumentText(
                source_path=project.sources[0].url if project.sources else "announcement.html",
                file_type="html",
                status="text_extracted",
                method="html",
                pages=[project.announcement_text],
            ))
        for file_record in project.files:
            if file_record.status != "downloaded" or not file_record.local_path:
                continue
            result = extract_document_text(
                store.project_dir(project) / file_record.local_path,
                enable_ocr=task.enable_ocr,
            )
            store.save_document_result(project, file_record, result.to_dict())
            documents.append(result)
        extracted = extract_fields(
            documents,
            project_name=project.project_name,
            project_code=project.project_code,
            published_at=project.sources[0].published_at if project.sources else None,
        )
        extracted.fields = {**project.extracted_fields, **extracted.fields}
        ai_error: str | None = None
        if task.extra.get("ai_enabled") and region_allowed:
            try:
                extracted = enrich_fields(
                    documents,
                    extracted,
                    project_name=project.project_name,
                    project_code=project.project_code,
                    config=task.extra,
                )
            except Exception as exc:  # noqa: BLE001 - AI is an optional fallback
                detail = str(exc) or type(exc).__name__
                project.sources[0].status = f"ai_failed: {detail[:300]}"
                ai_error = f"Kimi 调用失败: {detail}"
        project.extracted_fields.update(extracted.fields)
        if extracted.fields.get("city"):
            project.city = extracted.fields["city"]
        if extracted.fields.get("district"):
            project.district = extracted.fields["district"]
        project.missing_reasons.update(extracted.missing_reasons)
        usable_text = any(document.text.strip() for document in documents)
        failed_files = [file.status for file in project.files if file.status != "downloaded"]
        parse_failures = [
            file.parse_status for file in project.files
            if file.status == "downloaded"
            and file.parse_status not in {"text_extracted", "ocr_extracted"}
        ]
        for name in REQUIRED_OUTPUTS:
            if project.extracted_fields.get(name):
                project.missing_reasons.pop(name, None)
                continue
            if name in project.missing_reasons:
                continue
            if not region_allowed:
                reason = f"地区核验状态为 {region_status}，未进入附件识别"
            elif ai_error:
                reason = ai_error
            elif not usable_text:
                reason = "公告正文和附件均未提取到可用文本"
            elif failed_files:
                reason = f"部分附件下载失败: {', '.join(dict.fromkeys(failed_files))}"
            elif parse_failures:
                reason = f"附件解析未完成: {', '.join(str(item) for item in dict.fromkeys(parse_failures))}"
            else:
                reason = "公告正文及附件中未找到明确证据"
            project.missing_reasons[name] = reason
        project.field_evidence = [item.to_dict() for item in extracted.evidence]
        project.refresh_quality()
        store.save_metadata(project)
    if report_path:
        keyword_hits = []
        report_keywords = tuple(keywords or ((keyword,) if keyword else ()))
        if report_keywords:
            keyword_hits = [
                {
                    "project_id": project.project_id,
                    "keyword": current_keyword,
                    "match_type": "project_name",
                    "matched_text": project.project_name,
                    "review_status": project.review_status,
                }
                for project in projects
                for current_keyword in report_keywords
                if current_keyword.casefold() in project.project_name.casefold()
            ]
        write_report(
            projects,
            report_path,
            run_info={
                "source_site": task.source_site,
                "keyword": ", ".join(report_keywords) or None,
                "projects_count": len(projects),
                "documents_count": sum(len(project.files) for project in projects),
                "ocr_enabled": task.enable_ocr,
                "projects_root": str(store.root),
            },
            keyword_hits=keyword_hits,
        )
    return projects
