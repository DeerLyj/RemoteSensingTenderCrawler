from openpyxl import load_workbook

from remote_sensing_tender_crawler.domain.models import Project, SourceRecord
from remote_sensing_tender_crawler.reports.excel import write_report


def test_report_contains_main_and_auxiliary_sheets(tmp_path) -> None:
    project = Project(
        project_id="ZJ-2025-demo",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="test", url="https://example.test")],
    )
    path = write_report(
        [project],
        tmp_path / "report.xlsx",
        run_info={"keyword": "遥感"},
        keyword_hits=[{"project_id": project.project_id, "keyword": "遥感"}],
    )

    workbook = load_workbook(path, read_only=True)

    assert "项目基本信息" in workbook.sheetnames
    assert "关键词命中" in workbook.sheetnames
    assert "采集运行" in workbook.sheetnames
    assert workbook["项目基本信息"]["B2"].value == "测试项目"
