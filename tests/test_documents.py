from documents.text import DocumentText, extract_document_text
from extraction.fields import extract_fields
from zipfile import ZipFile


def test_plain_text_document_is_extracted(tmp_path) -> None:
    path = tmp_path / "sample.txt"
    path.write_text("采购单位：测试单位", encoding="utf-8")

    result = extract_document_text(path)

    assert result.status == "text_extracted"
    assert result.text == "采购单位：测试单位"


def test_docx_document_is_extracted_without_extra_dependency(tmp_path) -> None:
    path = tmp_path / "sample.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>采购单位：测试单位</w:t></w:r></w:p></w:body></w:document>",
        )

    result = extract_document_text(path)

    assert result.status == "text_extracted"
    assert result.method == "docx_xml"
    assert result.text == "采购单位：测试单位"


def test_extract_fields_keeps_page_evidence() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="contract.txt",
                file_type="txt",
                status="text_extracted",
                pages=["采购单位：浙江省自然资源厅\n合同金额：人民币 20 万元\n合同签订日期：2025年1月17日"],
            )
        ],
        project_name="卫星遥感环境监管项目",
        project_code="ZRZB-24301",
    )

    assert result.fields["purchaser"] == "浙江省自然资源厅"
    assert result.fields["final_amount"] == "人民币 20 万元"
    assert result.fields["result_date"] == "2025-01-17"
    assert {item.page for item in result.evidence if item.field_name == "purchaser"} == {1}


def test_empty_scanned_document_can_be_represented_without_fields() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="scan.pdf",
                file_type="pdf",
                status="ocr_unavailable",
                pages=[],
                error="缺少 OCR 依赖",
            )
        ],
        project_name="测试项目",
    )

    assert result.fields["project_name"] == "测试项目"
    assert not [item for item in result.evidence if item.field_name == "purchaser"]


def test_extraction_does_not_promote_generic_contract_text_to_result() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="contract.txt",
                file_type="txt",
                status="text_extracted",
                pages=["供应商应按合同约定完成服务，验收合格后付款。"],
            )
        ]
    )

    assert "winner" not in result.fields
    assert "implementation_status" not in result.fields


def test_contract_variants_fill_party_period_amount_address_and_tags() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="contract.txt",
                file_type="txt",
                status="text_extracted",
                pages=[
                    "发包方(甲方): 浙江省测绘科学技术研究院\n"
                    "承揽方(乙方): 武汉大学\n"
                    "项目名称: 地质灾害遥感解译项目\n"
                    "项目工期\n2025年10月30日前完成项目的全部工作内容。\n"
                    "合同金额: 120000.00元\n"
                    "送达地址: 浙江省杭州市西湖区\n"
                    "第十一条 乙方向甲方交付成果\n"
                    "疑似地质灾害遥感解译成果，shp/gdb；专题地图，pdf/tif。\n"
                    "基于L-SAR和遥感影像开展地质灾害监测。"
                ],
            )
        ]
    )

    assert result.fields["purchaser"] == "浙江省测绘科学技术研究院"
    assert result.fields["winner"] == "武汉大学"
    assert result.fields["project_name"] == "地质灾害遥感解译项目"
    assert "2025年10月30日" in result.fields["service_period"]
    assert "120000.00元" in result.fields["final_amount"]
    assert "浙江省杭州市西湖区" in result.fields["address"]
    assert "delivery_outputs" not in result.fields
    assert "地质灾害遥感" in result.fields["field_tags"]


def test_amount_prefers_contract_total_over_later_payment_installment() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="contract.txt",
                file_type="txt",
                status="text_extracted",
                pages=[
                    "合同价款\n"
                    "本项目合同成交人金额: @480.000.00\n"
                    "付款方式: 项目完成后支付合同金额的30%，计648,000.00元。\n"
                    "乙方银行账户信息和纳税人信息\n"
                    "户名;生态环境技术服务有限公司\n"
                    "地址;浙江省杭州市西湖区。"
                ],
            )
        ]
    )

    assert result.fields["final_amount"] == "480.000.00"
    assert result.fields["winner"] == "生态环境技术服务有限公司"
    assert result.fields["address"] == "浙江省杭州市西湖区"
    assert "purchaser_address" not in result.fields
    assert "city" not in result.fields


def test_ocr_party_alias_keeps_joint_supplier_name() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="contract.txt",
                file_type="txt",
                status="text_extracted",
                pages=["甲方: 宁波市生态环境局\nLA: 生态环境部卫星环境应用中心(乙方)、宁波市生态环境科学研究院(乙方) 联合体"],
            )
        ]
    )

    assert result.fields["winner"].endswith("联合体")


def test_scanned_contract_recovers_account_party_method_city_and_requirements() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="scan.pdf",
                file_type="pdf",
                status="ocr_extracted",
                pages=[
                    "甲方，浙江省海洋监测预报中心\n"
                    "地址: 杭州市西湖区天目山路 102 号\n"
                    "根据法律法规，通过【公开招标】方式，甲乙双方达成协议。",
                    "乙方银行账户信息\n开 户 名: 自然资源部第二海洋研究所\n"
                    "合同金额: 398000 元\n服务期限: 自合同签订之日起至2025年12月31日",
                    "(3) 监测频率与时间\n4-10月常态下每个工作日监测，赤潮期间逐日监测。\n"
                    "(4) 技术依据\n利用多源遥感影像（空间分辩率应优于500米）开展赤潮判别和叶绿素 a 反演。",
                ],
            )
        ]
    )

    assert result.fields["winner"] == "自然资源部第二海洋研究所"
    assert result.fields["procurement_method"] == "公开招标"
    assert result.fields["purchaser_address"] == "杭州市西湖区天目山路 102 号"
    assert result.fields["city"] == "杭州市"
    assert "赤潮判别" in result.fields["algorithm_requirement"]
    assert "叶绿素a反演" in result.fields["algorithm_requirement"]
    assert "逐日监测" in result.fields["implementation_notes"]
    assert "技术依据" not in result.fields["implementation_notes"]


def test_blank_contract_template_does_not_hide_quotation_result() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="tender.docx",
                file_type="docx",
                status="text_extracted",
                pages=[
                    "乙方：\n地址：\n服务期 项目负责人 备注\n"
                    "代理费以中标金额为基准，按《计价[2002]1980号》计取。"
                ],
            ),
            DocumentText(
                source_path="quotation.pdf",
                file_type="pdf",
                status="text_extracted",
                pages=[
                    "开标一览表（报价表）\n投标报价（元）\n（大写、小写）\n服务期 项目负责人 备注\n"
                    "叁拾玖万捌仟元整（398000）\n2025 年 4 月 1 日-2025 年 12 月 31 日\n"
                    "供应商名称（电子签名）：自然资源部第二海洋研究所"
                ],
            ),
        ]
    )

    assert result.fields["winner"] == "自然资源部第二海洋研究所"
    assert result.fields["final_amount"] == "398000"
    assert result.fields["service_period"] == "2025年4月1日-2025年12月31日"
    assert "winner_address" not in result.fields


def test_contract_placeholders_are_not_reported_as_real_values() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="template.docx",
                file_type="docx",
                status="text_extracted",
                pages=[
                    "甲方：（使用方）\n乙方：（供应商）\n预算金额：0000万元\n"
                    "签订地点：\n根据《中华人民共和国民法典》签订本合同。\n"
                    "中标供应商需根据采购人要求提供纸质投标文件。"
                ],
            )
        ]
    )

    assert "purchaser" not in result.fields
    assert "winner" not in result.fields
    assert "budget_amount" not in result.fields
    assert "delivery_location" not in result.fields


def test_score_summary_selects_rank_one_and_keeps_quote_evidence() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="标项1-得分汇总表.pdf",
                file_type="pdf",
                status="text_extracted",
                pages=[
                    "政府采购得分汇总表\n"
                    "序号\n供应商\n总报价(总价，元)\n技术商务得分\n报价分\n总得分\n排名\n是否推荐成交\n"
                    "2\n浙江省森林资源监\n测中心（浙江省林\n业调查规划设计院\n）\n"
                    "486000元（肆拾捌万陆仟元整）\n67.67\n18.33\n86.00\n1\n√\n"
                    "3\n浙江省林业科学研究院\n490000元（肆拾玖万元整）\n60.33\n18.18\n78.51\n2\n√\n"
                ],
            )
        ]
    )

    assert result.fields["winner"] == "浙江省森林资源监测中心（浙江省林业调查规划设计院）"
    assert result.fields["score_summary_winner"] == result.fields["winner"]
    assert result.fields["winner_rank"] == "1"
    assert result.fields["winner_total_score"] == "86.00"
    assert result.fields["winner_quote_amount"] == "486000元"
    assert result.fields["winner_selection_method"] == "score_summary_rank"
    assert result.fields["winner_conflict"] == "否"


def test_score_summary_overrides_conflicting_agency_as_winner() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="announcement.html",
                file_type="html",
                status="text_extracted",
                pages=["中标单位：宁波中基国际招标有限公司"],
            ),
            DocumentText(
                source_path="标项1-得分汇总表.pdf",
                file_type="pdf",
                status="text_extracted",
                pages=[
                    "政府采购得分汇总表\n"
                    "序号\n供应商\n总报价(总价，元)\n技术商务得分\n报价分\n总得分\n排名\n是否推荐成交\n"
                    "1\n宁波市测绘和遥感技术研究院（宁波市自然资源和规划调查监测中心）\n"
                    "793000元\n79.6\n10.0\n89.6\n1\n√\n"
                ],
            ),
        ]
    )

    assert result.fields["winner"] == "宁波市测绘和遥感技术研究院（宁波市自然资源和规划调查监测中心）"
    assert result.fields["score_summary_winner"] == result.fields["winner"]
    assert result.fields["winner_conflict"] == "是"


def test_amount_parser_keeps_full_decimal_before_wan_unit() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="announcement.html",
                file_type="html",
                status="text_extracted",
                pages=["公告概要\n总中标金额\n￥48.600000 万元（人民币）"],
            )
        ]
    )

    assert result.fields["final_amount"] == "￥48.600000 万元"
    assert result.fields["final_amount_yuan"] == "486000元"


def test_flattened_result_table_skips_address_header_before_winner() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="announcement.html",
                file_type="html",
                status="text_extracted",
                pages=[
                    "三、中标（成交）信息\n"
                    "中标（成交）金额(元)\n中标供应商名称\n中标供应商地址\n"
                    "1\n总报价：486000（元）\n浙江省森林资源监测中心（浙江省林业调查规划设计院）\n"
                    "浙江省杭州市江干区凤起东路71号"
                ],
            )
        ]
    )

    assert result.fields["winner"] == "浙江省森林资源监测中心（浙江省林业调查规划设计院）"


def test_official_announcement_overrides_template_fields_and_normalizes_location() -> None:
    result = extract_fields(
        [
            DocumentText(
                source_path="announcement.html",
                file_type="html",
                status="text_extracted",
                pages=[
                    "采购单位\n杭州市余杭区综合行政执法局\n"
                    "采购单位地址\n杭州市余杭区五常街道西坝路51号浙财科创中心C座\n"
                    "总中标金额\n￥140.000000 万元\n"
                    "中标供应商名称\n中标供应商地址\n1\n总价：1400000（元）\n"
                    "浙江省测绘科学技术研究院\n杭州市余杭区五常街道地信路2号"
                ],
            ),
            DocumentText(
                source_path="qualification.pdf",
                file_type="pdf",
                status="text_extracted",
                pages=["开标时间\n2025-12-30 09:30:00\n开标地点\nhttps://www.zcygov.cn/"],
            ),
            DocumentText(
                source_path="template.docx",
                file_type="docx",
                status="text_extracted",
                pages=["采购单位：服务所应遵守的技术规范与采购文件规定一致"],
            ),
        ]
    )

    assert result.fields["purchaser"] == "杭州市余杭区综合行政执法局"
    assert result.fields["publisher"] == "杭州市余杭区综合行政执法局"
    assert result.fields["city"] == "杭州市"
    assert result.fields["district"] == "余杭区"
    assert result.fields["purchaser_address"] == "杭州市余杭区五常街道西坝路51号浙财科创中心C座"
    assert result.fields["winner_address"] == "杭州市余杭区五常街道地信路2号"
    assert result.fields["opening_address"] == "https://www.zcygov.cn/"
    assert result.fields["result_date"] == "2025-12-30"
