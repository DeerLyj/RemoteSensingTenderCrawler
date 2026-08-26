"""Small, auditable rules for extracting common procurement fields."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Iterable

from documents.text import DocumentText


@dataclass
class FieldEvidence:
    field_name: str
    value: str
    source_path: str
    page: int | None
    matched_text: str
    method: str = "rule"
    confidence: str = "high"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExtractionResult:
    fields: dict[str, str] = field(default_factory=dict)
    evidence: list[FieldEvidence] = field(default_factory=list)
    missing_reasons: dict[str, str] = field(default_factory=dict)


_LABELS: dict[str, tuple[str, ...]] = {
    "purchaser": ("采购单位", "采购人", "买方"),
    "agency": ("代理机构名称", "采购代理机构名称", "代理机构"),
    "procurement_method": ("采购方式",),
    "budget_amount": ("预算金额", "采购预算", "项目预算"),
    "maximum_limit": ("最高限价", "最高限额"),
    "winner": (
        "中标（成交）人名称", "中标（成交）人", "中标供应商名称", "中标供应商",
        "中标人名称", "成交人名称", "中标单位", "成交供应商",
    ),
    "final_amount": (
        "总中标金额", "中标（成交）金额", "中标金额", "成交金额", "合同成交金额",
        "成交人金额", "合同价款", "总价合计", "项目总价", "总项目款", "合同金额", "项目款",
    ),
}

_SERVICE_PERIOD_LABELS = (
    "服务期限",
    "服务期",
    "合同期限",
    "合同履行期限",
    "合同履行期间",
    "项目工期",
    "项目实施时间",
    "有效期限",
)

_DELIVERY_LOCATION_LABELS = ("履行地点", "项目地点", "服务地点", "实施地点", "签订地点")
_OPENING_ADDRESS_LABELS = ("开标地点", "开标地址")

_PROCUREMENT_METHODS = (
    "竞争性磋商",
    "竞争性谈判",
    "单一来源采购",
    "公开招标",
    "邀请招标",
    "询价采购",
    "框架协议采购",
    "电子卖场",
    "自行采购",
)

_FIELD_TAGS: dict[str, tuple[str, ...]] = {
    "卫星遥感": ("卫星遥感", "卫星数据", "遥感影像", "遥感数据"),
    "海洋遥感": ("海洋", "近岸海域", "赤潮", "海岸带"),
    "生态环境": ("生态环境", "生态监测", "环境监管", "生态预警"),
    "水环境遥感": ("河湖", "水质", "黑臭水体", "水体遥感"),
    "自然资源与国土": ("自然资源", "国土", "耕地", "卫片", "执法图斑"),
    "地质灾害遥感": ("地质灾害", "InSAR", "L-SAR", "形变区域"),
    "变化监测": ("变化监测", "变化检测", "动态提取"),
    "智能解译": ("智能解译", "AI", "算法", "目标识别"),
}

_PLACEHOLDER_VALUES = {
    "地址", "备注", "名称", "单位名称", "采购人", "供应商", "甲方", "乙方",
    "联系人", "联系电话", "法定代表人", "项目负责人", "日期", "年月日", "支付", "邮编",
    "使用方", "承揽方", "委托方", "发包方",
}

_PARTY_PLACEHOLDERS = _PLACEHOLDER_VALUES | {"招标人", "投标人", "中标人", "成交人"}


def _clean_value(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" ：:;；,，。“”\"'\t")


def _normalize_for_match(text: str) -> str:
    text = text.replace("\u3000", " ")
    return re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", text)


def _is_party_candidate(value: str) -> bool:
    plain = _clean_value(value).strip("（）()【】[]_")
    if plain in _PARTY_PLACEHOLDERS:
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z0-9]", plain))


def _is_amount_candidate(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return bool(digits) and any(character != "0" for character in digits)


def _amount_yuan_value(value: str) -> str | None:
    match = re.search(r"(?P<number>\d[\d,._ ]*)\s*(?P<unit>万元|万|元)", value)
    if not match:
        return None
    number = match.group("number").replace(",", "").replace(" ", "")
    if number.count(".") > 1:
        return None
    try:
        amount = Decimal(number)
    except InvalidOperation:
        return None
    if match.group("unit") in {"万元", "万"}:
        amount *= Decimal("10000")
    if amount != amount.to_integral_value():
        return f"{amount.normalize()}元"
    return f"{int(amount)}元"


def _document_priority(document: DocumentText) -> int:
    """Prefer the official result, then score summary, before generic attachments."""

    text = document.text
    source = document.source_path
    if document.file_type == "html" or any(
        marker in text for marker in ("中标（成交）信息", "中标供应商名称", "中标结果")
    ):
        return 0
    if "得分汇总表" in text or "得分汇总表" in source:
        return 1
    if "开标记录" in text or "开标记录" in source:
        return 2
    if any(marker in text for marker in ("符合性审查", "资格审查", "评审专家抽取")):
        return 3
    return 4


def _score_summary_value(text: str) -> dict[str, str] | None:
    """Recover one winner row from a flattened score-summary PDF."""

    if "得分汇总表" not in text or "是否推荐成交" not in text:
        return None
    lines = [_clean_value(line) for line in _normalize_for_match(text).splitlines()]
    lines = [line for line in lines if line]
    try:
        header = next(index for index, line in enumerate(lines) if "是否推荐成交" in line)
    except StopIteration:
        return None

    amount_pattern = re.compile(r"(?P<number>\d[\d,._ ]{3,})\s*元")
    row_starts = [
        index for index in range(header + 1, len(lines))
        if re.fullmatch(r"\d{1,3}", lines[index])
        and index + 1 < len(lines)
        and not re.fullmatch(r"\d+(?:[.]\d+)?", lines[index + 1])
        and "√" not in lines[index + 1]
    ]
    candidates: list[dict[str, str]] = []
    for row_index, start in enumerate(row_starts):
        end = row_starts[row_index + 1] if row_index + 1 < len(row_starts) else len(lines)
        amount_index = next(
            (index for index in range(start + 1, end) if amount_pattern.search(lines[index])),
            None,
        )
        if amount_index is None:
            continue
        supplier = re.sub(r"\s+", "", "".join(lines[start + 1 : amount_index])).strip()
        if not _is_party_candidate(supplier) or supplier in {"供应商", "序号"}:
            continue
        amount_match = amount_pattern.search(lines[amount_index])
        if not amount_match:
            continue
        tail = lines[amount_index + 1 : end]
        numeric = [
            line for line in tail
            if re.fullmatch(r"\d+(?:[.]\d+)?", line)
        ]
        if len(numeric) < 4:
            continue
        candidates.append(
            {
                "winner": supplier,
                "winner_quote_amount": f"{amount_match.group('number').replace(',', '').replace(' ', '')}元",
                "winner_technical_score": numeric[0],
                "winner_price_score": numeric[1],
                "winner_total_score": numeric[2],
                "winner_rank": numeric[3],
                "winner_recommended": "是" if any("√" in line for line in tail) else "否",
            }
        )
    if not candidates:
        return None
    winner = next(
        (item for item in candidates if item["winner_rank"] == "1" and item["winner_recommended"] == "是"),
        None,
    ) or next((item for item in candidates if item["winner_rank"] == "1"), None)
    if winner is None:
        winner = max(candidates, key=lambda item: float(item["winner_total_score"]))
    return winner | {
        "winner_selection_method": "score_summary_rank",
        "winner_confidence": "high" if winner["winner_rank"] == "1" else "medium",
    }


def _label_value(text: str, labels: Iterable[str]) -> tuple[str, str] | None:
    text = _normalize_for_match(text)
    for label in labels:
        match = re.search(
            rf"{re.escape(label)}[ \t]*[：:]?[ \t]*([^\n\r；;，,。]{{2,100}})",
            text,
        )
        if match:
            value = _clean_value(match.group(1))
            if value and value not in _PLACEHOLDER_VALUES and re.search(r"[\u4e00-\u9fffA-Za-z0-9]", value):
                return value, match.group(0).strip()
    return None


def _strict_label_value(text: str, labels: Iterable[str]) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    for label in labels:
        match = re.search(
            rf"{re.escape(label)}[ \t]*[：:][ \t]*([^\n\r；;，,。]{{2,100}})",
            normalized,
        )
        if match:
            value = _clean_value(match.group(1))
            if _is_party_candidate(value):
                return value, match.group(0).strip()
    return None


def _label_or_next_line_value(text: str, labels: Iterable[str]) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    lines = normalized.splitlines()
    for index, line in enumerate(lines):
        found = _label_value(line, labels)
        if found and any(
            re.match(rf"^\s*{re.escape(label)}(?:\s*[：:]|\s+|$)", line)
            for label in labels
        ):
            return found
        standalone_label = next(
            (
                label for label in labels
                if re.match(rf"^\s*{re.escape(label)}(?:\s*[：:]\s*|\s*$)", line)
            ),
            None,
        )
        if standalone_label:
            for next_line in lines[index + 1 : index + 3]:
                value = _clean_value(next_line)
                if value and value not in _PLACEHOLDER_VALUES and not re.match(r"^(?:第?[一二三四五六七八九十]+[、.]|\d+[、.])", value):
                    return value, f"{line} {next_line}".strip()
    return None


def _winner_label_value(text: str) -> tuple[str, str] | None:
    """Read winner cells from DOCX tables and flattened HTML result tables."""

    labels = _LABELS["winner"]
    normalized = _normalize_for_match(text)
    lines = normalized.splitlines()
    for index, line in enumerate(lines):
        if not any(
            re.match(rf"^\s*{re.escape(label)}(?:\s*[：:]|\s+|$)", line)
            for label in labels
        ):
            continue
        same_line = _label_value(line, labels)
        if same_line and _is_party_candidate(same_line[0]):
            return same_line
        for next_line in lines[index + 1 : index + 10]:
            value = _clean_value(next_line)
            if not value or re.fullmatch(r"\d+(?:[.]\d+)?", value):
                continue
            if re.search(r"(?:地址|金额|总报价|报价|供应商|序号|排名|评分|联系人|电话)$", value):
                continue
            if re.search(r"\d.*(?:元|万元)", value):
                continue
            if _is_party_candidate(value):
                return value, f"{line} {value}".strip()
    return None


def _winner_address_value(text: str) -> tuple[str, str] | None:
    winner = _winner_label_value(text)
    if not winner:
        return None
    normalized = _normalize_for_match(text)
    lines = normalized.splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if winner[0] in line)
    except StopIteration:
        return None
    for line in lines[start + 1 : start + 6]:
        value = _clean_value(line)
        if not value or re.fullmatch(r"\d+(?:[.]\d+)?", value):
            continue
        if re.search(r"(?:地址|金额|总价|报价|供应商|序号|排名|评分)$", value):
            continue
        if re.search(r"(?:省|市|区|县|路|街|道|号)", value) and not re.search(r"标项|服务范围|服务要求", value):
            return value, f"{winner[0]} {value}"
    return None


def _party_label_value(text: str, party: str) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    labels = (
        ("采购单位", "采购人", "买方", "委托方", "发包方")
        if party == "甲方"
        else ("中标单位", "成交供应商", "承揽方", "供应商", "QO")
    )
    prefix = "|".join(re.escape(label) for label in labels)
    patterns: list[str] = []
    if party == "乙方":
        patterns.extend(
            [
                r"(?m)^[ \t]*(?:QO|LA)[ \t]*[：:][ \t]*([^\n\r]{2,200})(?:\n[ \t]*([^\n\r]{1,100}))?",
                rf"(?m)^[ \t]*(?:{prefix})?[ \t]*[（(〈<]?[ \t]*{party}[ \t]*[）)〉>]?[ \t]*[：:，,;；][ \t]*([^\n\r；;，,。]{{2,160}})",
            ]
        )
    else:
        patterns.append(
            rf"(?m)^[ \t]*(?:{prefix})?[ \t]*[（(〈<]?[ \t]*{party}[ \t]*[）)〉>]?[ \t]*[：:，,;；][ \t]*([^\n\r；;，,。]{{2,160}})"
        )
    for pattern in patterns:
      for match in re.finditer(pattern, normalized):
        value = _clean_value(match.group(1))
        if match.lastindex and match.lastindex >= 2 and match.group(2):
            continuation = _clean_value(match.group(2))
            if value.endswith(("乙", "甲", "(", "（")) or continuation.startswith(("方", "、", "联合体")):
                value = _clean_value(f"{value} {continuation}")
        value = re.split(r"\s*(?:签订地点|合同编号|地址|联系人|联系电话|法定代表人)\s*[：:]", value, maxsplit=1)[0]
        if value and _is_party_candidate(value) and not re.match(r"^(?:在|应|须|承担|提供|完成|不得|必须|未|因|对|按照|向|如|且|收到|根据|负责|双方)", value):
            if re.search(r"授权(?:代表)?|法定代表|法人代表|签名或盖章|单位名称", value):
                continue
            if not re.search(r"(?:合同款项|合同金额的|支付|工作日|提供服务|履行本合同)", value):
                return value, match.group(0).strip()
    return None


def _party_value(text: str, party: str) -> tuple[str, str] | None:
    found = _party_label_value(text, party)
    if found:
        return found
    text = _normalize_for_match(text)
    if party == "乙方":
        signature = re.search(
            r"(?m)^[ \t]*供应商名称(?:[（(][^\n\r）)]{0,20}[）)])?[ \t]*[：:][ \t]*([^\n\r；;，,。]{2,100})",
            text,
        )
        if signature:
            value = _clean_value(signature.group(1))
            if value and _is_party_candidate(value) and not value.startswith(("（", "(", "_")):
                return value, signature.group(0).strip()
    match = re.search(
        rf"([\u4e00-\u9fffA-Za-z0-9·]{{3,40}})\s*[（(〈<][^。\n]{{0,20}}{party}[^。\n]{{0,10}}[）)〉>]",
        text,
    )
    if not match:
        if party == "甲方":
            lines = _normalize_for_match(text).splitlines()
            for index, line in enumerate(lines):
                if "承揽方" not in line or "乙方" not in line:
                    continue
                for previous in reversed(lines[max(0, index - 3) : index]):
                    candidate = re.search(r"[：:]\s*([^\n\r；;，,。]{3,80})", previous)
                    if candidate:
                        value = _clean_value(candidate.group(1))
                        value = _clean_value(re.split(r"\s*(?:合同编号|签订地点|地址)\s*[：:]?", value, maxsplit=1)[0])
                        if value and not re.search(r"授权(?:代表)?|法定代表|法人代表|签名或盖章|单位名称", value):
                            return value, previous.strip()
        else:
            for line in text.splitlines():
                match = re.search(
                    r"^\s*(?:开户名|开户名称|账户名称|户名)\s*[：:;；]\s*([^\n\r；;，,。]{3,80})",
                    line,
                )
                if match:
                    value = _clean_value(match.group(1))
                    if value:
                        return value, line.strip()
        return None
    value = _clean_value(match.group(1))
    if not value or not _is_party_candidate(value) or re.search(r"授权(?:代表)?|法定代表|法人代表|签名或盖章|单位名称", value):
        return None
    return value, match.group(0).strip()


def _amount_value(text: str, labels: Iterable[str]) -> tuple[str, str] | None:
    amount_pattern = re.compile(
        r"(?P<number>[\dOIl@#]{1,}(?:[\s.,_]+[\dOIl@#]{1,})*)[_\s]*(?:元|万元|人民币|¥|￥)"
    )
    raw_amount_pattern = re.compile(r"(?:[¥￥@]\s*)?[\dOIl#]{1,}(?:[\s.,_]+[\dOIl#]{1,})*")
    normalized = _normalize_for_match(text)
    lines = normalized.splitlines()
    for label in labels:
        for index, line in enumerate(lines):
            if label not in line:
                continue
            for candidate in lines[index : index + 4]:
                match = amount_pattern.search(candidate)
                if match:
                    prefix = re.search(r"(?:人民币|¥|￥)\s*$", candidate[: match.start()])
                    if prefix:
                        value = _clean_value(candidate[prefix.start() : match.end()])
                        if _is_amount_candidate(value):
                            return value, match.group(0).strip()
                        continue
                    value = _clean_value(match.group(0))
                    if _is_amount_candidate(value):
                        return value, match.group(0).strip()
                    continue
                if label in candidate:
                    after_label = candidate.split(label, 1)[1]
                    prefix_match = re.match(r"^[ \t]*(?:[（(][^）)]{0,8}[）)])?[ \t]*(?:[：:=]|为|合计)[ \t]*", after_label)
                    if not prefix_match:
                        continue
                    amount_tail = after_label[prefix_match.end() :]
                    for raw_match in raw_amount_pattern.finditer(amount_tail):
                        if raw_match.start() != 0:
                            break
                        raw_value = raw_match.group(0)
                        digits = re.sub(r"\D", "", raw_value)
                        if len(digits) >= 4 and _is_amount_candidate(raw_value) and not re.search(r"%", amount_tail[raw_match.end() : raw_match.end() + 2]):
                            value = _clean_value(raw_value).lstrip("@")
                            return value, raw_value.strip()

    found = _label_value(text, labels)
    if found:
        match = amount_pattern.search(found[0])
        if match:
            if re.match(r"^(?:人民币|¥|￥)\s*", found[0]) and len(found[0]) <= 40:
                return found if _is_amount_candidate(found[0]) else None
            value = _clean_value(match.group(0))
            return (value, match.group(0).strip()) if _is_amount_candidate(value) else None
    return None


def _quotation_amount_value(text: str) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    match = re.search(
        r"投标(?:总)?报价(?:[（(][^）)\n]{0,12}[）)])?[\s\S]{0,350}?[（(][ \t]*([0-9][0-9,._ \t]{3,})[ \t]*[）)]",
        normalized,
    )
    if not match:
        return None
    value = _clean_value(match.group(1))
    return (value, match.group(0).strip()) if len(re.sub(r"\D", "", value)) >= 5 and _is_amount_candidate(value) else None


def _service_period_value(text: str) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    date_range = re.compile(
        r"(20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?\s*(?:至|到|[-—~～])\s*20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?)"
    )
    for label in _SERVICE_PERIOD_LABELS:
        start = normalized.find(label)
        if start < 0:
            continue
        segment = normalized[start : start + 350]
        match = date_range.search(segment)
        if match:
            value = re.sub(r"\s+", "", match.group(1))
            return value, match.group(0).strip()
    found = _label_or_next_line_value(text, _SERVICE_PERIOD_LABELS)
    if (
        found
        and not re.search(r"项目负责人|备注|序号|供应商名称|服务范围|服务要求|服务标准", found[0])
        and not re.fullmatch(r"\d+", found[0])
        and re.search(r"(?:年|月|日|起|至|到|完成|交付|期限|合同)", found[0])
    ):
        return found
    return None


def _date_value(text: str, labels: Iterable[str]) -> tuple[str, str] | None:
    for label in labels:
        match = re.search(
            rf"{re.escape(label)}[^\d]{{0,12}}(20\d{{2}})[年/-](\d{{1,2}})[月/-](\d{{1,2}})日?",
            text,
        )
        if match:
            value = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
            return value, match.group(0).strip()
    return None


def _procurement_method_value(text: str) -> tuple[str, str] | None:
    found = _label_value(text, _LABELS["procurement_method"])
    if found:
        method = next((item for item in _PROCUREMENT_METHODS if item in found[0]), found[0])
        return method, found[1]
    normalized = _normalize_for_match(text)
    methods = "|".join(re.escape(item) for item in _PROCUREMENT_METHODS)
    match = re.search(
        rf"(?:通过|采用|以|按)?\s*[【\[]?\s*({methods})\s*[】\]]?\s*(?:方式|采购|的结果)",
        normalized,
    )
    return (match.group(1), match.group(0).strip()) if match else None


def _add(
    result: ExtractionResult,
    field_name: str,
    value: str | None,
    source_path: str,
    page: int | None,
    matched_text: str,
    method: str = "rule",
    confidence: str = "high",
) -> None:
    if not value or field_name in result.fields:
        return
    result.fields[field_name] = value
    result.evidence.append(
        FieldEvidence(
            field_name=field_name,
            value=value,
            source_path=source_path,
            page=page,
            matched_text=matched_text,
            method=method,
            confidence=confidence,
        )
    )


def _section_value(text: str, labels: Iterable[str], *, max_chars: int = 700) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    for label in labels:
        for match in re.finditer(re.escape(label), normalized):
            line_start = normalized.rfind("\n", 0, match.start()) + 1
            heading = normalized[line_start : normalized.find("\n", match.start()) if "\n" in normalized[match.start() :] else len(normalized)].strip()
            is_contract_section = bool(re.match(r"^第?[一二三四五六七八九十百]+条", heading))
            is_chinese_heading = bool(re.match(rf"^[一二三四五六七八九十百]+[、.]\s*{re.escape(label)}", heading))
            is_numbered_heading = bool(re.match(rf"^[A-Za-z（(]?\d+[）)、.]\s*{re.escape(label)}", heading))
            if not (is_contract_section or is_chinese_heading or is_numbered_heading or heading.startswith(label)):
                continue
            chunk = normalized[match.end() : match.end() + max_chars]
            lines: list[str] = []
            for line in chunk.splitlines():
                value = _clean_value(line)
                if lines and re.match(
                    r"^(?:第?[一二三四五六七八九十百]+(?:条|[、.])|[A-Za-z（(]?\d+[）)、.])",
                    value,
                ):
                    break
                if value:
                    lines.append(value)
            value = "；".join(lines).strip("；")
            if value:
                return value, value[:max_chars]
    return None


def _address_values(text: str) -> list[tuple[str, str]]:
    normalized = _normalize_for_match(text)
    values: list[tuple[str, str]] = []
    for match in re.finditer(
        r"(?:地址|通讯地址|送达地址)[ \t]*[：:;；][ \t]*([^\n\r；;，,。]{4,120})",
        normalized,
    ):
        value = _clean_value(match.group(1))
        if value and value not in _PLACEHOLDER_VALUES and not value.startswith(("根据", "按照", "遵循")) and len(re.findall(r"[\u4e00-\u9fff]", value)) >= 2 and all(value != item[0] for item in values):
            values.append((value, match.group(0).strip()))
    return values


def _address_value(text: str) -> tuple[str, str] | None:
    values = _address_values(text)
    if not values:
        return None
    value = "；".join(item[0] for item in values[:4])
    return value, value


def _party_address_value(text: str, party: str) -> tuple[str, str] | None:
    normalized = _normalize_for_match(text)
    party_match = re.search(rf"(?m)^[ \t]*{party}[ \t]*[：:，,;；]", normalized)
    if not party_match:
        return None
    other_party = "乙方" if party == "甲方" else "甲方"
    next_party = re.search(rf"(?m)^[ \t]*{other_party}[ \t]*[：:，,;；]", normalized[party_match.end() :])
    end = party_match.end() + next_party.start() if next_party else min(len(normalized), party_match.end() + 700)
    values = _address_values(normalized[party_match.start() : end])
    return values[0] if values else None


def _city_value(address: str) -> tuple[str, str] | None:
    match = re.search(r"(?:省|自治区)([\u4e00-\u9fff]{2,8}?市)", address)
    if not match:
        match = re.search(r"([\u4e00-\u9fff]{2,8}?市)", address)
    return (match.group(1), address) if match else None


def _field_tag_hits(text: str) -> list[str]:
    return [tag for tag, keywords in _FIELD_TAGS.items() if any(keyword in text for keyword in keywords)]


def _party_score(value: str) -> int:
    chinese = len(re.findall(r"[\u4e00-\u9fff]", value))
    latin = len(re.findall(r"[A-Za-z]", value))
    return (200 if "联合体" in value else 0) + chinese * 3 - latin * 2 + min(len(value), 80)


def _technology_hits(text: str) -> dict[str, str]:
    groups = {
        "satellite_data": ("卫星遥感", "遥感影像", "卫星数据", "遥感数据"),
        "software_platform": ("软件平台", "信息平台", "GIS", "系统建设", "平台建设"),
        "hardware_requirement": ("服务器", "工作站", "设备采购", "硬件"),
    }
    hits = {
        field_name: "、".join(keyword for keyword in keywords if keyword in text)
        for field_name, keywords in groups.items()
        if any(keyword in text for keyword in keywords)
    }
    algorithm_hits = [
        label
        for pattern, label in (
            (r"算法", "算法"),
            (r"智能解译", "智能解译"),
            (r"变化检测", "变化检测"),
            (r"目标识别", "目标识别"),
            (r"赤潮判别", "赤潮判别"),
            (r"叶绿素\s*a?\s*反演", "叶绿素a反演"),
        )
        if re.search(pattern, text, re.IGNORECASE)
    ]
    resolution = re.search(
        r"空间分[辨辩]率[^。\n]{0,30}?(?:优于|不低于|不高于|不大于)[^。\n]{0,15}?(?:米|m)",
        text,
        re.IGNORECASE,
    )
    if resolution:
        algorithm_hits.append(_clean_value(resolution.group(0)))
    if algorithm_hits:
        hits["algorithm_requirement"] = "、".join(dict.fromkeys(algorithm_hits))
    return hits


def extract_fields(
    documents: Iterable[DocumentText],
    *,
    project_name: str | None = None,
    project_code: str | None = None,
    published_at: str | None = None,
) -> ExtractionResult:
    documents = sorted(list(documents), key=_document_priority)
    result = ExtractionResult()
    field_tags: list[str] = []
    tag_source_path: str | None = None
    tag_page: int | None = None
    if project_name:
        _add(result, "project_name", project_name, "source_metadata", None, project_name)
    if project_code:
        _add(result, "project_code", project_code, "source_metadata", None, project_code)
    if published_at:
        _add(result, "publish_date", published_at, "source_metadata", None, published_at)

    score_summary_winner: str | None = None

    for document in documents:
        for page_no, page_text in enumerate(document.pages, start=1):
            if not page_text.strip():
                continue
            score_fields = _score_summary_value(page_text)
            if score_fields:
                score_summary_winner = score_fields["winner"]
                for name, value in score_fields.items():
                    if name == "winner":
                        _add(
                            result,
                            "score_summary_winner",
                            value,
                            document.source_path,
                            page_no,
                            value,
                            method="score_summary",
                            confidence=score_fields["winner_confidence"],
                        )
                        if "winner" not in result.fields:
                            _add(
                                result,
                                "winner",
                                value,
                                document.source_path,
                                page_no,
                                value,
                                method="score_summary",
                                confidence=score_fields["winner_confidence"],
                            )
                    elif name != "winner_recommended":
                        _add(
                            result,
                            name,
                            value,
                            document.source_path,
                            page_no,
                            value,
                            method="score_summary",
                            confidence=score_fields["winner_confidence"],
                        )
                        if name == "winner_quote_amount" and "final_amount" not in result.fields:
                            _add(
                                result,
                                "final_amount",
                                value,
                                document.source_path,
                                page_no,
                                value,
                                method="score_summary",
                                confidence=score_fields["winner_confidence"],
                            )
                            _add(
                                result,
                                "final_amount_yuan",
                                value,
                                document.source_path,
                                page_no,
                                value,
                                method="amount_normalization",
                                confidence="high",
                            )
            if "project_name" not in result.fields:
                found = _label_or_next_line_value(page_text, ("项目名称", "项目名", "合同名称"))
                if found:
                    _add(result, "project_name", found[0], document.source_path, page_no, found[1])
            for field_name, labels in _LABELS.items():
                if field_name == "purchaser":
                    continue
                if field_name in {"budget_amount", "maximum_limit", "final_amount"}:
                    found = (
                        _quotation_amount_value(page_text)
                        if field_name == "final_amount"
                        else None
                    ) or _amount_value(page_text, labels)
                elif field_name == "procurement_method":
                    found = _procurement_method_value(page_text)
                elif field_name == "winner":
                    found = _winner_label_value(page_text) or _strict_label_value(page_text, labels)
                else:
                    found = _label_or_next_line_value(page_text, labels) if field_name == "agency" else _label_value(page_text, labels)
                    if field_name == "agency" and found and found[0] in {"提出质疑", "名称", "信息"}:
                        found = None
                    if field_name == "winner" and found and not _is_party_candidate(found[0]):
                        found = None
                if found:
                    _add(
                        result,
                        field_name,
                        found[0],
                        document.source_path,
                        page_no,
                        found[1],
                        method="official_result" if field_name == "winner" and _document_priority(document) == 0 else "rule",
                        confidence="high" if field_name == "winner" and _document_priority(document) == 0 else "medium" if field_name == "winner" else "high",
                    )
                    if field_name == "final_amount":
                        normalized_amount = _amount_yuan_value(found[0])
                        if normalized_amount:
                            _add(
                                result,
                                "final_amount_yuan",
                                normalized_amount,
                                document.source_path,
                                page_no,
                                found[1],
                                method="amount_normalization",
                                confidence="high",
                            )
            if "purchaser" not in result.fields:
                found = _label_or_next_line_value(page_text, _LABELS["purchaser"]) or _party_value(page_text, "甲方")
                if found:
                    _add(result, "purchaser", found[0], document.source_path, page_no, found[1], method="party_label")
            if "purchaser" in result.fields and "publisher" not in result.fields:
                _add(result, "publisher", result.fields["purchaser"], document.source_path, page_no, result.fields["purchaser"], method="same_as_purchaser")
            if "purchaser_address" not in result.fields:
                found = _label_or_next_line_value(page_text, ("采购单位地址", "采购人地址"))
                if found:
                    _add(result, "purchaser_address", found[0], document.source_path, page_no, found[1], method="official_result")
            if "purchaser" not in result.fields:
                found = _strict_label_value(page_text, _LABELS["purchaser"])
                if found and _is_party_candidate(found[0]) and not re.search(r"授权(?:代表)?|法定代表|法人代表|签名或盖章|单位名称", found[0]):
                    _add(result, "purchaser", found[0], document.source_path, page_no, found[1], method="label")
            if "winner" not in result.fields:
                found = _party_value(page_text, "乙方")
                if found:
                    _add(result, "winner", found[0], document.source_path, page_no, found[1], method="party_label")
            if "winner_address" not in result.fields:
                found = _winner_address_value(page_text)
                if found:
                    _add(result, "winner_address", found[0], document.source_path, page_no, found[1], method="official_result")
            if "opening_address" not in result.fields:
                found = _label_or_next_line_value(page_text, _OPENING_ADDRESS_LABELS)
                if found and ("zcygov.cn" in found[0] or "政府采购云平台" in found[0]):
                    _add(result, "opening_address", found[0], document.source_path, page_no, found[1], method="opening_record")
            if "service_period" not in result.fields:
                found = _service_period_value(page_text)
                if found:
                    _add(result, "service_period", found[0], document.source_path, page_no, found[1])
            for field_name, party in (("purchaser_address", "甲方"), ("winner_address", "乙方")):
                if field_name in result.fields:
                    continue
                found = _party_address_value(page_text, party)
                if found:
                    _add(result, field_name, found[0], document.source_path, page_no, found[1], method="party_block")
            if "address" not in result.fields:
                found = _address_value(page_text)
                if found:
                    _add(result, "address", found[0], document.source_path, page_no, found[1])
            if "city" not in result.fields:
                address = result.fields.get("purchaser_address")
                found = _city_value(address) if address else None
                if found:
                    _add(result, "city", found[0], document.source_path, page_no, found[1], method="address_normalization", confidence="medium")
            if "district" not in result.fields:
                address = result.fields.get("purchaser_address")
                match = re.search(r"市([\u4e00-\u9fff]{2,8}区)", address or "")
                if match:
                    _add(result, "district", match.group(1), document.source_path, page_no, address or match.group(1), method="address_normalization", confidence="medium")
            if "delivery_location" not in result.fields:
                found = _label_or_next_line_value(page_text, _DELIVERY_LOCATION_LABELS)
                if found and found[0] not in _PLACEHOLDER_VALUES and not found[0].startswith(("根据", "按照", "遵循")):
                    _add(result, "delivery_location", found[0], document.source_path, page_no, found[1])
            if "implementation_notes" not in result.fields:
                found = _section_value(page_text, ("监测频率与时间", "实施安排", "进度安排", "工作安排"), max_chars=600)
                if found:
                    _add(result, "implementation_notes", found[0], document.source_path, page_no, found[1], method="section", confidence="medium")
            for field_name, labels in {
                "bid_deadline": ("投标截止时间", "投标截止日期", "递交截止时间", "提交投标文件截止时间"),
                "opening_date": ("开标时间", "开标日期"),
                "result_date": ("中标日期", "成交日期", "签订日期", "合同签订日期"),
            }.items():
                found = _date_value(page_text, labels)
                if found:
                    _add(result, field_name, found[0], document.source_path, page_no, found[1])
            for field_name, value in _technology_hits(page_text).items():
                _add(result, field_name, value, document.source_path, page_no, value, confidence="medium")
            for tag in _field_tag_hits(page_text):
                if tag not in field_tags:
                    field_tags.append(tag)
                    tag_source_path = tag_source_path or document.source_path
                    tag_page = tag_page or page_no
    if field_tags and "field_tags" not in result.fields:
        value = "、".join(field_tags)
        _add(result, "field_tags", value, tag_source_path or "document", tag_page, value, method="taxonomy", confidence="medium")
    if "opening_date" in result.fields and "result_date" not in result.fields:
        _add(
            result,
            "result_date",
            result.fields["opening_date"],
            "opening_date_fallback",
            None,
            f"中标/成交日期回退为开标时间：{result.fields['opening_date']}",
            method="date_fallback",
            confidence="medium",
        )
    if score_summary_winner:
        previous_winner = result.fields.get("winner")
        conflict = previous_winner not in {None, "", score_summary_winner}
        if conflict:
            score_evidence = next(
                (
                    item for item in reversed(result.evidence)
                    if item.field_name == "score_summary_winner"
                ),
                None,
            )
            result.fields["winner"] = score_summary_winner
            result.evidence.append(
                FieldEvidence(
                    field_name="winner",
                    value=score_summary_winner,
                    source_path=score_evidence.source_path if score_evidence else "score_summary",
                    page=score_evidence.page if score_evidence else None,
                    matched_text=f"评分表第一名覆盖冲突值：{previous_winner}",
                    method="score_summary_override",
                    confidence="high",
                )
            )
        _add(
            result,
            "winner_conflict",
            "是" if conflict else "否",
            "score_summary",
            None,
            f"评分表第一名：{score_summary_winner}",
            method="cross_check",
            confidence="high",
        )
    return result
