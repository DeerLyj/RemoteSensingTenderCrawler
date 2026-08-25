from __future__ import annotations

from typing import Any

from common.config import TaskConfig
from domain.models import FileRecord, Project, SourceRecord
from sources.zhejiang.client import ZhejiangProcurementClient
from sources.zhejiang.districts import resolve_district_codes
from sources.zhejiang.parser import parse_search_results, parse_project
from pipeline.collect import filter_search_results, search_candidates
from pipeline.collect import collect_projects
from storage.project_store import ProjectStore
from storage.downloader import download_project_files


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self.payload


class FakeSession:
    def __init__(self) -> None:
        self.post_payload: dict[str, Any] | None = None

    def post(self, url: str, *, json: dict[str, Any], timeout: float) -> FakeResponse:
        self.post_payload = json
        return FakeResponse(
            {
                "success": True,
                "result": {
                    "data": {
                        "total": 1,
                        "data": [
                            {
                                "articleId": "article-1",
                                "title": "<em>遥感</em>项目公告",
                                "projectName": "遥感项目",
                                "projectCode": "ZJ-001",
                                "districtName": "杭州市",
                                "publishDate": 1735689600000,
                            }
                        ],
                    }
                },
            }
        )

    def get(self, url: str, *, params: dict[str, Any], timeout: float) -> FakeResponse:
        return FakeResponse(
            {
                "success": True,
                "result": {
                    "data": {
                        "projectCode": "ZJ-001",
                        "projectName": "遥感项目",
                        "publishDate": 1735689600000,
                        "belongingName": "杭州市",
                        "attachmentVO": {
                            "attachments": [
                                {
                                    "name": "招标文件.pdf",
                                    "fileId": "1024FPA/example/a.pdf",
                                }
                            ]
                        },
                    }
                },
            }
        )


class DistrictSession:
    def get(self, url: str, *, params: dict[str, Any], timeout: float) -> FakeResponse:
        if str(params["pId"]) == "953":
            return FakeResponse(
                {
                    "success": True,
                    "result": [{"id": 954, "code": "330100", "name": "杭州市"}],
                }
            )
        return FakeResponse({"success": True, "result": []})


class DownloadResponse:
    def __enter__(self) -> "DownloadResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int) -> list[bytes]:
        return [b"sample-pdf"]


class DownloadSession:
    def get(self, url: str, *, stream: bool, timeout: float) -> DownloadResponse:
        return DownloadResponse()


class PagedSession:
    def __init__(self) -> None:
        self.pages: list[int] = []

    def post(self, url: str, *, json: dict[str, Any], timeout: float) -> FakeResponse:
        page_no = int(json["pageNo"])
        self.pages.append(page_no)
        start = (page_no - 1) * 2
        rows = [
            {
                "articleId": f"article-{index}",
                "title": f"遥感项目{index}",
                "projectName": f"遥感项目{index}",
                "publishDate": 1735689600000,
            }
            for index in range(start + 1, min(start + 3, 4))
        ]
        return FakeResponse({"success": True, "result": {"data": {"total": 3, "data": rows}}})


class DetailFailureSession(FakeSession):
    def get(self, url: str, *, params: dict[str, Any], timeout: float) -> FakeResponse:
        raise RuntimeError("detail unavailable")


def test_search_builds_site_payload_and_parses_result() -> None:
    session = FakeSession()
    client = ZhejiangProcurementClient(session=session)
    task = TaskConfig.from_dict(
        {
            "source_site": "zhejiang_gov_procurement",
            "province": "浙江",
            "date_from": "2025-01-01",
            "date_to": "2025-01-31",
            "districts": ["330100"],
        }
    )

    data = client.search(task, "遥感", ["330100"])
    results = parse_search_results(data, client.base_url)

    assert session.post_payload is not None
    assert session.post_payload["keyword"] == "遥感"
    assert session.post_payload["districtCode"] == ["330100"]
    assert session.post_payload["publishDateBegin"] == 1735660800000
    assert len(results) == 1
    assert results[0].title == "遥感项目公告"


def test_search_candidates_paginates_until_total() -> None:
    session = PagedSession()
    client = ZhejiangProcurementClient(session=session)
    task = TaskConfig.from_dict({"source_site": "zhejiang_gov_procurement", "province": "浙江"})

    results = search_candidates(task, "遥感", client, page_size=2)

    assert session.pages == [1, 2]
    assert [result.article_id for result in results] == ["article-1", "article-2", "article-3"]


def test_exclude_keywords_filters_title_and_project_name() -> None:
    results = parse_search_results(
        {
            "data": [
                {"articleId": "1", "title": "遥感项目", "projectName": "遥感项目"},
                {"articleId": "2", "title": "培训项目", "projectName": "培训项目"},
            ]
        },
        "https://example.test",
    )

    filtered = filter_search_results(results, ["培训"])

    assert [result.article_id for result in filtered] == ["1"]


def test_include_keywords_requires_title_or_project_name_match() -> None:
    results = parse_search_results(
        {
            "data": [
                {"articleId": "1", "title": "卫星遥感监测服务"},
                {"articleId": "2", "title": "生态环境调查", "projectName": "遥感影像解译"},
                {"articleId": "3", "title": "办公设备采购"},
            ]
        },
        "https://example.test",
    )

    filtered = filter_search_results(results, (), ("遥感", "InSAR"))

    assert [result.article_id for result in filtered] == ["1", "2"]


def test_collect_projects_keeps_candidate_when_detail_fails(tmp_path) -> None:
    result = parse_search_results(
        {"data": [{"articleId": "1", "title": "遥感项目", "projectName": "遥感项目"}]},
        "https://example.test",
    )[0]
    task = TaskConfig.from_dict(
        {
            "source_site": "zhejiang_gov_procurement",
            "province": "浙江",
            "download_attachments": False,
        }
    )

    projects = collect_projects(
        task,
        [result],
        ZhejiangProcurementClient(session=DetailFailureSession()),
        ProjectStore(tmp_path),
    )

    assert len(projects) == 1
    assert projects[0].project_name == "遥感项目"
    assert projects[0].sources[0].status == "failed: RuntimeError"


def test_detail_is_converted_to_project_with_attachment_metadata() -> None:
    client = ZhejiangProcurementClient(session=FakeSession())
    result = parse_search_results(
        client.search(
            TaskConfig.from_dict(
                {"source_site": "zhejiang_gov_procurement", "province": "浙江"}
            ),
            "遥感",
            [],
        ),
        client.base_url,
    )[0]

    project = parse_project(result, client.detail(result.article_id))

    assert project.project_code == "ZJ-001"
    assert project.sources[0].site == "zhejiang_gov_procurement"
    assert project.files[0].file_name == "招标文件.pdf"
    assert project.files[0].file_type == "pdf"
    assert project.files[0].url == (
        "https://zcy-gov-open-doc.oss-cn-north-2-gov-1.aliyuncs.com/1024FPA/example/a.pdf"
    )


def test_district_name_resolves_to_site_code() -> None:
    client = ZhejiangProcurementClient(session=DistrictSession())

    assert resolve_district_codes(client, ["杭州市"]) == ["330100"]


def test_store_downloads_file_and_records_hash(tmp_path) -> None:
    project = Project(
        project_id="ZJ-2025-demo",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="test", url="https://example.test")],
        files=[FileRecord(file_name="招标文件.pdf", url="https://files.test/a.pdf")],
    )

    stored = download_project_files(project, ProjectStore(tmp_path), session=DownloadSession())

    assert stored.files[0].status == "downloaded"
    assert stored.files[0].sha256
    assert (tmp_path / "浙江" / "unknown" / "ZJ-2025-demo" / "original" / "招标文件.pdf").exists()


def test_downloader_restores_extension_from_file_type(tmp_path) -> None:
    project = Project(
        project_id="ZJ-2025-no-suffix",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="test", url="https://example.test")],
        files=[FileRecord(file_name="中标附件", file_type="pdf", url="https://files.test/a.pdf")],
    )

    stored = download_project_files(project, ProjectStore(tmp_path), session=DownloadSession())

    assert stored.files[0].local_path == "original/中标附件.pdf"
    assert (tmp_path / "浙江" / "unknown" / "ZJ-2025-no-suffix" / "original" / "中标附件.pdf").exists()


def test_parse_results_do_not_collide_when_attachment_names_repeat(tmp_path) -> None:
    project = Project(
        project_id="ZJ-2025-duplicates",
        project_name="测试项目",
        province="浙江",
        files=[
            FileRecord(file_name="标项1", url="https://files.test/a.pdf", local_path="original/标项1.pdf"),
            FileRecord(file_name="标项1", url="https://files.test/b.pdf", local_path="original/标项1-abcd1234.pdf"),
        ],
    )
    store = ProjectStore(tmp_path)

    first = store.save_document_result(project, project.files[0], {"status": "text_extracted"})
    second = store.save_document_result(project, project.files[1], {"status": "text_extracted"})

    assert first != second
    assert first.exists() and second.exists()
