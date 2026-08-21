"""Orchestrate one manually triggered collection task."""

from __future__ import annotations

from pathlib import Path

from ..config import TaskConfig
from ..domain.merge import merge_projects
from ..domain.models import Project
from ..reports.excel import write_report
from ..sources.zhejiang.client import ZhejiangProcurementClient
from ..sources.zhejiang.districts import resolve_district_codes
from ..sources.zhejiang.parser import ZhejiangSearchResult, parse_project, parse_search_results
from ..storage.downloader import download_project_files
from ..storage.project_store import ProjectStore


def search_candidates(
    task: TaskConfig,
    keyword: str,
    client: ZhejiangProcurementClient,
    *,
    page_size: int = 15,
) -> list[ZhejiangSearchResult]:
    district_codes = resolve_district_codes(client, list(task.districts or task.cities))
    data = client.search(task, keyword, district_codes, page_size=page_size)
    return parse_search_results(data, client.base_url)


def collect_projects(
    task: TaskConfig,
    results: list[ZhejiangSearchResult],
    client: ZhejiangProcurementClient,
    store: ProjectStore,
    *,
    report_path: Path | None = None,
) -> list[Project]:
    projects = merge_projects(
        parse_project(result, client.detail(result.article_id)) for result in results
    )
    for project in projects:
        if task.download_attachments:
            download_project_files(project, store, session=client.session)
        else:
            store.save_metadata(project)
    if report_path:
        write_report(
            projects,
            report_path,
            run_info={"source_site": task.source_site},
        )
    return projects
