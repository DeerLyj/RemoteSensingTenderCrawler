"""Parse CCGP HTML search/detail pages into the common project model."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import PurePosixPath
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from domain.models import FileRecord, Project, SourceRecord, stable_project_id


_FILE_SUFFIXES = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".wps", ".zip", ".rar",
    ".7z", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".txt",
}


class CCGPPageError(RuntimeError):
    """Base error for a response that is not a usable search page."""

    def __init__(self, message: str, *, page_type: str, url: str = "", status_code: int | None = None, response_length: int = 0, title: str = "") -> None:
        super().__init__(message)
        self.page_type = page_type
        self.url = url
        self.status_code = status_code
        self.response_length = response_length
        self.title = title


class CCGPBlockedError(CCGPPageError):
    pass


class CCGPCaptchaError(CCGPPageError):
    pass


class CCGPUnknownPageError(CCGPPageError):
    pass


_BLOCKED_MARKERS = ("访问过于频繁", "请稍后再试", "异常访问")
_CAPTCHA_MARKERS = (
    "安全验证",
    "请输入验证码",
    "请填写验证码",
    "滑动验证",
    "点击完成验证",
)
_EMPTY_MARKERS = ("没有找到相关", "暂无数据", "无符合条件", "共0条", "共 0 条")
_PROVINCES = (
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "香港",
    "澳门", "台湾",
)
_CITY_TO_PROVINCE = {
    "杭州市": "浙江", "宁波市": "浙江", "温州市": "浙江",
    "绍兴市": "浙江", "湖州市": "浙江", "嘉兴市": "浙江",
    "金华市": "浙江", "衢州市": "浙江", "舟山市": "浙江",
    "台州市": "浙江", "丽水市": "浙江",
}
_DISTRICT_TO_CITY = {
    "海曙区": "宁波市", "鄞州区": "宁波市", "余杭区": "杭州市",
}


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", unescape(value or "")).strip(" \t\r\n|：:")


class _VisibleTextParser(HTMLParser):
    """Collect visible text while ignoring scripts, styles, and hidden nodes."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_stack: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._VOID_TAGS:
            return
        attributes = dict(attrs)
        style = (attributes.get("style") or "").lower()
        classes = (attributes.get("class") or "").lower()
        hidden = (
            tag in {"script", "style", "noscript", "template"}
            or "hidden" in attributes
            or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", style)
            or re.search(r"(?:^|\s)(?:hidden|d-none)(?:\s|$)", classes)
        )
        self._skip_stack.append(bool(self._skip_stack and self._skip_stack[-1]) or bool(hidden))

    def handle_endtag(self, tag: str) -> None:
        if tag not in self._VOID_TAGS and self._skip_stack:
            self._skip_stack.pop()

    def handle_data(self, data: str) -> None:
        if not self._skip_stack or not self._skip_stack[-1]:
            self.parts.append(data)


def _visible_text(html: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(html)
    return _clean(" ".join(parser.parts))


def _search_markup(html: str) -> str:
    return re.sub(r"<(?:script|style|noscript|template)\b[^>]*>.*?</(?:script|style|noscript|template)>", " ", html, flags=re.I | re.S)


def _date(value: str) -> str | None:
    match = re.search(r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})", value)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


def page_title(html: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.I | re.S)
    return _clean(match.group(1)) if match else ""


def page_type(html: str) -> str:
    text = _visible_text(html)
    if any(marker in text for marker in _BLOCKED_MARKERS):
        return "blocked"
    if re.search(r"class\s*=\s*[\"'][^\"']*vT-srch-result-list-bid", _search_markup(html), flags=re.I):
        return "normal"
    if any(marker in text for marker in _EMPTY_MARKERS):
        return "empty"
    if any(marker in text for marker in _CAPTCHA_MARKERS) or "验证码" in text:
        return "captcha"
    return "unknown"


def validate_search_page(
    html: str,
    *,
    url: str = "",
    status_code: int | None = None,
) -> str:
    kind = page_type(html)
    title = page_title(html)
    details = {
        "url": url,
        "status": status_code,
        "length": len(html),
        "title": title or "-",
        "page_type": kind,
    }
    if kind == "blocked":
        raise CCGPBlockedError(
            "中国政府采购网返回访问限制页面，请降低请求频率并稍后重试。 "
            + " ".join(f"{key}={value}" for key, value in details.items()),
            page_type=kind,
            url=url,
            status_code=status_code,
            response_length=len(html),
            title=title,
        )
    if kind == "captcha":
        raise CCGPCaptchaError(
            "中国政府采购网返回验证码或安全验证页面，请稍后重试或转人工。 "
            + " ".join(f"{key}={value}" for key, value in details.items()),
            page_type=kind,
            url=url,
            status_code=status_code,
            response_length=len(html),
            title=title,
        )
    if kind == "unknown":
        raise CCGPUnknownPageError(
            "中国政府采购网返回未知 HTML 页面，未找到结果列表。 "
            + " ".join(f"{key}={value}" for key, value in details.items()),
            page_type=kind,
            url=url,
            status_code=status_code,
            response_length=len(html),
            title=title,
        )
    return kind


def has_next_page(data: dict[str, Any]) -> bool:
    """Use the site's next-page link; never infer pagination from a guessed page size."""

    html = str(data.get("html", ""))
    for match in re.finditer(
        r"<a(?P<attrs>[^>]*)>(?P<body>.*?)</a>", html, flags=re.I | re.S
    ):
        label = _clean(re.sub(r"<[^>]+>", " ", match.group("body")))
        if "下一页" not in label:
            continue
        attrs = match.group("attrs").lower()
        if not re.search(r"disabled|不可用|无效|禁用", attrs):
            return True
    return False


def result_total(data: dict[str, Any]) -> int | None:
    """Read the site's displayed total so pagination does not depend on link markup."""

    text = _visible_text(str(data.get("html", "")))
    match = re.search(r"共\s*(?:找到|检索到)?\s*(\d+)\s*条", text)
    return int(match.group(1)) if match else None


class _SearchParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict[str, str]] = []
        self._item: dict[str, str] | None = None
        self._item_depth = 0
        self._anchor: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "li":
            self._item = {"text": "", "href": "", "title": ""}
            self._item_depth = 1
        elif self._item is not None:
            self._item_depth += 1
        if self._item is not None and tag == "a":
            self._anchor = {"href": attributes.get("href", ""), "text": ""}

    def handle_data(self, data: str) -> None:
        if self._item is not None:
            self._item["text"] += data
        if self._anchor is not None:
            self._anchor["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if self._anchor is not None and tag == "a" and self._item is not None:
            href = self._anchor["href"]
            title = _clean(self._anchor["text"])
            if href and title and not self._item["href"]:
                self._item["href"] = href
                self._item["title"] = title
            self._anchor = None
        if self._item is not None:
            self._item_depth -= 1
            if tag == "li" and self._item_depth == 0:
                self.items.append(self._item)
                self._item = None


class _DetailParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.links: list[dict[str, str]] = []
        self._anchor: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "div", "p", "li", "tr", "td", "h1", "h2", "h3", "h4"}:
            self.text.append("\n")
        if tag == "a":
            self._anchor = {"href": dict(attrs).get("href", ""), "text": ""}

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._anchor is not None:
            self._anchor["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._anchor is not None:
            self.links.append(self._anchor)
            self._anchor = None


@dataclass
class CCGPSearchResult:
    article_id: str
    title: str
    project_name: str | None = None
    project_code: str | None = None
    district_name: str | None = None
    publish_date: str | None = None
    detail_url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def parse_search_results(data: dict[str, Any], base_url: str) -> list[CCGPSearchResult]:
    html = str(data.get("html", ""))
    validate_search_page(
        html,
        url=str(data.get("url", "")),
        status_code=data.get("status_code"),
    )
    parser = _SearchParser()
    parser.feed(html)
    results: list[CCGPSearchResult] = []
    seen: set[str] = set()
    for item in parser.items:
        href = item.get("href", "")
        if not href or href.lower().startswith(("javascript:", "#")):
            continue
        detail = urljoin(base_url, href)
        path = urlparse(detail).path.lower()
        if detail in seen or "ccgp.gov.cn" not in urlparse(detail).netloc:
            continue
        if not ("/cggg/" in path or path.endswith((".htm", ".html"))):
            continue
        seen.add(detail)
        text = _clean(item.get("text"))
        results.append(
            CCGPSearchResult(
                article_id=detail,
                title=_clean(item.get("title")) or text,
                publish_date=_date(text),
                detail_url=detail,
                raw=item,
            )
        )
    return results


def _detail_fields(text: str) -> dict[str, str | None]:
    def find(*labels: str) -> str | None:
        pattern = "|".join(re.escape(label) for label in labels)
        match = re.search(
            rf"(?:{pattern})\s*(?:[：:]|\n)\s*([^\n\r|；;]{{2,160}})",
            text,
        )
        return _clean(match.group(1)) if match else None

    return {
        "project_name": find("项目名称", "采购项目名称"),
        "project_code": find("项目编号", "招标文件编号"),
        "purchaser": find("采购单位", "采购人"),
        "purchaser_address": find("采购单位地址", "采购人地址"),
        "region": find("行政区域"),
        "publish_date": _date(find("公告时间") or text),
    }


def _province_from_region(value: str | None) -> str | None:
    return next((province for province in _PROVINCES if province in (value or "")), None)


def _city_from_address(value: str | None) -> str | None:
    match = re.search(r"([\u4e00-\u9fff]{2,8}市)", value or "")
    return match.group(1) if match else None


def _district_from_address(value: str | None) -> str | None:
    match = re.search(r"市([\u4e00-\u9fff]{2,8}区)", value or "")
    return match.group(1) if match else None


def _district_from_region(value: str | None) -> str | None:
    match = re.search(r"([\u4e00-\u9fff]{2,8}(?:区|县|市))", value or "")
    return match.group(1) if match else None


def _province_from_location(
    region: str | None,
    city: str | None,
    district: str | None,
) -> str | None:
    explicit = _province_from_region(region)
    if explicit:
        return explicit
    city = city or _DISTRICT_TO_CITY.get(district or "")
    return _CITY_TO_PROVINCE.get(city or "")


def parse_project(
    result: CCGPSearchResult,
    detail: dict[str, Any] | None = None,
    *,
    province: str = "全国",
) -> Project:
    detail = detail or {}
    html = str(detail.get("html", ""))
    parser = _DetailParser()
    parser.feed(_search_markup(html))
    raw_text = unescape(" ".join(parser.text))
    text = _clean(raw_text)
    fields = _detail_fields(raw_text)
    project_name = fields["project_name"] or result.project_name or result.title
    published_at = fields["publish_date"] or result.publish_date
    city = _city_from_address(fields["purchaser_address"])
    district = _district_from_address(fields["purchaser_address"])
    district = district or _district_from_region(fields["region"])
    actual_province = _province_from_location(fields["region"], city, district)
    expected_province = province.removesuffix("省").removesuffix("市")
    if actual_province:
        region_status = "confirmed" if actual_province == expected_province else "mismatch"
    else:
        region_status = "unknown" if detail else "unverified"
    project_province = actual_province or province
    extracted_fields = {
        key: value
        for key, value in {
            "purchaser": fields["purchaser"],
            "publisher": fields["purchaser"],
            "purchaser_address": fields["purchaser_address"],
            "city": city or _DISTRICT_TO_CITY.get(district or ""),
            "district": district,
            "publish_date": published_at,
            "region_status": region_status,
            "region_evidence": fields["region"],
        }.items()
        if value
    }
    project = Project(
        project_id=stable_project_id(
            province=project_province,
            project_name=project_name or result.title,
            published_at=published_at,
            project_code=fields["project_code"] or result.project_code,
        ),
        project_name=project_name or result.title,
        province=project_province,
        project_code=fields["project_code"] or result.project_code,
        city=city or _DISTRICT_TO_CITY.get(district or ""),
        district=district or result.district_name,
        announcement_text=raw_text.strip() or None,
        extracted_fields=extracted_fields,
        sources=[SourceRecord(
            site="ccgp_gov_procurement",
            url=result.detail_url or result.article_id,
            page_type="announcement",
            published_at=published_at,
        )],
    )
    for link in parser.links:
        name = _clean(link.get("text"))
        href = link.get("href", "")
        suffix = PurePosixPath(urlparse(href).path).suffix.lower()
        if not href or href.lower().startswith(("javascript:", "mailto:")):
            continue
        if "附件" not in name and suffix not in _FILE_SUFFIXES:
            continue
        name = re.sub(r"^附件\s*\d+\s*[：:|]?\s*", "", name) or "未命名附件"
        url = urljoin(result.detail_url or result.article_id, href)
        file_suffix = PurePosixPath(urlparse(url).path).suffix.lower()
        file_type = (file_suffix or PurePosixPath(name).suffix).lstrip(".") or "unknown"
        if not any(file.url == url for file in project.files):
            project.files.append(FileRecord(file_name=name, url=url, file_type=file_type))
    return project
