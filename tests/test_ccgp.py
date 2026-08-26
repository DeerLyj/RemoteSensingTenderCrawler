from common.config import TaskConfig
from cli import _search_ccgp_results
from functools import partial
import requests
from pipeline.collect import collect_projects
from storage.project_store import ProjectStore
from sources.ccgp.client import CCGPProcurementClient
from sources.ccgp.parser import (
    CCGPBlockedError,
    CCGPCaptchaError,
    CCGPUnknownPageError,
    parse_project,
    parse_search_results,
    result_total,
)
from sources.ccgp.tracer import trace_related_announcements


SEARCH_HTML = """
<ul class="vT-srch-result-list-bid">
  <li><a href="/cggg/dfgg/zbgg/202601/t20260128_26126404.htm">遥感监测项目中标公告</a>
  <span>2026年01月28日 14:34</span></li>
</ul>
"""


def test_ccgp_search_uses_ui_filters() -> None:
    class Response:
        url = "https://search.ccgp.gov.cn/bxsearch"
        text = SEARCH_HTML

        def raise_for_status(self):
            return None

    class Session:
        def __init__(self):
            self.headers = {}
            self.params = None

        def get(self, url, *, params, timeout):
            self.params = params
            return Response()

    session = Session()
    client = CCGPProcurementClient(session=session)
    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
        "date_from": "2025-08-24",
        "date_to": "2026-08-24",
        "cities": ["杭州市"],
        "bid_type": 1,
        "search_scope": "fulltext",
    })
    results = parse_search_results(client.search(task, "遥感"), client.base_url)
    assert session.params["bidType"] == 1
    assert session.params["searchtype"] == "2"
    assert session.params["displayZone"] == "杭州市"
    assert session.params["zoneId"] == ""
    assert session.params["start_time"] == "2025:08:24"
    assert results[0].title == "遥感监测项目中标公告"
    assert results[0].publish_date == "2026-01-28"


def test_ccgp_search_maps_zhejiang_to_zone_id() -> None:
    class Response:
        url = "https://search.ccgp.gov.cn/bxsearch"
        text = SEARCH_HTML

        def raise_for_status(self):
            return None

    class Session:
        def __init__(self):
            self.headers = {}
            self.params = None

        def get(self, url, *, params, timeout):
            self.params = params
            return Response()

    session = Session()
    client = CCGPProcurementClient(session=session)
    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
    })

    client.search(task, "遥感")

    assert session.params["displayZone"] == "浙江"
    assert session.params["zoneId"] == "33"


def test_ccgp_detail_extracts_common_attachments() -> None:
    result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]
    project = parse_project(result, {"html": """
      <div>采购项目名称：卫星遥感监测</div>
      <div>项目编号：ZJ-001</div>
      <div>采购单位：浙江省自然资源厅</div>
      <div>行政区域：浙江省</div>
      <a href="/download/a.pdf">附件1：中标公告.pdf</a>
      <a href="/download/b.docx">附件2：招标文件.docx</a>
    """}, province="浙江")
    assert project.project_name == "卫星遥感监测"
    assert project.project_code == "ZJ-001"
    assert project.province == "浙江"
    assert project.extracted_fields["region_status"] == "confirmed"
    assert "采购项目名称" in project.announcement_text
    assert project.files[0].file_type == "pdf"
    assert project.files[1].file_type == "docx"


def test_ccgp_detail_extracts_purchaser_location_and_publisher() -> None:
    result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]
    project = parse_project(result, {"html": """
      <div>采购项目名称：余杭航空监测</div>
      <div>项目编号：ZJ-002</div>
      <div>采购单位：杭州市余杭区综合行政执法局</div>
      <div>采购单位地址：杭州市余杭区五常街道西坝路51号浙财科创中心C座</div>
      <div>行政区域：浙江省</div>
    """}, province="浙江")

    assert project.extracted_fields["publisher"] == "杭州市余杭区综合行政执法局"
    assert project.extracted_fields["purchaser_address"] == "杭州市余杭区五常街道西坝路51号浙财科创中心C座"
    assert project.extracted_fields["city"] == "杭州市"
    assert project.extracted_fields["district"] == "余杭区"
    assert project.city == "杭州市"
    assert project.district == "余杭区"


def test_ccgp_region_infers_zhejiang_from_haishu_district() -> None:
    result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]
    project = parse_project(result, {"html": """
      <div>项目名称：海曙区耕地保护服务</div>
      <div>项目编号：2025NBHSWT576</div>
      <div>采购单位：宁波市自然资源和规划局海曙分局</div>
      <div>行政区域：海曙区</div>
    """}, province="浙江")

    assert project.extracted_fields["region_status"] == "confirmed"
    assert project.extracted_fields["city"] == "宁波市"
    assert project.extracted_fields["district"] == "海曙区"
    assert project.province == "浙江"


def test_ccgp_trace_merges_public_tender_attachments() -> None:
    base_result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]
    project = parse_project(base_result, {"html": """
      <div>项目名称：海曙区耕地保护服务</div>
      <div>项目编号：2025NBHSWT576</div>
      <div>采购单位：宁波市自然资源和规划局海曙分局</div>
      <div>行政区域：海曙区</div>
    """}, province="浙江")
    tender_html = """
      <ul class="vT-srch-result-list-bid">
        <li><a href="/cggg/dfgg/gkzb/202512/t20251211_25909386.htm">海曙区耕地保护服务公开招标公告</a><span>2025年12月11日</span></li>
      </ul><div>共找到1条内容</div>
    """

    class Client:
        base_url = "https://search.ccgp.gov.cn/bxsearch"

        def __init__(self):
            self.search_calls = []

        def search(self, task, keyword, *, page_no, page_size):
            self.search_calls.append(
                (task.extra["bid_type"], keyword, task.date_from, task.date_to)
            )
            return {"html": tender_html}

        def detail(self, article_id):
            return {"html": """
              <div>项目名称：海曙区耕地保护服务</div>
              <div>项目编号：2025NBHSWT576</div>
              <div>采购单位：宁波市自然资源和规划局海曙分局</div>
              <div>行政区域：海曙区</div>
              <a href="/download/tender.docx">招标文件.docx</a>
            """}

    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
        "date_from": "2025-01-01",
        "date_to": "2026-08-25",
        "trace_related": True,
        "trace_bid_types": [1],
    })
    client = Client()
    trace_related_announcements(project, client, task)

    assert any(source.page_type == "public_tender" for source in project.sources)
    assert any(file.url.endswith("tender.docx") for file in project.files)
    assert {(call[2], call[3]) for call in client.search_calls} == {
        ("2025-01-01", "2025-12-31"),
        ("2026-01-01", "2026-08-25"),
    }


def test_ccgp_trace_stops_after_rate_limit_and_skips_later_projects() -> None:
    base_result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]

    class Client:
        base_url = "https://search.ccgp.gov.cn/bxsearch"

        def search(self, task, keyword, *, page_no, page_size):
            raise CCGPBlockedError("访问过于频繁", page_type="blocked")

    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
        "trace_related": True,
        "trace_bid_types": [1],
    })
    client = Client()
    first = parse_project(base_result, {"html": "<div>行政区域：浙江省</div>"}, province="浙江")
    second = parse_project(base_result, {"html": "<div>行政区域：浙江省</div>"}, province="浙江")

    trace_related_announcements(first, client, task)
    trace_related_announcements(second, client, task)

    assert first.extracted_fields["trace_status"] == "blocked"
    assert second.extracted_fields["trace_status"] == "skipped_after_blocked"


def test_ccgp_block_page_is_not_silently_returned_as_empty() -> None:
    html = "<html><title>频繁访问</title><body>访问过于频繁，请稍后再试</body></html>"
    try:
        parse_search_results({"html": html}, "https://search.ccgp.gov.cn")
    except CCGPBlockedError as exc:
        assert "降低请求频率" in str(exc)
    else:
        raise AssertionError("限流页面必须抛出 CCGPBlockedError")


def test_ccgp_captcha_and_unknown_pages_are_identified() -> None:
    for html, error in (
        ("<html><body>安全验证：请输入验证码</body></html>", CCGPCaptchaError),
        ("<html><title>其他页面</title><body>暂时无法显示</body></html>", CCGPUnknownPageError),
    ):
        try:
            parse_search_results({"html": html}, "https://search.ccgp.gov.cn")
        except error:
            pass
        else:
            raise AssertionError(f"页面必须抛出 {error.__name__}")


def test_ccgp_empty_page_is_a_valid_empty_result() -> None:
    html = '<ul class="vT-srch-result-list-bid"></ul><div>暂无数据</div>'
    assert parse_search_results({"html": html}, "https://search.ccgp.gov.cn") == []


def test_ccgp_normal_page_wins_over_hidden_captcha_markup() -> None:
    html = SEARCH_HTML + """
      <div hidden>验证码</div>
      <script>var label = '验证码';</script>
      <style>.captcha { display: none; }</style>
    """
    results = parse_search_results({"html": html}, "https://search.ccgp.gov.cn")
    assert len(results) == 1


def test_ccgp_pagination_uses_next_link_not_assumed_page_size() -> None:
    first_page = SEARCH_HTML + '<a href="?page_index=2">下一页</a>'
    second_page = '<ul class="vT-srch-result-list-bid"></ul><div>暂无数据</div>'

    class Client:
        base_url = "https://search.ccgp.gov.cn/bxsearch"

        def __init__(self):
            self.pages = []

        def search(self, task, keyword, *, page_no, page_size):
            self.pages.append(page_no)
            return {"html": first_page if page_no == 1 else second_page}

    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
    })
    client = Client()
    results = _search_ccgp_results(task, ("遥感",), client, 15)
    assert client.pages == [1, 2]
    assert len(results) == 1


def test_ccgp_pagination_uses_displayed_total_when_next_link_markup_changes() -> None:
    pages = {
        1: SEARCH_HTML + "<div>共找到2条内容</div>",
        2: SEARCH_HTML.replace("26126404", "26126405").replace("遥感监测", "林地监测")
        + "<div>共找到2条内容</div>",
    }

    class Client:
        base_url = "https://search.ccgp.gov.cn/bxsearch"

        def __init__(self):
            self.pages = []

        def search(self, task, keyword, *, page_no, page_size):
            self.pages.append(page_no)
            return {"html": pages[page_no]}

    task = TaskConfig.from_dict({"source_site": "ccgp_gov_procurement", "province": "浙江"})
    client = Client()

    results = _search_ccgp_results(task, ("监测",), client, 15)

    assert client.pages == [1, 2]
    assert len(results) == 2
    assert result_total({"html": pages[1]}) == 2


def test_ccgp_utf8_detail_is_not_kept_as_mojibake() -> None:
    expected = "<title>浙江省林业遥感中标公告</title>"

    class Response:
        content = expected.encode("utf-8")
        text = content.decode("latin1")
        encoding = "ISO-8859-1"
        apparent_encoding = "utf-8"

    assert CCGPProcurementClient._response_text(Response()) == expected


def test_ccgp_rejects_search_window_over_366_days() -> None:
    class Session:
        def __init__(self):
            self.headers = {}

    client = CCGPProcurementClient(session=Session())
    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
        "date_from": "2024-01-01",
        "date_to": "2026-01-01",
    })

    try:
        client.search(task, "林业")
    except ValueError as exc:
        assert "366 天" in str(exc)
    else:
        raise AssertionError("超过 366 天的 CCGP 查询必须被拒绝")


def test_ccgp_detail_marks_region_mismatch() -> None:
    result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]
    project = parse_project(
        result,
        {"html": "<div>行政区域：山东省</div>"},
        province="浙江",
    )

    assert project.province == "山东"
    assert project.extracted_fields["region_status"] == "mismatch"


def test_ccgp_strict_region_keeps_mismatch_but_skips_attachment_download(tmp_path) -> None:
    result = parse_search_results({"html": SEARCH_HTML}, "https://search.ccgp.gov.cn")[0]

    class Client:
        session = object()

        def detail(self, article_id):
            return {"html": """
              <div>项目名称：森林遥感监测</div>
              <div>采购人：山东省自然资源厅</div>
              <div>行政区域：山东省</div>
              <a href="/download/result.pdf">附件：结果.pdf</a>
            """}

    task = TaskConfig.from_dict({
        "source_site": "ccgp_gov_procurement",
        "province": "浙江",
        "strict_region": True,
        "download_attachments": True,
    })

    projects = collect_projects(
        task,
        [result],
        Client(),
        ProjectStore(tmp_path),
        project_parser=partial(parse_project, province="浙江"),
    )

    assert projects[0].province == "山东"
    assert projects[0].review_status == "region_mismatch"
    assert projects[0].files[0].status == "discovered"
    assert projects[0].extracted_fields["purchaser"] == "山东省自然资源厅"
    assert "未进入附件识别" in projects[0].missing_reasons["winner"]


def test_ccgp_client_sets_headers_and_applies_delay_between_requests() -> None:
    sleeps = []

    class Response:
        url = "https://search.ccgp.gov.cn/bxsearch"
        text = SEARCH_HTML
        status_code = 200

        def raise_for_status(self):
            return None

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, *, params, timeout):
            return Response()

    client = CCGPProcurementClient(
        session=Session(),
        request_delay=4,
        sleep=lambda seconds: sleeps.append(seconds),
    )
    task = TaskConfig.from_dict({"source_site": "ccgp_gov_procurement", "province": "浙江"})
    client.search(task, "遥感")
    client.search(task, "卫片")
    assert "Accept" in client.session.headers
    assert client.session.headers["Accept-Language"].startswith("zh-CN")
    assert sleeps and sleeps[-1] > 0


def test_ccgp_homepage_preflight_network_error_does_not_mask_search() -> None:
    class Response:
        url = "https://search.ccgp.gov.cn/bxsearch"
        text = SEARCH_HTML
        status_code = 200

        def raise_for_status(self):
            return None

    class Session:
        def __init__(self):
            self.headers = {}
            self.calls = 0

        def get(self, url, *, params, timeout):
            self.calls += 1
            if self.calls == 1:
                raise requests.ConnectionError("homepage unavailable")
            return Response()

    client = CCGPProcurementClient(session=Session())
    task = TaskConfig.from_dict({"source_site": "ccgp_gov_procurement", "province": "浙江"})

    assert client.search(task, "林业")["page_type"] == "normal"
