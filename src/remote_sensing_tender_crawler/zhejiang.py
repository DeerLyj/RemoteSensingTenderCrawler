"""浙江政府采购网的最小可用搜索与详情采集器。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from html import unescape
from pathlib import PurePosixPath
import re
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import requests

from .config import TaskConfig
from .models import FileRecord, Project, SourceRecord, stable_project_id


CHINA_TZ = timezone(timedelta(hours=8))


def _date_to_epoch_ms(value: str | None, *, end_of_day: bool = False) -> int | None:
    if not value:
        return None
    parsed = date.fromisoformat(value)
    moment = datetime.combine(parsed, time.max if end_of_day else time.min)
    return int(moment.replace(tzinfo=CHINA_TZ).timestamp() * 1000)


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


@dataclass
class ZhejiangSearchResult:
    """搜索接口的一条公告，保留原始字段便于后续补字段。"""

    article_id: str
    title: str
    project_name: str | None = None
    project_code: str | None = None
    district_name: str | None = None
    publish_date: str | None = None
    detail_url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class ZhejiangGovProcurementSpider:
    """只负责浙江站点的 HTTP 访问和字段初步解析，不自动下载文件。"""

    def __init__(
        self,
        base_url: str = "https://zfcg.czt.zj.gov.cn",
        *,
        timeout: float = 30,
        site_id: int = 110,
        district_root_id: str = "953",
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self.site_id = site_id
        self.district_root_id = district_root_id
        self.session = session or requests.Session()

    def _url(self, endpoint: str) -> str:
        return urljoin(self.base_url, endpoint.lstrip("/"))

    def _detail_url(self, article_id: str) -> str:
        encoded_id = quote(article_id, safe="")
        return self._url(f"/site/detail?articleId={encoded_id}")

    def list_districts(self, parent_id: str | int | None = None) -> list[dict[str, Any]]:
        response = self.session.get(
            self._url("/api/core/getSubDistrictByPid"),
            params={
                "pId": parent_id or self.district_root_id,
                "siteId": self.site_id,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success") or not isinstance(payload.get("result"), list):
            raise RuntimeError(f"浙江政府采购网区划接口返回失败: {payload}")
        return payload["result"]

    def resolve_district_codes(self, names: list[str]) -> list[str]:
        """把市/区县名称或代码解析成站点 districtCode；未匹配项被忽略。"""

        wanted = {name.strip() for name in names if name.strip()}
        if not wanted:
            return []
        if all(name.isdigit() for name in wanted):
            return list(wanted)

        found: list[str] = []
        pending = self.list_districts()
        while pending:
            item = pending.pop(0)
            candidates = {
                str(item.get(key) or "").strip()
                for key in ("name", "fullName", "nameBone", "code")
            }
            if wanted & candidates and item.get("code"):
                found.append(str(item["code"]))
                wanted -= candidates
                continue
            if item.get("id") and item.get("code"):
                pending.extend(self.list_districts(item["id"]))
        return found

    @staticmethod
    def _data(response: requests.Response) -> dict[str, Any]:
        response.raise_for_status()
        payload = response.json()
        if not payload.get("success"):
            raise RuntimeError(f"浙江政府采购网接口返回失败: {payload}")
        return payload.get("result", {}).get("data", {})

    def search(
        self,
        task: TaskConfig,
        keyword: str,
        *,
        page_no: int = 1,
        page_size: int = 15,
    ) -> list[ZhejiangSearchResult]:
        """按公告发布时间检索关键词，返回轻量搜索结果。"""

        district_codes = self.resolve_district_codes(list(task.districts or task.cities))
        payload = {
            "keyword": keyword,
            "firstCode": "",
            "secondCode": "",
            "districtCode": district_codes,
            "publishDateBegin": _date_to_epoch_ms(task.date_from),
            "publishDateEnd": _date_to_epoch_ms(task.date_to, end_of_day=True),
            "pageNo": page_no,
            "pageSize": page_size,
            "isTitleSearch": None,
            "order": "desc",
        }
        response = self.session.post(
            self._url("/portal/all"), json=payload, timeout=self.timeout
        )
        data = self._data(response)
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
                    detail_url=self._detail_url(article_id),
                    raw=row,
                )
            )
        return results

    def detail(self, article_id: str) -> dict[str, Any]:
        response = self.session.get(
            self._url("/portal/detail"),
            params={"articleId": article_id},
            timeout=self.timeout,
        )
        data = self._data(response)
        if not isinstance(data, dict):
            raise RuntimeError(f"浙江政府采购网详情数据格式异常: {article_id}")
        return data

    def parse_project(
        self,
        result: ZhejiangSearchResult,
        detail: dict[str, Any] | None = None,
    ) -> Project:
        """把搜索结果和可选详情合并成两层模型中的项目层。"""

        detail = detail or {}
        project_code = detail.get("projectCode") or result.project_code
        project_name = (
            _clean_html(detail.get("projectName"))
            or result.project_name
            or result.title
        )
        published_at = _epoch_ms_to_date(detail.get("publishDate")) or result.publish_date
        source_url = result.detail_url or self._detail_url(result.article_id)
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
                    url=source_url,
                    page_type="announcement",
                    published_at=published_at,
                )
            ],
        )
        attachments = (detail.get("attachmentVO") or {}).get("attachments", [])
        for attachment in attachments:
            file_name = str(attachment.get("name") or "未命名附件")
            file_url = str(attachment.get("fileId") or "")
            if not file_url:
                continue
            project.files.append(
                FileRecord(
                    file_name=file_name,
                    url=file_url,
                    file_type=_file_type(file_name, file_url),
                )
            )
        return project

    def fetch_project(self, result: ZhejiangSearchResult) -> Project:
        return self.parse_project(result, self.detail(result.article_id))
