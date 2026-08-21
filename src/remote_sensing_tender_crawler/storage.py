"""Project-level local file storage."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
import re

import requests

from .models import Project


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

    def download_files(
        self,
        project: Project,
        *,
        session: requests.Session | None = None,
        timeout: float = 60,
    ) -> Project:
        """下载已人工确认项目的附件，失败文件只标记状态，不中断其他文件。"""

        client = session or requests.Session()
        project_dir = self.project_dir(project)
        original_dir = project_dir / "original"
        original_dir.mkdir(parents=True, exist_ok=True)
        for file_record in project.files:
            safe_name = re.sub(r"[^\w.()\- \u4e00-\u9fff]", "_", Path(file_record.file_name).name)
            target = original_dir / (safe_name or "attachment")
            relative_path = target.relative_to(project_dir).as_posix()
            if target.exists():
                file_record.local_path = relative_path
                file_record.status = "downloaded"
                continue
            part = target.with_suffix(target.suffix + ".part")
            try:
                digest = sha256()
                with client.get(file_record.url, stream=True, timeout=timeout) as response:
                    response.raise_for_status()
                    with part.open("wb") as handle:
                        for chunk in response.iter_content(chunk_size=1024 * 256):
                            if chunk:
                                handle.write(chunk)
                                digest.update(chunk)
                part.replace(target)
                file_record.sha256 = digest.hexdigest()
                file_record.local_path = relative_path
                file_record.status = "downloaded"
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop a batch
                file_record.status = f"failed: {type(exc).__name__}"
                if part.exists():
                    part.unlink()
        self.save_metadata(project)
        return project
