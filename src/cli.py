"""Command line entry point for manual batch tasks."""

from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import date
from functools import partial
import os
from pathlib import Path
import sys

import requests

from common.config import load_task
from pipeline.collect import collect_projects, filter_search_results, search_candidates
from sources.zhejiang.client import ZhejiangProcurementClient
from sources.zhejiang.parser import parse_project
from storage.project_store import ProjectStore
from reports.excel import write_report
from sources.ccgp.client import CCGPProcurementClient
from sources.ccgp.parser import CCGPPageError, has_next_page, result_total
from sources.ccgp.parser import parse_project as parse_ccgp_project
from sources.ccgp.parser import parse_search_results as parse_ccgp_search_results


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
        help="站内检索关键词；不传时使用任务配置中的关键词",
    )
    parser.add_argument(
        "--page-size", type=int, default=15,
        help="浙江接口的单页数量；CCGP 使用网站固定分页，仅作为兼容参数，默认 15",
    )
    parser.add_argument(
        "--delay", type=float,
        help="CCGP 请求间隔秒数；不传时读取任务配置 request_delay，默认 4 秒",
    )
    parser.add_argument(
        "--debug", action="store_true",
        help="输出 CCGP 请求 URL、状态码、响应长度、标题和页面类型",
    )
    parser.add_argument(
        "--summary-only", action="store_true",
        help="只输出结果数量；避免大量标题触发终端编码或输出过载",
    )
    parser.add_argument(
        "--split-by-year", action="store_true",
        help="按任务日期范围逐年检索，适合多年历史数据",
    )
    parser.add_argument(
        "--candidate-report", type=Path,
        help="将检索候选项目先输出为 Excel，不下载附件",
    )
    parser.add_argument(
        "--limit", type=int,
        help="限制本次进入详情/下载阶段的项目数；不传表示不限制",
    )
    parser.add_argument(
        "--max-pages", type=int,
        help="限制每个关键词、每个时间窗口的搜索页数，适合小样本测试",
    )
    return parser


def _year_tasks(task, split_by_year: bool):
    if not split_by_year or not task.date_from or not task.date_to:
        return [task]
    start = date.fromisoformat(task.date_from)
    end = date.fromisoformat(task.date_to)
    if start > end:
        raise SystemExit("任务 date_from 不能晚于 date_to")
    return [
        replace(
            task,
            date_from=max(start, date(year, 1, 1)).isoformat(),
            date_to=min(end, date(year, 12, 31)).isoformat(),
        )
        for year in range(start.year, end.year + 1)
    ]


def _search_results(task, keywords, client, page_size):
    all_results = [
        result
        for keyword in keywords
        for result in search_candidates(task, keyword, client, page_size=page_size)
    ]
    include_keywords = keywords if task.extra.get("title_only") else ()
    results = filter_search_results(all_results, task.exclude_keywords, include_keywords)
    return list({result.article_id: result for result in results}.values())


def _search_ccgp_results(task, keywords, client, page_size):
    all_results = []
    for keyword in keywords:
        page_no = 1
        keyword_ids: set[str] = set()
        while True:
            data = client.search(task, keyword, page_no=page_no, page_size=page_size)
            page_results = parse_ccgp_search_results(data, client.base_url)
            all_results.extend(page_results)
            new_ids = {result.article_id for result in page_results} - keyword_ids
            keyword_ids.update(new_ids)
            total = result_total(data)
            if (
                not page_results
                or not new_ids
                or (total is not None and len(keyword_ids) >= total)
                or (total is None and not has_next_page(data))
                or page_no >= int(task.extra.get("max_pages", 1000))
            ):
                break
            page_no += 1
    include_keywords = keywords if task.extra.get("title_only") else ()
    results = filter_search_results(all_results, task.exclude_keywords, include_keywords)
    return list({result.article_id: result for result in results}.values())


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    task = load_task(args.task)
    print(f"source_site: {task.source_site}")
    print(f"province: {task.province}")
    print(f"date: {task.date_from or '-'} -> {task.date_to or '-'} ({task.date_field})")
    print(f"keyword_mode: {task.keyword_mode}")
    print(f"keywords: {', '.join(task.keywords) if task.keywords else '-'}")
    print(
        f"exclude_keywords: {', '.join(task.exclude_keywords) if task.exclude_keywords else '-'}"
    )
    print(f"cities: {', '.join(task.cities) if task.cities else '全部'}")
    print(f"manual_review: {task.manual_review}")
    if args.dry_run:
        print("dry-run: no network request and no data written")
        return 0
    if not args.search and not args.collect:
        return 0
    keywords = (args.keyword,) if args.keyword else task.keywords
    if not keywords:
        raise SystemExit("未提供 --keyword，且任务配置没有可用 keywords")
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit 必须大于 0")
    if args.max_pages is not None:
        if args.max_pages < 1:
            raise SystemExit("--max-pages 必须大于 0")
        task.extra["max_pages"] = args.max_pages
    if args.page_size < 1:
        raise SystemExit("--page-size 必须大于 0")
    if args.collect and task.extra.get("ai_enabled"):
        api_key_env = str(task.extra.get("api_key_env", "MOONSHOT_API_KEY"))
        if not task.extra.get("api_key") and not os.getenv(api_key_env):
            raise SystemExit(
                f"Kimi 已启用，但未设置 {api_key_env}。"
                "请设置环境变量，或在任务配置中将 ai_enabled 改为 false。"
            )
    results = []
    if task.source_site == "zhejiang_gov_procurement":
        client = ZhejiangProcurementClient()
        search_fn = _search_results
        project_parser = None
    elif task.source_site == "ccgp_gov_procurement":
        request_delay = args.delay if args.delay is not None else task.extra.get("request_delay", 4)
        if float(request_delay) < 0:
            raise SystemExit("--delay/request_delay 不能小于 0")
        client = CCGPProcurementClient(
            request_delay=float(request_delay),
            debug=args.debug or bool(task.extra.get("debug", False)),
        )
        search_fn = _search_ccgp_results
        project_parser = partial(parse_ccgp_project, province=task.province)
    else:
        raise SystemExit(f"暂不支持站点: {task.source_site}")
    for window_task in _year_tasks(task, args.split_by_year):
        try:
            window_results = search_fn(window_task, keywords, client, args.page_size)
        except (CCGPPageError, requests.RequestException, ValueError) as exc:
            print(f"CCGP 搜索失败: {exc}", file=sys.stderr)
            return 2
        results.extend(window_results)
        results = list({result.article_id: result for result in results}.values())
        if args.split_by_year:
            print(
                f"window: {window_task.date_from or '-'} -> {window_task.date_to or '-'}; "
                f"results: {len(window_results)}; accumulated: {len(results)}"
            )
    print(f"results: {len(results)}")
    if args.limit is not None:
        results = results[:args.limit]
        print(f"limited_results: {len(results)}")
    if not args.summary_only:
        for result in results:
            print(
                f"- {result.publish_date or '-'} | "
                f"{result.project_code or '-'} | {result.title} | {result.detail_url}"
            )
    if args.candidate_report:
        candidate_projects = [
            (project_parser or parse_project)(result) for result in results
        ]
        write_report(
            candidate_projects,
            args.candidate_report,
            run_info={
                "source_site": task.source_site,
                "date_from": task.date_from,
                "date_to": task.date_to,
                "keywords": ", ".join(keywords),
                "projects_count": len(candidate_projects),
                "mode": "candidate_index",
            },
        )
        print(f"candidate_report: {args.candidate_report}")
    if args.collect:
        store = ProjectStore(Path(task.output_path).parent / "projects")
        projects = collect_projects(
            task,
            results,
            client,
            store,
            report_path=Path(task.output_path) / "tender_report.xlsx",
            keyword=args.keyword,
            keywords=keywords,
            project_parser=project_parser or parse_project,
        )
        if not args.summary_only:
            for project in projects:
                print(f"saved: {store.project_dir(project)}")
        region_counts: dict[str, int] = {}
        for project in projects:
            status = project.extracted_fields.get("region_status", "unknown")
            region_counts[status] = region_counts.get(status, 0) + 1
        downloaded = sum(
            file.status == "downloaded" for project in projects for file in project.files
        )
        parsed = sum(
            file.parse_status in {"text_extracted", "ocr_extracted"}
            for project in projects for file in project.files
        )
        trace_statuses: dict[str, int] = {}
        for project in projects:
            status = project.extracted_fields.get("trace_status", "completed_or_not_needed")
            trace_statuses[status] = trace_statuses.get(status, 0) + 1
        print(
            "benchmark: "
            f"regions={region_counts}; attachments_downloaded={downloaded}; "
            f"attachments_parsed={parsed}; trace_statuses={trace_statuses}"
        )
        print(f"report: {Path(task.output_path) / 'tender_report.xlsx'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
