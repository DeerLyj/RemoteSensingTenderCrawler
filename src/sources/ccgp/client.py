"""HTTP client for the public China Government Procurement search pages."""

from __future__ import annotations

from datetime import date
import re
import sys
import time
from typing import Any
from urllib.parse import urljoin

import requests

from common.config import TaskConfig
from sources.ccgp.parser import (
    CCGPBlockedError,
    CCGPCaptchaError,
    page_title,
    page_type,
    validate_search_page,
)


SEARCH_URL = "https://search.ccgp.gov.cn/bxsearch"

# CCGP uses the two-digit provincial administrative code for zoneId.
CCGP_PROVINCE_ZONE_IDS = {
    "北京": "11", "天津": "12", "河北": "13", "山西": "14", "内蒙古": "15",
    "辽宁": "21", "吉林": "22", "黑龙江": "23", "上海": "31", "江苏": "32",
    "浙江": "33", "安徽": "34", "福建": "35", "江西": "36", "山东": "37",
    "河南": "41", "湖北": "42", "湖南": "43", "广东": "44", "广西": "45",
    "海南": "46", "重庆": "50", "四川": "51", "贵州": "52", "云南": "53",
    "西藏": "54", "陕西": "61", "甘肃": "62", "青海": "63", "宁夏": "64",
    "新疆": "65",
}


class CCGPProcurementClient:
    """Request layer only; HTML interpretation belongs to parser.py."""

    def __init__(
        self,
        base_url: str = SEARCH_URL,
        *,
        timeout: float = 30,
        session: requests.Session | None = None,
        request_delay: float = 4.0,
        max_retries: int = 2,
        backoff_factor: float = 2.0,
        debug: bool = False,
        sleep: Any = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.request_delay = max(0.0, request_delay)
        self.max_retries = max(0, max_retries)
        self.backoff_factor = max(0.0, backoff_factor)
        self.debug = debug
        self._sleep = sleep
        self._last_request_at: float | None = None
        self._session_initialized = False
        self.home_url = "https://www.ccgp.gov.cn/"
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Edg/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://www.ccgp.gov.cn/",
            "Connection": "keep-alive",
        })

    def _ensure_session(self) -> None:
        if self._session_initialized:
            return
        try:
            response = self.session.get(self.home_url, params={}, timeout=self.timeout)
            html = self._response_text(response)
            kind = page_type(html)
            if kind == "blocked":
                raise CCGPBlockedError(
                    "中国政府采购网主页返回访问限制页面，请稍后重试。",
                    page_type=kind,
                    url=getattr(response, "url", self.home_url),
                    status_code=getattr(response, "status_code", None),
                    response_length=len(html),
                    title=page_title(html),
                )
            if kind == "captcha":
                raise CCGPCaptchaError(
                    "中国政府采购网主页返回验证码或安全验证页面，请稍后重试。",
                    page_type=kind,
                    url=getattr(response, "url", self.home_url),
                    status_code=getattr(response, "status_code", None),
                    response_length=len(html),
                    title=page_title(html),
                )
        except (CCGPBlockedError, CCGPCaptchaError):
            raise
        except requests.RequestException:
            # A homepage preflight is helpful but must not make a usable search impossible.
            pass
        self._session_initialized = True
        self._last_request_at = None

    @staticmethod
    def _response_text(response: requests.Response) -> str:
        text = str(getattr(response, "text", ""))
        raw = getattr(response, "content", b"")
        if not isinstance(raw, bytes):
            return text
        candidates = [text]
        encodings = [
            "utf-8", "gb18030", "gbk",
            getattr(response, "apparent_encoding", None),
            getattr(response, "encoding", None),
        ]
        meta = re.search(br"charset\s*=\s*['\"]?([\w-]+)", raw[:4096], flags=re.I)
        if meta:
            encodings.insert(0, meta.group(1).decode("ascii", errors="ignore"))
        for encoding in dict.fromkeys(item for item in encodings if item):
            try:
                candidates.append(raw.decode(encoding))
            except (LookupError, UnicodeDecodeError):
                continue
        markers = ("访问过于频繁", "请稍后再试", "验证码", "安全验证", "异常访问")
        def score(value: str) -> int:
            chinese = len(re.findall(r"[\u4e00-\u9fff]", value))
            mojibake = sum(value.count(marker) for marker in ("Ã", "Â", "æ", "å", "�"))
            return chinese + 1000 * sum(value.count(marker) for marker in markers) - 20 * mojibake

        return max(candidates, key=score)

    def _get(self, url: str, *, params: dict[str, Any]) -> requests.Response:
        for attempt in range(self.max_retries + 1):
            if self._last_request_at is not None:
                remaining = self.request_delay - (time.monotonic() - self._last_request_at)
                if remaining > 0:
                    self._sleep(remaining)
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
                self._last_request_at = time.monotonic()
                status_code = getattr(response, "status_code", 200)
                if status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    self._sleep(self.backoff_factor * (2**attempt))
                    continue
                response.raise_for_status()
                return response
            except requests.RequestException:
                if attempt >= self.max_retries:
                    raise
                self._sleep(self.backoff_factor * (2**attempt))
        raise RuntimeError("CCGP 请求重试逻辑异常")

    def _debug_response(
        self,
        response: requests.Response,
        html: str,
        *,
        kind: str | None = None,
    ) -> None:
        if not self.debug:
            return
        print(
            "CCGP response: "
            f"url={getattr(response, 'url', '-')}; "
            f"status={getattr(response, 'status_code', '-')}; "
            f"length={len(html)}; title={page_title(html) or '-'}; "
            f"page_type={kind or page_type(html)}",
            file=sys.stderr,
        )

    def search(
        self,
        task: TaskConfig,
        keyword: str,
        *,
        page_no: int = 1,
        page_size: int = 15,
    ) -> dict[str, Any]:
        extra = task.extra
        if task.date_from and task.date_to:
            start = date.fromisoformat(task.date_from)
            end = date.fromisoformat(task.date_to)
            if start > end:
                raise ValueError("CCGP 开始日期不能晚于结束日期")
            if (end - start).days > 365:
                raise ValueError("CCGP 单次查询时间范围不能超过 366 天，请使用 --split-by-year")
        zone = extra.get("display_zone")
        if zone is None:
            zone = task.province if task.province not in {"全国", "全部"} else ""
        if task.cities and not extra.get("display_zone"):
            zone = task.cities[0]
        configured_zone_id = str(extra.get("zone_id") or "").strip()
        province_name = str(zone).removesuffix("省").removesuffix("市")
        zone_id = configured_zone_id or CCGP_PROVINCE_ZONE_IDS.get(province_name, "")
        search_scope = str(extra.get("search_scope", "title")).lower()
        search_type = {"title": "1", "fulltext": "2"}.get(
            search_scope,
            str(extra.get("search_type", "1")),
        )
        params = {
            "searchtype": search_type,
            "page_index": page_no,
            "bidSort": extra.get("bid_sort", "0"),
            "buyerName": extra.get("buyer_name", ""),
            "projectId": extra.get("project_id", ""),
            "pinMu": extra.get("pin_mu", "0"),
            "bidType": extra.get("bid_type", "7"),
            "dbselect": "bidx",
            "kw": keyword,
            "start_time": (task.date_from or "").replace("-", ":"),
            "end_time": (task.date_to or "").replace("-", ":"),
            "timeType": extra.get("time_type", "6"),
            "displayZone": zone,
            "zoneId": zone_id,
            "pppStatus": extra.get("ppp_status", "0"),
            "agentName": extra.get("agent_name", ""),
            "searchparam": extra.get("search_param", ""),
            "searchchannel": extra.get("search_channel", "0"),
        }
        self._ensure_session()
        response = self._get(self.base_url, params=params)
        html = self._response_text(response)
        self._debug_response(response, html)
        validate_search_page(
            html,
            url=getattr(response, "url", self.base_url),
            status_code=getattr(response, "status_code", None),
        )
        return {
            "html": html,
            "url": getattr(response, "url", self.base_url),
            "params": params,
            "status_code": getattr(response, "status_code", None),
            "page_type": page_type(html),
            "page_title": page_title(html),
        }

    def detail(self, article_id: str) -> dict[str, Any]:
        url = article_id if article_id.startswith(("http://", "https://")) else urljoin(self.base_url, article_id)
        self._ensure_session()
        response = self._get(url, params={})
        html = self._response_text(response)
        self._debug_response(response, html, kind="announcement")
        kind = page_type(html)
        if kind == "blocked":
            raise CCGPBlockedError(
                "中国政府采购网详情页返回访问限制页面，请降低请求频率并稍后重试。",
                page_type=kind,
                url=getattr(response, "url", url),
                status_code=getattr(response, "status_code", None),
                response_length=len(html),
                title=page_title(html),
            )
        if kind == "captcha":
            raise CCGPCaptchaError(
                "中国政府采购网详情页返回验证码或安全验证页面，请稍后重试。",
                page_type=kind,
                url=getattr(response, "url", url),
                status_code=getattr(response, "status_code", None),
                response_length=len(html),
                title=page_title(html),
            )
        return {"html": html, "url": getattr(response, "url", url)}
