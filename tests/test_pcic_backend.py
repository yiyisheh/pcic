import json
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models import REVIEWERS, SIGNOFFS, State, now
from backend.seed import CARTON, CERTIFICATE, EXECUTION_DEMO
from backend.workflow_engine import sweep_sla


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "pcic.sqlite3")) as test_client:
        yield test_client


def url(ecn_id, route=""):
    return f"/api/ecns/{ecn_id}{route}"


def call(client, method, path, department="业务部", actor=None, body=None, code=200):
    headers = {"X-Actor": quote(actor or REVIEWERS.get(department, department)),
               "X-Department": quote(department)}
    kwargs = {"json": body} if body is not None else {}
    response = client.request(method, path, headers=headers, **kwargs)
    assert response.status_code == code, response.text
    return response.json()


def get_ecn(client, ecn_id):
    return call(client, "GET", url(ecn_id))


def new_ecn(client, ecn_id="TEST-ECN", **overrides):
    form = {"ecn_id": ecn_id, "customer_name": "样例客户", "customer_part_no": "CUST-123",
            "product_code": "TEST-PRODUCT", "change_trigger": "试产异常",
            "before_change": "原工艺", "after_change": "改进工艺", "change_types": ["工艺"],
            "switch_condition_type": "BY_ORDER", "switch_condition_value": "SO-001"}
    return call(client, "POST", "/api/ecns", body={**form, **overrides}, code=201)


def submit(client, ecn_id):
    return call(client, "POST", url(ecn_id, "/submit"))


def review(client, ecn_id, department, approved=True, code=200, actor=None, details=None):
    return call(client, "POST", url(ecn_id, f"/reviews/{department}"), department, actor,
                {"approved": approved, "opinion": "会签意见", "details": details or {}}, code)


def accept_headers(client, ecn_id, changes=None):
    validation = call(client, "POST", url(ecn_id, "/assessments/validation"))
    assert {"客户", "产品品号", "客户料号"} <= set(validation["missing_fields"])
    body = {"decision": "MODIFY", "changes": changes} if changes else {"decision": "ACCEPT"}
    call(client, "POST", url(ecn_id, "/assessments/validation/review"), body=body)
    return validation


def approve_final(client, ecn_id, decision="同意变更", code=200):
    return call(client, "POST", url(ecn_id, "/final-approval"), "副总经理", body={
        "decision": decision, "switch_condition_type": "BY_ORDER", "switch_condition_value": "SO-001",
        "execution_mode": "按客户要求变更", "cost_borne_by_company": False,
    }, code=code)


def assert_explainable(item):
    assert item["explanation"] and item["rule_references"]
    assert 0 <= item["confidence"] <= 1


@pytest.mark.parametrize("ecn_id", [CERTIFICATE, CARTON])
def test_real_pdf_workflow_from_draft_to_archived(client, ecn_id):
    record = get_ecn(client, ecn_id)
    assert record["status"] == State.DRAFT
    assert record["form_code"] == "YL-RD4-001" and record["version"] == "A"
    assert record["source_evidence"]["final_approval"]["decision"] == "同意变更"
    assert record["final_approval"]["approved_at"] is None
    call(client, "POST", url(ecn_id, "/submit"), code=422)
    validation = accept_headers(client, ecn_id, {"customer_part_no": "KT0469-CHECKED"} if ecn_id == CERTIFICATE else None)
    assert_explainable(validation)
    for entry in validation["inventory_candidates"] + validation["warnings"]:
        assert_explainable(entry)
    warnings = {row["code"]: row["explanation"] for row in validation["warnings"]}
    routing = call(client, "POST", url(ecn_id, "/assessments/routing"))
    assert_explainable(routing)
    assert routing["complexity"] == "COMPLEX"
    assert routing["departments"]["财务部"]["required"]
    assert "YL-SL3-001 B/0" in routing["departments"]["财务部"]["rule_references"]
    call(client, "POST", url(ecn_id, "/assessments/routing/review"), body={
        "decision": "OVERRIDE", "opinion": "按原单内容复核，制度必审节点照常保留",
    })
    copilot = call(client, "POST", url(ecn_id, "/assessments/copilot"))
    assert_explainable(copilot)
    assert set(copilot["risks"]) == {"delivery", "cost", "quality_compliance", "material_kitting"}
    for risk in copilot["risks"].values():
        assert_explainable(risk)
    if ecn_id == CERTIFICATE:
        assert validation["header_candidates"]["product_code"] == "KT0469"
        assert "黄260，黑40" in warnings["MISSING_DISPOSITION"]
        assert "MISSING_IMPORT_MODE" in warnings
        assert copilot["risks"]["material_kitting"]["zero_stock_items"] == ["3304843", "3304911"]
        assert get_ecn(client, ecn_id)["customer_part_no"] == "KT0469-CHECKED"
        assert submit(client, ecn_id)["status"] == State.FINAL
    else:
        assert validation["suppliers"] == ["三松包装"]
        assert "95，但未清点20" in warnings["UNRECONCILED_STOCK"]
        assert "1200" in warnings["PURCHASE_WIP_NO_DISPOSITION"]
        assert "FINANCE_SIGNATURE_MISSING" in warnings
        assert copilot["risks"]["cost"]["increase_pct"] == 13.59
        assert copilot["risks"]["cost"]["potential_scrap_rmb"] == 5916
        assert {"requirement": "耐破", "equipment": "破裂强度试验机", "requires_validation": True} in (
            copilot["risks"]["quality_compliance"]["checks"]
        )
        assert submit(client, ecn_id)["status"] == State.EVALUATION
        approve_final(client, ecn_id, code=409)
        assert review(client, ecn_id, "财务部")["status"] == State.FINAL
    call(client, "POST", url(ecn_id, "/assessments/copilot/review"), body={"decision": "ACCEPT"})
    call(client, "POST", url(ecn_id, "/release"), "开发部", code=409)
    approved = approve_final(client, ecn_id)
    assert approved["final_approval"]["approved_at"]
    assert approved["final_approval"]["actual_effective_at"] is None
    released = call(client, "POST", url(ecn_id, "/release"), "开发部")
    assert released["status"] == State.SIGNING and released["ecn_release"]["documents_to_change"]
    call(client, "POST", url(ecn_id, "/effective"), "计划部", body={"condition_value": "WRONG"}, code=422)
    effective = call(client, "POST", url(ecn_id, "/effective"), "计划部", body={"condition_value": "SO-001"})
    assert effective["final_approval"]["actual_effective_at"] > effective["final_approval"]["approved_at"]
    issue = call(client, "POST", url(ecn_id, "/issues"), "品质部",
                 body={"department": "品管", "description": "新旧料隔离确认"}, code=201)
    close_url = url(ecn_id, "/close")
    reasons = call(client, "POST", close_url, "品质部", code=409)["detail"]["reasons"]
    assert {"SIGNOFF_AND_FEEDBACK", "DISPOSITION", "ISSUES"} <= {row["gate"] for row in reasons}
    call(client, "POST", url(ecn_id, "/signoffs/业务"), "业务部")
    assert any(row.get("department") == "业务" for row in call(client, "GET", url(ecn_id, "/closure"))["reasons"])
    for department in SIGNOFFS:
        signed = call(client, "POST", url(ecn_id, f"/signoffs/{department}"), department,
                      body={"execution_feedback": "已完成切换和验证"})
    assert signed["status"] == State.TRACKING
    expected = {"finished_goods_sales.wip_qty_total": 300} if ecn_id == CERTIFICATE else {
        "finished_goods_sales.stock_qty": 95, "material_purchasing.ordered_wip_qty": 1200,
    }
    assert {key: item["quantity"] for key, item in signed["dispositions"].items()} == expected
    for item_id, item in signed["dispositions"].items():
        route = url(ecn_id, f"/dispositions/{item_id}")
        call(client, "PUT", route, body={"status": "DISPOSED_COMPLETED"}, code=422)
        call(client, "PUT", route, body={**{key: item[key] for key in ("method", "disposition_pic")},
                                        "status": "DISPOSED_COMPLETED"})
    reasons = call(client, "GET", url(ecn_id, "/closure"))["reasons"]
    assert [row["gate"] for row in reasons] == ["ISSUES"]
    call(client, "POST", url(ecn_id, f"/issues/{issue['issue_id']}/resolve"), "品质部",
         body={"resolution": "已验证并隔离"})
    assert call(client, "GET", url(ecn_id, "/closure")) == {"can_close": True, "reasons": []}
    call(client, "POST", close_url, code=403)
    closed = call(client, "POST", close_url, "QC" if ecn_id == CERTIFICATE else "副总经理")
    assert closed["status"] == State.CLOSED and closed["closed_at"]
    actions = {row["action"] for row in call(client, "GET", url(ecn_id, "/audit"))}
    assert {"IMPORT_PDF", "AI_GENERATED", "AI_ACCEPT", "AI_OVERRIDE", "SUBMITTED",
            "FINAL_APPROVAL", "ECN_RELEASED", "SIGNED_OFF", "EXECUTION_FEEDBACK",
            "ISSUE_REPORTED", "ISSUE_RESOLVED", "DISPOSITION_UPDATED", "CLOSED"} <= actions


def test_veto_and_targeted_then_full_revision(client):
    accept_headers(client, CERTIFICATE)
    assert submit(client, CERTIFICATE)["status"] == State.FINAL
    assert review(client, CERTIFICATE, "财务部", False)["status"] == State.REJECTED
    approve_final(client, CERTIFICATE, code=409)
    call(client, "POST", url(CERTIFICATE, "/release"), "开发部", code=409)
    updates = {"price_handling": "重报", "cost_bearer": "公司承担"}
    preview = call(client, "POST", url(CERTIFICATE, "/resubmission-diff"), body=updates)
    assert preview["mode"] == "TARGETED"
    assert {row["field"] for row in preview["diff"]} == updates.keys()
    assert set(preview["reset_departments"]) == {"业务部", "财务部"}
    targeted = call(client, "POST", url(CERTIFICATE, "/resubmit"), body=updates)
    assert targeted["ecn"]["version"] == "B"
    for name, record in targeted["ecn"]["feasibility_reviews"].items():
        assert record["approved"] is (None if name in preview["reset_departments"] else True)
    review(client, CERTIFICATE, "工程部", False)
    full = call(client, "POST", url(CERTIFICATE, "/resubmit"), body={"after_change": "新增物料，修订技术参数"})
    assert full["mode"] == "FULL" and full["ecn"]["version"] == "C"
    assert all(item["approved"] is None for item in full["ecn"]["feasibility_reviews"].values())
    assert any(row["status"] == "EXPIRED" and row["previous_review"]["approved"] is True
               for row in full["ecn"]["review_history"])
    audit = call(client, "GET", url(CERTIFICATE, "/audit"))
    assert sum(row["action"] == "VETO" for row in audit) == 2
    veto = [row for row in audit if row["action"] == "VETO"][0]
    assert veto["before_snapshot"]["status"] == State.FINAL
    assert veto["after_snapshot"]["status"] == State.REJECTED


def test_optional_rejection_and_late_required_veto(client):
    deed = new_ecn(client)["ecn_id"]
    assert submit(client, deed)["status"] == State.EVALUATION
    assert review(client, deed, "采购部", False)["status"] == State.EVALUATION
    for department in ("工程部", "业务部", "计划部", "生产部", "品质部"):
        result = review(client, deed, department)
    assert result["status"] == State.FINAL
    approve_final(client, deed, "与客户沟通后再通知变更")
    call(client, "POST", url(deed, "/release"), "工程部", code=409)
    approve_final(client, deed)
    assert review(client, deed, "工程部", False)["status"] == State.REJECTED
    call(client, "POST", url(deed, "/release"), "工程部", code=409)


@pytest.mark.parametrize(("urgency", "hours"), [("URGENT", 4), ("NORMAL", 24)])
def test_sla_reminders_escalations_and_delegation(client, urgency, hours):
    ecn_id = new_ecn(client, urgency=urgency)["ecn_id"]
    ecn = submit(client, ecn_id)
    assigned = datetime.fromisoformat(ecn["feasibility_reviews"]["工程部"]["assigned_at"])
    summary = call(client, "GET", "/api/rules")
    assert set(summary) == {"resubmission", "sla", "closure"}
    route = url(ecn_id, "/sla/check")
    for factor, level in ((0.74, None), (0.75, 0), (1.01, 1), (2.01, 2), (3, None)):
        payload = {"at": (assigned + timedelta(hours=hours * factor)).isoformat()}
        result = call(client, "POST", route, body=payload)
        assert result["sla_hours"] == hours
        assert {row["level"] for row in result["new_events"]} == ({level} if level is not None else set())
        if level == 1:
            assert "PMC计划经理" in result["new_events"][0]["recipients"]
        if level == 2:
            assert result["new_events"][0]["recipients"] == ["副总经理"]
    delegation = call(client, "POST", url(ecn_id, "/delegations/工程部"), "工程部", body={
        "delegate_to": "李代理", "reason": "原责任人离岗", "effective_until": (now() + timedelta(hours=2)).isoformat(),
    }, code=201)
    assert delegation["original_assignee"] == "陈学文"
    review(client, ecn_id, "工程部", code=403)
    done = review(client, ecn_id, "工程部", actor="李代理")
    assert done["feasibility_reviews"]["工程部"]["reviewer"] == "李代理"
    assert len(call(client, "GET", url(ecn_id, "/sla"))["delegations"]) == 1


def test_repeat_order_lineage_and_trace_reporting(client):
    invalid = {"ecn_id": "RE-1", "change_scenario": "REPEAT_ORDER"}
    call(client, "POST", "/api/ecns", body=invalid, code=422)
    call(client, "POST", "/api/ecns", body={**invalid, "product_code": "KT0469", "base_product_version": "V0.1",
                                          "parent_ecn_id": "HIST-KT0469-11"}, code=422)
    followup = new_ecn(client, "RE-1", change_scenario="REPEAT_ORDER", product_code="KT0469", product_version="V1.2",
                       base_product_version="V1.1", parent_ecn_id="HIST-KT0469-11", apply_date="2026-07-12")
    assert followup["parent_ecn_id"] == "HIST-KT0469-11"
    trace = call(client, "GET", "/api/traceability?customer=CUST-SANTUO&product_code=KT0469")
    assert [node["product_version"] for node in trace["version_trees"]["KT0469"]] == ["V1.0", "V1.1", "V2.0"]
    assert all(row["diff"] for row in trace["changes"])
    period = call(client, "GET", "/api/traceability?product_code=KT0469&start=2026-10-01&end=2026-10-31")
    assert [row["ecn_id"] for row in period["changes"]] == [CERTIFICATE]
    stats = call(client, "GET", "/api/reports")
    assert stats["customer_frequency"][0]["customer_id"] == "CUST-SANTUO"
    assert stats["product_version_statistics"] == {"KT0469": 4, "YL-CAT6-SZ380": 2}
    assert sum(row["percentage"] for row in stats["trigger_distribution"]) == pytest.approx(100)
    assert stats["cost_impact"]["cumulative_rmb"] == pytest.approx(7151.20)


def test_factory_routing_required_fields_and_finance_director(client):
    path = "/api/factories/IDN-JKT/routing"
    call(client, "PUT", path + "/包装", "系统", body={
        "required_fields": ["order_qty"], "optional_departments": ["财务部", "采购部", "计划部"],
        "notification_departments": ["品管", "仓库"], "finance_director_cost_threshold": 500,
    })
    assert call(client, "GET", path + "?change_type=包装")["required_fields"] == ["order_qty"]
    ecn_id = new_ecn(client, factory_id="IDN-JKT", change_types=["包装", "物料"],
                     added_material_codes=["3304911"])["ecn_id"]
    call(client, "POST", url(ecn_id, "/submit"), code=422)
    call(client, "PATCH", url(ecn_id), body={"order_qty": 1000})
    assert submit(client, ecn_id)["required_signoffs"] == ["品管", "仓库"]
    result = review(client, ecn_id, "采购部", details={"original_price": 0, "current_price": 1})
    assert result["feasibility_reviews"]["财务部"]["required"]
    assert result["feasibility_reviews"]["财务总监"]["assigned_at"] is None
    assert not result["feasibility_reviews"]["计划部"]["required"]
    review(client, ecn_id, "财务总监", code=409)
    for department in ("工程部", "业务部", "生产部", "品质部", "财务部"):
        result = review(client, ecn_id, department)
    assert result["feasibility_reviews"]["财务总监"]["assigned_at"]
    assert review(client, ecn_id, "财务总监")["status"] == State.FINAL


def test_wms_sync_ai_review_validation_and_persistence(client):
    store = client.app.state.store
    with store.transaction(write=True) as tx:
        key = "CIXI-HQ/3304911"
        external = tx.get("external_wms", key)
        tx.put("external_wms", key, {**external, "stock_qty": 20})
    synced = call(client, "POST", "/api/factories/CIXI-HQ/inventory/sync", "仓库")
    assert synced["synced_count"] and {"risk": "STOCK_CHANGED", "item_id": "3304911", "difference": 20} in synced["warnings"]
    accept_headers(client, CERTIFICATE)
    report = call(client, "POST", url(CERTIFICATE, "/assessments/copilot"))
    assert report["risks"]["material_kitting"]["zero_stock_items"] == ["3304843"]
    path = url(CERTIFICATE, "/assessments/copilot/review")
    call(client, "POST", path, body={"decision": "OVERRIDE"}, code=422)
    call(client, "POST", path, body={"decision": "MODIFY", "changes": {"bad": "bad"}}, code=422)
    changed = call(client, "POST", path, body={
        "decision": "MODIFY", "changes": {"finished_goods_sales.wip_qty_total": {
            "method": "改作它用", "disposition_pic": "王工"}},
    })
    assert changed["applied"]["finished_goods_sales.wip_qty_total"]["method"] == "改作它用"
    with TestClient(create_app(store.path)) as restarted:
        row = get_ecn(restarted, CERTIFICATE)
        assert row["customer_name"].startswith("三拓")
        assert row["dispositions"]["finished_goods_sales.wip_qty_total"]["disposition_pic"] == "王工"
        assert call(restarted, "GET", "/health") == {"status": "ok", "seeded": True}
    with store.transaction(write=True) as tx:
        for statement in ("UPDATE audit_logs SET body='{}'", "DELETE FROM audit_logs",
                          "INSERT OR REPLACE INTO audit_logs (seq, ecn_id, body) VALUES (1, 'fake', '{}')"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                tx.conn.execute(statement)


def test_desensitization_and_natural_language_queries(client):
    accept_headers(client, CARTON)
    export = call(client, "GET", url(CARTON, "/export"))
    blob = json.dumps(export, ensure_ascii=False)
    for value in ("深圳山泽基业科技有限公司", "洪佳萍", "SAMZHE-BOX-380", "4.93", "5.6"):
        assert value not in blob
    assert "深圳山***有限公司" in blob and "洪*萍" in blob
    audit = call(client, "GET", url(CARTON, "/audit?desensitize=true"))
    assert "洪佳萍" not in json.dumps(audit, ensure_ascii=False)
    for query, intent, reference in (
        ("查一下KT0469近半年改过几次、改了什么", "PRODUCT_HISTORY", CERTIFICATE),
        ("山泽纸箱变更那单采购单价涨了多少、有哪些风险", "CHANGE_RISK", CARTON),
        ("统计各客户的变更频次", "CUSTOMER_FREQUENCY", CERTIFICATE),
    ):
        answer = call(client, "POST", "/api/nlq", body={"query": query, "as_of": "2026-11-27"})
        assert answer["intent"] == intent and reference in answer["references"] and answer["summary"]
        if intent == "PRODUCT_HISTORY":
            assert answer["answer"]["count"] == 2
        if intent == "CHANGE_RISK":
            assert answer["answer"]["cost"]["increase_pct"] == 13.59
            safe = call(client, "POST", "/api/nlq?desensitize=true", body={"query": query})
            assert safe["answer"]["cost"]["original_price"] == "***"
            assert "0.67" not in safe["summary"]
    call(client, "POST", "/api/nlq", body={"query": "任意无关内容"}, code=422)


@pytest.mark.parametrize("ecn_id,material", [(CERTIFICATE, "3304911"), (CARTON, "BOX-SZ-380")])
def test_supply_chain_bom_kitting_reschedule_confirm_and_rollback(client, ecn_id, material):
    raw = call(client, "GET", "/api/supply-chain/bom/CU")
    assert ["CU", "CORE", "CABLE", "KT0469"] in raw["downstream_paths"]
    assert set(raw["affected_components"]) == {"CORE", "CABLE"}
    bom = call(client, "GET", f"/api/supply-chain/bom/{material}")
    assert bom["purchase_orders"] and bom["customer_order_batches"] and bom["graph"]["edges"]
    if ecn_id == CARTON:
        assert bom["suppliers"] == ["三松包装"]
        assert sum(row["quantity"] for row in bom["purchase_orders"] if row["state"] == "ORDERED_WIP") == 1200
    kitting = call(client, "GET", url(ecn_id, "/kitting"))
    assert_explainable(kitting)
    assert len(kitting["work_orders"]) == 2
    total_remaining = 0
    for row in kitting["work_orders"]:
        assert row["kitting_rate_pct"] < 100
        shortage = next(item for item in row["shortage_list"] if item["item_id"] == material)
        assert shortage["shortage_qty"] > 0
        total_remaining += shortage["remaining_after_planned_receipts"]
        assert "紧急催交" in {item["action"] for item in shortage["recommendations"]}
        if ecn_id == CARTON:
            assert "替代料" in {item["action"] for item in shortage["recommendations"]}
    assert total_remaining == (50 if ecn_id == CERTIFICATE else 160)
    work_order_url = "/api/factories/CIXI-HQ/work-orders"
    original = call(client, "GET", work_order_url)
    plan = call(client, "POST", url(ecn_id, "/schedule"), "计划部", code=201)
    assert_explainable(plan)
    assert plan["delayed_orders_count"]["after"] > plan["delayed_orders_count"]["before"]
    assert plan["switching_cost_rmb"] > 0 and plan["unresolved_supply"]
    assert len(plan["line_utilization_diff"]) == 4
    assert any(row["new_end"] > row["original_end"] for row in plan["order_schedule_Comparison"])
    assert call(client, "GET", work_order_url) == original
    plan_url = url(ecn_id, f"/schedule/{plan['plan_id']}")
    assert call(client, "POST", plan_url, "计划部", body={"decision": "CONFIRM"})["status"] == "CONFIRMED"
    assert call(client, "GET", work_order_url) != original
    assert call(client, "POST", plan_url, "计划部", body={"decision": "ROLLBACK"})["status"] == "ROLLED_BACK"
    assert call(client, "GET", work_order_url) == original
    assert call(client, "POST", plan_url, "计划部", body={"decision": "ROLLBACK"})["status"] == "ROLLED_BACK"
    assert call(client, "POST", plan_url, "计划部", body={"decision": "CONFIRM"}, code=409)


def test_schedule_conflict_leaves_mes_intact(client):
    first = call(client, "POST", url(CERTIFICATE, "/schedule"), "计划部", code=201)
    second = call(client, "POST", url(CARTON, "/schedule"), "计划部", code=201)
    call(client, "POST", url(CERTIFICATE, f"/schedule/{first['plan_id']}"), "计划部", body={"decision": "CONFIRM"})
    current = call(client, "GET", "/api/factories/CIXI-HQ/work-orders")
    call(client, "POST", url(CARTON, f"/schedule/{second['plan_id']}"), "计划部", body={"decision": "CONFIRM"}, code=409)
    assert call(client, "GET", "/api/factories/CIXI-HQ/work-orders") == current


def test_final_task_is_covered_by_automatic_sla_sweep(client):
    accept_headers(client, CERTIFICATE)
    record = submit(client, CERTIFICATE)
    at = datetime.fromisoformat(record["final_approval"]["assigned_at"]) + timedelta(hours=25)
    sweep_sla(client.app.state.store, at)
    events = call(client, "GET", url(CERTIFICATE, "/sla"))["events"]
    assert [(event["task"], event["level"]) for event in events] == [("副总经理", 1)]
    sweep_sla(client.app.state.store, at)
    assert call(client, "GET", url(CERTIFICATE, "/sla"))["events"] == events


def test_header_inference_on_new_draft_and_stale_review(client):
    new_ecn(client, customer_name=None, customer_part_no=None, product_code=None,
            before_change="KT0469 三拓 圆型标签客供", after_change="改为外购标签")
    draft = url("TEST-ECN")
    validation = call(client, "POST", draft + "/assessments/validation")
    assert validation["header_candidates"] == {
        "customer_name": "三拓科技", "customer_id": "CUST-SANTUO", "product_code": "KT0469",
    }
    assert any(row["item_id"] == "KT0469" for row in validation["inventory_candidates"])
    call(client, "PATCH", draft, body={"product_code": "KT0469"})
    call(client, "POST", draft + "/assessments/validation/review", body={"decision": "ACCEPT"}, code=409)


def test_carton_finance_approval_expires_after_purchase_requote(client):
    accept_headers(client, CARTON)
    submit(client, CARTON)
    assert review(client, CARTON, "财务部")["status"] == State.FINAL
    updated = review(client, CARTON, "采购部", details={"current_price": 5.75})
    assert updated["status"] == State.EVALUATION
    assert updated["feasibility_reviews"]["财务部"]["status"] == "EXPIRED"
    approve_final(client, CARTON, code=409)


def test_human_routing_classification_is_applied_without_waiving_finance(client):
    accept_headers(client, CARTON)
    call(client, "POST", url(CARTON, "/assessments/routing"))
    applied = call(client, "POST", url(CARTON, "/assessments/routing/review"), body={
        "decision": "MODIFY", "changes": {"change_types": ["包装"]},
    })
    assert applied["applied"]["change_types"] == ["包装"]
    submitted = submit(client, CARTON)
    assert submitted["change_types"] == ["包装"]
    assert submitted["feasibility_reviews"]["财务部"]["required"]
    call(client, "POST", url(CARTON, "/assessments/routing"))
    assert review(client, CARTON, "财务部")["change_types"] == ["包装"]


def test_finance_waits_for_all_required_predecessors_and_reopens_on_changed_basis(client):
    ecn_id = new_ecn(client, changed_material_codes=["BOX-SZ-380"])["ecn_id"]
    record = submit(client, ecn_id)
    assert record["feasibility_reviews"]["财务部"]["assigned_at"] is None
    message = review(client, ecn_id, "财务部", code=400)["detail"]
    upstream = set(REVIEWERS) - {"财务部"}
    assert all(name in message for name in upstream)
    for name in ("工程部", "业务部", "计划部", "生产部", "品质部", "采购部"):
        record = review(client, ecn_id, name)
    assert record["feasibility_reviews"]["财务部"]["assigned_at"]
    assert review(client, ecn_id, "财务部")["status"] == State.FINAL

    change = {"material_warehouse": {"stock_qty": 10}}
    stock_update = call(client, "PUT", url(ecn_id, "/inventory"), "仓库", body=change)
    assert stock_update["feasibility_reviews"]["财务部"]["status"] == "EXPIRED"
    assert stock_update["status"] == State.EVALUATION
    assert review(client, ecn_id, "财务部")["status"] == State.FINAL
    assert call(client, "PUT", url(ecn_id, "/inventory"), "仓库", body=change)["status"] == State.FINAL
    price_update = review(client, ecn_id, "采购部", details={"original_price": 2, "current_price": 3})
    assert price_update["feasibility_reviews"]["财务部"]["status"] == "EXPIRED"
    review(client, ecn_id, "财务部")
    quantity_update = review(client, ecn_id, "生产部", details={"estimated_usage_qty": 21})
    assert quantity_update["feasibility_reviews"]["财务部"]["status"] == "EXPIRED"
    log = call(client, "GET", url(ecn_id, "/audit"))
    expires = [row for row in log if row["action"] == "FINANCE_REVIEW_EXPIRED"]
    assert [row["department"] for row in expires] == ["仓库", "采购部", "生产部"]
    assert all(row["after_snapshot"]["feasibility_reviews"]["财务部"]["status"] == "EXPIRED" for row in expires)


@pytest.mark.parametrize("initiator_dept, trigger, notify", [
    ("工程部", "CUSTOMER_REQ", True),
    ("生产部", "TRIAL_ISSUE", False),
    ("业务部", "CUSTOMER_REQ", False),
])
def test_veto_routes_to_original_initiator_and_notifies_sales_when_customer_related(client, initiator_dept, trigger, notify):
    ecn_id = "TEST-RETURN-ROUTE"
    form = {"ecn_id": ecn_id, "product_code": "TEST-BOX", "change_trigger": trigger, "change_types": ["包装"],
            "before_change": "旧包装", "after_change": "新版包装",
            **({"customer_name": "演示客户", "customer_part_no": "BOX-123"} if trigger == "CUSTOMER_REQ" else {})}
    call(client, "POST", "/api/ecns", initiator_dept, "原申请人", form, 201)
    call(client, "POST", url(ecn_id, "/submit"), initiator_dept, "原申请人")
    returned = review(client, ecn_id, "品质部", False)
    assert returned["status"] == State.REJECTED
    expected = {"returned_to_actor": "原申请人", "returned_to_department": initiator_dept,
                "notify_sales_on_return": notify}
    audit = call(client, "GET", url(ecn_id, "/audit"))
    assert audit[-1]["action"] == "VETO"
    for field, value in expected.items():
        assert returned[field] == audit[-1]["after_snapshot"][field] == value
    safe = call(client, "GET", url(ecn_id, "/export"))
    assert safe["returned_to_actor"] != expected["returned_to_actor"]


def test_carton_dimension_attributes_and_inventory_states(client):
    carton = call(client, "POST", url(CARTON, "/assessments/validation"))
    warnings = {row["code"]: row for row in carton["warnings"]}
    assert "第1页载明外尺寸 380×380×280 mm" in warnings["CARTON_DIMENSION_ATTRIBUTES"]["explanation"]
    assert "第4页展开图所列 370×370×270 mm" in warnings["CARTON_DIMENSION_ATTRIBUTES"]["explanation"]
    assert "制造尺寸/内折尺寸" in warnings["CARTON_DIMENSION_ATTRIBUTES"]["explanation"]
    assert {"第1页·外尺寸", "第4页·制造尺寸/内折尺寸"} <= set(warnings["CARTON_DIMENSION_ATTRIBUTES"]["rule_references"])
    assert "线边余料、隔离冻结量" in warnings["UNRECONCILED_STOCK"]["explanation"]
    assert [step["decision"] for step in carton["old_stock_switch_plan"]] == [
        "停止补购旧料", "开始采购新料", "首张适用工单领用新料",
    ]
    certificate = call(client, "POST", url(CERTIFICATE, "/assessments/validation"))
    rows = {row["item_id"]: row for row in certificate["inventory_checks"]}
    assert rows["finished_goods_sales.stock_qty"]["status"] == "CONFIRMED_ZERO"
    assert rows["finished_goods_sales.stock_qty"]["quantity"] == 0
    for key in ("semi_finished_pmc.stock_qty", "material_warehouse.stock_qty", "material_purchasing.in_transit_qty"):
        assert rows[key]["status"] == "PENDING_CHECK"
        assert rows[key]["paper_status"] == "BLANK"
        assert rows[key]["quantity"] is None
    new_ecn(client)
    assert get_ecn(client, "TEST-ECN")["inventory_query"]["material_warehouse"]["quantity_states"]["stock_qty"] == "BLANK"


def test_isolation_and_partial_disposal_block_closure_until_posting_and_drawing_are_verified(client):
    demo = get_ecn(client, EXECUTION_DEMO)
    item_id = "material_warehouse.stock_qty"
    endpoint = url(EXECUTION_DEMO, f"/dispositions/{item_id}")
    issue_id, = demo["issues"]
    probe = url(EXECUTION_DEMO, "/close")
    gate = call(client, "POST", probe, "品质部", code=409)["detail"]
    gap = next(row for row in gate["reasons"] if row["gate"] == "DISPOSITION")
    assert (gap["approved_qty"], gap["completed_qty"], gap["remaining_qty"]) == (10, 6, 4)
    assert gap["disposition_pic"] == "演示仓管员"
    assert gap["batch_no"] == "DEMO-OLD-LOT-01"
    assert any(row["gate"] == "ISSUES" and row["work_order"] == "DEMO-WO-001" for row in gate["reasons"])
    audit = call(client, "GET", url(EXECUTION_DEMO, "/audit"))
    isolated = next(event["after_snapshot"] for event in audit if event["action"] == "DISPOSITION_UPDATED")
    assert isolated["dispositions"][item_id]["status"] == "ISOLATED"
    # Replay the isolated snapshot through both closure endpoints before resuming the partial state.
    with client.app.state.store.transaction(write=True) as tx:
        tx.put("ecn", EXECUTION_DEMO, isolated)
    blocked = call(client, "POST", probe, "品质部", code=409)["detail"]["reasons"]
    assert next(row for row in blocked if row["gate"] == "DISPOSITION")["remaining_qty"] == 10
    call(client, "PUT", endpoint, "仓库", body={"status": "PARTIAL_DISPOSED", "completed_qty": 6}, code=422)
    call(client, "PUT", endpoint, "仓库", body={
        "status": "PARTIAL_DISPOSED", "completed_qty": 6, "voucher_no": "DEMO-SCRAP-006",
    })
    completion = {"status": "DISPOSED_COMPLETED", "completed_qty": 10}
    for voucher in (None, "DEMO-SCRAP-006"):
        call(client, "PUT", endpoint, "仓库", body={**completion, "voucher_no": voucher}, code=422)
    done = call(client, "PUT", endpoint, "仓库", body={**completion, "voucher_no": "DEMO-SCRAP-004"})
    assert done["dispositions"][item_id]["vouchers"] == {"DEMO-SCRAP-006": 6, "DEMO-SCRAP-004": 4}
    assert done["dispositions"][item_id]["remaining_qty"] == 0
    reasons = call(client, "GET", url(EXECUTION_DEMO, "/closure"))["reasons"]
    assert [reason["gate"] for reason in reasons] == ["ISSUES"]
    resolution = url(EXECUTION_DEMO, f"/issues/{issue_id}/resolve")
    call(client, "POST", resolution, "品质部", body={"resolution": "已复核"}, code=409)
    call(client, "POST", url(EXECUTION_DEMO, "/signoffs/生产"), "生产部", body={
        "execution_evidence": {"work_order": "DEMO-WO-001", "actual_version": "DWG-B", "voucher_no": "FIRST-ARTICLE-001"},
    })
    call(client, "POST", resolution, "品质部", body={"resolution": "复核整改凭证 FIRST-ARTICLE-001"})
    actual = call(client, "POST", url(EXECUTION_DEMO, "/effective"), "计划部", body={"condition_value": "DEMO-WO-001"})
    assert actual["final_approval"]["triggered_at"] < actual["final_approval"]["actual_effective_at"]
    assert call(client, "POST", probe, "品质部")["status"] == State.CLOSED


def test_three_workflow_clocks_distinguish_approved_wait_and_execution_delay(client):
    accept_headers(client, CERTIFICATE)
    submit(client, CERTIFICATE)
    path = url(CERTIFICATE, "/sla")
    assert call(client, "GET", path)["clock_category"] == "APPROVAL_WAIT"
    approve_final(client, CERTIFICATE)
    call(client, "POST", url(CERTIFICATE, "/release"), "工程部")
    waiting = call(client, "GET", path)
    assert waiting["clock_category"] == "APPROVED_CONSUMING_OLD_STOCK"
    assert not waiting["execution_overdue"] and waiting["clock_deadline"] is None
    call(client, "POST", url(CERTIFICATE, "/trigger"), "计划部", body={"condition_value": "SO-001"})
    assert call(client, "GET", path)["clock_category"] == "EXECUTION_AFTER_TRIGGER"
    demo = call(client, "GET", url(EXECUTION_DEMO, "/sla"))
    assert demo["clock_category"] == "EXECUTION_AFTER_TRIGGER"
    assert demo["execution_overdue"] and demo["wrong_version"]


@pytest.mark.parametrize("method, route, body", [
    ("POST", "/reviews/财务部", {"approved": True}),
    ("POST", "/final-approval", {"decision": "同意变更"}),
    ("POST", "/release", None),
    ("PUT", "/dispositions/material_warehouse.stock_qty", {"status": "DISPOSED_COMPLETED"}),
    ("POST", "/close", None),
])
def test_ai_marked_requests_are_denied_and_audited(client, method, route, body):
    before = get_ecn(client, EXECUTION_DEMO)
    for department, actor in [("AI", "演示助手"), ("品质部", "AI-Copilot")]:
        result = call(client, method, url(EXECUTION_DEMO, route), department, actor, body, 403)
        assert "AI 能力边界拦截" in result["detail"]
    assert get_ecn(client, EXECUTION_DEMO) == before
    log = call(client, "GET", url(EXECUTION_DEMO, "/audit"))
    assert [event["action"] for event in log[-2:]] == ["AI_ACTION_DENIED"] * 2


def test_acceptance_criteria_returns_live_evidence_and_four_case_studies(client):
    endpoint = "/api/acceptance-criteria"
    result = call(client, "GET", endpoint)
    assert [row["id"] for row in result["criteria"]] == list(range(1, 9))
    assert {row["name"] for row in result["case_studies"]} == {"Teradyne", "航盛电子", "ERPNext", "OPA"}
    for row in result["criteria"] + result["case_studies"]:
        assert row["evidence"]
        assert all(entry["href"].startswith("#/") and entry["api"].startswith("/api/")
                   and entry["role"] and entry["steps"] and entry["observed"] for entry in row["evidence"])
    assert result["criteria"][1]["status"] == "PENDING_VERIFICATION"
    call(client, "POST", url(EXECUTION_DEMO, "/close"), "AI", code=403)
    refreshed = call(client, "GET", endpoint)
    assert refreshed["criteria"][1]["status"] == "VERIFIED"
    assert refreshed["criteria"][1]["evidence"][0]["observed"]["denial_audit_ids"]


def test_frontend_static_files_are_served(client):
    import re
    from pathlib import Path

    index = client.get("/")
    assert index.status_code == 200 and "text/html" in index.headers["content-type"]
    assert "/assets/js/app.js" in index.text and "/assets/css/app.css" in index.text
    root = Path(__file__).resolve().parents[1] / "frontend"
    modules = sorted((root / "assets" / "js").rglob("*.js"))
    assert {"app.js", "api.js", "ui.js", "components.js"} <= {path.name for path in modules}
    for path in [root / "assets" / "favicon.svg", root / "assets" / "css" / "app.css", *modules]:
        response = client.get("/" + path.relative_to(root).as_posix())
        assert response.status_code == 200, path
        assert response.content == path.read_bytes()
        if path.suffix == ".js":
            assert "javascript" in response.headers["content-type"]
            for target in re.findall(r"""(?:from\s+|import\()\s*['"](\.{1,2}/[^'"]+)['"]""", response.text):
                assert (path.parent / target).resolve().is_file(), f"{path.name} -> {target}"
    assert client.get("/assets/js/missing.js").status_code == 404
    assert client.get("/api/ecns").status_code == 200


def test_repeat_order_without_parent_ecn_and_derived_part_and_dynamic_switch_plan(client):
    # 1. 首次从存量老品基线返单（无系统内历史 parent_ecn_id）+ 留存 Excel 导入原表快照
    first_repeat = new_ecn(
        client, "REPEAT-NO-PARENT",
        change_scenario="REPEAT_ORDER",
        product_code="KT0469",
        base_product_version="V1.0",
        product_version="V1.1",
        parent_ecn_id=None,
        source_pdf="ERP_返单导出_KT0469.csv",
        source_evidence={"import_source_file": "ERP_返单导出_KT0469.csv",
                         "header_raw": {"customer_on_paper": "三拓科技"}},
    )
    assert first_repeat["change_scenario"] == "REPEAT_ORDER"
    assert first_repeat["parent_ecn_id"] is None
    assert first_repeat["source_pdf"] == "ERP_返单导出_KT0469.csv"

    # 2. 衍生型号返单（KT0469-B 关联父单 HIST-KT0469-11）允许通过
    derived_repeat = new_ecn(
        client, "REPEAT-DERIVED",
        change_scenario="REPEAT_ORDER",
        product_code="KT0469-B",
        base_product_version="V1.1",
        product_version="V2.0",
        parent_ecn_id="HIST-KT0469-11",
    )
    assert derived_repeat["product_code"] == "KT0469-B"

    # 3. 新旧料供求关系动态切换顺序验证：
    # (a) 三拓合格证单 (CERTIFICATE)：旧料为0，新料采购周期3天 -> 推荐先采新料防断料 (PROCURE_NEW_FIRST_THEN_STOP_OLD)
    cert_val = call(client, "POST", url(CERTIFICATE, "/assessments/validation"))
    cert_sd = cert_val["supply_demand_analysis"]
    assert cert_sd["strategy"] == "PROCURE_NEW_FIRST_THEN_STOP_OLD"
    assert cert_sd["first_applicable_work_order"] == "WO-001"
    assert cert_sd["steps"][1]["recommended_order"] == 1  # 开始采购新料排第1

    # (b) 山泽纸箱单 (CARTON)：旧料采购在制 1200 只（可撑 3.2 天 > 新料周期 2 天）-> 推荐先停补购旧料、自然消耗 (STOP_OLD_AND_NATURAL_CONSUME)
    carton_val = call(client, "POST", url(CARTON, "/assessments/validation"))
    carton_sd = carton_val["supply_demand_analysis"]
    assert carton_sd["strategy"] == "STOP_OLD_AND_NATURAL_CONSUME"
    assert carton_sd["first_applicable_work_order"] == "WO-002"
    assert carton_sd["steps"][0]["recommended_order"] == 1  # 停止补购旧料排第1

    # (c) 安规法规触发 -> 立即冻结旧料并加急采新料 (IMMEDIATE_FREEZE_AND_PROCURE)
    reg_ecn = new_ecn(client, "REG-SWITCH", change_trigger="安规法规", changed_material_codes=["BOX-SZ-380"])
    reg_sla = call(client, "GET", url(reg_ecn["ecn_id"], "/sla"))
    assert reg_sla["supply_demand_analysis"]["strategy"] == "IMMEDIATE_FREEZE_AND_PROCURE"

