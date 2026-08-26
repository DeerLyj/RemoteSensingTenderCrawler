"""Attachment download and integrity recording."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

import requests

from domain.models import Project
from .project_store import ProjectStore


def download_project_files(
    project: Project,
    store: ProjectStore,
    *,
    session: requests.Session | None = None,
    timeout: float = 60,
) -> Project:
    """Download files independently; one failure does not stop the project."""

    client = session or requests.Session()
    project_dir = store.project_dir(project)
    original_dir = project_dir / "original"
    original_dir.mkdir(parents=True, exist_ok=True)
    used_targets: set[Path] = set()
    for file_record in project.files:
        safe_name = re.sub(
            r"[^\w.()\- \u4e00-\u9fff]",
            "_",
            Path(file_record.file_name).name,
        )
        safe_name = safe_name or "attachment"
        if not Path(safe_name).suffix and file_record.file_type not in {"", "unknown"}:
            safe_name += f".{file_record.file_type.lstrip('.')}"
        target = original_dir / safe_name
        if target in used_targets:
            suffix = target.suffix
            target = target.with_name(
                f"{target.stem}-{sha256(file_record.url.encode('utf-8')).hexdigest()[:8]}{suffix}"
            )
        used_targets.add(target)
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
        except Exception as exc:  # noqa: BLE001 - isolate one bad attachment
            file_record.status = f"failed: {type(exc).__name__}"
            if part.exists():
                part.unlink()
    store.save_metadata(project)
    return project
