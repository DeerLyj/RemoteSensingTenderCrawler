from __future__ import annotations

from typing import Any

from remote_sensing_tender_crawler.config import TaskConfig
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
