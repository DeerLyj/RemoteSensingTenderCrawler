"""Project-level merge rules shared by all source adapters."""

from __future__ import annotations

from copy import deepcopy
from typing import Iterable

from .models import Project


def merge_projects(projects: Iterable[Project]) -> list[Project]:
    """Merge only identical stable IDs and retain distinct source/file records."""

    merged: dict[str, Project] = {}
    for project in projects:
        current = merged.get(project.project_id)
        if current is None:
            merged[project.project_id] = deepcopy(project)
            continue
        for field_name in (
            "project_name", "project_code", "city", "district", "announcement_text",
        ):
            if not getattr(current, field_name) and getattr(project, field_name):
                setattr(current, field_name, getattr(project, field_name))
        current.extracted_fields.update(project.extracted_fields)
        current.missing_reasons.update(project.missing_reasons)
        source_keys = {(item.site, item.url) for item in current.sources}
        current.sources.extend(
            item for item in project.sources if (item.site, item.url) not in source_keys
        )
        file_keys = {(item.url, item.file_name) for item in current.files}
        current.files.extend(
            item for item in project.files if (item.url, item.file_name) not in file_keys
        )
    return list(merged.values())
