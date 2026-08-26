"""Re-run field extraction and rebuild a report from already downloaded files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from documents.text import DocumentText
from domain.models import FileRecord, Project, SourceRecord
from extraction.fields import extract_fields
from reports.excel import write_report
from storage.project_store import ProjectStore


def _load_project(path: Path) -> Project:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Project(
        project_id=data["project_id"],
        project_name=data["project_name"],
        province=data["province"],
        project_code=data.get("project_code"),
        city=data.get("city"),
        district=data.get("district"),
        sources=[SourceRecord(**item) for item in data.get("sources", [])],
        files=[FileRecord(**item) for item in data.get("files", [])],
        review_status=data.get("review_status", "candidate"),
    )


def _load_documents(project: Project, project_dir: Path) -> list[DocumentText]:
    documents = []
    for file_record in project.files:
        if not file_record.parsed_path:
            continue
        parsed_path = project_dir / file_record.parsed_path
        if not parsed_path.exists():
            continue
        data = json.loads(parsed_path.read_text(encoding="utf-8"))
        documents.append(
            DocumentText(
                source_path=data.get("source_path") or str(parsed_path),
                file_type=data.get("file_type") or file_record.file_type,
                status=data.get("status") or "unknown",
                method=data.get("method"),
                pages=data.get("pages") or [],
                error=data.get("error"),
            )
        )
    return documents


def reprocess(root: Path, report_path: Path) -> list[Project]:
    store = ProjectStore(root)
    projects = []
    for metadata_path in sorted(root.rglob("metadata.json")):
        project = _load_project(metadata_path)
        documents = _load_documents(project, metadata_path.parent)
        extracted = extract_fields(
            documents,
            project_name=project.project_name,
            project_code=project.project_code,
            published_at=project.sources[0].published_at if project.sources else None,
        )
        project.extracted_fields = extracted.fields
        project.field_evidence = [item.to_dict() for item in extracted.evidence]
        project.refresh_quality()
        store.save_metadata(project)
        projects.append(project)
    write_report(
        projects,
        report_path,
        run_info={
            "source_site": "zhejiang_gov_procurement",
            "keyword": "遥感, 卫片, InSAR, 卫星影像, 航空摄影, 正射影像",
            "projects_count": len(projects),
            "documents_count": sum(len(project.files) for project in projects),
            "ocr_enabled": False,
            "mode": "local_reprocess",
        },
    )
    return projects


def main() -> int:
    parser = argparse.ArgumentParser(description="基于本地附件重新识别字段并生成汇总表")
    parser.add_argument("--root", type=Path, required=True, help="项目归档根目录")
    parser.add_argument("--report", type=Path, required=True, help="输出 Excel 路径")
    args = parser.parse_args()
    projects = reprocess(args.root, args.report)
    print(f"projects: {len(projects)}")
    print(f"report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
