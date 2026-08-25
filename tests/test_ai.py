from documents.text import DocumentText
from extraction.ai import enrich_fields
from extraction.ai import AIRequestError
from extraction.fields import extract_fields


class Response:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "model": "kimi-k2.6",
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            "choices": [{"message": {"content": (
                '{"fields":{"winner":"测试供应商","field_tags":["林业遥感","森林资源监测"],'
                '"project_summary":"利用遥感开展森林资源监测",'
                '"forestry_remote_sensing":"是"},'
                '"missing_reasons":{"service_period":"原文未说明周期"}}'
            )}}],
        }


def test_ai_fallback_fills_missing_field_without_overwriting_rules():
    request = {}

    def post(*args, **kwargs):
        request.update(kwargs)
        return Response()

    result = extract_fields([DocumentText("a.txt", "txt", "text_extracted", pages=["采购项目"])])
    enriched = enrich_fields(
        [DocumentText("a.txt", "txt", "text_extracted", pages=["中标供应商：测试供应商"])],
        result,
        config={"ai_enabled": True, "api_key": "test", "ai_model": "test-model"},
        post=post,
    )
    assert "temperature" not in request["json"]
    assert enriched.fields["winner"] == "测试供应商"
    assert enriched.fields["field_tags"] == "林业遥感；森林资源监测"
    assert enriched.fields["project_summary"] == "利用遥感开展森林资源监测"
    assert enriched.fields["ai_total_tokens"] == "120"
    assert enriched.missing_reasons["service_period"] == "原文未说明周期"
    assert enriched.evidence[-1].method == "ai"


def test_ai_timeout_retries_and_returns_safe_diagnostic():
    calls = 0

    def post(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise __import__("requests").Timeout("read timed out")

    result = extract_fields([DocumentText("a.txt", "txt", "text_extracted", pages=["采购项目"])])
    try:
        enrich_fields(
            [DocumentText("a.txt", "txt", "text_extracted", pages=["采购项目"])],
            result,
            config={
                "ai_enabled": True,
                "api_key": "test",
                "ai_model": "test-model",
                "ai_timeout": 1,
                "ai_retries": 1,
                "ai_retry_delay": 0,
            },
            post=post,
        )
    except AIRequestError as exc:
        assert calls == 2
        assert "尝试2次" in str(exc)
        assert "test" not in str(exc)
    else:
        raise AssertionError("应在重试耗尽后抛出 AIRequestError")
