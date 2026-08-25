"""Convert Zhejiang API responses into source results and domain projects."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import PurePosixPath
import re
from typing import Any
from urllib.parse import quote, urlparse

from domain.models import FileRecord, Project, SourceRecord, stable_project_id


CHINA_TZ = timezone(timedelta(hours=8))
ATTACHMENT_BASE_URL = "https://zcy-gov-open-doc.oss-cn-north-2-gov-1.aliyuncs.com"


def _epoch_ms_to_date(value: int | float | str | None) -> str | None:
    if value in (None, ""):
        return None
    return datetime.fromtimestamp(float(value) / 1000, CHINA_TZ).date().isoformat()


def _clean_html(value: str | None) -> str:
    text = unescape(value or "")
    text = re.sub(r"</?em[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _file_type(file_name: str, file_url: str) -> str:
    suffix = PurePosixPath(urlparse(file_url).path or file_name).suffix.lower()
    return suffix.lstrip(".") or "unknown"


def _attachment_url(value: str) -> str:
    value = value.strip()
    if not value or urlparse(value).scheme:
        return value
    return f"{ATTACHMENT_BASE_URL}/{value.lstrip('/')}"


@dataclass
class ZhejiangSearchResult:
    article_id: str
    title: str
    project_name: str | None = None
    project_code: str | None = None
    district_name: str | None = None
    publish_date: str | None = None
    detail_url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def detail_url(base_url: str, article_id: str) -> str:
    return f"{base_url.rstrip('/')}/site/detail?articleId={quote(article_id, safe='')}"


def parse_search_results(data: dict[str, Any], base_url: str) -> list[ZhejiangSearchResult]:
    rows = data.get("data", []) if isinstance(data, dict) else []
    results: list[ZhejiangSearchResult] = []
    for row in rows:
        article_id = str(row.get("articleId") or "").strip()
        if not article_id:
            continue
        results.append(
            ZhejiangSearchResult(
                article_id=article_id,
                title=_clean_html(row.get("title")),
                project_name=_clean_html(row.get("projectName")) or None,
                project_code=row.get("projectCode") or None,
                district_name=row.get("districtName") or None,
                publish_date=_epoch_ms_to_date(row.get("publishDate")),
                detail_url=detail_url(base_url, article_id),
                raw=row,
            )
        )
    return results


def parse_project(
    result: ZhejiangSearchResult,
    detail: dict[str, Any] | None = None,
) -> Project:
    detail = detail or {}
    project_code = detail.get("projectCode") or result.project_code
    project_name = (
        _clean_html(detail.get("projectName"))
        or result.project_name
        or result.title
    )
    published_at = _epoch_ms_to_date(detail.get("publishDate")) or result.publish_date
    project = Project(
        project_id=stable_project_id(
            province="浙江",
            project_name=project_name,
            published_at=published_at,
            project_code=project_code,
        ),
        project_name=project_name,
        province="浙江",
        project_code=project_code,
        district=detail.get("belongingName") or result.district_name,
        sources=[
            SourceRecord(
                site="zhejiang_gov_procurement",
                url=result.detail_url or "",
                page_type="announcement",
                published_at=published_at,
            )
        ],
    )
    attachments = (detail.get("attachmentVO") or {}).get("attachments", [])
    for attachment in attachments:
        file_name = str(attachment.get("name") or "未命名附件")
        file_url = _attachment_url(str(attachment.get("fileId") or ""))
        if file_url:
            project.files.append(
                FileRecord(
                    file_name=file_name,
                    url=file_url,
                    file_type=_file_type(file_name, file_url),
                )
            )
    return project
