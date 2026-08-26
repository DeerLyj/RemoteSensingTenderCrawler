"""Find related CCGP announcements for one project."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
import re
from typing import Any
from urllib.parse import urlparse

from common.config import TaskConfig
from domain.models import Project, SourceRecord
from sources.ccgp.parser import (
    CCGPPageError,
    CCGPSearchResult,
    has_next_page,
    parse_project,
    parse_search_results,
    result_total,
)


def _normal(value: str | None) -> str:
    return re.sub(r"\s+", "", value or "").casefold()


def _page_type(url: str) -> str:
    path = urlparse(url).path.lower()
    if "/gkzb/" in path:
        return "public_tender"
    if "/zbgg/" in path:
        return "result"
    return "related_announcement"


def _same_project(base: Project, candidate: Project) -> bool:
    if base.project_code and candidate.project_code:
        return _normal(base.project_code) == _normal(candidate.project_code)
    left, right = _normal(base.project_name), _normal(candidate.project_name)
    if not left or not right:
        return False
    if left != right and left not in right and right not in left:
        return False
    if base.city and candidate.city and _normal(base.city) != _normal(candidate.city):
        return False
    return True


def _merge_related(base: Project, related: Project) -> None:
    source = related.sources[0] if related.sources else None
    if source:
        source.page_type = _page_type(source.url)
        if not any(item.url == source.url for item in base.sources):
            base.sources.append(source)
    if related.announcement_text:
        marker = related.announcement_text.strip()
        if marker and marker not in (base.announcement_text or ""):
            base.announcement_text = "\n\n--- 关联公告 ---\n\n".join(
                item for item in (base.announcement_text or "", marker) if item
            )
    if related.extracted_fields.get("region_status") == "confirmed":
        for name in ("region_status", "region_evidence", "city", "district"):
            if related.extracted_fields.get(name):
                base.extracted_fields[name] = related.extracted_fields[name]
    for name, value in related.extracted_fields.items():
        if value and not base.extracted_fields.get(name):
            base.extracted_fields[name] = value
    base.city = base.city or related.city
    base.district = base.district or related.district
    file_keys = {(item.url, item.file_name) for item in base.files}
    base.files.extend(
        item for item in related.files
        if (item.url, item.file_name) not in file_keys
    )


def _trace_task(task: TaskConfig, bid_type: Any) -> TaskConfig:
    extra = dict(task.extra)
    extra.update({"bid_type": bid_type, "search_scope": "fulltext", "title_only": False})
    return replace(task, extra=extra)


def _trace_windows(task: TaskConfig) -> list[TaskConfig]:
    """Split related-announcement searches into CCGP-safe calendar-year windows."""

    if not task.date_from or not task.date_to:
        return [task]
    start = date.fromisoformat(task.date_from)
    end = date.fromisoformat(task.date_to)
    if start > end:
        raise ValueError("任务 date_from 不能晚于 date_to")

    windows: list[TaskConfig] = []
    cursor = start
    while cursor <= end:
        window_end = min(end, date(cursor.year, 12, 31))
        windows.append(
            replace(
                task,
                date_from=cursor.isoformat(),
                date_to=window_end.isoformat(),
            )
        )
        cursor = window_end + timedelta(days=1)
    return windows


def _trace_failure(project: Project, client: Any, exc: CCGPPageError, *, skipped: bool = False) -> Project:
    """Stop tracing for this client after CCGP rejects a trace request."""

    if not skipped:
        setattr(client, "_ccgp_trace_blocked", True)
        setattr(client, "_ccgp_trace_error", str(exc))
    project.extracted_fields["trace_status"] = "skipped_after_blocked" if skipped else "blocked"
    project.extracted_fields["trace_error"] = str(
        getattr(client, "_ccgp_trace_error", str(exc))
    )[:500]
    if project.sources:
        project.sources[0].status = "trace_skipped_after_blocked" if skipped else "trace_blocked"
    return project


def trace_related_announcements(
    project: Project,
    client: Any,
    task: TaskConfig,
    *,
    page_size: int = 15,
) -> Project:
    """Add matching public-tender/result pages and their attachments to project."""

    if getattr(client, "_ccgp_trace_blocked", False):
        return _trace_failure(
            project,
            client,
            CCGPPageError(
                "此前追溯请求已被中国政府采购网限制，跳过后续追溯。",
                page_type="blocked",
            ),
            skipped=True,
        )

    keywords = [item for item in (project.project_code, project.project_name) if item]
    bid_types = task.extra.get("trace_bid_types", (1,))
    if isinstance(bid_types, (str, int)):
        bid_types = (bid_types,)
    max_pages = max(1, int(task.extra.get("trace_max_pages", 2)))
    seen: set[str] = set()
    for bid_type in bid_types:
        for trace_window in _trace_windows(task):
            trace_task = _trace_task(trace_window, bid_type)
            for keyword in keywords:
                for page_no in range(1, max_pages + 1):
                    try:
                        data = client.search(
                            trace_task,
                            keyword,
                            page_no=page_no,
                            page_size=page_size,
                        )
                    except CCGPPageError as exc:
                        return _trace_failure(project, client, exc)
                    candidates = parse_search_results(data, client.base_url)
                    if not candidates:
                        break
                    for result in candidates:
                        if result.detail_url in seen or any(
                            source.url == result.detail_url for source in project.sources
                        ):
                            continue
                        seen.add(result.detail_url or result.article_id)
                        try:
                            detail = client.detail(result.article_id)
                        except CCGPPageError as exc:
                            return _trace_failure(project, client, exc)
                        related = parse_project(result, detail, province=task.province)
                        if _same_project(project, related):
                            _merge_related(project, related)
                    total = result_total(data)
                    if (
                        (total is not None and page_no * page_size >= total)
                        or (total is None and not has_next_page(data))
                    ):
                        break
    return project
