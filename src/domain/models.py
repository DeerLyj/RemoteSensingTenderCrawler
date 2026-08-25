"""Stable domain models independent from websites and output formats."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import re
from typing import Any


def _normalize(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", "", value).strip().lower()


def stable_project_id(
    *,
    province: str,
    project_name: str,
    published_at: str | None = None,
    project_code: str | None = None,
) -> str:
    """Create a repeatable ID without depending on run order."""

    normalized_code = _normalize(project_code)
    placeholder_codes = {"-", "/", "1", "2", "3", "无", "暂无", "未编号", "none", "null"}
    identity = (
        project_code
        if normalized_code and normalized_code not in placeholder_codes
        else "|".join([_normalize(province), _normalize(project_name), (published_at or "0000")[:4]])
    )
    digest = sha256(identity.encode("utf-8")).hexdigest()[:12]
    year = (published_at or "0000")[:4]
    return f"{_normalize(province).upper()[:2] or 'XX'}-{year}-{digest}"


@dataclass
class SourceRecord:
    site: str
    url: str
    page_type: str = "unknown"
    published_at: str | None = None
    fetched_at: str | None = None
    status: str = "discovered"


@dataclass
class FileRecord:
    file_name: str
    url: str
    file_type: str = "unknown"
    sha256: str | None = None
    local_path: str | None = None
    status: str = "discovered"
    parse_status: str | None = None
    parsed_path: str | None = None
    ocr_path: str | None = None


@dataclass
class Project:
    project_id: str
    project_name: str
    province: str
    project_code: str | None = None
    city: str | None = None
    district: str | None = None
    sources: list[SourceRecord] = field(default_factory=list)
    files: list[FileRecord] = field(default_factory=list)
    review_status: str = "candidate"
    data_quality: str = "D"
    announcement_text: str | None = None
    extracted_fields: dict[str, str] = field(default_factory=dict)
    missing_reasons: dict[str, str] = field(default_factory=dict)
    field_evidence: list[dict[str, Any]] = field(default_factory=list)

    def refresh_quality(self) -> None:
        fields = self.extracted_fields
        has_tender = any(fields.get(name) for name in ("purchaser", "budget_amount", "bid_deadline", "opening_date"))
        has_result = bool(fields.get("winner") and fields.get("final_amount"))
        has_contract = any("合同" in item.file_name and item.status == "downloaded" for item in self.files)
        has_implementation = bool(fields.get("implementation_status"))
        if has_tender and has_result and has_contract and has_implementation:
            self.data_quality = "A"
        elif has_tender and has_result:
            self.data_quality = "B"
        elif has_tender:
            self.data_quality = "C"
        else:
            self.data_quality = "D"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
