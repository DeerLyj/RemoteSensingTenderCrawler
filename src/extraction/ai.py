"""Optional OpenAI-compatible fallback for fields rules cannot resolve."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Callable

import requests

from documents.text import DocumentText
from extraction.fields import ExtractionResult, FieldEvidence


FIELD_NAMES = {
    "purchaser", "publisher", "winner", "procurement_method", "budget_amount", "maximum_limit",
    "final_amount", "final_amount_yuan", "service_period", "address", "opening_address", "purchaser_address", "winner_address",
    "delivery_location", "implementation_notes", "algorithm_requirement",
    "field_tags", "project_name", "project_code", "bid_deadline", "opening_date", "result_date",
    "project_summary", "forestry_remote_sensing", "city", "district", "score_summary_winner",
    "winner_rank", "winner_total_score", "winner_quote_amount", "winner_selection_method",
    "winner_confidence", "winner_conflict",
}

REQUIRED_OUTPUTS = {
    "project_name", "purchaser", "winner", "budget_amount", "final_amount",
    "service_period", "field_tags", "project_summary", "forestry_remote_sensing",
}


class AIRequestError(RuntimeError):
    """Safe diagnostic for an AI request without exposing credentials."""


def _content(documents: list[DocumentText], max_chars: int) -> str:
    blocks = []
    for document in documents:
        for page_no, page in enumerate(document.pages, start=1):
            if page.strip():
                blocks.append(f"[文件: {document.source_path}; 页: {page_no}]\n{page}")
    text = "\n\n".join(blocks)
    if len(text) <= max_chars:
        return text
    head = int(max_chars * 0.8)
    return text[:head] + "\n...[中间内容已截断]...\n" + text[-(max_chars - head):]


def _summary_source(documents: list[DocumentText]) -> str:
    candidates = [document for document in documents if document.file_type != "html"]
    if not candidates:
        return documents[0].source_path if documents else "ai://unknown"
    candidates.sort(
        key=lambda document: (
            not any(marker in document.source_path for marker in ("定稿", "招标", "采购", "项目")),
            document.source_path,
        )
    )
    return candidates[0].source_path


def _json_response(content: str) -> dict[str, Any]:
    content = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", content, flags=re.S | re.I)
    if fenced:
        content = fenced.group(1).strip()
    payload = json.loads(content)
    if not isinstance(payload, dict):
        raise ValueError("AI 响应不是 JSON 对象")
    return payload


def enrich_fields(
    documents: list[DocumentText],
    rule_result: ExtractionResult,
    *,
    project_name: str | None = None,
    project_code: str | None = None,
    config: dict[str, Any] | None = None,
    post: Callable[..., requests.Response] = requests.post,
) -> ExtractionResult:
    """Fill missing fields; existing rule values are kept unless ai_overwrite is true."""

    config = config or {}
    if not config.get("ai_enabled"):
        return rule_result
    api_key = config.get("api_key") or os.getenv(str(config.get("api_key_env", "MOONSHOT_API_KEY")))
    if not api_key:
        raise RuntimeError("AI 已启用，但未找到 API Key 环境变量")
    base_url = str(config.get("ai_base_url", "https://api.moonshot.cn/v1")).rstrip("/")
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    model = str(config.get("ai_model", "kimi-k2.6"))
    prompt = {
        "任务": (
            "从政府采购中标公告及附件文本中抽取字段并分类。只能使用原文，禁止猜测。"
            "同义字段可归并：发标单位/甲方/采购单位=purchaser；"
            "中标单位/乙方/投标单位=winner；中标金额/报价总价=final_amount；"
            "项目周期/完成期限/交付周期=service_period。"
        ),
        "项目名称": project_name,
        "项目编号": project_code,
        "已有规则结果": rule_result.fields,
        "字段": sorted(FIELD_NAMES),
        "原文": _content(documents, int(config.get("ai_max_chars", 60000))),
        "输出要求": {
            "fields": {
                "project_name": "项目名称或null",
                "purchaser": "采购单位或null",
                "winner": "中标单位或null",
                "budget_amount": "预算/发标金额或null",
                "final_amount": "中标/报价总价或null",
                "service_period": "项目周期或null",
                "field_tags": ["1至5个领域标签"],
                "project_summary": "项目目标和主要内容摘要",
                "forestry_remote_sensing": "是/否/不确定",
            },
            "evidence": {"字段名": "支持该值的原文短引"},
            "missing_reasons": {"缺失字段名": "原文不存在/内容冲突/无法确定等具体原因"},
        },
    }
    request_body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你是严谨的政府采购文档信息抽取器，只返回合法 JSON。"},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
    }
    thinking = str(config.get("ai_thinking", "")).strip()
    if thinking:
        request_body["thinking"] = {"type": thinking}
    timeout = float(config.get("ai_timeout", 180))
    retries = max(0, int(config.get("ai_retries", 1)))
    retry_delay = max(0.0, float(config.get("ai_retry_delay", 2)))
    response = None
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=request_body,
                timeout=timeout,
            )
            status = getattr(response, "status_code", None)
            if status in {408, 429} or (status is not None and status >= 500):
                response.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt >= retries:
                raise AIRequestError(
                    f"Kimi 请求超时或网络连接失败（尝试{attempt + 1}次，单次超时{timeout:g}秒）: {type(exc).__name__}"
                ) from exc
            time.sleep(retry_delay * (attempt + 1))
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            transient = status in {408, 429} or (status is not None and status >= 500)
            if transient and attempt < retries:
                last_error = exc
                time.sleep(retry_delay * (attempt + 1))
                continue
            detail = f"HTTP {status}" if status else type(exc).__name__
            raise AIRequestError(f"Kimi 请求失败: {detail}") from exc
    if response is None:
        raise AIRequestError(f"Kimi 未返回响应: {type(last_error).__name__ if last_error else 'unknown'}")
    response.raise_for_status()
    body = response.json()
    content = body["choices"][0]["message"]["content"]
    payload = _json_response(content)
    fields = payload.get("fields", payload)
    evidence = payload.get("evidence", {})
    missing_reasons = payload.get("missing_reasons", {})
    if not isinstance(fields, dict):
        raise ValueError("AI 响应缺少 fields 对象")
    overwrite = bool(config.get("ai_overwrite", False))
    for name, value in fields.items():
        if name not in FIELD_NAMES or value in (None, ""):
            continue
        value = "；".join(str(item).strip() for item in value if str(item).strip()) if isinstance(value, list) else str(value).strip()
        if not value or value in {"未找到", "未知", "null", "None"}:
            continue
        if (
            name in rule_result.fields
            and not overwrite
            and name not in {"field_tags", "project_summary", "forestry_remote_sensing"}
        ):
            continue
        rule_result.fields[name] = value
        rule_result.evidence.append(FieldEvidence(
            field_name=name,
            value=value,
            source_path=_summary_source(documents) if name == "project_summary" else "ai://" + model,
            page=None,
            matched_text=str(evidence.get(name, "AI 根据附件文本抽取"))[:500],
            method="ai",
            confidence="medium",
        ))
    score_winner = rule_result.fields.get("score_summary_winner")
    if score_winner and rule_result.fields.get("winner") != score_winner:
        rule_result.fields["winner"] = score_winner
        rule_result.fields["winner_conflict"] = "是"
        rule_result.evidence.append(FieldEvidence(
            field_name="winner",
            value=score_winner,
            source_path="score_summary",
            page=None,
            matched_text="评分表第一名覆盖 AI 冲突值",
            method="score_summary_override",
            confidence="high",
        ))
    if isinstance(missing_reasons, dict):
        for name, reason in missing_reasons.items():
            if name in REQUIRED_OUTPUTS and reason:
                rule_result.missing_reasons[name] = str(reason).strip()[:500]
    usage = body.get("usage") or {}
    rule_result.fields["ai_model"] = str(body.get("model") or model)
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens"):
        if usage.get(key) is not None:
            rule_result.fields[f"ai_{key}"] = str(usage[key])
    return rule_result
