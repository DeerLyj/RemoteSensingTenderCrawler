"""Project-level local metadata storage."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from domain.models import Project


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def project_dir(self, project: Project) -> Path:
        published_at = project.sources[0].published_at if project.sources else None
        year = published_at[:4] if published_at else "unknown"
        return self.root / project.province / year / project.project_id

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

    def save_document_result(
        self,
        project: Project,
        file_record: Any,
        result: dict[str, Any],
    ) -> Path:
        """Persist one parse result and update the file processing pointers."""

        project_dir = self.project_dir(project)
        source_name = file_record.local_path or file_record.file_name
        stem = re.sub(r"[^\w\u4e00-\u9fff.-]", "_", Path(source_name).stem) or "document"
        parsed_path = project_dir / "parsed" / f"{stem}.json"
        parsed_path.parent.mkdir(parents=True, exist_ok=True)
        parsed_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        file_record.parse_status = result.get("status")
        file_record.parsed_path = parsed_path.relative_to(project_dir).as_posix()
        if result.get("method") == "tesseract" and result.get("text"):
            ocr_path = project_dir / "ocr" / f"{stem}.txt"
            ocr_path.parent.mkdir(parents=True, exist_ok=True)
            ocr_path.write_text(result["text"], encoding="utf-8")
            file_record.ocr_path = ocr_path.relative_to(project_dir).as_posix()
        return parsed_path
