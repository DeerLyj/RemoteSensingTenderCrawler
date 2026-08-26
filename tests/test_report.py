from openpyxl import load_workbook

from domain.models import FileRecord, Project, SourceRecord
from reports.excel import write_report


def test_report_is_one_chinese_summary_sheet(tmp_path) -> None:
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

    assert workbook.sheetnames == ["项目汇总"]
    headers = [cell.value for cell in workbook["项目汇总"][1]]
    assert "项目名称" in headers
    assert "招标单位/甲方" in headers
    assert "甲方地址" in headers
    assert "乙方地址" in headers
    assert "缺失核心字段" in headers
    assert "未找到原因" in headers
    assert "地区核验状态" in headers
    assert "项目内容摘要" in headers
    assert "摘要原文件" in headers
    assert "交付成果" not in headers
    assert "本地原文件路径" in headers
    assert "开标地址" in headers
    assert "采购方式" not in headers
    assert all(not any(char.isascii() and char.isalpha() for char in str(header)) for header in headers)
    assert workbook["项目汇总"][1][1].value == "项目名称"
    assert workbook["项目汇总"][2][1].value == "测试项目"


def test_report_links_summary_source_as_relative_path(tmp_path) -> None:
    projects_root = tmp_path / "projects"
    original = projects_root / "浙江" / "2025" / "ZJ-2025-demo" / "original" / "定稿.docx"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"demo")
    project = Project(
        project_id="ZJ-2025-demo",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="test", url="https://example.test", published_at="2025-01-01")],
        files=[FileRecord(file_name="定稿.docx", url="https://example.test/file", file_type="docx", local_path="original/定稿.docx", status="downloaded")],
        extracted_fields={"project_summary": "摘要内容"},
        field_evidence=[{"field_name": "project_summary", "source_path": str(original)}],
    )
    path = write_report([project], tmp_path / "reports" / "report.xlsx", run_info={"projects_root": str(projects_root)})
    workbook = load_workbook(path, read_only=False)
    sheet = workbook["项目汇总"]
    headers = [cell.value for cell in sheet[1]]
    column = headers.index("摘要原文件") + 1
    cell = sheet.cell(row=2, column=column)

    assert cell.value == "../projects/浙江/2025/ZJ-2025-demo/original/定稿.docx"
    assert cell.hyperlink.target == cell.value
