"""Small, serializable domain models used by the first pipeline stage."""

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

    identity = project_code or "|".join(
        [_normalize(province), _normalize(project_name), _normalize(published_at)]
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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
