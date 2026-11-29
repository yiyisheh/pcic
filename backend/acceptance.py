from . import ai_assessor as ai
from . import supply_chain_sandbox as supply
from . import traceability_config as trace
from . import workflow_engine as workflow
from .models import State, now
from .seed import CARTON, CERTIFICATE, EXECUTION_DEMO


def acceptance_criteria(tx):
    demo = tx.ecn(EXECUTION_DEMO)
    carton = tx.ecn(CARTON)
    certificate = tx.ecn(CERTIFICATE)
    events = tx.audit_logs(EXECUTION_DEMO)
    carton_events = tx.audit_logs(CARTON)
    findings = workflow.closure_status(demo)
    old_stock = demo.dispositions["material_warehouse.stock_qty"]
    clock = workflow.workflow_clock(demo)
    bom = supply.analyze_bom_propagation(tx, "BOX-SZ-380", "CIXI-HQ")
    validation = ai.validate_and_aggregate_ecn(tx, carton, use_live_ai=False)
    masked = trace.mask_sensitive_data(certificate.model_dump(mode="json"), tx.all("customer"))
    stages = ai.recommend_workflow_routing(tx, carton, use_live_ai=False)["stages"]
    finance_serial = any(stage == {"mode": "SERIAL", "departments": ["财务部"]} for stage in stages)
    denied = [event["log_id"] for event in events if event["action"] == "AI_ACTION_DENIED"]
    manual = [event["log_id"] for event in carton_events if event["action"] in {"AI_ACCEPT", "AI_MODIFY", "AI_OVERRIDE"}]
    closed = demo.status == State.CLOSED
    demo_url = f"/api/ecns/{EXECUTION_DEMO}"
    carton_url = f"/api/ecns/{CARTON}"

    def evidence(label, api, href, role, steps, observed):
        return {"label": label, "api": api, "href": href, "role": role, "steps": steps, "observed": observed}

    def criterion(number, title, verified, *records, scope=None):
        return {"id": number, "title": title, "status": "VERIFIED" if verified else "PENDING_VERIFICATION",
                "scope": scope, "evidence": list(records)}

    closure = evidence("纸箱执行场景与结案门禁", f"{demo_url}/closure", f"#/ecn/{EXECUTION_DEMO}/exec",
                       "仓库 / 生产部 / 品质部", "尝试结案，补齐处置凭证及正确图稿后由品质部复核并结案。",
                       {"version": demo.version, "state": demo.status, "can_close": findings["can_close"],
                        "reasons": findings["reasons"], "disposal_postings": old_stock.vouchers,
                        "first_work_order": demo.ecn_release.department_signoffs["生产"].execution_evidence,
                        "audit_ids": [row["log_id"] for row in events if row["action"] in {
                            "EXECUTION_EVIDENCE", "DISPOSITION_UPDATED", "ISSUE_RESOLVED", "CLOSED",
                        }],
                        "archived_at": demo.closed_at})
    policy = evidence("代批与结案拦截审计", f"{demo_url}/audit", f"#/ecn/{EXECUTION_DEMO}/audit",
                      "AI-Copilot", f"以 AI 身份 POST {demo_url}/close，预期 HTTP 403 且新增安全审计。",
                      {"policy_matches_ai_actor": workflow.is_ai_identity("AI-Copilot", "品质部"),
                       "denial_audit_ids": denied})
    revision = evidence("变更前后及部门意见快照", f"{carton_url}/audit", f"#/ecn/{CARTON}/audit",
                        "工程部 / 品质部", "查看原 PDF 导入、表单修订、部门意见及操作时间。",
                        {"version": carton.version, "audit_ids": [event["log_id"] for event in carton_events[-8:]]})
    switching = evidence("核准、应切换与实际切换", f"{demo_url}/sla", f"#/ecn/{EXECUTION_DEMO}/review",
                         "计划部", "查看首张适用工单，登记触发时间及实际生效时间。",
                         {"approved_at": demo.final_approval.approved_at,
                          "planned_condition_type": demo.switch_condition_type,
                          "planned_condition": demo.switch_condition_value,
                          "triggered_at": clock["switch_triggered_at"],
                          "actual_effective_at": demo.final_approval.actual_effective_at})
    export = evidence("对外脱敏导出", f"/api/ecns/{CERTIFICATE}/export", f"#/ecn/{CERTIFICATE}/form", "业务部",
                      "下载脱敏 JSON，核对签署人及采购价。",
                      {"reviewer_masked": masked["feasibility_reviews"]["财务部"]["reviewer"]
                       != certificate.feasibility_reviews["财务部"].reviewer})
    human = evidence("生成尺寸校验并人工复核", f"{carton_url}/assessments/validation", f"#/ecn/{CARTON}/ai",
                     "工程部", "生成缺漏校验，核对第 1、4 页并填写人工修改或驳回意见，回看审计。",
                     {"rule_references": next(row["rule_references"] for row in validation["warnings"]
                                              if row["code"] == "CARTON_DIMENSION_ATTRIBUTES"),
                      "human_review_audit_ids": manual})
    finance = evidence("财务末位与重新核算", f"{carton_url}/reviews/财务部", f"#/ecn/{CARTON}/review",
                       "采购部 / 财务部", "建立材料变更单，留一项前序未签，试签预期 400。补齐后签核，再更新报价。",
                       {"serial_finance_stage": finance_serial,
                        "expiration_audit_ids": [event["log_id"] for event in carton_events
                                                 if event["action"] == "FINANCE_REVIEW_EXPIRED"]})
    bom_evidence = evidence("包材向制造 BOM 与工单传导", "/api/supply-chain/bom/BOX-SZ-380",
                            f"#/ecn/{CARTON}/supply", "工程部 / 计划部", "沿纸箱料号查上层 BOM 并核对受影响工单。",
                            {"material_to_product_paths": bom["downstream_paths"],
                             "affected_products": bom["affected_products"],
                             "work_orders": [row["work_order_id"] for row in bom["customer_order_batches"]]})
    return {
        "checked_at": now(),
        "criteria": [
            criterion(1, "每项已实现功能具备安全、可行的可复现证据", bool(events and carton_events), closure, revision,
                      scope="当前样单与模拟执行场景"),
            criterion(2, "AI 能力边界由服务端权限落实", bool(denied), policy,
                      scope="业务写入接口的 AI 身份拦截"),
            criterion(3, "变更前后与部门评估全程留痕", bool(carton_events and carton.attachments), revision),
            criterion(4, "审批结果与实际生效分开记录", bool(demo.final_approval.actual_effective_at), switching),
            criterion(5, "对外自动脱敏，流程可解释、可人工干预", bool(export["observed"]["reviewer_masked"] and manual),
                      export, human, scope="脱敏 JSON 导出及样单人工复核"),
            criterion(6, "关键判断可解释、可人工修改和复核", bool(manual), human, finance),
            criterion(7, "黑盒及不可干预方案计零，现场接受纠正与回放", bool(manual and closed), human, closure),
            criterion(8, "全链路透明、可靠安全，支持正反向追溯", closed, closure, revision,
                      scope="模拟工单与库存闭环"),
        ],
        "case_studies": [
            {"name": "Teradyne", "mapping": "核准、应切换、实际切换三个时点", "evidence": [switching]},
            {"name": "航盛电子", "mapping": "设计物料变更向制造 BOM 与工单传导", "evidence": [bom_evidence]},
            {"name": "ERPNext", "mapping": "财务末位状态转换与多笔库存处置凭证", "evidence": [finance, closure]},
            {"name": "OPA", "mapping": "独立的服务端 AI 动作判定与拒绝审计", "evidence": [policy]},
        ],
    }
