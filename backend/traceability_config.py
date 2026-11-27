import re
from calendar import monthrange
from collections import Counter
from copy import deepcopy
from datetime import date

from .database import DomainError
from .models import ChangeType, ECNForm, REVIEWERS, SIGNOFFS, now
from .seed import TRIGGERS
from pydantic import BaseModel, Field


class RoutingConfig(BaseModel):
    required_departments: list[str] = Field(default_factory=list)
    optional_departments: list[str] = Field(default_factory=list)
    required_fields: list[str] = Field(default_factory=list)
    notification_departments: list[str] | None = None
    finance_director_cost_threshold: float | None = Field(default=None, ge=0, allow_inf_nan=False)


def effective_config(tx, factory_id, change_types):
    result = RoutingConfig().model_dump()
    for scope in ("DEFAULT", *sorted(set(change_types))):
        config = tx.get("config", f"{factory_id}/{scope}")
        if config is None:
            continue
        for key in ("required_departments", "optional_departments"):
            opposite = "optional_departments" if key == "required_departments" else "required_departments"
            result[key] = sorted(set(result[key]) | set(config[key]))
            result[opposite] = sorted(set(result[opposite]) - set(config[key]))
        result["required_fields"] = sorted(set(result["required_fields"]) | set(config["required_fields"]))
        for key in ("notification_departments", "finance_director_cost_threshold"):
            if config[key] is not None:
                result[key] = config[key]
    return result


def save_config(tx, factory_id, scope, config, actor):
    if not tx.get("factory", factory_id):
        raise DomainError("工厂不存在", 404)
    if scope not in ("DEFAULT", *ChangeType.__args__):
        raise DomainError("无效变更类型", 422)
    required = set(config.required_departments)
    optional = set(config.optional_departments)
    if required & optional or (required | optional) - REVIEWERS.keys():
        raise DomainError("无效或相互冲突的审批部门", 422)
    if set(config.required_fields) - ECNForm.model_fields.keys():
        raise DomainError("无效必填字段", 422)
    if config.notification_departments is not None and (
        not config.notification_departments or set(config.notification_departments) - set(SIGNOFFS)
    ):
        raise DomainError("无效通知部门", 422)
    key = f"{factory_id}/{scope}"
    before = tx.get("config", key)
    after = config.model_dump(mode="json")
    tx.put("config", key, after)
    tx.audit(key, actor, "系统", "CONFIG_UPDATED", before, after, "更新工厂审批规则")
    return after


def field_diff(before, after, prefix=""):
    differences = []
    for key in sorted(before.keys() | after.keys()):
        previous, updated = before.get(key), after.get(key)
        field = f"{prefix}.{key}" if prefix else key
        if previous == updated:
            continue
        if isinstance(previous, dict) and isinstance(updated, dict):
            differences.extend(field_diff(previous, updated, field))
        else:
            differences.append({"field": field, "before": previous, "after": updated})
    return differences


def identity(ecn):
    inferred = ecn.get("source_evidence", {}).get("ai_inferred_header", {})
    return {key: ecn.get(key) or inferred.get(key)
            for key in ("customer_name", "product_code", "customer_part_no")}


def trace_changes(tx, customer=None, product_code=None, start=None, end=None):
    if start and end and start > end:
        raise DomainError("开始日期晚于结束日期", 422)
    records = tx.all("ecn")
    by_id = {record["ecn_id"]: record for record in records}
    customers = tx.all("customer")
    result = []
    for ecn in sorted(records, key=lambda row: (row["apply_date"], row["ecn_id"])):
        inferred = identity(ecn)
        customer_info = next((row for row in customers if row["name"] == inferred["customer_name"]
                              or row["customer_id"] == ecn["customer_id"]
                              or (inferred["customer_name"] or "").startswith(row["name"])), {})
        customer_search = " ".join(str(value or "") for value in (
            inferred["customer_name"], customer_info.get("customer_id"), customer_info.get("short_name"),
        ))
        if customer and customer.casefold() not in customer_search.casefold():
            continue
        if product_code and product_code.casefold() != (inferred["product_code"] or "").casefold():
            continue
        applied = date.fromisoformat(ecn["apply_date"])
        if (start and applied < start) or (end and applied > end):
            continue
        parent = by_id.get(ecn["parent_ecn_id"])
        previous = {"description": ecn["before_change"]}
        updated = {"description": ecn["after_change"]}
        if parent:
            previous.update(product_version=parent["product_version"], change_types=parent["change_types"],
                            attachments=parent["attachments"])
            updated.update(product_version=ecn["product_version"], change_types=ecn["change_types"],
                           attachments=ecn["attachments"])
        result.append({
            "ecn_id": ecn["ecn_id"], **inferred,
            "customer_id": ecn["customer_id"] or customer_info.get("customer_id"),
            "apply_date": ecn["apply_date"], "status": ecn["status"],
            "version": ecn["version"], "product_version": ecn["product_version"], "is_demo": ecn.get("is_demo", False),
            "base_product_version": ecn["base_product_version"], "parent_ecn_id": ecn["parent_ecn_id"],
            "before_change": ecn["before_change"], "after_change": ecn["after_change"],
            "diff": field_diff(previous, updated), "revision_history": ecn.get("revision_history", []),
        })
    trees = {}
    for row in result:
        if row["product_code"] and row["product_version"]:
            trees.setdefault(row["product_code"], []).append({
                key: row[key] for key in ("ecn_id", "parent_ecn_id", "base_product_version", "product_version")
            })
    return {"changes": result, "version_trees": trees}


def statistics(tx, start=None, end=None):
    from .ai_assessor import cost_impact

    changes = [row for row in trace_changes(tx, start=start, end=end)["changes"] if not row["is_demo"]]
    customers = Counter()
    triggers = Counter()
    versions = {}
    costs = []
    for row in changes:
        ecn = tx.ecn(row["ecn_id"])
        customers[(row["customer_id"], (tx.get("customer", row["customer_id"] or "") or {}).get(
            "name", row["customer_name"]))] += 1
        trigger = ecn.change_trigger or "UNKNOWN"
        triggers[TRIGGERS.get(trigger, trigger)] += 1
        if row["product_code"] and row["product_version"]:
            versions.setdefault(row["product_code"], set()).add(row["product_version"])
        costs.append({"ecn_id": ecn.ecn_id, **cost_impact(tx, ecn)})
    return {
        "customer_frequency": [
            {"customer_id": customer_id, "customer_name": name, "count": count}
            for (customer_id, name), count in customers.most_common()
        ],
        "trigger_distribution": [{"trigger": key, "count": count, "percentage": round(100 * count / len(changes), 2)}
                                 for key, count in triggers.most_common()],
        "product_version_statistics": {product: len(items) for product, items in versions.items()},
        "cost_impact": {"cumulative_rmb": round(sum(row["total_rmb"] for row in costs), 2), "by_ecn": costs},
    }


class SimulatedWMSConnector:
    def fetch_inventory(self, tx, factory_id):
        return [row for row in tx.all("external_wms") if row["factory_id"] == factory_id]


def sync_inventory(tx, factory_id, actor, connector=None):
    if tx.get("factory", factory_id) is None:
        raise DomainError("工厂不存在", 404)
    rows = (connector or SimulatedWMSConnector()).fetch_inventory(tx, factory_id)
    seen = set()
    warnings = []
    before = {}
    after = {}
    for row in rows:
        item = row.get("item_id")
        if (row.get("factory_id") != factory_id or not item or item in seen
                or any(type(row.get(key)) is not int or row[key] < 0 for key in ("stock_qty", "wip_qty"))):
            raise DomainError("外部库存快照无效", 422)
        seen.add(item)
        key = f"{factory_id}/{item}"
        old = tx.get("wms", key)
        tx.put("wms", key, row)
        before[item] = old
        after[item] = row
        if row["stock_qty"] == 0:
            warnings.append({"item_id": item, "risk": "NO_ON_HAND_STOCK"})
        if old is not None and old["stock_qty"] != row["stock_qty"]:
            warnings.append({"item_id": item, "risk": "STOCK_CHANGED",
                             "difference": row["stock_qty"] - old["stock_qty"]})
    tx.audit(factory_id, actor, "仓库", "WMS_SYNC", before, after, "同步 WMS/ERP 外部库存")
    return {"factory_id": factory_id, "synced_count": len(rows), "synced_at": now().isoformat(), "warnings": warnings}


def mask_sensitive_data(data, customers=()):
    data = deepcopy(data)
    names = set(REVIEWERS.values())
    companies = {customer["name"] for customer in customers} | {"深圳山泽基业科技有限公司", "三拓科技"}
    parts = set()
    people_fields = {
        "actor", "decision_actor", "assignee", "reviewer", "signer", "pic_name", "disposition_pic", "approver",
        "dev_dept_approver", "dev_dept_reviewer", "dev_dept_operator", "operator_header",
        "reviewer_header", "approver_header", "author", "delegate_to", "original_assignee", "responsible_person",
        "initiator_actor", "returned_to_actor", "owner",
    }
    role_names = {"副总经理", "财务总监", "系统", "系统管理员", "QC"}

    def collect(value, field=""):
        if isinstance(value, dict):
            diff_field = value.get("field")
            for key, child in value.items():
                collect(child, diff_field if isinstance(diff_field, str) and key in {"before", "after"} else key)
        elif isinstance(value, list):
            for child in value:
                collect(child, field)
        elif isinstance(value, str) and value:
            key = field.rsplit(".", 1)[-1]
            if key in people_fields and value not in role_names:
                names.add(value)
            if key in {"customer_name", "customer_on_paper"}:
                companies.add(value.split(" (")[0])
            if key in {"customer_part_no", "customer_part_no_on_paper"}:
                parts.add(value)

    collect(data)
    replacements = {name: name[0] + "*" * max(1, len(name) - 2) + (name[-1] if len(name) > 2 else "")
                    for name in names}
    for company in companies:
        suffix = "有限公司" if company.endswith("有限公司") else ""
        replacements[company] = company[:3 if suffix else 2] + "***" + suffix
    replacements.update({part: "***" for part in parts})
    pattern = re.compile("|".join(re.escape(s) for s in sorted(replacements, key=len, reverse=True)))

    def redact(value, field=""):
        key = field.rsplit(".", 1)[-1]
        if isinstance(value, dict):
            diff_field = value.get("field")
            return {name: redact(item, diff_field if isinstance(diff_field, str) and name in {"before", "after"}
                                 else name) for name, item in value.items()}
        if isinstance(value, list):
            return [redact(item, field) for item in value]
        if value is not None and (key in {"customer_part_no", "customer_part_no_on_paper", "unit_delta_rmb"}
                                  or key.endswith("_price") or key == "unit_price"):
            return "***"
        if isinstance(value, str):
            value = pattern.sub(lambda match: replacements[match.group()], value)
            value = re.sub(r"\d+\.\d+\s*(?=元|[×xX*])", "***", value)
        return value

    return redact(data)


def natural_language_query(tx, query, as_of=None):
    from .ai_assessor import cost_impact, department_risks

    as_of = as_of or now().date()
    if "频次" in query and ("各客户" in query or "排行" in query):
        ranking = statistics(tx)["customer_frequency"]
        return {"intent": "CUSTOMER_FREQUENCY", "answer": ranking,
                "summary": f"共统计 {len(ranking)} 个客户的变更频次。",
                "references": [row["ecn_id"] for row in trace_changes(tx)["changes"]]}
    if any(token in query for token in ("单价", "涨了", "风险")):
        matches = [row for row in trace_changes(tx)["changes"] if re.search(
            r"(?<![A-Za-z0-9-])" + re.escape(row["product_code"] or "\0") + r"(?![A-Za-z0-9-])",
            query, re.IGNORECASE,
        )]
        if not matches:
            matches = [row for row in trace_changes(tx)["changes"]
                       if "山泽" in query and "纸箱" in query and "山泽" in (row["customer_name"] or "")]
        if matches:
            ecn = tx.ecn(matches[-1]["ecn_id"])
            impact = cost_impact(tx, ecn)
            percent = impact["increase_pct"]
            summary = (f"采购单价变动 {percent:.2f}%，每件变动 {impact['unit_delta_rmb']:.2f} 元。"
                       if percent is not None else "缺少可比较的原采购单价。")
            return {"intent": "CHANGE_RISK", "answer": {"cost": impact, "risks": department_risks(tx, ecn)},
                    "summary": summary, "references": [ecn.ecn_id]}
    products = {row["product_code"] for row in trace_changes(tx)["changes"] if row["product_code"]}
    for product in sorted(products, key=lambda item: (-len(item), item)):
        if not re.search(rf"(?<![A-Za-z0-9-]){re.escape(product)}(?![A-Za-z0-9-])", query, re.IGNORECASE):
            continue
        start = None
        if "半年" in query:
            year, month = divmod(as_of.year * 12 + as_of.month - 7, 12)
            start = date(year, month + 1, min(as_of.day, monthrange(year, month + 1)[1]))
        result = trace_changes(tx, product_code=product, start=start, end=as_of)
        return {"intent": "PRODUCT_HISTORY", "answer": {"count": len(result["changes"]), **result},
                "summary": f"{product} 在查询期间共有 {len(result['changes'])} 次变更。",
                "references": [row["ecn_id"] for row in result["changes"]]}
    raise DomainError("无法识别查询，请输入产品品号、变更风险或客户频次", 422)
