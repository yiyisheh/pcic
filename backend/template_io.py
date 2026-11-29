"""YL-RD4-001 workbook generation and draft imports."""

import csv
import hashlib
import json
import re
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.datavalidation import DataValidation
from lxml.etree import XMLSyntaxError
from pdfminer.pdfdocument import PDFEncryptionError
from pdfminer.pdfparser import PDFSyntaxError
from pdfplumber.utils.exceptions import PdfminerException
from pydantic import TypeAdapter, ValidationError

from . import llm_client
from .database import DomainError
from .models import ECN, ECNForm, InventoryQuery, Quantity, REVIEWERS, SIGNOFFS, now
from .seed import CARTON, CERTIFICATE, KNOWLEDGE_PATH, import_real_sample

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = ROOT / "templates"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORM_SHEET = "YL-RD4-001变更申请单"
TABLE_SHEET = "批量导入标准表(横向表头)"
GUIDE_SHEET = "填写规范与YL-SL3-001制度说明"
TEMPLATE_FILES = {
    "blank-xlsx": "YL-RD4-001_工程变更申请通知单_标准空白模板.xlsx",
    "erp-repeat-xlsx": "ERP_返单变更导出_三拓KT0469_V2.1.xlsx",
    "cust-pack-xlsx": "客户变更通知单_山泽基业_SZ380纸箱.xlsx",
    "real-pdf-cert": "工程变更申请(ECR)通知(ECN)-增加合格证变更.pdf",
    "real-pdf-carton": "工程变更申请(ECR)通知(ECN)-纸箱变更.pdf",
}
SCAN_IDS = {
    "b3f3df0797ca812ba260a357e8ce7f9066aa58c6729512bb98754e97cb440541": CERTIFICATE,
    "c732696ffe25a8617e48cabea0ff22dbed5c89bf32710edad68d9242a1810ccb": CARTON,
}
HEADERS = {
    "factory_id": "工厂", "apply_date": "申请日期", "customer_name": "客户名称",
    "customer_id": "客户编码", "product_code": "产品品号", "customer_part_no": "客户料号",
    "change_trigger": "变更原因", "urgency": "紧急度", "change_scenario": "变更场景",
    "parent_ecn_id": "关联父ECN", "base_product_version": "原产品版本", "product_version": "新产品版本",
    "switch_condition_type": "切换条件", "switch_condition_value": "切换条件值",
    "order_qty": "订单量", "change_types": "变更类别", "before_change": "变更前状况",
    "after_change": "变更后状况", "changed_material_codes": "变更物料", "added_material_codes": "新增物料",
    "attachments": "附件图纸", "price_handling": "价格处理", "cost_bearer": "费用承担",
}
INVENTORY = {
    "finished_goods_sales": ("成品－业务部", {
        "in_transit_qty": "成品在途量", "wip_qty_total": "成品在制量", "wip_qty_detail": "成品在制明细",
        "stock_qty": "成品库存量", "stock_note": "成品库存备注", "pic_name": "成品担当人",
    }),
    "semi_finished_pmc": ("半成品－计划部", {
        "wip_qty": "半成品在制量", "stock_qty": "半成品库存量", "pic_name": "半成品担当人",
    }),
    "material_warehouse": ("材料－仓库", {
        "material_name": "仓库材料名称", "stock_qty": "仓库材料库存量", "pic_name": "仓库担当人",
    }),
    "material_purchasing": ("材料－采购部", {
        "material_name": "采购材料名称", "in_transit_qty": "采购在途量",
        "ordered_wip_qty": "采购已下单在制量", "ordered_note": "采购备注", "pic_name": "采购担当人",
    }),
}
INVENTORY_HEADERS = {
    f"{group}.{field}": label for group, (_, fields) in INVENTORY.items() for field, label in fields.items()
}
STATES = {"CONFIRMED_ZERO": "确认零库存", "BLANK": "留空待查", "PENDING_CHECK": "待核实", "RECORDED": "有存量"}
DROPDOWNS = {
    "factory_id": ("CIXI-HQ", "IDN-JKT"),
    "change_trigger": ("客户要求", "试产异常", "量产品质异常", "安规法规"),
    "urgency": ("NORMAL", "URGENT"),
    "change_scenario": ("IN_PRODUCTION", "REPEAT_ORDER"),
    "switch_condition_type": ("BY_ORDER", "BY_BATCH", "BY_DATE"),
    "price_handling": ("维持原价", "重报", "重新选样确认"),
    "cost_bearer": ("客户承担", "客户不承担", "公司承担", "待确认"),
}
CHOICES = {
    "factory_id": {"慈溪": "CIXI-HQ", "慈溪总部": "CIXI-HQ", "印尼": "IDN-JKT", "印尼工厂": "IDN-JKT"},
    "change_scenario": {"生产中": "IN_PRODUCTION", "量产变更": "IN_PRODUCTION", "返单": "REPEAT_ORDER",
                        "返单变更": "REPEAT_ORDER"},
    "urgency": {"紧急": "URGENT", "普通": "NORMAL", "正常": "NORMAL"},
    "switch_condition_type": {"按订单": "BY_ORDER", "按批次": "BY_BATCH", "按日期": "BY_DATE"},
}
ALIASES = {label: field for field, label in {**HEADERS, **INVENTORY_HEADERS}.items()}
ALIASES.update({field: field for field in (*HEADERS, *INVENTORY_HEADERS, "form_code", "inventory_query")})
ALIASES.update({
    "客户": "customer_name", "品号": "product_code", "产品料号": "product_code",
    "客户物料号": "customer_part_no", "父ECN": "parent_ecn_id", "变更前": "before_change",
    "变更后": "after_change", "变更前状况": "before_change", "变更后状况": "after_change",
    "变更前状态": "before_change", "变更后状态": "after_change", "附件": "attachments",
    "变更分类": "change_types", "客户编号": "customer_id", "申请时间": "apply_date",
})
ALIASES = {label.casefold(): key for label, key in ALIASES.items()}
PAPER_GROUPS = (
    (re.compile(r"半成品(?:&车间原料)?\s*[-－(（]?\s*计划"), "semi_finished_pmc"),
    (re.compile(r"成品\s*[-－(（]?\s*业务"), "finished_goods_sales"),
    (re.compile(r"材料\s*[-－(（]?\s*仓库"), "material_warehouse"),
    (re.compile(r"材料\s*[-－(（]?\s*采购"), "material_purchasing"),
)
PAPER_QUANTITIES = {
    "finished_goods_sales": {"在途量": "in_transit_qty", "在制量": "wip_qty_total", "库存量": "stock_qty",
                             "在制明细": "wip_qty_detail", "库存备注": "stock_note"},
    "semi_finished_pmc": {"在制量": "wip_qty", "库存量": "stock_qty"},
    "material_warehouse": {"库存量": "stock_qty", "材料名称": "material_name"},
    "material_purchasing": {"在途量": "in_transit_qty", "已下单在制": "ordered_wip_qty",
                            "已下单在制量": "ordered_wip_qty", "材料名称": "material_name"},
}
PAPER_LABEL = re.compile(r"(已下单在制量?|在制明细|库存备注|在途量|在制量|库存量|材料名称|担当人)\s*[:：]")
FORM_ADAPTERS = {
    key: TypeAdapter(field.rebuild_annotation())
    for key, field in ECNForm.model_fields.items() if key not in {"source_pdf", "source_evidence"}
}
QUANTITY_ADAPTER = TypeAdapter(Quantity)
LIST_FIELDS = {"change_types", "changed_material_codes", "added_material_codes", "attachments"}
INSTRUCTIONS = {
    "apply_date": "YYYY-MM-DD", "order_qty": "非负整数", "customer_id": "例 CUST-SANTUO",
    "change_types": "规格 / 工艺 / 物料 / 标贴 / 包装（可多选）",
    "parent_ecn_id": "返单时填写关联 ECN 编号", "base_product_version": "返单必填，例如 V2.0",
}
MAX_IMPORT_SIZE = 15 * 1024 * 1024


def template_paths(directory=TEMPLATES_DIR):
    return {key: (ROOT if key.startswith("real-pdf") else Path(directory)) / name
            for key, name in TEMPLATE_FILES.items()}


def _display(value):
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return "、".join(value) or None
    if isinstance(value, list) and value and all(
        isinstance(item, dict) and item.keys() == {"name"} and isinstance(item["name"], str)
        and not re.search(r"[,，;；、|\n]|\s+/\s+", item["name"]) for item in value
    ):
        return "、".join(item["name"] for item in value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str) if value else None
    return value


def _cell(sheet, row, column, value=None, kind="value"):
    color, ink = {"section": ("12304A", "FFFFFF"), "label": ("E3EDF5", "15364D"),
                  "value": ("FFFFFF", "152F47"), "hint": ("F0F6FA", "34536C")}[kind]
    cell = sheet.cell(row, column)
    cell.value = _display(value)
    if isinstance(cell.value, str):
        cell.data_type = "s"
    cell.fill = PatternFill("solid", fgColor=color)
    cell.font = Font(name="Microsoft YaHei", size=10, color=ink, bold=kind in {"label", "section"})
    cell.alignment = Alignment(vertical="center", wrap_text=True)
    line = Side(style="thin", color="CCDCE7")
    cell.border = Border(bottom=line, right=line, top=line, left=line)
    return cell


def _band(sheet, row, title, last=4):
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last)
    _cell(sheet, row, 1, title, "section")
    sheet.row_dimensions[row].height = 25


def _configure(sheet, widths, *, landscape=False):
    sheet.sheet_view.showGridLines = False
    sheet.sheet_format.defaultRowHeight = 23
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape" if landscape else "portrait"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def _dropdown(sheet, key, target):
    if key in DROPDOWNS:
        rule = DataValidation(type="list", formula1='"' + ",".join(DROPDOWNS[key]) + '"',
                              allow_blank=True, showErrorMessage=True, error="请选择列表中的值。")
        sheet.add_data_validation(rule)
        rule.add(target)


def _make_form(workbook, data, *, exported=False):
    sheet = workbook.active
    sheet.title = FORM_SHEET
    _configure(sheet, (22, 34, 23, 44))
    sheet.freeze_panes = "B4"
    sheet.print_title_rows = "1:2"
    _band(sheet, 1, "慈溪市甬联电子有限公司")
    _band(sheet, 2, "工程变更申请(ECR)通知(ECN)  [YL-RD4-001 A]")
    _band(sheet, 3, "变更申请")
    row = 4
    if exported:
        for col, value in enumerate(("ECN编号", data.get("ecn_id"), "状态 / 版本",
                                     f"{data.get('status', '')} / {data.get('version', '')}"), 1):
            _cell(sheet, row, col, value, "label" if col % 2 else "value")
        row += 1
    compact = [(key, label) for key, label in HEADERS.items() if key not in {"before_change", "after_change"}]
    for index, (key, label) in enumerate(compact):
        column = 1 + index % 2 * 2
        _cell(sheet, row, column, label, "label")
        cell = _cell(sheet, row, column + 1, data.get(key))
        if not exported:
            _dropdown(sheet, key, cell.coordinate)
        if column == 3:
            row += 1
    row += len(compact) % 2
    for key in ("before_change", "after_change"):
        _cell(sheet, row, 1, HEADERS[key], "label")
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        _cell(sheet, row, 2, data.get(key))
        sheet.row_dimensions[row].height = min(300, 45 + 18 * (len(data.get(key) or "") // 42))
        row += 1
    _band(sheet, row, "四方库存查询")
    row += 1
    inventory = data.get("inventory_query") or {}
    for group, (department, fields) in INVENTORY.items():
        _band(sheet, row, department)
        row += 1
        entry = inventory.get(group, {})
        for field, label in fields.items():
            _cell(sheet, row, 1, label, "label")
            _cell(sheet, row, 2, entry.get(field))
            if field.endswith(("_qty", "_qty_total")):
                value = entry.get(field)
                state = entry.get("quantity_states", {}).get(field)
                state = state or ("PENDING_CHECK" if field in entry.get("pending_check_fields", [])
                                  else "BLANK" if value is None else "CONFIRMED_ZERO" if value == 0 else "RECORDED")
                if exported or state == "PENDING_CHECK":
                    _cell(sheet, row, 3, STATES[state], "hint")
            row += 1
    sheet.print_area = f"A1:D{row - 1}"


def _make_template(data):
    workbook = Workbook()
    _make_form(workbook, data)
    table = workbook.create_sheet(TABLE_SHEET)
    fields = {**HEADERS, **INVENTORY_HEADERS}
    _configure(table, [23] * len(fields), landscape=True)
    table.freeze_panes = "B3"
    table.row_dimensions[2].height = 35
    for column, (key, label) in enumerate(fields.items(), 1):
        _cell(table, 1, column, label, "label")
        hint = INSTRUCTIONS.get(key) or " / ".join(DROPDOWNS.get(key, ()))
        if not hint:
            hint = "输入数量，0 表示已确认无库存" if key.endswith(("_qty", "_qty_total")) else "按单据填写"
        _cell(table, 2, column, f"填写说明：{hint}", "hint")
        if data:
            group, _, field = key.partition(".")
            value = data.get("inventory_query", {}).get(group, {}).get(field) if field else data.get(key)
            _cell(table, 3, column, value)
        letter = get_column_letter(column)
        _dropdown(table, key, f"{letter}3:{letter}1048576")
    guide = workbook.create_sheet(GUIDE_SHEET)
    _configure(guide, (21, 85))
    _band(guide, 1, "YL-RD4-001 填写及会签规则", 2)
    for row, (label, detail) in enumerate((
        ("确认零库存", "填写数字 0，表示已盘点确认无库存。"),
        ("留空待查", "尚未核实的数量留空。对有账面数量但未核实的库存保留数量及盘点备注。"),
        ("有存量", "填写实际数量，并在备注记录未清点或其他特殊情况。"),
        ("财务必审", "依据 YL-SL3-001 B/0，新增或变更物料、采购价格变动时须经财务成本核算与签核。"),
        ("批量导入", "第 1 行为表头，第 2 行为填写说明，从第 3 行开始填写。每次导入预览首条有效记录。"),
    ), 2):
        _cell(guide, row, 1, label, "label")
        _cell(guide, row, 2, detail)
        guide.row_dimensions[row].height = 32
    return workbook


def _samples():
    data = json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8-sig"))
    return {sample["sample_id"]: sample for sample in data["extracted_real_samples"]}


def _template_samples():
    samples = _samples()
    return {
        "erp-repeat-xlsx": {
            "factory_id": "CIXI-HQ", "customer_name": "三拓科技", "customer_id": "CUST-SANTUO",
            "product_code": "KT0469", "customer_part_no": "KT0469-ST-2026", "apply_date": "2026-11-28",
            "change_trigger": "客户要求", "urgency": "URGENT", "change_scenario": "REPEAT_ORDER",
            "parent_ecn_id": CERTIFICATE, "base_product_version": "V2.0", "product_version": "V2.1",
            "switch_condition_type": "BY_ORDER", "switch_condition_value": "SO-20261128-88", "order_qty": 3000,
            "change_types": ["包装", "标贴", "物料"],
            "before_change": "沿用 V2.0 双色合格证（3304843 黄 / 3304911 黑），外袋未加印欧盟 REACH 环保追溯二维码。",
            "after_change": "返单升级 V2.1：合格证背面加印 REACH SVHC 240 项环保批次二维码，并同步更新外箱环保标贴。",
            "changed_material_codes": ["3304843", "3304911"], "added_material_codes": ["LBL-REACH-QR01"],
            "attachments": [{"name": "KT0469_V2.1_客户返单受控规范.pdf"}, {"name": "REACH_QR标贴刀模图_RevB.dwg"}],
            "price_handling": "维持原价", "cost_bearer": "客户承担",
            "inventory_query": samples[CERTIFICATE]["inventory_query"],
        },
        "cust-pack-xlsx": {
            "factory_id": "CIXI-HQ", "customer_name": "深圳山泽基业科技有限公司", "customer_id": "CUST-SAMZHE",
            "product_code": "YL-CAT6-SZ380", "customer_part_no": "SAMZHE-BOX-380B", "apply_date": "2026-11-28",
            "change_trigger": "客户要求", "urgency": "NORMAL", "change_scenario": "IN_PRODUCTION",
            "base_product_version": "V1.1", "product_version": "V1.2", "switch_condition_type": "BY_BATCH",
            "switch_condition_value": "LOT-202612-01", "order_qty": 2000, "change_types": ["包装", "规格"],
            "before_change": "380×380×280mm 五层瓦楞纸箱（边压≥6000N/m、耐破≥1400KPa），表面普通水印。",
            "after_change": "外箱尺寸 380×380×280mm 保持不变（展开图制造尺寸 370×370×270mm），外层增加防潮哑光覆膜与防伪条码。",
            "changed_material_codes": ["BOX-SZ-380"], "attachments": [{"name": "山泽380纸箱防潮覆膜技术规范书.xlsx"}],
            "price_handling": "重报", "cost_bearer": "客户承担", "inventory_query": samples[CARTON]["inventory_query"],
        },
    }


def ensure_templates(templates_dir=TEMPLATES_DIR, *, overwrite=False):
    paths = template_paths(templates_dir)
    missing = {key: path for key, path in paths.items()
               if path.suffix == ".xlsx" and (overwrite or not path.is_file())}
    if missing:
        samples = _template_samples()
        Path(templates_dir).mkdir(parents=True, exist_ok=True)
        for key, target in missing.items():
            workbook = _make_template(samples.get(key, {}))
            with NamedTemporaryFile(dir=target.parent, suffix=".xlsx", delete=False) as temporary:
                part = Path(temporary.name)
            try:
                workbook.save(part)
                part.replace(target)
            finally:
                part.unlink(missing_ok=True)
    return paths


def _field(label):
    if not isinstance(label, str):
        return None
    label = re.sub(r"\s+", "", label).strip(":：").casefold()
    return ALIASES.get(label)


def _present(value):
    return value is not None and value != "" and value != [] and value != {}


def _put(target, field, value):
    if not _present(value):
        return
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return
    group, dot, key = field.partition(".")
    if dot:
        target.setdefault("inventory_query", {}).setdefault(group, {})[key] = value
    else:
        target[field] = value


def _combine(primary, secondary):
    """Fill missing leaves, preserving explicit zero and False."""
    result = secondary.copy()
    for key, value in primary.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _combine(value, result[key])
        elif _present(value):
            result[key] = value
    return result


def _paper_group(value):
    if isinstance(value, str):
        return next((group for pattern, group in PAPER_GROUPS if pattern.match(value.strip())), None)
    return None


def _paper_field(label, group):
    key = _field(label)
    if key or not group or not isinstance(label, str):
        return key
    label = label.strip().rstrip(":：")
    name = "pic_name" if label == "担当人" else PAPER_QUANTITIES[group].get(label)
    return f"{group}.{name}" if name else None


def _from_rows(rows, *, tabular=False):
    for index, row in enumerate(rows[:-1]):
        labels = [_field(value) for value in row]
        indexes = [i for i, key in enumerate(labels) if key]
        if len(indexes) < 2 or (not tabular and (
            len(indexes) < sum(_present(value) for value in row) / 2
            or not any(right == left + 1 for left, right in zip(indexes, indexes[1:]))
        )):
            continue
        data_rows = []
        for values in rows[index + 1:]:
            if any(isinstance(value, str) and value.startswith("填写说明：") for value in values):
                continue
            record = {}
            for field, value in zip(labels, values):
                if field and not _field(value):
                    _put(record, field, value)
            if record:
                data_rows.append(record)
        if data_rows:
            return data_rows[0], len(data_rows)
        if tabular:
            return {}, 0
    fields, group = {}, None
    for row in rows:
        group = next((detected for value in row if (detected := _paper_group(value))), group)
        for index, label in enumerate(row):
            key = _paper_field(label, group)
            if not key:
                continue
            for i, value in enumerate(row[index + 1:], index + 1):
                if _paper_field(value, group):
                    break
                if _present(value):
                    if "." in key and value in ("确认零库存", "留空待查", "有存量"):
                        break
                    _put(fields, key, value)
                    if "." in key and i + 1 < len(row) and row[i + 1] == "待核实":
                        group, field = key.split(".")
                        fields["inventory_query"][group].setdefault("pending_check_fields", []).append(field)
                    break
    return fields, 0


TEXT_LABEL = re.compile(
    r"(?:^|(?<=[\s|；;]))(" + "|".join(re.escape(label) for label in sorted(ALIASES, key=len, reverse=True))
    + r")\s*[:：][ \t]*", re.IGNORECASE | re.MULTILINE,
)


def _from_text(text):
    matches = list(TEXT_LABEL.finditer(text))
    fields = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        key = _field(match[1])
        value = text[match.end():end].strip(" \t\n\r|；;")
        if key in {"before_change", "after_change"}:
            lines = []
            for line in value.splitlines():
                if re.match(r"\s*(四方库存查询|库存查询|变更可行性审核|通知签收|材料[（(]|成品[（(]|半成品[（(])", line):
                    break
                lines.append(line)
            value = "\n".join(lines)
        else:
            value = value.splitlines()[0].strip() if value else value
        _put(fields, key, value)
    for line in text.splitlines():
        for group_pattern, group in PAPER_GROUPS:
            match = group_pattern.search(line)
            if not match:
                continue
            body = line[match.end():]
            parts = list(PAPER_LABEL.finditer(body))
            for index, part in enumerate(parts):
                end = parts[index + 1].start() if index + 1 < len(parts) else len(body)
                key = "pic_name" if part[1] == "担当人" else PAPER_QUANTITIES[group].get(part[1])
                if key:
                    _put(fields, f"{group}.{key}", body[part.end():end].strip(" |；;/"))
            break
    return fields


def _rows_text(rows):
    return "\n".join(" | ".join(str(value) if value is not None else "" for value in row)
                     for row in rows if any(_present(value) for value in row))


def _read_excel(content):
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    result, count, text = {}, 0, []
    try:
        for sheet in workbook:
            if sheet.title == GUIDE_SHEET:
                continue
            rows = list(sheet.values)
            fields, records = _from_rows(rows, tabular=sheet.title == TABLE_SHEET)
            if fields:
                result = _combine(result, fields)
            count = max(count, records)
            text.append(_rows_text([row for row in rows if not any(
                isinstance(value, str) and value.startswith("填写说明：") for value in row
            )]))
    finally:
        workbook.close()
    return result, "\n\n".join(text), count


def _read_pdf(content):
    import pdfplumber

    result, text = {}, []
    with pdfplumber.open(BytesIO(content)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text.append(page_text)
            for table in page.extract_tables():
                fields, _ = _from_rows(table)
                result = _combine(result, fields)
                text.append(_rows_text(table))
            result = _combine(result, _from_text(page_text))
    if any(part.strip() for part in text):
        return result, "\n\n".join(text), 0, None
    sample_id = SCAN_IDS.get(hashlib.sha256(content).hexdigest())
    sample = _samples()[sample_id] if sample_id else None
    if sample:
        raw = import_real_sample(sample).model_dump(mode="json", include=set(FORM_ADAPTERS))
        transcription = "\n".join(f"{HEADERS[key]}：{_display(value)}" for key, value in raw.items()
                                  if key in HEADERS and _present(value))
        return raw, transcription, 0, sample
    return {}, "", 0, None


def _read_docx(content):
    from docx import Document

    document = Document(BytesIO(content))
    text = ["\n".join(paragraph.text for paragraph in document.paragraphs)]
    result = _from_text(text[0])
    for table in document.tables:
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        fields, _ = _from_rows(rows)
        result = _combine(fields, result)
        text.append(_rows_text(rows))
    return result, "\n\n".join(text), 0


def _decode(content):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unsupported text encoding")


def _read_text(content, file_type):
    text = _decode(content)
    if file_type == "json":
        data = json.loads(text)
        records = data if isinstance(data, list) else [data]
        if not records or not all(isinstance(row, dict) for row in records):
            raise ValueError("Expected a JSON form object or a list of form objects")
        fields = {}
        for name, value in records[0].items():
            key = _field(name)
            if key:
                _put(fields, key, value)
        return fields, text, len(records)
    if file_type in {"csv", "tsv"}:
        try:
            delimiter = "\t" if file_type == "tsv" else csv.Sniffer().sniff(text[:4096], delimiters=",;\t").delimiter
        except csv.Error:
            delimiter = ","
        records = list(csv.reader(StringIO(text), delimiter=delimiter))
        fields, count = _from_rows(records)
        return fields, text, count
    return _from_text(text), text, 0


def _list_value(value):
    if not isinstance(value, str):
        return value
    if value.startswith("["):
        decoded = json.loads(value)
        if isinstance(decoded, list):
            return decoded
    return [item.strip() for item in re.split(r"[,，;；、|\n]+|\s+/\s+", value) if item.strip()]


def _inventory_fields(data, warnings):
    result = {}
    if not isinstance(data, dict):
        warnings.append("库存查询格式无效。")
        return result
    for group, group_model in InventoryQuery.model_fields.items():
        if not isinstance(data.get(group), dict):
            continue
        result[group] = values = {}
        pending = data[group].get("pending_check_fields", [])
        pending = set(item for item in pending if isinstance(item, str)) if isinstance(pending, list) else set()
        for key, value in data[group].items():
            if key not in group_model.annotation.model_fields or key == "pending_check_fields":
                continue
            if key.endswith(("_qty", "_qty_total")):
                if value is None or str(value).strip() in {"", "未清点", "待核实", "待查", "留空待查", "-", "—"}:
                    pending.add(key)
                    values[key] = None
                    continue
                try:
                    if isinstance(value, bool):
                        raise ValueError("Expected inventory quantity")
                    if isinstance(value, str):
                        value = re.sub(r"\s*(只|件|个|箱|套|PCS)$", "", value.strip(), flags=re.IGNORECASE)
                        value = value.replace(",", "").replace("，", "")
                    values[key] = QUANTITY_ADAPTER.validate_python(value)
                except (ValueError, ValidationError):
                    warnings.append(f"{INVENTORY_HEADERS[f'{group}.{key}']}数量无效，待核实。")
                    pending.add(key)
                    values[key] = None
            elif _present(value):
                values[key] = str(value).strip()
        if pending:
            values["pending_check_fields"] = sorted(pending & group_model.annotation.model_fields.keys())
    return result


def _normalize(raw, warnings):
    result = {}
    for key, value in raw.items():
        if key not in FORM_ADAPTERS or not _present(value):
            continue
        try:
            if key == "inventory_query":
                result[key] = _inventory_fields(value, warnings)
                continue
            if isinstance(value, str):
                value = value.strip()
                value = CHOICES.get(key, {}).get(value, value)
            if key in LIST_FIELDS:
                value = _list_value(value)
                if key == "attachments":
                    if isinstance(value, dict):
                        value = [value]
                    if isinstance(value, list):
                        value = [{"name": item} if isinstance(item, str) else item for item in value]
                elif isinstance(value, list):
                    value = [str(item) for item in value if isinstance(item, (str, int))]
            if key == "apply_date":
                if isinstance(value, datetime):
                    value = value.date()
                elif isinstance(value, str):
                    value = re.sub(r"[./年月至]", "-", value.rstrip("日"))
                    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", value):
                        value = date(*(int(part) for part in value.split("-")))
            elif key == "order_qty" and isinstance(value, str):
                value = value.replace(",", "").replace("，", "")
            elif key not in LIST_FIELDS and key != "order_qty" and isinstance(value, (int, float)):
                value = str(value)
            result[key] = FORM_ADAPTERS[key].dump_python(FORM_ADAPTERS[key].validate_python(value), mode="json")
        except (ValueError, TypeError):
            warnings.append(f"{HEADERS.get(key, key)}值无效，请复核。")
    return result


def _missing_inventory_merge(rule, ai):
    inventory = rule.get("inventory_query", {})
    suggested = ai.get("inventory_query", {})
    for group, fields in suggested.items():
        for key in inventory.get(group, {}).get("pending_check_fields", []):
            fields.pop(key, None)
    result = _combine(rule, ai)
    for group, fields in inventory.items():
        result.setdefault("inventory_query", {}).setdefault(group, {}).update(fields)
    return result


def _draft_from_sources(raw, text, filename, tx, use_ai, sample, warnings):
    from .ai_assessor import infer_header

    rule = _normalize(raw, warnings)
    meta = llm_client.deterministic_meta()
    fields = rule
    if use_ai and text.strip() and llm_client.get_ai_config()["live"]:
        response, meta = llm_client.extract_ecn_from_text(text, filename)
        suggestions = response.get("parsed_fields", response)
        if isinstance(suggestions, dict):
            fields = _missing_inventory_merge(rule, _normalize(suggestions, warnings))
        notes = response.get("extracted_warnings")
        if isinstance(notes, list):
            warnings.extend(note[:500] for note in notes if isinstance(note, str))
    candidate = ECN.model_construct(ecn_id="IMPORT-PREVIEW", **fields, source_evidence={
        "ai_inferred_header": (sample or {}).get("ai_inferred_header", {}),
    })
    if not fields and text.strip():
        candidate.before_change = text[:24000]
    inferred = infer_header(tx, candidate) if tx is not None else {}
    fields.update(inferred)
    header = {key: value for key, value in fields.items()
              if key in {"customer_name", "customer_id", "product_code", "customer_part_no"}
              and key not in rule}
    if fields.get("change_scenario") == "REPEAT_ORDER" and not (
        fields.get("product_code") and fields.get("base_product_version")
    ):
        warnings.append("返单变更缺少产品品号或原产品版本，请补全后重新选择返单场景。")
        fields.pop("change_scenario")
    return fields, meta, header


def _parse_file(filename, content, tx, use_ai, *, as_text=False):
    filename = Path(filename.replace("\\", "/")).name
    file_type = "txt" if as_text else Path(filename).suffix.lower().lstrip(".")
    if file_type not in {"xlsx", "pdf", "docx", "csv", "tsv", "txt", "json"}:
        raise DomainError("不支持的导入文件格式", 415)
    if not content or len(content) > MAX_IMPORT_SIZE:
        raise DomainError("文件为空或超过 15 MiB", 413 if content else 422)
    sample = None
    try:
        if file_type == "xlsx":
            raw, text, count = _read_excel(content)
        elif file_type == "pdf":
            raw, text, count, sample = _read_pdf(content)
        elif file_type == "docx":
            raw, text, count = _read_docx(content)
        else:
            raw, text, count = _read_text(content, file_type)
    except (OSError, ValueError, BadZipFile, InvalidFileException, KeyError, SyntaxError,
            XMLSyntaxError, PDFSyntaxError, PDFEncryptionError, PdfminerException, csv.Error) as exc:
        raise DomainError("无法读取文件，请检查格式及内容", 422) from exc
    warnings = []
    if file_type == "pdf" and not text.strip():
        warnings.append("PDF 没有可提取的文本层，请提供 OCR 识别后的 PDF。")
    if count > 1:
        warnings.append(f"文件包含 {count} 条记录，本次预览首条记录。")
    allow_ai = use_ai and not (file_type == "xlsx" and not raw)
    fields, meta, inferred = _draft_from_sources(raw, text, filename, tx, allow_ai, sample, warnings)
    for key in ("customer_name", "product_code", "before_change", "after_change"):
        if not fields.get(key):
            warnings.append(f"待补全：{HEADERS[key]}。")
    snapshot = json.loads(json.dumps(sample or raw, ensure_ascii=False, default=str))
    header = (sample or {}).get("header_raw", {
        key: snapshot[key] for key in HEADERS if key in snapshot
        and key not in {"before_change", "after_change", "attachments"}
    })
    evidence = {
        "import_source_file": filename, "imported_at": now().isoformat(), "file_type": file_type,
        "raw_text_preview": text[:4000],
        "raw_snapshot": snapshot, "header_raw": header,
        "ai_inferred_header": inferred,
    }
    if sample:
        evidence["extraction_method"] = "repository_transcription"
        evidence["inventory_query"] = sample["inventory_query"]
    if file_type == "pdf":
        fields["source_pdf"] = filename
    field_count = len(fields) - ("source_pdf" in fields)
    fields["source_evidence"] = evidence
    return {"filename": filename, "file_type": file_type, "parsed_fields": fields, "field_count": field_count,
            "source_evidence": evidence, "ai_meta": meta, "extracted_warnings": list(dict.fromkeys(warnings))}


def parse_uploaded_file(filename: str, content: bytes, tx, use_ai: bool = True) -> dict:
    return _parse_file(filename, content, tx, use_ai)


def parse_form_text(filename: str, text: str, tx) -> dict:
    return _parse_file(filename, text.encode("utf-8"), tx, True, as_text=True)


def _export_table(sheet, row, title, columns, records):
    _band(sheet, row, title, len(columns))
    for column, label in enumerate(columns, 1):
        _cell(sheet, row + 1, column, label, "label")
    for index, record in enumerate(records, row + 2):
        for column, value in enumerate(record, 1):
            _cell(sheet, index, column, value)
        longest = max((len(str(_display(value) or "")) for value in record), default=0)
        sheet.row_dimensions[index].height = min(260, max(25, 15 * (1 + longest // 14)))
    return row + len(records) + 3


def export_ecn_xlsx(ecn_dict: dict) -> bytes:
    workbook = Workbook()
    _make_form(workbook, ecn_dict, exported=True)
    sheet = workbook.create_sheet("会签与执行")
    _configure(sheet, (25, 20, 23, 26, 38, 48), landscape=True)
    sheet.freeze_panes = "B3"
    reviews = ecn_dict.get("feasibility_reviews") or {}
    row = _export_table(sheet, 1, "变更可行性审核",
                        ("部门", "必审", "状态", "审核人", "意见及明细", "审核时间"), [
        (name, "是" if review.get("required") else "否" if "required" in review else None,
         review.get("status"), review.get("reviewer"),
         "\n".join(filter(None, (review.get("opinion"), _display(review.get("details"))))) or None,
         review.get("reviewed_at"))
        for name in dict.fromkeys((*REVIEWERS, *reviews)) for review in [reviews.get(name, {})]
    ])
    approval = ecn_dict.get("final_approval") or {}
    release = ecn_dict.get("ecn_release") or {}
    for title, values, labels in (
        ("最终批准", approval, {"decision": "批准决定", "execution_mode": "执行方式", "cost_borne_by_company": "公司承担费用",
                                "approver": "批准人", "assigned_at": "分派时间", "approved_at": "批准时间",
                                "effective_at": "计划生效", "actual_effective_at": "实际生效", "triggered_at": "触发时间"}),
        ("ECN 正式发布", release, {"documents_to_change": "变更文件", "execution_rules": "执行要求",
                                    "dev_dept_approver": "开发部核准", "dev_dept_reviewer": "开发部审核",
                                    "dev_dept_operator": "开发部经办", "approved_drawing_version": "受控图纸版本",
                                    "released_at": "发布时间"}),
    ):
        row = _export_table(sheet, row, title, ("项目", "记录"),
                            [(label, values.get(key)) for key, label in labels.items()])
    signoffs = release.get("department_signoffs") or {}
    row = _export_table(sheet, row, "通知签收", ("单位", "已签收", "签收人", "签收时间", "反馈", "执行凭证"), [
        (name, "是" if entry.get("signed") else "否", entry.get("signer"), entry.get("signed_at"),
         entry.get("execution_feedback"), entry.get("execution_evidence"))
        for name in dict.fromkeys((*SIGNOFFS, *signoffs)) for entry in [signoffs.get(name, {})]
    ])
    dispositions = ecn_dict.get("dispositions") or {}
    _export_table(sheet, row, "存量处置", ("项目 / 料号", "原数量", "方式 / 状态", "负责人",
                                         "批准 / 完成 / 剩余", "隔离 / 批次 / 凭证"), [
        (f"{item_id}\n{entry.get('material_code') or ''}", entry.get("quantity"),
         " / ".join(filter(None, (entry.get("method"), entry.get("status")))), entry.get("disposition_pic"),
         " / ".join(str(entry[key]) if entry.get(key) is not None else "—"
                    for key in ("approved_qty", "completed_qty", "remaining_qty")),
         "\n".join(filter(None, (entry.get("isolation_location"), entry.get("batch_no"),
                                  entry.get("voucher_no"), _display(entry.get("vouchers"))))))
        for item_id, entry in dispositions.items()
    ])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
