from __future__ import annotations

from typing import Any

from remote_sensing_tender_crawler.config import TaskConfig
from remote_sensing_tender_crawler.models import FileRecord, Project, SourceRecord
from remote_sensing_tender_crawler.storage import ProjectStore
from remote_sensing_tender_crawler.zhejiang import ZhejiangGovProcurementSpider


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
                                    "fileId": "https://files.example/a.pdf",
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


def test_search_builds_site_payload_and_parses_result() -> None:
    session = FakeSession()
    spider = ZhejiangGovProcurementSpider(session=session)
    task = TaskConfig.from_dict(
        {
            "source_site": "zhejiang_gov_procurement",
            "province": "浙江",
            "date_from": "2025-01-01",
            "date_to": "2025-01-31",
            "districts": ["330100"],
        }
    )

    results = spider.search(task, "遥感")

    assert session.post_payload is not None
    assert session.post_payload["keyword"] == "遥感"
    assert session.post_payload["districtCode"] == ["330100"]
    assert session.post_payload["publishDateBegin"] == 1735660800000
    assert len(results) == 1
    assert results[0].title == "遥感项目公告"


def test_detail_is_converted_to_project_with_attachment_metadata() -> None:
    spider = ZhejiangGovProcurementSpider(session=FakeSession())
    result = spider.search(
        TaskConfig.from_dict(
            {"source_site": "zhejiang_gov_procurement", "province": "浙江"}
        ),
        "遥感",
    )[0]

    project = spider.fetch_project(result)

    assert project.project_code == "ZJ-001"
    assert project.sources[0].site == "zhejiang_gov_procurement"
    assert project.files[0].file_name == "招标文件.pdf"
    assert project.files[0].file_type == "pdf"


def test_district_name_resolves_to_site_code() -> None:
    spider = ZhejiangGovProcurementSpider(session=DistrictSession())

    assert spider.resolve_district_codes(["杭州市"]) == ["330100"]


def test_store_downloads_file_and_records_hash(tmp_path) -> None:
    project = Project(
        project_id="ZJ-2025-demo",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="test", url="https://example.test")],
        files=[FileRecord(file_name="招标文件.pdf", url="https://files.test/a.pdf")],
    )

    stored = ProjectStore(tmp_path).download_files(project, session=DownloadSession())

    assert stored.files[0].status == "downloaded"
    assert stored.files[0].sha256
    assert (tmp_path / "浙江" / "unknown" / "ZJ-2025-demo" / "original" / "招标文件.pdf").exists()
