from pathlib import Path

from remote_sensing_tender_crawler.config import load_task
from remote_sensing_tender_crawler.models import Project, SourceRecord, stable_project_id
from remote_sensing_tender_crawler.storage import ProjectStore


ROOT = Path(__file__).resolve().parents[1]


def test_project_id_is_stable():
    args = {
        "province": "浙江",
        "project_name": "海洋遥感监测项目",
        "published_at": "2025-01-02",
    }
    assert stable_project_id(**args) == stable_project_id(**args)
    assert stable_project_id(**args).startswith("浙江-")


def test_task_config_loads():
    task = load_task(ROOT / "config" / "task.example.yaml")
    assert task.source_site == "zhejiang_gov_procurement"
    assert task.date_field == "publish_date"
    assert task.keyword_mode == "expanded"
    assert task.manual_review is True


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
