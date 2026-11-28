from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, computed_field, model_validator


class State(StrEnum):
    DRAFT = "DRAFT"
    EVALUATION = "INVENTORY_AND_EVALUATION"
    FINAL = "PENDING_FINAL_APPROVAL"
    REJECTED = "REJECTED_RETURNED"
    SIGNING = "ECN_RELEASED_SIGNING"
    TRACKING = "QUALITY_TRACKING"
    CLOSED = "CLOSED_ARCHIVED"


REVIEWERS = {
    "工程部": "陈学文", "业务部": "洪佳萍", "计划部": "何巧玲", "生产部": "胡高见",
    "采购部": "任巧利", "品质部": "王工", "财务部": "孙光阳",
}
SIGNOFFS = ("业务", "采购", "计划", "生产", "仓库", "品管", "财务")
ChangeType = Literal["规格", "工艺", "物料", "标贴", "包装"]
ChangeTrigger = Literal[
    "客户要求", "试产异常", "量产品质异常", "安规法规",
    "CUSTOMER_REQ", "TRIAL_ISSUE", "MASS_PROD_ISSUE", "REGULATION_REQ",
]
DispositionMethod = Literal["改作它用", "改作他用", "闲置", "搁置", "报废", "返工"]
Decision = Literal["同意变更", "不同意判退", "与客户沟通后再通知变更"]
Quantity = Annotated[int, Field(ge=0)]
DispositionStatus = Literal["PENDING", "ISOLATED", "PARTIAL_DISPOSED", "DISPOSED_COMPLETED"]


def now() -> datetime:
    return datetime.now(timezone.utc)


class InventorySource(BaseModel):
    pending_check_fields: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def quantity_states(self) -> dict[str, str]:
        states = {}
        for field in type(self).model_fields:
            if not field.endswith(("_qty", "_qty_total")):
                continue
            value = getattr(self, field)
            needs_check = field in self.pending_check_fields or (
                field == "stock_qty" and "未清点" in (getattr(self, "stock_note", None) or "")
            )
            states[field] = ("PENDING_CHECK" if needs_check else "BLANK" if value is None
                             else "CONFIRMED_ZERO" if value == 0 else "RECORDED")
        return states

class FinishedGoods(InventorySource):
    in_transit_qty: Quantity | None = None
    wip_qty_total: Quantity | None = None
    wip_qty_detail: str | None = None
    stock_qty: Quantity | None = None
    stock_note: str | None = None
    pic_name: str | None = None


class SemiFinished(InventorySource):
    wip_qty: Quantity | None = None
    stock_qty: Quantity | None = None
    pic_name: str | None = None


class WarehouseStock(InventorySource):
    material_name: str | None = None
    stock_qty: Quantity | None = None
    pic_name: str | None = None


class PurchasingStock(InventorySource):
    material_name: str | None = None
    in_transit_qty: Quantity | None = None
    ordered_wip_qty: Quantity | None = None
    ordered_note: str | None = None
    pic_name: str | None = None


class InventoryQuery(BaseModel):
    finished_goods_sales: FinishedGoods = Field(default_factory=FinishedGoods)
    semi_finished_pmc: SemiFinished = Field(default_factory=SemiFinished)
    material_warehouse: WarehouseStock = Field(default_factory=WarehouseStock)
    material_purchasing: PurchasingStock = Field(default_factory=PurchasingStock)


class Review(BaseModel):
    required: bool = True
    approved: bool | None = None
    opinion: str | None = None
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    status: Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED", "WAIVED"] = "PENDING"
    assigned_at: datetime | None = None


class FinalApproval(BaseModel):
    decision: Decision | None = None
    execution_mode: str | None = None
    cost_borne_by_company: bool | None = None
    approver: str | None = None
    assigned_at: datetime | None = None
    approved_at: datetime | None = None
    effective_at: datetime | None = None
    actual_effective_at: datetime | None = None
    triggered_at: datetime | None = None


class Signoff(BaseModel):
    signed: bool = False
    signer: str | None = None
    signed_at: datetime | None = None
    execution_feedback: str | None = None
    issue_reported: bool = False
    issue_resolved: bool = False
    execution_evidence: dict[str, str] | None = None


class Release(BaseModel):
    documents_to_change: list[Literal["包装规范", "品号信息", "BOM"]] = Field(default_factory=list)
    execution_rules: list[str] = Field(default_factory=list)
    dev_dept_approver: str | None = None
    dev_dept_reviewer: str | None = None
    dev_dept_operator: str | None = None
    approved_drawing_version: str | None = None
    released_at: datetime | None = None
    department_signoffs: dict[str, Signoff] = Field(
        default_factory=lambda: {name: Signoff() for name in SIGNOFFS}
    )


class Disposition(BaseModel):
    item_id: str
    quantity: Quantity
    method: DispositionMethod | None = None
    disposition_pic: str | None = None
    status: DispositionStatus = "PENDING"
    approved_qty: Quantity | None = None
    completed_qty: Quantity | None = None
    remaining_qty: Quantity | None = None
    isolation_location: str | None = None
    voucher_no: str | None = None
    batch_no: str | None = None
    material_code: str | None = None
    vouchers: dict[str, Quantity] = Field(default_factory=dict)


class Issue(BaseModel):
    issue_id: str
    department: str
    description: str
    status: Literal["OPEN", "RESOLVED"] = "OPEN"
    resolution: str | None = None
    code: str | None = None
    work_order: str | None = None
    owner: str | None = None


class ECNForm(BaseModel):
    model_config = {"extra": "forbid"}

    form_code: Literal["YL-RD4-001"] = "YL-RD4-001"
    factory_id: Literal["CIXI-HQ", "IDN-JKT"] = "CIXI-HQ"
    customer_id: str | None = None
    customer_name: str | None = None
    product_code: str | None = None
    customer_part_no: str | None = None
    apply_date: date = Field(default_factory=lambda: now().date())
    change_scenario: Literal["IN_PRODUCTION", "REPEAT_ORDER"] = "IN_PRODUCTION"
    parent_ecn_id: str | None = None
    base_product_version: str | None = None
    product_version: str | None = None
    switch_condition_type: Literal["BY_ORDER", "BY_BATCH", "BY_DATE"] | None = None
    switch_condition_value: str | None = None
    change_trigger: ChangeTrigger | None = None
    change_types: list[ChangeType] = Field(default_factory=list)
    before_change: str | None = None
    after_change: str | None = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    inventory_query: InventoryQuery = Field(default_factory=InventoryQuery)
    price_handling: str | None = None
    cost_bearer: str | None = None
    urgency: Literal["URGENT", "NORMAL"] = "NORMAL"
    changed_material_codes: list[str] = Field(default_factory=list)
    added_material_codes: list[str] = Field(default_factory=list)
    order_qty: Quantity | None = None

    @model_validator(mode="after")
    def validate_repeat_order(self):
        if self.change_scenario == "REPEAT_ORDER" and not all(
            value and value.strip()
            for value in (self.product_code, self.parent_ecn_id, self.base_product_version)
        ):
            raise ValueError("返单变更必须关联原产品、历史 ECN 和原产品版本")
        return self


class ECN(ECNForm):
    ecn_id: str
    version: str = "A"
    status: State = State.DRAFT
    initiator_actor: str | None = None
    initiator_department: str | None = None
    returned_to_actor: str | None = None
    returned_to_department: str | None = None
    notify_sales_on_return: bool = False
    is_demo: bool = False
    feasibility_reviews: dict[str, Review] = Field(
        default_factory=lambda: {name: Review() for name in REVIEWERS}
    )
    final_approval: FinalApproval = Field(default_factory=FinalApproval)
    ecn_release: Release = Field(default_factory=Release)
    required_signoffs: list[str] = Field(default_factory=lambda: list(SIGNOFFS))
    dispositions: dict[str, Disposition] = Field(default_factory=dict)
    issues: dict[str, Issue] = Field(default_factory=dict)
    ai_assessments: dict[str, dict[str, Any]] = Field(default_factory=dict)
    sla_events: list[dict[str, Any]] = Field(default_factory=list)
    delegations: list[dict[str, Any]] = Field(default_factory=list)
    review_history: list[dict[str, Any]] = Field(default_factory=list)
    revision_history: list[dict[str, Any]] = Field(default_factory=list)
    source_pdf: str | None = None
    source_evidence: dict[str, Any] = Field(default_factory=dict)
    closed_at: datetime | None = None

    @model_validator(mode="after")
    def retain_paper_inventory_basis(self):
        for group, original in self.source_evidence.get("inventory_query", {}).items():
            current = getattr(self.inventory_query, group, None)
            if current is None:
                continue
            for field, state in current.quantity_states.items():
                if state == "BLANK" and field in original and original[field] is None:
                    current.pending_check_fields.append(field)
        return self


class AuditLog(BaseModel):
    log_id: str
    ecn_id: str
    timestamp: datetime
    actor: str
    department: str
    action: str
    before_snapshot: dict[str, Any] | None
    after_snapshot: dict[str, Any] | None
    explanation: str
