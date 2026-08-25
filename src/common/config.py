"""Configuration loading and validation for manual batch tasks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class TaskConfig:
    source_site: str
    province: str
    date_from: str | None = None
    date_to: str | None = None
    date_field: str = "publish_date"
    cities: tuple[str, ...] = ()
    districts: tuple[str, ...] = ()
    keyword_mode: str = "expanded"
    keywords: tuple[str, ...] = ()
    exclude_keywords: tuple[str, ...] = ()
    download_attachments: bool = True
    enable_ocr: bool = True
    manual_review: bool = True
    output_path: str = "data/reports"
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TaskConfig":
        required = ("source_site", "province")
        missing = [name for name in required if not raw.get(name)]
        if missing:
            raise ValueError(f"缺少任务配置字段: {', '.join(missing)}")

        known = {
            "source_site", "province", "date_from", "date_to", "date_field",
            "cities", "districts", "keyword_mode", "keywords",
            "exclude_keywords", "download_attachments", "enable_ocr",
            "manual_review", "output_path",
        }
        return cls(
            source_site=str(raw["source_site"]),
            province=str(raw["province"]),
            date_from=raw.get("date_from"),
            date_to=raw.get("date_to"),
            date_field=str(raw.get("date_field", "publish_date")),
            cities=tuple(raw.get("cities") or ()),
            districts=tuple(raw.get("districts") or ()),
            keyword_mode=str(raw.get("keyword_mode", "expanded")),
            keywords=tuple(raw.get("keywords") or ()),
            exclude_keywords=tuple(raw.get("exclude_keywords") or ()),
            download_attachments=bool(raw.get("download_attachments", True)),
            enable_ocr=bool(raw.get("enable_ocr", True)),
            manual_review=bool(raw.get("manual_review", True)),
            output_path=str(raw.get("output_path", "data/reports")),
            extra={key: value for key, value in raw.items() if key not in known},
        )


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层必须是对象: {path}")
    return data


def load_task(path: Path) -> TaskConfig:
    raw = load_yaml(path)
    if not raw.get("keywords"):
        keyword_path = path.parent / "keywords.yaml"
        if keyword_path.exists():
            keyword_config = load_yaml(keyword_path)
            modes = keyword_config.get("keyword_modes") or {}
            defaults = modes.get(raw.get("keyword_mode", "expanded")) or ()
            raw = {**raw, "keywords": defaults}
    return TaskConfig.from_dict(raw)
