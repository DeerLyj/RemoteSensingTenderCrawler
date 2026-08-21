"""Command line entry point for manual batch tasks."""

from __future__ import annotations

import argparse
from pathlib import Path

from .config import load_task
from .report import write_report
from .storage import ProjectStore
from .zhejiang import ZhejiangGovProcurementSpider


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="遥感领域政府招标项目采集系统")
    parser.add_argument(
        "--task", type=Path, default=Path("config/task.example.yaml"),
        help="任务配置文件路径",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只读取并显示任务配置，不访问网站或写入数据",
    )
    parser.add_argument(
        "--search", action="store_true",
        help="执行一次人工触发的站内关键词检索",
    )
    parser.add_argument(
        "--collect", action="store_true",
        help="检索后读取详情、归档项目并按任务配置下载附件",
    )
    parser.add_argument(
        "--keyword",
        help="站内检索关键词；与 --search 一起使用",
    )
    parser.add_argument(
        "--page-size", type=int, default=15,
        help="单页检索数量，默认 15",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    task = load_task(args.task)
    print(f"source_site: {task.source_site}")
    print(f"province: {task.province}")
    print(f"date: {task.date_from or '-'} -> {task.date_to or '-'} ({task.date_field})")
    print(f"keyword_mode: {task.keyword_mode}")
    print(f"cities: {', '.join(task.cities) if task.cities else '全部'}")
    print(f"manual_review: {task.manual_review}")
    if args.dry_run:
        print("dry-run: no network request and no data written")
        return 0
    if not args.search and not args.collect:
        return 0
    if not args.keyword:
        raise SystemExit("--search 必须同时提供 --keyword")
    if task.source_site != "zhejiang_gov_procurement":
        raise SystemExit(f"暂不支持站点: {task.source_site}")

    spider = ZhejiangGovProcurementSpider()
    results = spider.search(task, args.keyword, page_size=args.page_size)
    print(f"results: {len(results)}")
    for result in results:
        print(
            f"- {result.publish_date or '-'} | "
            f"{result.project_code or '-'} | {result.title} | {result.detail_url}"
        )
    if args.collect:
        store = ProjectStore(Path(task.output_path).parent / "projects")
        projects = []
        for result in results:
            project = spider.fetch_project(result)
            if task.download_attachments:
                store.download_files(project, session=spider.session)
            else:
                store.save_metadata(project)
            projects.append(project)
            print(f"saved: {store.project_dir(project)}")
        report_path = Path(task.output_path) / "tender_report.xlsx"
        write_report(projects, report_path, run_info={"keyword": args.keyword, "source_site": task.source_site})
        print(f"report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
