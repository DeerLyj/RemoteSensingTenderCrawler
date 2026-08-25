from pathlib import Path

from cli import _year_tasks
from common.config import TaskConfig, load_task
from domain.merge import merge_projects
from domain.models import Project, SourceRecord, stable_project_id
from storage.project_store import ProjectStore


ROOT = Path(__file__).resolve().parents[1]


def test_project_id_is_stable():
    args = {
        "province": "浙江",
        "project_name": "海洋遥感监测项目",
        "published_at": "2025-01-02",
    }
    assert stable_project_id(**args) == stable_project_id(**args)
    assert stable_project_id(**args).startswith("浙江-")


def test_placeholder_project_code_does_not_merge_unrelated_projects() -> None:
    common = {"province": "浙江", "published_at": "2025-11-01", "project_code": "1"}

    first = stable_project_id(project_name="遥感处理平台", **common)
    second = stable_project_id(project_name="遥感地质服务", **common)

    assert first != second


def test_task_config_loads():
    task = load_task(ROOT / "config" / "task.example.yaml")
    assert task.source_site == "zhejiang_gov_procurement"
    assert task.date_field == "publish_date"
    assert task.keyword_mode == "expanded"
    assert "遥感" in task.keywords
    assert task.manual_review is True


def test_year_tasks_split_date_range():
    task = TaskConfig.from_dict(
        {
            "source_site": "zhejiang_gov_procurement",
            "province": "浙江",
            "date_from": "2016-03-01",
            "date_to": "2018-02-28",
        }
    )

    windows = _year_tasks(task, True)

    assert [(item.date_from, item.date_to) for item in windows] == [
        ("2016-03-01", "2016-12-31"),
        ("2017-01-01", "2017-12-31"),
        ("2018-01-01", "2018-02-28"),
    ]


def test_project_store_writes_metadata(tmp_path):
    project = Project(
        project_id="ZJ-2025-test",
        project_name="测试项目",
        province="浙江",
        sources=[
            SourceRecord(
                site="zhejiang_gov_procurement",
                url="https://example.test/project",
                published_at="2025-01-02",
            )
        ],
    )
    metadata_path = ProjectStore(tmp_path).save_metadata(project)
    assert metadata_path.exists()
    assert metadata_path.parent.name == "ZJ-2025-test"


def test_merge_projects_keeps_distinct_sources():
    first = Project(
        project_id="ZJ-2025-same",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="site-a", url="https://a.example")],
    )
    second = Project(
        project_id="ZJ-2025-same",
        project_name="测试项目",
        province="浙江",
        sources=[SourceRecord(site="site-b", url="https://b.example")],
    )

    merged = merge_projects([first, second])

    assert len(merged) == 1
    assert {source.site for source in merged[0].sources} == {"site-a", "site-b"}
