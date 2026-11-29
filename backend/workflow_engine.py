import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from .ai_assessor import cost_impact, inventory_items, recommend_workflow_routing
from .database import DomainError
from .models import Disposition, ECN, ECNForm, FinalApproval, Issue, REVIEWERS, Review, State, now
from .traceability_config import field_diff, identity

EVALUATING = {State.EVALUATION, State.FINAL}
EXECUTING = {State.SIGNING, State.TRACKING}
COMMERCIAL = {"price_handling", "cost_bearer"}
TECHNICAL = {"product_code", "before_change", "after_change", "change_types", "attachments"}
SALES_ROLES = {"业务部", "业务", "销售", "销售部"}
CUSTOMER_TRIGGERS = {"客户要求", "CUSTOMER_REQ"}
FINANCE_INPUT = re.compile(r"price|cost|qty|quantity|amount|usage|用量|数量|金额|价格|报价|成本|\d+(?:\.\d+)?\s*(?:元|只|件|箱|kg|千克|米)", re.I)
AI_IDENTITY = re.compile(r"^(?:ai|llm|copilot)(?:$|[\W_]|模型|助手)", re.I)
BASE_FIELDS = {"customer_name", "product_code", "customer_part_no", "change_trigger",
               "before_change", "after_change"}
RULES = {
    "resubmission": {"targeted_fields": sorted(COMMERCIAL), "targeted_departments": ["业务部", "财务部"],
                     "technical_fields": sorted(TECHNICAL), "default_mode": "FULL"},
    "sla": {"urgent_hours": 4, "normal_hours": 24, "reminder_fraction_elapsed": 0.75,
            "escalation_levels": {"1": ["部门主管", "PMC计划经理"], "2": ["副总经理"]}},
    "closure": {"required_percentage": 100, "gates": ["SIGNOFF_AND_FEEDBACK", "DISPOSITION", "ISSUES"],
                "authorized_roles": ["品质部", "QC", "副总经理"], "rule_reference": "YL-SL3-001 §5.6"},
}


def require_state(ecn, allowed):
    if ecn.status not in allowed:
        raise DomainError(f"当前状态 {ecn.status} 不允许此操作")


def require_role(department, roles):
    if department not in roles:
        raise DomainError("当前部门无权执行此操作", 403)


def is_ai_identity(actor, department):
    return any(AI_IDENTITY.match(value) for value in (actor, department))


def persist(tx, ecn, actor, department, action, explanation):
    return tx.save_ecn(ecn, actor=actor, department=department, action=action, explanation=explanation)


def validate_lineage(tx, ecn):
    if ecn.parent_ecn_id:
        parent = tx.ecn(ecn.parent_ecn_id)
        parent_product = identity(parent.model_dump())["product_code"]
        product = identity(ecn.model_dump())["product_code"]
        same_or_derived = bool(
            product and parent_product and (
                product == parent_product
                or product.startswith(f"{parent_product}-")
                or parent_product.startswith(f"{product}-")
            )
        )
        if (ecn.parent_ecn_id == ecn.ecn_id or not same_or_derived
                or not parent.product_version or parent.product_version != ecn.base_product_version):
            raise DomainError("原 ECN、产品（或派生型号）和历史版本必须一致", 422)
        visited = {ecn.ecn_id}
        while parent:
            if parent.ecn_id in visited:
                raise DomainError("版本关联形成循环", 422)
            visited.add(parent.ecn_id)
            parent = tx.ecn(parent.parent_ecn_id) if parent.parent_ecn_id else None


def create_ecn(tx, form, ecn_id, actor, department):
    if tx.get("ecn", ecn_id):
        raise DomainError("ECN 编号已存在")
    ecn = ECN(ecn_id=ecn_id, initiator_actor=actor, initiator_department=department, **form.model_dump())
    validate_lineage(tx, ecn)
    return persist(tx, ecn, actor, department, "CREATED", "创建 YL-RD4-001 变更草稿")


def form_update(ecn, updates):
    if not updates.keys() <= ECNForm.model_fields.keys():
        raise DomainError("包含不可直接修改的 ECN 字段", 422)
    return ECN.model_validate({**ecn.model_dump(), **updates})


def update_draft(tx, ecn, updates, actor, department):
    require_state(ecn, {State.DRAFT})
    updated = form_update(ecn, updates)
    validate_lineage(tx, updated)
    return persist(tx, updated, actor, department, "FIELDS_UPDATED", "修改表单字段")


def finance_predecessors(ecn):
    # 财务总监是财务核算之后的加签节点，不属于前序部门。
    return {name: item for name, item in ecn.feasibility_reviews.items()
            if name not in {"财务部", "财务总监"} and item.required}


def prepare_route(tx, ecn, at):
    routing = recommend_workflow_routing(tx, ecn, use_live_ai=False)
    ecn.required_signoffs = routing["notification_departments"]
    for name, node in routing["departments"].items():
        review = ecn.feasibility_reviews.setdefault(name, Review())
        review.required = node["required"]
        if not node["required"]:
            review.status = "WAIVED"
            review.assigned_at = None
        elif review.approved is None:
            if review.status != "EXPIRED":
                review.status = "PENDING"
        else:
            review.status = "APPROVED" if review.approved else "REJECTED"
    if "财务总监" not in routing["departments"] and "财务总监" in ecn.feasibility_reviews:
        director = ecn.feasibility_reviews["财务总监"]
        director.required, director.status, director.assigned_at = False, "WAIVED", None
    for name, review in ecn.feasibility_reviews.items():
        if not review.required or review.approved is not None:
            continue
        dependencies = (finance_predecessors(ecn).values() if name == "财务部" else
                        [item for node, item in ecn.feasibility_reviews.items() if node != name and item.required]
                        if name == "财务总监" else [])
        review.assigned_at = (review.assigned_at or at) if all(
            item.status == "APPROVED" for item in dependencies
        ) else None


def validate_submission(tx, ecn):
    validate_lineage(tx, ecn)
    routing = recommend_workflow_routing(tx, ecn, use_live_ai=False)
    fields = BASE_FIELDS | set(routing["required_fields"])
    if ecn.initiator_department and ecn.initiator_department not in SALES_ROLES and not customer_related(ecn):
        fields -= {"customer_name", "customer_part_no"} - set(routing["required_fields"])
    missing = []
    for field in sorted(fields):
        value = getattr(ecn, field)
        if value is None or isinstance(value, str) and not value.strip() or isinstance(value, list) and not value:
            missing.append(field)
    if not routing["change_types"]:
        missing.append("change_types")
    if missing:
        raise DomainError({"message": "待补全字段", "fields": missing}, 422)
    ecn.change_types = routing["change_types"]


def customer_related(ecn):
    return bool(ecn.change_trigger in CUSTOMER_TRIGGERS or ecn.customer_id
                or ecn.customer_name or ecn.customer_part_no)


def mark_return(tx, ecn):
    if not ecn.initiator_actor:
        creation = next((event for event in tx.audit_logs(ecn.ecn_id) if event["action"] == "CREATED"), None)
        ecn.initiator_actor = creation["actor"] if creation else REVIEWERS["业务部"]
        ecn.initiator_department = creation["department"] if creation else "业务部"
    ecn.status = State.REJECTED
    ecn.returned_to_actor = ecn.initiator_actor
    ecn.returned_to_department = ecn.initiator_department
    ecn.notify_sales_on_return = ecn.initiator_department not in SALES_ROLES and customer_related(ecn)


def review_progress(tx, ecn, actor, department):
    rejected = [name for name, review in ecn.feasibility_reviews.items() if review.required and review.approved is False]
    if rejected:
        mark_return(tx, ecn)
        return persist(tx, ecn, actor, department, "VETO", "必审部门否决：" + "、".join(rejected))
    if all(review.approved is True for review in ecn.feasibility_reviews.values() if review.required):
        if ecn.status != State.FINAL:
            ecn.status = State.FINAL
            ecn.final_approval.assigned_at = now()
            persist(tx, ecn, actor, department, "READY_FOR_FINAL", "必审部门全部通过，送副总经理核准")
    elif ecn.status != State.EVALUATION:
        ecn.status = State.EVALUATION
        ecn.final_approval.assigned_at = None
        persist(tx, ecn, actor, department, "REVIEW_REQUIRED", "仍有必审节点待会签")
    return ecn


def submit_ecn(tx, ecn, actor, department):
    require_state(ecn, {State.DRAFT})
    validate_submission(tx, ecn)
    ecn.status = State.EVALUATION
    prepare_route(tx, ecn, now())
    persist(tx, ecn, actor, department, "SUBMITTED", "按制度、工厂和变更类别进入库存与可行性评估")
    return review_progress(tx, ecn, actor, department)


def update_inventory(tx, ecn, inventory, actor, department):
    require_state(ecn, EVALUATING)
    if ecn.final_approval.approved_at:
        raise DomainError("最终核准已完成")
    def quantities_and_basis(query):
        return {group: {field: value for field, value in stock.items() if field != "pic_name"}
                for group, stock in query.model_dump().items()}

    previous_basis = quantities_and_basis(ecn.inventory_query)
    ecn.inventory_query = inventory
    ecn.retain_paper_inventory_basis()
    changed = previous_basis != quantities_and_basis(ecn.inventory_query)
    quantities = dict(inventory_items(ecn))
    ecn.dispositions = {key: row for key, row in ecn.dispositions.items() if quantities.get(key) == row.quantity}
    if changed:
        expire_finance(tx, ecn, actor, department, "四方库存核算依据变更")
    prepare_route(tx, ecn, now())
    persist(tx, ecn, actor, department, "INVENTORY_UPDATED", "更新四方库存盘点")
    return review_progress(tx, ecn, actor, department)


def expire_finance(tx, ecn, actor, department, reason, *, except_task=None):
    expired = []
    for name in ("财务部", "财务总监"):
        previous = ecn.feasibility_reviews.get(name)
        if name == except_task or not previous or previous.status != "APPROVED":
            continue
        ecn.review_history.append({"department": name, "version": ecn.version, "status": "EXPIRED",
                                   "reason": reason, "previous_review": previous.model_dump(mode="json")})
        ecn.feasibility_reviews[name] = Review(required=previous.required, details=previous.details, status="EXPIRED")
        expired.append(name)
    if expired:
        persist(tx, ecn, actor, department, "FINANCE_REVIEW_EXPIRED", f"{reason}，{'、'.join(expired)}需重新核算")


def department_review(tx, ecn, task, approved, opinion, details, actor, department):
    require_state(ecn, EVALUATING)
    require_role(department, {task})
    review = ecn.feasibility_reviews.get(task)
    if review is None:
        raise DomainError("审批节点不存在", 404)
    if ecn.final_approval.approved_at and (approved or not review.required):
        raise DomainError("最终核准已完成，仅接受必审部门否决")
    if task == "财务部" and approved:
        pending = [name for name, item in finance_predecessors(ecn).items() if item.status != "APPROVED"]
        if pending:
            raise DomainError(f"财务末位会签约束：前序必审部门 [{', '.join(pending)}] 尚未完成会签，财务部不能提前签核", 400)
    if task == "财务总监" and (not review.required or any(
        item.required and item.approved is not True
        for name, item in ecn.feasibility_reviews.items() if name != task
    )):
        raise DomainError("财务总监加签需等待七方必审会签通过")
    at = now()
    check_task_operator(ecn, task, actor, at)
    previous_cost = cost_impact(tx, ecn)
    changed_inputs = any(FINANCE_INPUT.search(key) and value != review.details.get(key)
                         for key, value in details.items())
    changed_opinion = opinion != review.opinion and FINANCE_INPUT.search(f"{review.opinion or ''} {opinion or ''}")
    changed_commercial = task == "业务部" and any(
        getattr(ecn, key) != details[key] for key in details.keys() & COMMERCIAL
    )
    review.approved = approved
    review.opinion = opinion
    review.reviewer = actor
    review.reviewed_at = at
    review.details.update(details)
    review.status = "APPROVED" if approved else "REJECTED"
    if task == "业务部":
        for key in COMMERCIAL & details.keys():
            setattr(ecn, key, details[key])
    if not approved and review.required:
        persist(tx, ecn, actor, department, "DEPARTMENT_REVIEWED", f"{task}提交可行性评估")
        return review_progress(tx, ecn, actor, department)
    if task != "财务总监" and (changed_inputs or changed_opinion or cost_impact(tx, ecn) != previous_cost
                           or changed_commercial):
        expire_finance(tx, ecn, actor, department, f"{task}更新金额或用量评估依据", except_task=task)
    prepare_route(tx, ecn, at)
    persist(tx, ecn, actor, department, "DEPARTMENT_REVIEWED", f"{task}提交可行性评估")
    return review_progress(tx, ecn, actor, department)


def next_version(version):
    number = 0
    for char in version:
        number = number * 26 + ord(char) - ord("A") + 1
    number += 1
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(ord("A") + remainder) + result
    return result


def resubmission_diff(ecn, updates):
    require_state(ecn, {State.REJECTED})
    updated = form_update(ecn, updates)
    before = ecn.model_dump(mode="json", include=set(ECNForm.model_fields))
    after = updated.model_dump(mode="json", include=set(ECNForm.model_fields))
    diff = field_diff(before, after)
    changed = {row["field"].split(".")[0] for row in diff}
    if not changed:
        raise DomainError("重提需要修改表单字段", 422)
    targeted = changed <= COMMERCIAL
    reset = {"业务部", "财务部"} if targeted else set(updated.feasibility_reviews)
    if targeted and "财务总监" in updated.feasibility_reviews:
        reset.add("财务总监")
    return updated, {"mode": "TARGETED" if targeted else "FULL", "diff": diff,
                     "reset_departments": sorted(reset),
                     "previous_version": ecn.version, "new_version": next_version(ecn.version)}


def resubmit_after_rejection(tx, ecn, updates, actor, department):
    updated, result = resubmission_diff(ecn, updates)
    if result["mode"] == "TARGETED" and any(
        review.required and review.approved is False and name not in result["reset_departments"]
        for name, review in ecn.feasibility_reviews.items()
    ):
        raise DomainError("商务修改未解除其他必审部门的否决，请修订相关字段")
    updated.ai_assessments.clear()
    validate_submission(tx, updated)
    updated.version = result["new_version"]
    for name in result["reset_departments"]:
        review = updated.feasibility_reviews[name]
        expired = review.approved is not None
        if expired:
            updated.review_history.append({
                "department": name, "version": ecn.version, "status": "EXPIRED",
                "previous_review": review.model_dump(mode="json"),
            })
        details = dict(review.details)
        if name == "业务部":
            details.update(price_handling=updated.price_handling, cost_bearer=updated.cost_bearer)
        updated.feasibility_reviews[name] = Review(details=details, status="EXPIRED" if expired else "PENDING")
    updated.revision_history.append(result)
    updated.final_approval = FinalApproval()
    updated.returned_to_actor = updated.returned_to_department = None
    updated.notify_sales_on_return = False
    updated.status = State.EVALUATION
    updated.dispositions.clear()
    prepare_route(tx, updated, now())
    persist(tx, updated, actor, department, "RESUBMITTED", f"{result['mode']} 重审，版本 {updated.version}")
    review_progress(tx, updated, actor, department)
    return updated, result


def active_delegation(ecn, task, at):
    return next((row for row in reversed(ecn.delegations)
                 if row["task"] == task and row["version"] == ecn.version
                 and datetime.fromisoformat(row["effective_from"]) <= at < datetime.fromisoformat(row["effective_until"])),
                None)


def check_task_operator(ecn, task, actor, at):
    delegation = active_delegation(ecn, task, at)
    if delegation and actor != delegation["delegate_to"]:
        raise DomainError("审批任务在代理有效期内", 403)
    if not delegation and any(row["task"] == task and row["delegate_to"] == actor for row in ecn.delegations):
        raise DomainError("当前代理授权已失效", 403)


def pending_tasks(ecn):
    tasks = {task: review.assigned_at for task, review in ecn.feasibility_reviews.items()
             if review.required and review.approved is None and review.assigned_at}
    if any(item.status != "APPROVED" for item in finance_predecessors(ecn).values()):
        tasks.pop("财务部", None)
    if ecn.status == State.FINAL and not ecn.final_approval.approved_at and ecn.final_approval.assigned_at:
        tasks["副总经理"] = ecn.final_approval.assigned_at
    return tasks


def check_sla_and_escalate(tx, ecn, at, actor, department):
    require_state(ecn, EVALUATING)
    hours = RULES["sla"]["urgent_hours" if ecn.urgency == "URGENT" else "normal_hours"]
    events = []
    for task, assigned_at in pending_tasks(ecn).items():
        elapsed = (at - assigned_at) / timedelta(hours=hours)
        if elapsed <= 1:
            stage = ("REMINDER", 0, [task]) if elapsed >= 0.75 else None
        elif elapsed <= 2:
            stage = ("ESCALATED", 1, [f"{task}主管", "PMC计划经理"])
        else:
            stage = ("ESCALATED", 2, ["副总经理"])
        if not stage:
            continue
        event_type, level, recipients = stage
        deadline = (assigned_at + timedelta(hours=hours)).isoformat()
        if any(event["version"] == ecn.version and event["task"] == task and event["level"] >= level
               and event["deadline"] == deadline
               for event in ecn.sla_events):
            continue
        delegate = active_delegation(ecn, task, at)
        events.append({"task": task, "version": ecn.version, "type": event_type, "level": level,
                       "clock_category": "APPROVAL_WAIT",
                       "recipients": recipients, "assignee": delegate["delegate_to"] if delegate else REVIEWERS.get(task, task),
                       "deadline": deadline,
                       "timestamp": at.isoformat()})
    if events:
        ecn.sla_events.extend(events)
        persist(tx, ecn, actor, department, "SLA_CHECK", "记录未完成必审节点的催办与升级")
    return {"sla_hours": hours, "new_events": events, "events": ecn.sla_events, **workflow_clock(ecn, at)}


def sweep_sla(store, at=None):
    checked_at = at or now()
    with store.transaction(write=True) as tx:
        for row in tx.all("ecn"):
            if row["status"] in EVALUATING:
                check_sla_and_escalate(tx, ECN.model_validate(row), checked_at, "系统", "系统")


def workflow_clock(ecn, at=None):
    at = at or now()
    approval = ecn.final_approval
    triggered = approval.triggered_at or approval.actual_effective_at
    if not triggered and approval.approved_at and ecn.ecn_release.released_at and (
        ecn.switch_condition_type == "BY_DATE" and ecn.switch_condition_value
    ):
        scheduled = datetime.fromisoformat(ecn.switch_condition_value).replace(tzinfo=approval.approved_at.tzinfo)
        triggered = max(filter(None, (scheduled, approval.effective_at, ecn.ecn_release.released_at)))
    if not approval.approved_at:
        category = "APPROVAL_WAIT"
        started = min(pending_tasks(ecn).values(), default=None) if ecn.status in EVALUATING else None
    elif not triggered or triggered > at:
        category = "APPROVED_CONSUMING_OLD_STOCK"
        started = approval.approved_at
    else:
        category = "EXECUTION_AFTER_TRIGGER"
        started = triggered
    hours = RULES["sla"]["urgent_hours" if ecn.urgency == "URGENT" else "normal_hours"]
    due = started + timedelta(hours=hours) if started and category != "APPROVED_CONSUMING_OLD_STOCK" else None
    open_wrong_version = any(issue.code == "WRONG_DRAWING_VERSION" and issue.status == "OPEN"
                             for issue in ecn.issues.values())
    finished = ecn.closed_at or at
    return {"clock_category": category, "clock_started_at": started, "clock_deadline": due,
            "clock_elapsed_hours": round(max(0, (finished - started).total_seconds()) / 3600, 2) if started else None,
            "switch_triggered_at": triggered if triggered and triggered <= at else None,
            "execution_overdue": bool(category == "EXECUTION_AFTER_TRIGGER" and due and at > due
                                      and ecn.status in EXECUTING
                                      and (not approval.actual_effective_at or closure_status(ecn)["reasons"])),
            "wrong_version": open_wrong_version}


def delegate_task(tx, ecn, task, proxy, reason, start, end, actor, department):
    require_state(ecn, EVALUATING)
    require_role(department, {task, "副总经理"})
    if task not in pending_tasks(ecn):
        raise DomainError("仅待处理必审任务可转交")
    original = REVIEWERS.get(task, task)
    if end <= start or end <= now() or proxy == original or not proxy.strip() or not reason.strip():
        raise DomainError("代理人、授权原因或有效期无效", 422)
    for previous in ecn.delegations:
        if (previous["task"] == task and previous["version"] == ecn.version
                and datetime.fromisoformat(previous["effective_until"]) > start
                and datetime.fromisoformat(previous["effective_from"]) < end):
            raise DomainError("该时间内已有代理人")
    delegation = {"task": task, "version": ecn.version, "original_assignee": original, "delegate_to": proxy,
                  "reason": reason, "effective_from": start.isoformat(), "effective_until": end.isoformat()}
    ecn.delegations.append(delegation)
    persist(tx, ecn, actor, department, "TASK_DELEGATED", "记录代理授权，保留审批节点")
    return delegation


def final_approval(tx, ecn, decision, execution_mode, cost_borne_by_company, switch_type, switch_value,
                   effective_at, actor, department):
    require_state(ecn, {State.FINAL})
    require_role(department, {"副总经理"})
    if ecn.final_approval.approved_at:
        raise DomainError("最终核准已完成")
    if any(review.required and review.approved is not True for review in ecn.feasibility_reviews.values()):
        raise DomainError("必审节点未全部通过")
    at = now()
    check_task_operator(ecn, "副总经理", actor, at)
    ecn.switch_condition_type = switch_type or ecn.switch_condition_type
    ecn.switch_condition_value = switch_value or ecn.switch_condition_value
    if decision == "同意变更":
        if not ecn.switch_condition_type or not (ecn.switch_condition_value or "").strip():
            raise DomainError("核准前需明确变更切换条件", 422)
        if ecn.switch_condition_type == "BY_DATE":
            try:
                date.fromisoformat(ecn.switch_condition_value)
            except ValueError as exc:
                raise DomainError("时间切换条件必须为 ISO 日期", 422) from exc
    ecn.final_approval = FinalApproval(
        decision=decision, execution_mode=execution_mode, cost_borne_by_company=cost_borne_by_company,
        approver=actor, approved_at=at if decision == "同意变更" else None, effective_at=effective_at,
        assigned_at=ecn.final_approval.assigned_at,
    )
    if decision == "不同意判退":
        mark_return(tx, ecn)
    return persist(tx, ecn, actor, department, "FINAL_APPROVAL", decision)


def release_ecn(tx, ecn, changes, actor, department):
    require_state(ecn, {State.FINAL})
    require_role(department, {"开发部", "工程部"})
    if ecn.final_approval.decision != "同意变更" or not ecn.final_approval.approved_at:
        raise DomainError("副总经理正式核准后方可发布")
    if any(review.required and review.approved is not True for review in ecn.feasibility_reviews.values()):
        raise DomainError("必审节点未全部通过")
    release = ecn.ecn_release
    for key, value in changes.items():
        if value is not None:
            setattr(release, key, value)
    if not release.dev_dept_approver or not release.dev_dept_operator:
        raise DomainError("缺少开发部核准人或经办人", 422)
    release.released_at = now()
    for item_id, quantity in inventory_items(ecn):
        ecn.dispositions.setdefault(item_id, Disposition(item_id=item_id, quantity=quantity))
    ecn.status = State.SIGNING
    return persist(tx, ecn, actor, department, "ECN_RELEASED", "正式发行 ECN 并通知执行部门")


def check_switch_condition(ecn, condition_value, at):
    if at < ecn.ecn_release.released_at or at > now():
        raise DomainError("切换时间须在发行后及当前时间之前", 422)
    if ecn.final_approval.effective_at and at < ecn.final_approval.effective_at:
        raise DomainError("尚未达到计划生效时间", 422)
    expected = ecn.switch_condition_value
    matches = (at.date() >= date.fromisoformat(expected) if ecn.switch_condition_type == "BY_DATE"
               else condition_value == expected)
    if not matches:
        raise DomainError("尚未满足切换条件", 422)


def record_trigger(tx, ecn, condition_value, triggered_at, actor, department):
    require_state(ecn, EXECUTING)
    require_role(department, {"工程部", "计划部", "品质部", "副总经理"})
    if ecn.final_approval.triggered_at or ecn.final_approval.actual_effective_at:
        raise DomainError("切换触发时间已登记")
    check_switch_condition(ecn, condition_value, triggered_at)
    ecn.final_approval.triggered_at = triggered_at
    return persist(tx, ecn, actor, department, "SWITCH_TRIGGERED", "确认切换条件达成，启动现场执行时钟")


def record_effective(tx, ecn, condition_value, actual_at, actor, department):
    require_state(ecn, EXECUTING)
    require_role(department, {"工程部", "计划部", "品质部", "副总经理"})
    if ecn.final_approval.actual_effective_at:
        raise DomainError("实际生效时间已登记")
    check_switch_condition(ecn, condition_value, actual_at)
    triggered_at = ecn.final_approval.triggered_at or workflow_clock(ecn)["switch_triggered_at"]
    if triggered_at and actual_at < triggered_at:
        raise DomainError("实际生效时间不可早于切换条件触发", 422)
    ecn.final_approval.triggered_at = triggered_at or actual_at
    ecn.final_approval.actual_effective_at = actual_at
    return persist(tx, ecn, actor, department, "EFFECTIVE", "登记实际生效时间")


def approved_drawing(ecn):
    return ecn.ecn_release.approved_drawing_version or ecn.product_version or ecn.version


def execution_signoff(tx, ecn, task, feedback, actor, department, *, evidence=None):
    require_state(ecn, EXECUTING)
    require_role(department, {task, f"{task}部", "品质部" if task == "品管" else task})
    if task not in ecn.required_signoffs:
        raise DomainError("当前部门不在 ECN 通知清单", 422)
    signoff = ecn.ecn_release.department_signoffs[task]
    if not signoff.signed:
        signoff.signed = True
        signoff.signer = actor
        signoff.signed_at = now()
        persist(tx, ecn, actor, department, "SIGNED_OFF", f"{task}签收 ECN")
    if feedback is not None:
        if not feedback.strip():
            raise DomainError("执行反馈不可为空", 422)
        signoff.execution_feedback = feedback
        persist(tx, ecn, actor, department, "EXECUTION_FEEDBACK", f"{task}记录执行反馈")
    if evidence is not None:
        if task != "生产":
            raise DomainError("首张工单图稿凭证由生产岗位登记", 422)
        before = signoff.execution_evidence or {}
        if before.get("work_order") and before["work_order"] != evidence["work_order"]:
            raise DomainError("整改凭证须关联已登记的首张工单", 422)
        signoff.execution_evidence = evidence
        work_order = evidence["work_order"]
        expected = approved_drawing(ecn)
        if expected != evidence["actual_version"]:
            existing = next((issue for issue in ecn.issues.values() if issue.status == "OPEN"
                             and issue.code == "WRONG_DRAWING_VERSION" and issue.work_order == work_order), None)
            issue = existing or Issue(issue_id=uuid4().hex, department=task, description="",
                                      code="WRONG_DRAWING_VERSION", work_order=work_order, owner=actor)
            issue.description = f"工单 {work_order} 错用图稿 {evidence['actual_version']}，应执行 {expected}"
            ecn.issues[issue.issue_id] = issue
            signoff.issue_reported = True
            signoff.issue_resolved = False
        elif any(issue.status == "OPEN" and issue.code == "WRONG_DRAWING_VERSION" and issue.work_order == work_order
                 for issue in ecn.issues.values()):
            if before.get("actual_version") != expected and before.get("voucher_no") == evidence["voucher_no"]:
                raise DomainError("错版整改须提供新的执行凭证号", 422)
        persist(tx, ecn, actor, department, "EXECUTION_EVIDENCE", f"记录工单 {work_order} 实用图稿及凭证")
    if ecn.status == State.SIGNING and not missing_signoffs(ecn):
        ecn.status = State.TRACKING
        persist(tx, ecn, actor, department, "QUALITY_TRACKING", "全部通知部门完成签收及执行反馈")
    return ecn


def set_disposition(tx, ecn, item_id, updates, actor, department):
    require_state(ecn, EXECUTING)
    quantity = dict(inventory_items(ecn)).get(item_id)
    if not quantity:
        raise DomainError("不存在该非零存量", 404)
    item = ecn.dispositions.get(item_id) or Disposition(item_id=item_id, quantity=quantity)
    data = {**item.model_dump(), **updates}
    status = data["status"]
    tracked = item.approved_qty is not None or status in {"ISOLATED", "PARTIAL_DISPOSED"} or (
        data["method"] == "报废" and item.status != "DISPOSED_COMPLETED"
    ) or bool(
        updates.keys() & {"approved_qty", "completed_qty", "remaining_qty", "voucher_no", "isolation_location"}
    )
    completion_data = data if tracked else updates
    if status == "DISPOSED_COMPLETED" and (not completion_data.get("method") or not completion_data.get("disposition_pic")):
        raise DomainError("完成处置须记录方式和责任人", 422)
    if tracked:
        approved = data["approved_qty"] if data["approved_qty"] is not None else quantity
        if not 0 < approved <= quantity or (item.vouchers and approved < item.approved_qty):
            raise DomainError("批准数量须在存量范围内，已过账后不可减少批准量", 422)
        completed = data["completed_qty"] if data["completed_qty"] is not None else 0
        remaining = approved - completed
        if ("remaining_qty" in updates and updates["remaining_qty"] != remaining
                or completed > approved or completed < (item.completed_qty or 0)):
            raise DomainError("处置累计数量与批准数量或未清差额不一致", 422)
        if (status in {"ISOLATED", "PENDING"} and completed
                or status == "PARTIAL_DISPOSED" and not 0 < completed < quantity
                or status == "DISPOSED_COMPLETED" and (remaining or completed != quantity)):
            raise DomainError("处置状态与累计数量不符，存量全量核平后才能完成", 422)
        if completed > (item.completed_qty or 0):
            voucher = updates.get("voucher_no")
            if not voucher or voucher in item.vouchers:
                raise DomainError("新增实物处置须填写一笔新的处置/过账凭证号", 422)
            data["vouchers"][voucher] = completed - (item.completed_qty or 0)
        elif data["voucher_no"] not in item.vouchers:
            data["voucher_no"] = item.voucher_no
        data.update(approved_qty=approved, completed_qty=completed, remaining_qty=remaining)
    updated = Disposition.model_validate(data)
    if item.status == "DISPOSED_COMPLETED" and updated != item:
        raise DomainError("已完成处置不可修改")
    ecn.dispositions[item_id] = updated
    return persist(tx, ecn, actor, department, "DISPOSITION_UPDATED", f"记录 {item_id} 存量处置")


def report_issue(tx, ecn, task, description, actor, department):
    require_state(ecn, EXECUTING)
    if task not in ecn.required_signoffs:
        raise DomainError("异常须关联通知部门", 422)
    issue = Issue(issue_id=uuid4().hex, department=task, description=description)
    ecn.issues[issue.issue_id] = issue
    ecn.ecn_release.department_signoffs[task].issue_reported = True
    ecn.ecn_release.department_signoffs[task].issue_resolved = False
    persist(tx, ecn, actor, department, "ISSUE_REPORTED", description)
    return issue


def resolve_issue(tx, ecn, issue_id, resolution, actor, department):
    require_state(ecn, EXECUTING)
    issue = ecn.issues.get(issue_id)
    if issue is None:
        raise DomainError("异常不存在", 404)
    if issue.code == "WRONG_DRAWING_VERSION":
        require_role(department, {"品质部", "QC", "副总经理"})
        evidence = ecn.ecn_release.department_signoffs[issue.department].execution_evidence or {}
        if evidence.get("work_order") != issue.work_order or evidence.get("actual_version") != approved_drawing(ecn):
            raise DomainError("须先补齐该工单的正确图稿版本及整改凭证")
    issue.status, issue.resolution = "RESOLVED", resolution
    ecn.ecn_release.department_signoffs[issue.department].issue_resolved = all(
        row.status == "RESOLVED" for row in ecn.issues.values() if row.department == issue.department
    )
    persist(tx, ecn, actor, department, "ISSUE_RESOLVED", resolution)
    return issue


def missing_signoffs(ecn):
    return [task for task in ecn.required_signoffs if not (
        ecn.ecn_release.department_signoffs[task].signed
        and (ecn.ecn_release.department_signoffs[task].execution_feedback or "").strip()
    )]


def closure_status(ecn):
    reasons = [{"gate": "SIGNOFF_AND_FEEDBACK", "department": task, "reason": "缺少签收或执行反馈"}
               for task in missing_signoffs(ecn)]
    if ecn.ecn_release.approved_drawing_version and "生产" in ecn.required_signoffs and (
        not ecn.ecn_release.department_signoffs["生产"].execution_evidence
    ):
        reasons.append({"gate": "SIGNOFF_AND_FEEDBACK", "department": "生产", "reason": "缺少首张适用工单的图稿及执行凭证"})
    for item_id, quantity in inventory_items(ecn):
        item = ecn.dispositions.get(item_id)
        if not item or item.quantity != quantity or not item.method or not (item.disposition_pic or "").strip() or (
            item.status != "DISPOSED_COMPLETED" or (item.remaining_qty or 0) > 0
            or item.approved_qty is not None and not (
                item.approved_qty == item.completed_qty == quantity == sum(item.vouchers.values())
            )
        ):
            approved = item.approved_qty if item and item.approved_qty is not None else quantity
            completed = (item.completed_qty or 0) if item else 0
            remaining = item.remaining_qty if item and item.remaining_qty is not None else approved - completed
            owner = item.disposition_pic if item else None
            material = " / ".join(filter(None, (item.batch_no, item.material_code))) if item else ""
            unapproved = max(quantity - approved, 0)
            detail = f"{material or item_id} 已批 {approved}、已完成 {completed}、未清差额 {remaining}"
            if unapproved:
                detail += f"、另有 {unapproved} 待批准"
            reasons.append({"gate": "DISPOSITION", "item_id": item_id, "approved_qty": approved,
                            "completed_qty": completed, "remaining_qty": remaining, "disposition_pic": owner,
                            "unapproved_qty": unapproved,
                            "batch_no": item.batch_no if item else None, "material_code": item.material_code if item else None,
                            "reason": f"{detail}，主责 {owner or '待指定'}"})
    reasons.extend({"gate": "ISSUES", "issue_id": issue.issue_id, "department": issue.department,
                    "work_order": issue.work_order, "owner": issue.owner, "reason": f"异常尚未解决：{issue.description}"
                    + (f"，主责 {issue.owner}" if issue.owner else "")}
                   for issue in ecn.issues.values() if issue.status != "RESOLVED")
    if ecn.status not in {State.TRACKING, State.CLOSED}:
        reasons.append({"gate": "WORKFLOW_STATE", "reason": "尚未进入品质追踪阶段"})
    return {"can_close": ecn.status == State.TRACKING and not reasons, "reasons": reasons}


def close_ecn(tx, ecn, actor, department):
    require_role(department, set(RULES["closure"]["authorized_roles"]))
    result = closure_status(ecn)
    if not result["can_close"]:
        raise DomainError({"message": "结案门禁未通过", **result})
    ecn.status = State.CLOSED
    ecn.closed_at = now()
    return persist(tx, ecn, actor, department, "CLOSED", "品质追踪完成，三个 100% 门禁均通过")
