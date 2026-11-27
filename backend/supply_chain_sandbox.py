from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4

from .ai_assessor import advice, product_of
from .database import DomainError
from .models import State, now

PACKAGING_ITEMS = {"BOX-SZ-380", "3304843", "3304911"}


def requirement_step(ecn, order, item_id):
    if item_id in PACKAGING_ITEMS or ("包装" in ecn.change_types and item_id in ecn.added_material_codes):
        return len(order["operations"]) - 1
    return 0


def factory_orders(tx, factory_id):
    return sorted(
        (order for order in tx.all("work_order") if order["factory_id"] == factory_id),
        key=lambda row: (row["start"], row["work_order_id"]),
    )


def analyze_bom_propagation(tx, item_id, factory_id):
    if not tx.get("factory", factory_id):
        raise DomainError("工厂不存在", 404)
    if not tx.get("item", item_id):
        raise DomainError("物料不存在", 404)
    components = {row["parent"]: row["components"] for row in tx.all("bom")}
    consumers = defaultdict(dict)
    for parent, children in components.items():
        for child, quantity in children.items():
            consumers[child][parent] = quantity

    def paths(start, direction, path):
        if start in path:
            raise DomainError("BOM 循环引用")
        path = [*path, start]
        neighbors = direction.get(start, {})
        if not neighbors:
            return [path]
        return [branch for item in sorted(neighbors) for branch in paths(item, direction, path)]

    downstream = paths(item_id, consumers, [])
    upstream = paths(item_id, components, [])
    impacted = {node for branch in downstream for node in branch}
    sourced = {node for branch in upstream for node in branch} | {item_id}
    nodes = {item: tx.get("item", item) for item in sorted(sourced | impacted)}
    orders = [row for row in factory_orders(tx, factory_id) if row["product_code"] in impacted]
    purchase_orders = [row for row in tx.all("po") if row["item_id"] in sourced and row["factory_id"] == factory_id]
    return {
        "item_id": item_id, "factory_id": factory_id,
        "suppliers": sorted({row["supplier"] for row in purchase_orders if row["supplier"]}
                            | {nodes[item]["supplier"] for item in sourced if nodes[item]["supplier"]}),
        "purchase_orders": purchase_orders, "upstream_paths": upstream, "downstream_paths": downstream,
        "affected_components": sorted((impacted - {item_id}) & consumers.keys()),
        "affected_products": sorted(impacted & (components.keys() - consumers.keys())),
        "customer_order_batches": [
            {key: row[key] for key in ("work_order_id", "customer_order", "batch", "product_code", "quantity", "due")}
            for row in orders
        ],
        "graph": {"nodes": list(nodes.values()), "edges": [
            {"from": child, "to": parent, "quantity_per_unit": consumers[child][parent]}
            for child, parent in sorted({(parent, child) for branch in upstream for child, parent in zip(branch, branch[1:])}
                                       | {(child, parent) for branch in downstream for child, parent in zip(branch, branch[1:])})
        ]},
    }


def affected_orders(tx, ecn, orders):
    affected = {product_of(ecn)}
    for material in set(ecn.added_material_codes + ecn.changed_material_codes):
        if tx.get("item", material):
            impact = analyze_bom_propagation(tx, material, ecn.factory_id)
            affected.update(impact["affected_products"] + impact["affected_components"])
    switch = ecn.switch_condition_type
    value = ecn.switch_condition_value
    if switch in {"BY_ORDER", "BY_BATCH"} and value:
        key = "customer_order" if switch == "BY_ORDER" else "batch"
        start = next((index for index, order in enumerate(orders) if order[key] == value), None)
        if start is None:
            return []
        orders = orders[start:]
    elif switch == "BY_DATE" and value:
        orders = [order for order in orders if order["start"][:10] >= value]
    return [order for order in orders if order["product_code"] in affected]


def check_material_kitting(tx, ecn):
    orders = affected_orders(tx, ecn, factory_orders(tx, ecn.factory_id))
    boms = {row["parent"]: row["components"] for row in tx.all("bom")}
    product = product_of(ecn)
    if product and ecn.added_material_codes:
        new_bom = boms.setdefault(product, {})
        for code in ecn.added_material_codes:
            new_bom.setdefault(code, 1)
    stock = {row["item_id"]: row for row in tx.all("wms") if row["factory_id"] == ecn.factory_id}
    purchasing = defaultdict(list)
    for row in tx.all("po"):
        if (row["factory_id"] == ecn.factory_id and row["state"] in {"IN_TRANSIT", "ORDERED_WIP"}
                and row["version"] != "OLD"):
            purchasing[row["item_id"]].append({**row, "remaining": row["quantity"]})
    for rows in purchasing.values():
        rows.sort(key=lambda row: row["eta"])
    bins = {item: {"stock": row["stock_qty"], "wip": row["wip_qty"]} for item, row in stock.items()}
    reservations = defaultdict(list)
    results = []
    for order in orders:
        demand = defaultdict(int)
        covered_now = defaultdict(int)
        covered_on_schedule = defaultdict(int)
        covered_future = defaultdict(int)
        required_by = {}
        arrivals = defaultdict(list)
        used = defaultdict(lambda: {"stock": 0, "wip": 0, "purchasing": 0})
        order_id = order["work_order_id"]

        def allocate(item_id, quantity, path):
            if item_id in path:
                raise DomainError("BOM 循环引用")
            item_bins = bins.setdefault(item_id, {"stock": 0, "wip": 0})
            issued = 0
            for bucket in ("stock", "wip"):
                taken = min(item_bins[bucket], quantity - issued)
                item_bins[bucket] -= taken
                used[item_id][bucket] += taken
                issued += taken
            if issued:
                reservations[item_id].append(order_id)
            remaining = quantity - issued
            if item_id in boms:
                for child, count in sorted(boms[item_id].items()):
                    if remaining:
                        allocate(child, remaining * count, {*path, item_id})
                return
            demand[item_id] += quantity
            covered_now[item_id] += issued
            covered_on_schedule[item_id] += issued
            covered_future[item_id] += issued
            step = requirement_step(ecn, order, item_id)
            required_by[item_id] = order["operations"][step]["start"] if order["operations"] else order["start"]
            for po in purchasing[item_id]:
                taken = min(po["remaining"], remaining)
                if not taken:
                    continue
                po["remaining"] -= taken
                remaining -= taken
                used[item_id]["purchasing"] += taken
                covered_future[item_id] += taken
                if datetime.fromisoformat(po["eta"]) <= datetime.fromisoformat(required_by[item_id]):
                    covered_on_schedule[item_id] += taken
                arrivals[item_id].append({"po_id": po["po_id"], "eta": po["eta"], "quantity": taken})
                reservations[item_id].append(order_id)

        for item, count in sorted(boms.get(order["product_code"], {}).items()):
            allocate(item, order["quantity"] * count, {order["product_code"]})
        shortages = []
        for item, required in sorted(demand.items()):
            amount = required - covered_on_schedule[item]
            if not amount:
                continue
            recommendations = [{"action": "紧急催交", "purchase_orders": [
                row["po_id"] for row in purchasing[item]
            ], "quantity": amount}]
            substitute = tx.get("substitute", item)
            if substitute:
                available = bins.get(substitute["item_id"], {}).get("stock", 0)
                if available:
                    recommendations.append({"action": "替代料", **substitute, "quantity": min(available, amount)})
            donors = sorted(set(reservations[item]) - {order_id})
            if donors:
                recommendations.append({"action": "跨工单挪用", "work_order_ids": donors,
                                        "requires_approval": True})
            shortages.append({
                "item_id": item, "required_qty": required, "shortage_qty": amount,
                "remaining_after_planned_receipts": required - covered_future[item],
                "required_by": required_by[item], "receipts": arrivals[item], "recommendations": recommendations,
            })
        total = sum(demand.values())
        results.append({
            "work_order_id": order_id, "product_code": order["product_code"],
            "kitting_rate_pct": round(100 * sum(covered_on_schedule.values()) / total, 2) if total else 100.0,
            "immediate_kitting_rate_pct": round(100 * sum(covered_now.values()) / total, 2) if total else 100.0,
            "projected_kitting_rate_pct": round(100 * sum(covered_future.values()) / total, 2) if total else 100.0,
            "requirements": [{"item_id": item, "required_qty": amount, "allocated": used[item]}
                             for item, amount in sorted(demand.items())],
            "shortage_list": shortages,
        })
    return advice(
        "按工单原计划顺序分配同一工厂的库存、在制与有效采购到货；齐套率按需求数量加权。",
        ["WMS", "ERP/PO", "MES", "BOM"], work_orders=results, ecn_id=ecn.ecn_id,
    )


def simulate_schedule_reschedule(tx, ecn, actor, department):
    if ecn.status == State.REJECTED:
        raise DomainError("退回的 ECN 需重提后才可模拟排产")
    if any(plan["ecn_id"] == ecn.ecn_id and plan["ecn_version"] == ecn.version
           and plan["status"] == "CONFIRMED" for plan in tx.all("schedule_plan")):
        raise DomainError("此版本已有已确认排程")
    before = factory_orders(tx, ecn.factory_id)
    kitting = check_material_kitting(tx, ecn)
    affected = {row["work_order_id"]: row["shortage_list"] for row in kitting["work_orders"]}
    if not affected:
        raise DomainError("当前工厂、变更及切换条件下无受影响工单", 422)
    waiting = []
    cost = 0.0
    next_available = {}
    after = deepcopy(before)
    rework_qty = ecn.inventory_query.finished_goods_sales.wip_qty_total or 0
    for order in after:
        order_id = order["work_order_id"]
        rework = min(rework_qty, order["quantity"]) if order_id in affected and order["product_code"] == product_of(ecn) else 0
        rework_qty -= rework
        ready_by_step = {}
        for shortage in affected.get(order_id, []):
            item_id = shortage["item_id"]
            step = requirement_step(ecn, order, item_id)
            need_at = datetime.fromisoformat(shortage["required_by"])
            ready = max((datetime.fromisoformat(po["eta"]) for po in shortage["receipts"]), default=need_at)
            if shortage["remaining_after_planned_receipts"]:
                ready = max(ready, need_at + timedelta(days=5))
                waiting.append({"work_order_id": order_id, "item_id": item_id,
                                "uncovered_qty": shortage["remaining_after_planned_receipts"],
                                "assumed_available_at": ready.isoformat()})
            ready_by_step[step] = max(ready, ready_by_step.get(step, ready))
        previous_end = datetime.fromisoformat(order["start"])
        for step, operation in enumerate(order["operations"]):
            line = operation["line_id"]
            original_start = datetime.fromisoformat(operation["start"])
            duration = datetime.fromisoformat(operation["end"]) - original_start
            start = max(original_start, previous_end, next_available.get(line, original_start),
                        ready_by_step.get(step, original_start))
            if step == len(order["operations"]) - 1 and order_id in affected:
                duration += timedelta(minutes=30, hours=rework / 100)
                cost += 50 + rework * 0.5
            end = start + duration
            operation.update(start=start.isoformat(), end=end.isoformat())
            previous_end = next_available[line] = end
        order["start"] = order["operations"][0]["start"]
        order["end"] = order["operations"][-1]["end"]
    horizon_start = min(datetime.fromisoformat(row["start"]) for row in before)
    horizon_end = max(datetime.fromisoformat(row["end"]) for row in after + before)
    horizon = (horizon_end - horizon_start).total_seconds()

    def utilization(orders):
        busy = defaultdict(float)
        for row in orders:
            for op in row["operations"]:
                busy[op["line_id"]] += (datetime.fromisoformat(op["end"]) - datetime.fromisoformat(op["start"])).total_seconds()
        return {line: 100 * seconds / horizon for line, seconds in busy.items()}

    old_util = utilization(before)
    new_util = utilization(after)
    plan_id = uuid4().hex
    plan = advice(
        "保持工单队列顺序，按材料到货、设备空闲及前序工序约束重排。无到货承诺的缺口按延后五日模拟。",
        ["MES", "WMS", "ERP/PO", "甬联电子设备资料"], 0.8, plan_id=plan_id,
        ecn_id=ecn.ecn_id, ecn_version=ecn.version, factory_id=ecn.factory_id, status="PROPOSED",
        delayed_orders_count={
            "before": sum(row["end"] > row["due"] for row in before),
            "after": sum(row["end"] > row["due"] for row in after),
        },
        line_utilization_diff={line: {
            "name": tx.get("line", line)["name"], "before_pct": round(old_util[line], 2),
            "after_pct": round(new_util[line], 2), "difference_pp": round(new_util[line] - old_util[line], 2),
        } for line in sorted(new_util)},
        switching_cost_rmb=round(cost, 2), unresolved_supply=waiting,
        assumptions={"setup_minutes_per_affected_order": 30, "setup_cost_rmb": 50,
                     "rework_units_per_hour": 100, "rework_unit_cost_rmb": 0.5,
                     "unconfirmed_supply_delay_days": 5, "queue_capacity_per_line": 1,
                     "utilization_window": {"start": horizon_start.isoformat(), "end": horizon_end.isoformat()}},
        order_schedule_Comparison=[{
            "work_order_id": old["work_order_id"], "customer_order": old["customer_order"],
            "original_start": old["start"], "original_end": old["end"],
            "new_start": new["start"], "new_end": new["end"], "due": old["due"],
            "affected_by_ecn": old["work_order_id"] in affected,
            "original_operations": old["operations"], "new_operations": new["operations"],
        } for old, new in zip(before, after)],
    )
    tx.put("schedule_plan", plan_id, {**plan, "before_rows": before, "after_rows": after,
                                     "kitting_baseline": kitting, "ecn_baseline": schedule_baseline(ecn)})
    tx.audit(ecn.ecn_id, actor, department, "SCHEDULE_SIMULATED", None, plan, plan["explanation"])
    return plan


def schedule_baseline(ecn):
    return ecn.model_dump(mode="json", include={
        "version", "factory_id", "product_code", "switch_condition_type", "switch_condition_value",
        "added_material_codes", "changed_material_codes", "inventory_query",
    })


def schedule_view(plan):
    return {key: value for key, value in plan.items()
            if key not in {"before_rows", "after_rows", "kitting_baseline", "ecn_baseline"}}


def confirm_or_rollback_schedule(tx, ecn, plan_id, decision, actor, department):
    plan = tx.get("schedule_plan", plan_id)
    if not plan or plan["ecn_id"] != ecn.ecn_id:
        raise DomainError("重排方案不存在", 404)
    old_status = plan["status"]
    target = "CONFIRMED" if decision == "CONFIRM" else "ROLLED_BACK"
    if old_status == target:
        return schedule_view(plan)
    if decision == "CONFIRM":
        if (ecn.status == State.REJECTED or old_status != "PROPOSED" or plan["ecn_baseline"] != schedule_baseline(ecn)
                or plan["kitting_baseline"] != check_material_kitting(tx, ecn)):
            raise DomainError("方案或齐套数据已过期，请重新模拟")
        expected, replacement = "before_rows", "after_rows"
    elif old_status == "CONFIRMED":
        expected, replacement = "after_rows", "before_rows"
    else:
        raise DomainError("仅可回退已确认的排程")
    current = {row["work_order_id"]: row for row in factory_orders(tx, plan["factory_id"])}
    if current != {row["work_order_id"]: row for row in plan[expected]}:
        raise DomainError("排产基线已变动")
    for row in plan[replacement]:
        tx.put("work_order", row["work_order_id"], row)
    snapshot = schedule_view(plan)
    plan["status"] = target
    plan["decision_actor"] = actor
    plan["decision_at"] = now().isoformat()
    tx.put("schedule_plan", plan_id, plan)
    result = schedule_view(plan)
    tx.audit(ecn.ecn_id, actor, department, f"SCHEDULE_{target}", snapshot, result, "人工确认或回退 MES 排产")
    return result
