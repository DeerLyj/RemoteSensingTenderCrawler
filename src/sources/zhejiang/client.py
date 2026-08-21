"""HTTP client for Zhejiang government procurement APIs."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import requests

from common.config import TaskConfig


CHINA_TZ = timezone(timedelta(hours=8))


def _date_to_epoch_ms(value: str | None, *, end_of_day: bool = False) -> int | None:
    if not value:
        return None
    parsed = date.fromisoformat(value)
    moment = datetime.combine(parsed, time.max if end_of_day else time.min)
    return int(moment.replace(tzinfo=CHINA_TZ).timestamp() * 1000)


class ZhejiangProcurementClient:
    """Request layer only; response interpretation belongs to parser.py."""

    def __init__(
        self,
        base_url: str = "https://zfcg.czt.zj.gov.cn",
        *,
        timeout: float = 30,
        site_id: int = 110,
        district_root_id: str = "953",
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.site_id = site_id
        self.district_root_id = district_root_id
        self.session = session or requests.Session()

    def url(self, endpoint: str) -> str:
        return f"{self.base_url}/{endpoint.lstrip('/')}"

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
        district_codes: list[str],
        *,
        page_no: int = 1,
        page_size: int = 15,
    ) -> dict[str, Any]:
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
            self.url("/portal/all"), json=payload, timeout=self.timeout
        )
        data = self._data(response)
        return data if isinstance(data, dict) else {}

    def detail(self, article_id: str) -> dict[str, Any]:
        response = self.session.get(
            self.url("/portal/detail"),
            params={"articleId": article_id},
            timeout=self.timeout,
        )
        data = self._data(response)
        if not isinstance(data, dict):
            raise RuntimeError(f"浙江政府采购网详情数据格式异常: {article_id}")
        return data

    def list_districts(self, parent_id: str | int | None = None) -> list[dict[str, Any]]:
        response = self.session.get(
            self.url("/api/core/getSubDistrictByPid"),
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
