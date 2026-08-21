"""Project-level local file storage."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Project


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def project_dir(self, project: Project) -> Path:
        year = (project.sources[0].published_at if project.sources else None) or "unknown"
        return self.root / project.province / year[:4] / project.project_id

    def save_metadata(self, project: Project) -> Path:
        project_dir = self.project_dir(project)
        for name in ("original", "parsed", "ocr", "evidence"):
            (project_dir / name).mkdir(parents=True, exist_ok=True)
        metadata_path = project_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(project.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return metadata_path
