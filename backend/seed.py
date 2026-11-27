import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .models import ECN, REVIEWERS, Review, State, now

KNOWLEDGE_PATH = Path(__file__).resolve().parents[1] / "data" / "pdf_extracted_knowledge.json"
CERTIFICATE = "REAL-ECN-20261027-01"
CARTON = "REAL-ECN-20261007-02"
EXECUTION_DEMO = "DEMO-ECN-CARTON-EXECUTION"
PAPER_DEPARTMENTS = dict(zip(
    ("engineering", "sales_disposition", "pmc", "production", "purchasing", "quality", "finance"),
    REVIEWERS,
))
TRIGGERS = {
    "客户要求": "CUSTOMER_REQ", "试产异常": "TRIAL_ISSUE",
    "量产品质异常": "MASS_PROD_ISSUE", "安规法规": "REGULATION_REQ",
}


def seed_database(store, knowledge_path=KNOWLEDGE_PATH):
    with store.transaction(write=True) as tx:
        if tx.get("meta", "seeded"):
            seed_execution_demo(tx)
            return
        knowledge = json.loads(Path(knowledge_path).read_text(encoding="utf-8-sig"))
        profile = knowledge["company_profile"]
        tx.put("reference", "company", profile)
        tx.put("reference", "standard", knowledge["management_standard_YL_SL3_001"])
        for factory in profile["factories"]:
            tx.put("factory", factory["factory_id"], factory)
        for customer in profile["major_customers"]:
            tx.put("customer", customer["customer_id"], customer)
        for line in profile["equipment_lines"]:
            tx.put("line", line["line_id"], line)
        history = (
            ("HIST-KT0469-10", "KT0469", "V1.0", None, None, "2025-12-01", "原始版本", "三拓圆型标签客供"),
            ("HIST-KT0469-11", "KT0469", "V1.1", "HIST-KT0469-10", "V1.0", "2026-06-12", "三拓圆型标签客供", "KT0469 三拓 圆型标签客供，无合格证"),
            ("HIST-SZ380-10", "YL-CAT6-SZ380", "V1.0", None, None, "2026-04-10", "旧包装", "旧版 380X380X280MM 纸箱"),
        )
        for ecn_id, product, version, parent, base, applied, before, after in history:
            customer_id = "CUST-SANTUO" if product == "KT0469" else "CUST-SAMZHE"
            ecn = ECN(
                ecn_id=ecn_id, status=State.CLOSED, product_code=product,
                customer_id=customer_id, customer_name=tx.get("customer", customer_id)["name"],
                product_version=version, parent_ecn_id=parent, base_product_version=base,
                apply_date=applied, before_change=before, after_change=after,
                change_types=["包装"], change_trigger="CUSTOMER_REQ",
                closed_at=datetime.combine(date.fromisoformat(applied), datetime.min.time(), UTC),
            )
            tx.save_ecn(ecn, actor="系统", department="系统", action="SEED_HISTORY",
                        explanation="模拟历史产品版本")
        for sample in knowledge["extracted_real_samples"]:
            ecn = import_real_sample(sample)
            tx.save_ecn(ecn, actor="系统", department="系统", action="IMPORT_PDF",
                        explanation=sample["source_pdf"])
        seed_supply_chain(tx)
        seed_execution_demo(tx)
        tx.put("meta", "seeded", {"complete": True})


def import_real_sample(sample):
    certificate = sample["sample_id"] == CERTIFICATE
    description = sample["change_description"]
    reviews = {}
    for key, paper_review in sample["feasibility_reviews"].items():
        details = dict(paper_review)
        approved = details.pop("approved")
        reviewer = details.pop("reviewer")
        reviews[PAPER_DEPARTMENTS[key]] = {
            "approved": approved, "reviewer": reviewer, "opinion": details.pop("reason", None),
            "details": details,
            "status": {True: "APPROVED", False: "REJECTED", None: "PENDING"}[approved],
        }
    sales = reviews["业务部"]["details"]
    return ECN(
        ecn_id=sample["sample_id"], source_pdf=sample["source_pdf"], source_evidence=sample,
        initiator_actor=reviews["业务部"]["reviewer"] or REVIEWERS["业务部"], initiator_department="业务部",
        form_code=sample["form_code"], version=sample["form_version"], apply_date=sample["apply_date"],
        change_scenario=sample["change_scenario"], change_types=sample["change_types"],
        change_trigger=TRIGGERS[description["reason"]],
        customer_name=sample["header_raw"]["customer_on_paper"] or None,
        product_code=sample["header_raw"]["product_code_on_paper"] or None,
        customer_part_no=sample["header_raw"]["customer_part_no_on_paper"] or None,
        before_change=description["before_change"], after_change=description["after_change"],
        attachments=description.get("attachments", []), inventory_query=sample["inventory_query"],
        feasibility_reviews=reviews, ecn_release=sample["ecn_release"],
        price_handling=sales["price_handling"], cost_bearer=sales["cost_bearer"],
        added_material_codes=["3304843", "3304911"] if certificate else [],
        changed_material_codes=[] if certificate else ["BOX-SZ-380"],
        parent_ecn_id="HIST-KT0469-11" if certificate else "HIST-SZ380-10",
        base_product_version="V1.1" if certificate else "V1.0",
        product_version="V2.0" if certificate else "V1.1",
    )


def seed_execution_demo(tx):
    from . import workflow_engine as workflow

    if tx.get("ecn", EXECUTION_DEMO):
        return
    released = now() - timedelta(days=32)
    triggered = now() - timedelta(days=2)
    sample = ECN(
        ecn_id=EXECUTION_DEMO, is_demo=True, status=State.SIGNING,
        initiator_actor="演示工程员", initiator_department="工程部",
        customer_name="演示客户", product_code="DEMO-BOX", customer_part_no="DEMO-BOX-CUSTOMER",
        before_change="旧版纸箱图稿 DWG-A", after_change="新版纸箱图稿 DWG-B，外尺寸保持",
        product_version="V2.0", apply_date=released.date(), change_types=["包装"], change_trigger="CUSTOMER_REQ",
        switch_condition_type="BY_ORDER", switch_condition_value="DEMO-WO-001",
        feasibility_reviews={name: Review(approved=True, status="APPROVED", reviewer=actor,
                                         reviewed_at=released - timedelta(days=1)) for name, actor in REVIEWERS.items()},
        final_approval={"decision": "同意变更", "approver": "演示副总", "approved_at": released - timedelta(hours=1),
                        "execution_mode": "旧料获准消耗一个月，首张适用工单切换", "triggered_at": triggered},
        ecn_release={"released_at": released, "approved_drawing_version": "DWG-B",
                     "documents_to_change": ["包装规范", "BOM"]},
        inventory_query={"material_warehouse": {"material_name": "演示旧纸箱", "stock_qty": 10}},
        required_signoffs=["生产", "仓库", "品管"],
    )
    tx.save_ecn(sample, actor="系统", department="系统", action="SEED_EXECUTION_DEMO",
                explanation="中评模拟，车间首单换版及旧料报废对账")
    workflow.execution_signoff(tx, sample, "生产", "车间已签收，已登记首单实用图稿", "演示班组长", "生产部",
                               evidence={"work_order": "DEMO-WO-001", "actual_version": "DWG-A", "voucher_no": "DEMO-WO-OLD"})
    workflow.execution_signoff(tx, sample, "仓库", "已登记旧料去向", "演示仓管员", "仓库")
    workflow.execution_signoff(tx, sample, "品管", "待复核错版整改及报废差额", "演示品质员", "品质部")
    item_id = "material_warehouse.stock_qty"
    workflow.set_disposition(tx, sample, item_id, {
        "method": "报废", "disposition_pic": "演示仓管员", "status": "ISOLATED",
        "batch_no": "DEMO-OLD-LOT-01", "material_code": "DEMO-BOX-OLD",
        "isolation_location": "演示隔离区 A1", "approved_qty": 10,
    }, "演示仓管员", "仓库")
    workflow.set_disposition(tx, sample, item_id, {
        "status": "PARTIAL_DISPOSED", "completed_qty": 6, "voucher_no": "DEMO-SCRAP-006",
    }, "演示仓管员", "仓库")


def seed_supply_chain(tx):
    items = (
        ("CU", "铜丝", None), ("PE", "PE绝缘料", None), ("AL", "铝箔", None),
        ("CORE", "半成品芯线", None), ("CABLE", "成缆裸线", None),
        ("3304843", "三拓圆形标签", "三拓标签供应商"),
        ("3304911", "三拓合格证", "三拓印刷供应商"),
        ("BOX-SZ-380", "山泽纸箱", "三松包装"),
        ("BOX-SZ-380-ALT", "同规格候选山泽纸箱", "三松包装"),
        ("KT0469", "三拓跳线", None), ("YL-CAT6-SZ380", "山泽网线", None),
    )
    for item_id, name, supplier in items:
        tx.put("item", item_id, {"item_id": item_id, "name": name, "supplier": supplier})
    for parent, components in {
        "CORE": {"CU": 2, "PE": 1},
        "CABLE": {"CORE": 1, "AL": 1},
        "KT0469": {"CABLE": 1, "3304843": 1, "3304911": 1},
        "YL-CAT6-SZ380": {"CABLE": 1, "BOX-SZ-380": 1},
    }.items():
        tx.put("bom", parent, {"parent": parent, "components": components})
    for factory in ("CIXI-HQ", "IDN-JKT"):
        for item, stock, wip in (
            ("CU", 10000, 0), ("PE", 8000, 0), ("AL", 7000, 0), ("CORE", 200, 100),
            ("CABLE", 100, 50), ("3304843", 0, 0), ("3304911", 0, 0),
            ("BOX-SZ-380", 0, 0), ("BOX-SZ-380-ALT", 60, 0),
            ("KT0469", 0, 300), ("YL-CAT6-SZ380", 95, 0),
        ):
            row = {
                "factory_id": factory, "item_id": item,
                "stock_qty": stock if factory == "CIXI-HQ" else 0,
                "wip_qty": wip if factory == "CIXI-HQ" else 0,
            }
            tx.put("wms", f"{factory}/{item}", row)
            tx.put("external_wms", f"{factory}/{item}", row)
    anchor = datetime(2026, 11, 27, 8, tzinfo=UTC)
    for item, quantity, days, state in (
        ("3304843", 500, 2, "IN_TRANSIT"), ("3304911", 500, 3, "IN_TRANSIT"),
        ("BOX-SZ-380", 600, 2, "IN_TRANSIT"), ("BOX-SZ-380", 1200, 1, "ORDERED_WIP"),
    ):
        po_id = f"PO-{item}-{state}"
        tx.put("po", po_id, {
            "po_id": po_id, "factory_id": "CIXI-HQ", "item_id": item, "quantity": quantity,
            "state": state, "version": "OLD" if state == "ORDERED_WIP" else "CURRENT",
            "supplier": tx.get("item", item)["supplier"], "lead_time_days": days,
            "eta": (anchor + timedelta(days=days)).isoformat(),
        })
    tx.put("substitute", "BOX-SZ-380", {"item_id": "BOX-SZ-380-ALT", "requires_approval": True})
    lines = ("LINE-ROSENDAHL-01", "LINE-GAODENG-01", "LINE-JACKET-01", "LINE-PACK-01")
    for index, (product, quantity) in enumerate(
        (("KT0469", 300), ("YL-CAT6-SZ380", 500), ("KT0469", 250), ("YL-CAT6-SZ380", 260)), 1
    ):
        work_order_id = f"WO-{index:03d}"
        start = anchor + timedelta(hours=(index - 1) * 8)
        tx.put("work_order", work_order_id, {
            "work_order_id": work_order_id, "factory_id": "CIXI-HQ",
            "product_code": product, "quantity": quantity, "customer_order": f"SO-{index:03d}",
            "batch": f"BATCH-{index:03d}", "line_id": lines[-1],
            "operations": [
                {"line_id": line, "start": (start + timedelta(hours=2 * step)).isoformat(),
                 "end": (start + timedelta(hours=2 * (step + 1))).isoformat()}
                for step, line in enumerate(lines)
            ],
            "start": start.isoformat(), "end": (start + timedelta(hours=8)).isoformat(),
            "due": (start + timedelta(hours=24)).isoformat(),
        })
