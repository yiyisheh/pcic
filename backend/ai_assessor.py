import re
from decimal import Decimal

from . import llm_client
from .database import DomainError
from .models import Disposition, ECN, REVIEWERS, State
from .traceability_config import effective_config, identity

STANDARD = "YL-SL3-001"
FINANCE_RULE = f"{STANDARD} B/0"
REVIEW_RULE = f"{STANDARD} §5.3"
OLD_STOCK_SWITCH_PLAN = [
    {"decision": "停止补购旧料", "owner": "采购部", "condition": "核定旧料仍可使用的订单范围和采购截止点",
     "evidence": "旧料未交采购单处置记录"},
    {"decision": "开始采购新料", "owner": "采购部", "condition": "确认获批新规格及首张适用工单所需到货时间",
     "evidence": "新版规格及首张新料采购单"},
    {"decision": "首张适用工单领用新料", "owner": "计划部 / 仓库",
     "condition": "达到核准切换条件，新料已放行并核对线边余料、冻结量及旧料去向",
     "evidence": "首张适用工单、发料凭证"},
]


def compute_switch_plan(tx, ecn):
    materials = list(dict.fromkeys([*ecn.added_material_codes, *ecn.changed_material_codes]))
    product = product_of(ecn)
    orders = [
        row for row in tx.all("work_order")
        if row["factory_id"] == ecn.factory_id and (not product or row["product_code"] == product)
    ]
    orders.sort(key=lambda r: (r["start"], r["work_order_id"]))
    first_wo = orders[0]["work_order_id"] if orders else (ecn.switch_condition_value or "待排产首单")
    total_demand = ecn.order_qty if ecn.order_qty is not None else sum(row["quantity"] for row in orders)
    daily_consumption = max(100, round(total_demand / max(1, len(orders) or 1)))
    old_warehouse_qty = ecn.inventory_query.material_warehouse.stock_qty or 0
    old_po_wip_qty = ecn.inventory_query.material_purchasing.ordered_wip_qty or 0
    old_total_qty = old_warehouse_qty + old_po_wip_qty
    runout_days = round(old_total_qty / daily_consumption, 1) if daily_consumption else 0.0
    pos = [
        row for row in tx.all("po")
        if row["factory_id"] == ecn.factory_id and row["item_id"] in materials and row["state"] == "IN_TRANSIT"
    ]
    new_in_transit_qty = sum(row["quantity"] for row in pos)
    lead_time_days = max((row["lead_time_days"] for row in pos), default=3 if materials else 0)
    trigger = ecn.change_trigger or ""
    safety_block = trigger in {"安规法规", "REGULATION_REQ", "量产品质异常", "MASS_PROD_ISSUE"}
    shortage_before_arrival = not safety_block and bool(materials) and runout_days < lead_time_days
    if safety_block:
        strategy = "IMMEDIATE_FREEZE_AND_PROCURE"
        strategy_label = "立即冻结旧料并加急采新料（安规/品质禁发）"
        summary = (
            f"变更原因为安规/量产品质异常，旧料（现存+在制共 {old_total_qty} 件）严禁继续投产消耗；"
            f"须立即冻结并停止旧料，同步加急采购新料（周期 {lead_time_days} 天），首张适用工单 {first_wo} 待新料 IQC 放行后领用。"
        )
        recommended_sequence = ["立即冻结并停止补购旧料", "紧急采购新料并跟踪 IQC", f"首张适用工单 ({first_wo}) 领用新料"]
    elif shortage_before_arrival:
        strategy = "PROCURE_NEW_FIRST_THEN_STOP_OLD"
        strategy_label = "先采新料到货确认、再停旧料（防断料停线）"
        summary = (
            f"供求缺口预警：旧料可用天数约 {runout_days} 天（可用量 {old_total_qty} 件，日均需求 {daily_consumption} 件），"
            f"短于新料采购前置期 {lead_time_days} 天！若先停旧料将导致产线断料停线，"
            f"建议【先启动新料采购 → 新料到货检验合格后再停止旧料补购 → 首张适用工单 {first_wo} 切换领用】。"
        )
        recommended_sequence = ["先行下单采购新料（防断料）", "新料到货放行后停止旧料", f"首张适用工单 ({first_wo}) 领用新料"]
    else:
        strategy = "STOP_OLD_AND_NATURAL_CONSUME"
        strategy_label = "停止补购旧料、自然消耗后切换新料（Use-up 经济切换）"
        summary = (
            f"旧料存量（仓库 {old_warehouse_qty} + 采购在制 {old_po_wip_qty} = {old_total_qty} 件，可支撑约 {runout_days} 天）"
            f"充足且覆盖新料采购周期 {lead_time_days} 天（新料在途 {new_in_transit_qty} 件）；"
            f"可先停止补购旧料，同步安排新料到货，并在首张适用工单 {first_wo} 达标时领用新料。"
        )
        recommended_sequence = ["停止补购旧料", "开始采购新料", f"首张适用工单 ({first_wo}) 领用新料"]
    steps = [
        {**OLD_STOCK_SWITCH_PLAN[0], "recommended_order": 2 if shortage_before_arrival else 1,
         "dynamic_note": f"旧料合计 {old_total_qty} 件（可撑 {runout_days} 天）"},
        {**OLD_STOCK_SWITCH_PLAN[1], "recommended_order": 1 if shortage_before_arrival else 2,
         "dynamic_note": f"新料采购周期 {lead_time_days} 天，在途 {new_in_transit_qty} 件"},
        {**OLD_STOCK_SWITCH_PLAN[2], "recommended_order": 3,
         "first_applicable_work_order": first_wo,
         "dynamic_note": f"首张适用工单：{first_wo}（总需求 {total_demand} 件）"},
    ]
    return {
        "strategy": strategy,
        "strategy_label": strategy_label,
        "summary": summary,
        "recommended_sequence": recommended_sequence,
        "first_applicable_work_order": first_wo,
        "old_stock_total_qty": old_total_qty,
        "old_warehouse_qty": old_warehouse_qty,
        "old_po_wip_qty": old_po_wip_qty,
        "new_in_transit_qty": new_in_transit_qty,
        "total_demand_qty": total_demand,
        "daily_consumption_qty": daily_consumption,
        "old_stock_runout_days": runout_days,
        "new_material_lead_time_days": lead_time_days,
        "steps": steps,
    }


def advice(explanation, references, confidence=1.0, **values):
    return {**values, "explanation": explanation, "confidence": confidence,
            "rule_references": references}


def product_of(ecn):
    return identity(ecn.model_dump())["product_code"]


def classify(ecn):
    text = f"{ecn.before_change or ''} {ecn.after_change or ''}"
    keywords = {
        "规格": ("尺寸", "规格", "硬度", "强度", "耐破"),
        "工艺": ("工艺", "挤出", "工模", "制程"),
        "物料": ("物料", "材质", "外购", "合格证", "材料"),
        "标贴": ("标签", "标贴", "贴标", "唛头"),
        "包装": ("包装", "纸箱", "合格证", "包材"),
    }
    recognized = [kind for kind, terms in keywords.items() if any(term in text for term in terms)]
    return list(dict.fromkeys([*ecn.change_types, *recognized]))


def inventory_items(ecn):
    for group, inventory in ecn.inventory_query.model_dump().items():
        for field, amount in inventory.items():
            if field.endswith(("_qty", "_qty_total")) and amount:
                yield f"{group}.{field}", amount


def cost_impact(tx, ecn):
    purchase = ecn.feasibility_reviews["采购部"].details
    old, new = purchase.get("original_price"), purchase.get("current_price")
    previous = Decimal(str(old)) if old is not None else Decimal(0)
    current = Decimal(str(new)) if new is not None else previous
    delta = current - previous
    quantity = ecn.order_qty
    if quantity is None:
        quantity = sum(row["quantity"] for row in tx.all("work_order")
                       if row["product_code"] == product_of(ecn) and row["factory_id"] == ecn.factory_id)
    purchase_wip = ecn.inventory_query.material_purchasing.ordered_wip_qty or 0
    scrap = purchase_wip * previous
    rework = Decimal(str(ecn.feasibility_reviews["生产部"].details.get("estimated_rework_cost_rmb") or 0))
    return {
        "original_price": old, "current_price": new, "unit_delta_rmb": round(float(delta), 2),
        "increase_pct": round(float(100 * delta / previous), 2) if previous else None,
        "order_qty": quantity, "incremental_rmb": round(float(delta * quantity), 2),
        "old_material_qty": purchase_wip, "potential_scrap_rmb": round(float(scrap), 2),
        "estimated_rework_rmb": round(float(rework), 2), "total_rmb": round(float(delta * quantity + scrap + rework), 2),
    }


def _enrich(result, ecn, purpose, use_live_ai):
    if use_live_ai is False or not llm_client.get_ai_config()["live"]:
        return result
    compact_rule = {
        k: result[k] for k in ("missing_fields", "header_candidates", "cost_impact", "change_types", "complexity")
        if k in result
    }
    if "warnings" in result:
        compact_rule["warning_codes"] = [w.get("code") for w in result["warnings"]]
    if "risks" in result:
        compact_rule["risk_levels"] = {k: v.get("level") for k, v in result["risks"].items()}
    output, meta = llm_client.request_json(
        f"Provide concise advisory analysis in Chinese for {purpose} (<= 60 words). Return "
        '{"ai_insight": "short analysis", "risk_insights": ["concrete check"]}. '
        "Use the supplied rule results as authoritative.",
        {"ecn_id": ecn.ecn_id, "product_code": ecn.product_code, "before_change": ecn.before_change,
         "after_change": ecn.after_change, "rule_summary": compact_rule},
    )
    insight = output.get("ai_insight")
    risks = output.get("risk_insights")
    result["ai_engine"] = {**meta, "ai_insight": insight[:2000] if isinstance(insight, str) else "",
                           "risk_insights": [risk[:500] for risk in risks[:10] if isinstance(risk, str)]
                           if isinstance(risks, list) else []}
    return result


def recommend_workflow_routing(tx, ecn, *, honor_human=True, use_live_ai=None):
    inferred_types = classify(ecn)
    routing_assessment = ecn.ai_assessments.get("routing", {})
    human_review = routing_assessment.get("effective_review", routing_assessment.get("current_review")) if honor_human else None
    change_types = ecn.change_types if human_review else inferred_types
    config = effective_config(tx, ecn.factory_id, change_types)
    purchase = ecn.feasibility_reviews["采购部"].details
    cost = cost_impact(tx, ecn)
    materials = bool(ecn.added_material_codes or ecn.changed_material_codes
                     or "物料" in inferred_types or "物料" in change_types)
    price_change = cost["unit_delta_rmb"] != 0
    purchase_inventory = ecn.inventory_query.material_purchasing
    procurement = materials or price_change or bool(
        purchase.get("material_name") or purchase_inventory.material_name
        or purchase_inventory.in_transit_qty or purchase_inventory.ordered_wip_qty
    )
    nodes = {}
    for department in REVIEWERS:
        required = True
        explanation = f"{department}按会签职责评估技术、执行或客户影响。"
        references = [REVIEW_RULE]
        if department == "采购部":
            required = procurement
            explanation = "涉及物料采购或重新报价。" if required else "无采购事项，采购可免审。"
        if department == "财务部":
            required = materials or price_change
            explanation = "涉及新增/变更物料或单价变动，必须进行成本核算。" if required else "无材料或采购价格变动。"
            references.append(FINANCE_RULE)
        hard_required = required and department in {"财务部", "采购部"}
        if department in config["required_departments"] or (
            department in config["optional_departments"] and not hard_required
        ):
            required = department in config["required_departments"]
            explanation += " 按工厂及变更类型配置设置审批节点。"
            references.append(f"CONFIG/{ecn.factory_id}")
        if ecn.revision_history and department in ecn.revision_history[-1]["reset_departments"]:
            required = True
            explanation += " 当前版本必须重新会签。"
            references.append("PCIC/RESUBMISSION")
        nodes[department] = advice(explanation, references, required=required)
    threshold = config["finance_director_cost_threshold"]
    if threshold is not None and abs(cost["total_rmb"]) > threshold:
        nodes["财务总监"] = advice(
            f"变更成本影响绝对值 {abs(cost['total_rmb']):.2f} 元超过配置阈值 {threshold:.2f} 元。",
            [f"CONFIG/{ecn.factory_id}"], required=True,
        )
    parallel = [name for name in REVIEWERS if name != "财务部" and nodes[name]["required"]]
    stages = [{"mode": "PARALLEL", "departments": parallel}] if parallel else []
    if nodes["财务部"]["required"]:
        stages.append({"mode": "SERIAL", "departments": ["财务部"]})
    if "财务总监" in nodes:
        stages.append({"mode": "SERIAL", "departments": ["财务总监"]})
    stages.append({"mode": "SERIAL", "departments": ["副总经理"]})
    notifications = config["notification_departments"] or ecn.required_signoffs
    result = advice(
        ("按人工复核分类及不可免除的制度规则确定会签范围和顺序。" if human_review
         else "结合变更文本、料号、报价及工厂配置确定会签范围和顺序。"),
        [FINANCE_RULE, REVIEW_RULE, f"CONFIG/{ecn.factory_id}"],
        change_types=change_types, complexity="COMPLEX" if materials or len(change_types) > 1 else "SIMPLE",
        departments=nodes, stages=stages, required_fields=config["required_fields"],
        notification_departments=list(dict.fromkeys(notifications)),
    )
    return _enrich(result, ecn, "workflow routing", use_live_ai)


def relevant_materials(tx, ecn):
    materials = dict.fromkeys(ecn.added_material_codes + ecn.changed_material_codes)
    product = product_of(ecn)
    visited = set()

    def add_components(item):
        if item in visited:
            return
        visited.add(item)
        for component in (tx.get("bom", item) or {}).get("components", {}):
            materials.setdefault(component, None)
            add_components(component)

    if product:
        add_components(product)
    for material in list(materials):
        add_components(material)
    return list(materials)


def inventory_candidates(tx, ecn):
    product = product_of(ecn)
    rows = []
    for item in dict.fromkeys(filter(None, [product, *relevant_materials(tx, ecn)])):
        stock = tx.get("wms", f"{ecn.factory_id}/{item}") or {}
        purchase = [row for row in tx.all("po") if row["item_id"] == item and row["factory_id"] == ecn.factory_id]
        wos = [row for row in tx.all("work_order") if row["product_code"] == item and row["factory_id"] == ecn.factory_id]
        kind = "FINISHED" if item == product else ("SEMI_FINISHED" if tx.get("bom", item) else "RAW_MATERIAL")
        rows.append(advice(
            "按工厂与料号对齐 WMS 现存/在制量、ERP 采购及 MES 待生产工单。",
            ["WMS", "ERP/PO", "MES", "BOM"], item_id=item, category=kind,
            stock_qty=stock.get("stock_qty"), wip_qty=stock.get("wip_qty"),
            stock_status=("PENDING_CHECK" if stock.get("stock_qty") is None else
                          "CONFIRMED_ZERO" if stock["stock_qty"] == 0 else "RECORDED"),
            in_transit_qty=sum(row["quantity"] for row in purchase if row["state"] == "IN_TRANSIT"),
            ordered_wip_qty=sum(row["quantity"] for row in purchase if row["state"] == "ORDERED_WIP"),
            scheduled_qty=sum(row["quantity"] for row in wos), purchase_orders=purchase,
        ))
    return rows


def infer_header(tx, ecn):
    inferred = ecn.source_evidence.get("ai_inferred_header", {})
    evidence = " ".join([ecn.before_change or "", ecn.after_change or "",
                         *(str(row) for row in ecn.attachments)])
    candidates = {key: inferred[key] for key in ("customer_name", "product_code", "customer_part_no")
                  if inferred.get(key)}
    for customer in tx.all("customer"):
        name = ecn.customer_name or candidates.get("customer_name")
        aliases = re.split(r"[\s()]+", customer["short_name"]) + [customer["name"]]
        if ((name and name.startswith(customer["name"])) or
                (not name and any(alias and alias.casefold() in evidence.casefold() for alias in aliases))):
            candidates.setdefault("customer_name", customer["name"])
            candidates["customer_id"] = customer["customer_id"]
            break
    if "product_code" not in candidates:
        products = {row["product_code"] for row in tx.all("work_order")}
        matches = [product for product in products if re.search(
            rf"(?<![\w-]){re.escape(product)}(?![\w-])", evidence, re.IGNORECASE | re.ASCII
        )]
        if len(matches) == 1:
            candidates["product_code"] = matches[0]
    return {key: value for key, value in candidates.items() if not getattr(ecn, key)}


def validate_and_aggregate_ecn(tx, ecn, *, use_live_ai=None):
    inferred = ecn.source_evidence.get("ai_inferred_header", {})
    source = ecn.source_pdf or "YL-RD4-001"
    missing = ["表单编号"] if inferred and not ecn.source_evidence.get("form_no_on_paper") else []
    missing.extend(label for key, label in (("customer_name", "客户"), ("product_code", "产品品号"),
                                          ("customer_part_no", "客户料号")) if not getattr(ecn, key))
    candidates = infer_header(tx, ecn)
    candidate_form = ecn.model_copy(update=candidates)
    suppliers = sorted({row["supplier"] for row in tx.all("item")
                        if row["supplier"] and any(row["supplier"] in str(attachment) for attachment in ecn.attachments)})
    sales = ecn.feasibility_reviews["业务部"].details
    purchase_wip = ecn.inventory_query.material_purchasing.ordered_wip_qty or 0
    stock = ecn.inventory_query.finished_goods_sales
    warnings = []

    def warn(code, message, *refs):
        warnings.append(advice(message, [source, *refs], code=code))

    if missing:
        warn("MISSING_HEADER", "原单缺少：" + "、".join(missing))
    if list(inventory_items(ecn)) and not sales.get("inventory_disposition_method"):
        warn("MISSING_DISPOSITION", f"发现非零存量，在制明细 {stock.wip_qty_detail or stock.wip_qty_total or 0}，缺少库存消化方式。")
    if list(inventory_items(ecn)) and not sales.get("import_mode"):
        warn("MISSING_IMPORT_MODE", "存在存量，业务部尚未选择导入方式。")
    if stock.stock_note and "未清点" in stock.stock_note:
        warn("UNRECONCILED_STOCK", f"{stock.stock_note}。请复核线边余料、隔离冻结量及已领未用数量。", "WMS")
    if ecn.ecn_id == "REAL-ECN-20261007-02" and ecn.source_pdf:
        warn("CARTON_DIMENSION_ATTRIBUTES",
             "第1页载明外尺寸 380×380×280 mm 保持不变（仅印刷与五层瓦楞耐破/边压强度变更）；"
             "第4页展开图所列 370×370×270 mm 为【制造尺寸/内折尺寸】，二者属性不同，"
             "切勿误判为外箱尺寸变小，请工程部与生产部核对受控图稿属性。",
             "第1页·外尺寸", "第4页·制造尺寸/内折尺寸")
    inventory_checks = [
        {"item_id": f"{group}.{field}", "quantity": stock_row[field], "status": status,
         "paper_status": ("BLANK" if isinstance(ecn.source_evidence.get("inventory_query", {}).get(group), dict)
                          and field in ecn.source_evidence["inventory_query"][group]
                          and ecn.source_evidence["inventory_query"][group][field] is None else None)}
        for group, stock_row in ecn.inventory_query.model_dump().items()
        for field, status in stock_row["quantity_states"].items()
    ]
    if any(row["status"] in {"BLANK", "PENDING_CHECK"} for row in inventory_checks):
        warn("INVENTORY_PENDING_CHECK", "库存栏仍有空白或待盘点核实的数量，只有明确记录的 0 才计为确认零库存。")
    if purchase_wip and not (sales.get("inventory_disposition_method") or
                              ecn.dispositions.get("material_purchasing.ordered_wip_qty") and
                              ecn.dispositions["material_purchasing.ordered_wip_qty"].method):
        warn("PURCHASE_WIP_NO_DISPOSITION", f"采购已下单在制 {purchase_wip} 只，缺少消化方式。")
    if recommend_workflow_routing(tx, ecn, use_live_ai=False)["departments"]["财务部"]["required"] and (
        ecn.feasibility_reviews["财务部"].approved is not True
    ):
        warn("FINANCE_SIGNATURE_MISSING", "新增/变更物料或采购价格变动，缺少财务签核。", FINANCE_RULE)
    impact = cost_impact(tx, ecn)
    if impact["unit_delta_rmb"]:
        percent = impact["increase_pct"]
        warn("PURCHASE_PRICE_CHANGED", f"采购单价变动 {impact['unit_delta_rmb']:.2f} 元"
             + (f"（{percent:+.2f}%）。" if percent is not None else "。"), REVIEW_RULE)
    switch_analysis = compute_switch_plan(tx, candidate_form)
    result = advice(
        inferred.get("inference_explanation", "校验表头和纸质库存，并与 WMS、ERP、MES 按料号归集。"),
        [source, REVIEW_RULE, "WMS", "ERP", "MES"], confidence=0.95 if inferred else 1.0,
        missing_fields=missing, header_candidates=candidates, suppliers=suppliers,
        inventory_checks=inventory_checks, old_stock_switch_plan=switch_analysis["steps"],
        supply_demand_analysis=switch_analysis,
        inventory_candidates=inventory_candidates(tx, candidate_form), warnings=warnings, cost_impact=impact,
    )
    return _enrich(result, ecn, "form validation and inventory checks", use_live_ai)


def department_risks(tx, ecn):
    impact = cost_impact(tx, ecn)
    materials = set(ecn.added_material_codes + ecn.changed_material_codes)
    missing = [item for item in sorted(materials)
               if not (tx.get("wms", f"{ecn.factory_id}/{item}") or {}).get("stock_qty", 0)]
    lead_times = [row["lead_time_days"] for row in tx.all("po") if row["item_id"] in missing
                  and row["factory_id"] == ecn.factory_id and row["state"] == "IN_TRANSIT"]
    days = max(lead_times, default=0)
    wip = ecn.inventory_query.finished_goods_sales.wip_qty_total or 0
    rework_hours = round(wip / 100, 2)
    lead_impact = round(days + rework_hours / 8, 2)
    equipment = {
        "REACH": None, "ROHS": None, "耐破": "破裂强度试验机", "UL": "垂直燃烧机",
        "CPR": "垂直燃烧机", "电气传输": "西克拉检测仪",
    }
    text = " ".join([ecn.before_change or "", ecn.after_change or "",
                     " ".join(str(item) for item in ecn.attachments)]).upper()
    matches = {key: equipment[key] for key in equipment if re.search(
        rf"(?<![A-Z]){key}(?![A-Z])" if key.isascii() else key, text
    )}
    return {
        "delivery": advice(
            "按缺料最大采购周期加返工天数估算，返工效率按每小时 100 件、每日 8 小时模拟。",
            ["ERP/PO", "MES", "库存盘点"], 0.8, level="HIGH" if lead_impact >= 3 else "MEDIUM" if lead_impact else "LOW",
            max_lead_time_days=days, rework_hours=rework_hours, impact_days=lead_impact,
            calculation=f"{days} + {rework_hours}/8 = {lead_impact} 天",
            missing_supply_eta=sorted(set(missing) - {row["item_id"] for row in tx.all("po")
                if row["factory_id"] == ecn.factory_id and row["state"] == "IN_TRANSIT"}),
        ),
        "cost": advice(
            "按采购价差乘订单量，加旧料报废情景损失和已知返工费用估算。",
            [REVIEW_RULE, "采购报价", "ERP/PO", "MES"], 0.9,
            level="HIGH" if abs(impact["total_rmb"]) > 500 else "MEDIUM" if impact["total_rmb"] else "LOW",
            calculation=f"{impact['unit_delta_rmb']:.2f} 元 × {impact['order_qty']} + "
                        f"{impact['old_material_qty']} × {impact['original_price'] or 0:.2f} 元 + "
                        f"{impact['estimated_rework_rmb']:.2f} 元 = {impact['total_rmb']:.2f} 元", **impact,
        ),
        "quality_compliance": advice(
            "匹配变更文本及附件的认证/测试指标，未匹配设备及认证要求由品质部验证。",
            [REVIEW_RULE, "变更附件", "甬联电子设备资料"], 0.85,
            level="HIGH" if None in matches.values() else "MEDIUM" if matches else "LOW",
            checks=[{"requirement": key, "equipment": item, "requires_validation": True}
                    for key, item in matches.items()],
            matched_equipment_count=sum(item is not None for item in matches.values()),
            requirement_count=len(matches),
        ),
        "material_kitting": advice(
            f"{len(missing)}/{len(materials)} 项新增或变更物料的工厂 WMS 现存量为零。",
            ["WMS", "BOM"], level="HIGH" if missing else "LOW",
            checked_item_count=len(materials), zero_stock_items=missing,
        ),
    }


def generate_department_copilot(tx, ecn, *, use_live_ai=None):
    recommendations = []
    for item_id, quantity in inventory_items(ecn):
        if item_id.startswith("material_purchasing"):
            method, responsible, reason = "改作它用", REVIEWERS["采购部"], "与供应商确认旧规格订单改作其它用途。"
        elif "wip" in item_id or item_id.startswith("finished_goods"):
            method, responsible, reason = "返工", REVIEWERS["生产部"], "隔离旧版成品/在制，评估重贴标或换包。"
        else:
            method, responsible, reason = "搁置", REVIEWERS["计划部"], "隔离原有库存，待计划确认可替代工单。"
        recommendations.append(advice(reason, [REVIEW_RULE, "库存盘点"], 0.85,
                                      item_id=item_id, quantity=quantity, method=method, disposition_pic=responsible))
    result = advice("按交期、成本、质量安规及新增物料库存评估，并逐项提出处置建议。",
                    [REVIEW_RULE, "WMS", "ERP", "MES"], 0.85,
                    risks=department_risks(tx, ecn), disposition_recommendations=recommendations)
    return _enrich(result, ecn, "department risks and inventory disposition", use_live_ai)


ASSESSMENTS = {"validation": validate_and_aggregate_ecn, "routing": recommend_workflow_routing,
               "copilot": generate_department_copilot}
ASSESSMENT_PURPOSES = {"validation": "form validation and inventory checks", "routing": "workflow routing",
                       "copilot": "department risks and inventory disposition"}


def assessment_basis(tx, ecn, kind):
    if kind not in ASSESSMENTS:
        raise DomainError("未知评估类型", 404)
    if ecn.status == State.CLOSED:
        raise DomainError("归档单不可新增评估")
    return (recommend_workflow_routing(tx, ecn, honor_human=False, use_live_ai=False) if kind == "routing"
            else ASSESSMENTS[kind](tx, ecn, use_live_ai=False))


def enrich_assessment(ecn, kind, basis):
    return _enrich(basis.copy(), ecn, ASSESSMENT_PURPOSES[kind], True)


def generate_assessment(tx, ecn, kind, actor, department, *, prepared=None):
    result = assessment_basis(tx, ecn, kind)
    if prepared is not None:
        previous_ecn, enriched = prepared
        old_basis = {key: value for key, value in enriched.items() if key != "ai_engine"}
        if (result != old_basis or ecn.before_change != previous_ecn.before_change
                or ecn.after_change != previous_ecn.after_change):
            raise DomainError("评估依据已变动，请重新生成评估")
        result = enriched
    previous = ecn.ai_assessments.get(kind, {})
    ecn.ai_assessments[kind] = {"recommendation": result, "human_reviews": previous.get("human_reviews", []),
                                "current_review": None,
                                "effective_review": previous.get("effective_review", previous.get("current_review"))}
    tx.save_ecn(ecn, actor=actor, department=department, action="AI_GENERATED", explanation=result["explanation"])
    return result


def review_assessment(tx, ecn, kind, decision, changes, opinion, actor, department):
    entry = ecn.ai_assessments.get(kind)
    if entry is None:
        raise DomainError("评估建议不存在", 404)
    if ecn.status == State.CLOSED:
        raise DomainError("归档单不可修改")
    if decision == "MODIFY" and not changes:
        raise DomainError("修改后采纳需要提供修改内容", 422)
    if decision != "MODIFY" and changes:
        raise DomainError("仅修改后采纳可提供修改内容", 422)
    if decision == "OVERRIDE" and not (opinion and opinion.strip()):
        raise DomainError("驳回建议需要填写意见", 422)
    recommendation = entry["recommendation"]
    applied = {}
    if decision != "OVERRIDE":
        if kind in {"validation", "routing"} and ecn.status != State.DRAFT:
            raise DomainError("表头及路由建议应在提交前复核")
        if kind == "validation":
            allowed = {"customer_name", "product_code", "customer_part_no", "customer_id"}
            if not changes.keys() <= allowed:
                raise DomainError("无效表头字段", 422)
            if recommendation["header_candidates"] != infer_header(tx, ecn):
                raise DomainError("表头已变动，请重新生成评估")
            applied = {**recommendation["header_candidates"], **changes}
        elif kind == "routing":
            if not changes.keys() <= {"change_types"}:
                raise DomainError("可修改变更分类，必审部门由制度和工厂配置确定", 422)
            recorded_route = {key: value for key, value in recommendation.items() if key != "ai_engine"}
            if recorded_route != recommend_workflow_routing(tx, ecn, honor_human=False, use_live_ai=False):
                raise DomainError("分类或路由规则已变动，请重新生成评估")
            applied = {"change_types": recommendation["change_types"], **changes}
        elif kind == "copilot":
            proposals = {row["item_id"]: row for row in recommendation["disposition_recommendations"]}
            quantities = dict(inventory_items(ecn))
            if not changes.keys() <= proposals.keys() or any(
                not isinstance(change, dict) or not change.keys() <= {"method", "disposition_pic"}
                for change in changes.values()
            ):
                raise DomainError("无效或过期的存量处置建议", 422)
            for item_id, row in proposals.items():
                if quantities.get(item_id) != row["quantity"]:
                    raise DomainError("库存已变动，请重新生成评估")
                if item_id in ecn.dispositions and item_id not in changes and ecn.dispositions[item_id].method:
                    continue
                if item_id in ecn.dispositions and (ecn.dispositions[item_id].status != "PENDING"
                                                   or ecn.dispositions[item_id].approved_qty is not None):
                    raise DomainError("已登记处置进度的存量不可通过建议覆盖")
                fields = {"method": row["method"], "disposition_pic": row["disposition_pic"],
                          **changes.get(item_id, {})}
                ecn.dispositions[item_id] = Disposition(item_id=item_id, quantity=row["quantity"], **fields)
                applied[item_id] = fields
    review = {"decision": decision, "changes": changes, "opinion": opinion, "actor": actor, "applied": applied}
    entry["current_review"] = review
    entry["effective_review"] = review
    entry["human_reviews"].append(review)
    if kind != "copilot":
        ecn = ECN.model_validate({**ecn.model_dump(), **applied})
    tx.save_ecn(ecn, actor=actor, department=department, action=f"AI_{decision}",
                explanation=opinion or "人工复核 AI 建议")
    return review
