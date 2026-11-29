import base64
import binascii
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote, unquote
from uuid import uuid4

import anyio
from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, Field, SecretStr, StringConstraints, TypeAdapter, ValidationError, model_validator
from starlette.datastructures import UploadFile

from . import ai_assessor as ai
from . import llm_client
from . import supply_chain_sandbox as supply
from . import traceability_config as trace
from . import template_io
from . import workflow_engine as workflow
from .acceptance import acceptance_criteria
from .database import DomainError, Repository, Store
from .models import Decision, DispositionMethod, DispositionStatus, ECNForm, InventoryQuery, Quantity, State, now
from .seed import KNOWLEDGE_PATH, seed_database

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SwitchType = Literal["BY_ORDER", "BY_BATCH", "BY_DATE"]
Assessment = Literal["validation", "routing", "copilot"]
FieldAmount = TypeAdapter(Annotated[float, Field(ge=0, allow_inf_nan=False)])
LOGGER = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


async def monitor_sla(store):
    while True:
        await anyio.sleep(60)
        try:
            await anyio.to_thread.run_sync(workflow.sweep_sla, store)
        except Exception:
            LOGGER.exception("SLA sweep failed")


class CreateForm(ECNForm):
    ecn_id: Annotated[str, Field(min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")] | None = None


class DepartmentReview(BaseModel):
    approved: bool
    opinion: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_details(self):
        for key in ("original_price", "current_price", "estimated_rework_cost_rmb"):
            if key in self.details and self.details[key] is not None:
                self.details[key] = FieldAmount.validate_python(self.details[key])
        for key in ("price_handling", "cost_bearer"):
            if key in self.details and self.details[key] is not None and not isinstance(self.details[key], str):
                raise ValueError(f"{key} 必须为字符串")
        return self


class FinalDecision(BaseModel):
    decision: Decision
    execution_mode: str | None = None
    cost_borne_by_company: bool | None = None
    switch_condition_type: SwitchType | None = None
    switch_condition_value: str | None = None
    effective_at: AwareDatetime | None = None


class ReleaseRequest(BaseModel):
    documents_to_change: list[Literal["包装规范", "品号信息", "BOM"]] | None = None
    execution_rules: list[str] | None = None
    dev_dept_approver: Text | None = None
    dev_dept_reviewer: Text | None = None
    dev_dept_operator: Text | None = None
    approved_drawing_version: Text | None = None


class EffectiveRequest(BaseModel):
    condition_value: str | None = None
    actual_at: AwareDatetime = Field(default_factory=now)


class ExecutionEvidence(BaseModel):
    work_order: Text
    actual_version: Text
    voucher_no: Text


class SignoffRequest(BaseModel):
    execution_feedback: Text | None = None
    execution_evidence: ExecutionEvidence | None = None


class DispositionRequest(BaseModel):
    method: DispositionMethod | None = None
    disposition_pic: Text | None = None
    status: DispositionStatus = "PENDING"
    approved_qty: Quantity | None = None
    completed_qty: Quantity | None = None
    remaining_qty: Quantity | None = None
    isolation_location: Text | None = None
    voucher_no: Text | None = None
    batch_no: Text | None = None
    material_code: Text | None = None


class IssueRequest(BaseModel):
    department: Text
    description: Text


class ResolveRequest(BaseModel):
    resolution: Text


class SLARequest(BaseModel):
    at: AwareDatetime = Field(default_factory=now)


class DelegationRequest(BaseModel):
    delegate_to: Text
    reason: Text
    effective_from: AwareDatetime = Field(default_factory=now)
    effective_until: AwareDatetime


class AIReviewRequest(BaseModel):
    decision: Literal["ACCEPT", "MODIFY", "OVERRIDE"]
    changes: dict[str, Any] = Field(default_factory=dict)
    opinion: str | None = None


class NLQRequest(BaseModel):
    query: Text
    as_of: date | None = None


class AIConfigRequest(BaseModel):
    provider: Literal["deepseek", "codex", "deterministic", "hybrid", "rule_fallback"] | None = None
    model: str | None = None
    api_key: SecretStr | None = None
    enabled: bool | None = None
    test_connectivity: bool = False
    test: bool = False


class AIExtractRequest(BaseModel):
    text: str = Field(min_length=1)
    filename: str = "form.txt"


class ImportOptions(BaseModel):
    use_ai: bool = True


class ImportRequest(ImportOptions):
    filename: str = Field(min_length=1)
    content_base64: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def one_content_source(self):
        if (self.content_base64 is None) == (self.text is None):
            raise ValueError("提供 content_base64 或 text 中的一项")
        return self


class ScheduleRequest(BaseModel):
    decision: Literal["CONFIRM", "ROLLBACK"]


def operator(x_actor: Annotated[str | None, Header()] = None,
             x_department: Annotated[str | None, Header()] = None):
    actor = unquote(x_actor or "").strip()
    department = unquote(x_department or "").strip()
    if not actor or not department:
        raise DomainError("请提供 X-Actor 和 X-Department 操作身份", 401)
    return actor, department


Operator = Annotated[tuple[str, str], Depends(operator)]


def human_action(request: Request):
    actor = unquote(request.headers.get("X-Actor", "")).strip()
    department = unquote(request.headers.get("X-Department", "")).strip()
    if workflow.is_ai_identity(actor, department):
        detail = "AI 能力边界拦截：AI 仅可生成评估草稿，无权代批、报废或结案"
        scope = request.path_params.get("ecn_id") or request.path_params.get("factory_id") or "PCIC"
        with request.app.state.store.transaction(write=True) as tx:
            tx.audit(scope, actor, department, "AI_ACTION_DENIED", None, None,
                     f"{detail}（{request.method} {request.scope['route'].path}）")
        raise DomainError(detail, 403)


HUMAN_ACTION = [Depends(human_action)]


def read_transaction(request: Request):
    with request.app.state.store.transaction() as tx:
        yield tx


def write_transaction(request: Request):
    with request.app.state.store.transaction(write=True) as tx:
        yield tx


Reader = Annotated[Repository, Depends(read_transaction, scope="function")]
Writer = Annotated[Repository, Depends(write_transaction, scope="function")]


def view(tx, result, desensitize):
    return trace.mask_sensitive_data(result, tx.all("customer")) if desensitize else result


def create_app(db_path=None, knowledge_path=KNOWLEDGE_PATH):
    path = db_path if db_path is not None else os.environ.get(
        "PCIC_DB_PATH", str(KNOWLEDGE_PATH.with_name("pcic.sqlite3"))
    )

    @asynccontextmanager
    async def lifespan(application):
        store = Store(path)
        application.state.store = store
        try:
            application.state.template_paths = template_io.ensure_templates()
            seed_database(store, Path(knowledge_path))
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(monitor_sla, store)
                try:
                    yield
                finally:
                    tasks.cancel_scope.cancel()
        finally:
            store.close()

    app = FastAPI(title="PCIC 生产变更智能协同系统", lifespan=lifespan)

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(ValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": exc.errors(include_input=False, include_context=False)}, status_code=422)

    @app.get("/health")
    def health(tx: Reader):
        return {"status": "ok", "seeded": bool(tx.get("meta", "seeded"))}

    @app.get("/api/reference")
    def reference(tx: Reader, desensitize: bool = False):
        return view(tx, {"company": tx.get("reference", "company"), "standard": tx.get("reference", "standard")}, desensitize)

    @app.get("/api/rules")
    def rules():
        return workflow.RULES

    @app.get("/api/acceptance-criteria")
    def acceptance(tx: Reader, desensitize: bool = False):
        return view(tx, acceptance_criteria(tx), desensitize)

    @app.get("/api/ecns")
    def list_ecns(tx: Reader, status: State | None = None, desensitize: bool = False):
        rows = [row for row in tx.all("ecn") if status is None or row["status"] == status]
        return view(tx, rows, desensitize)

    @app.get("/api/ai/status")
    def ai_status():
        return llm_client.get_ai_config()

    @app.post("/api/ai/config")
    def ai_config(body: AIConfigRequest):
        status = llm_client.set_ai_config(provider=body.provider, model=body.model, enabled=body.enabled,
                                          api_key=body.api_key.get_secret_value() if body.api_key else None)
        if body.test or body.test_connectivity:
            output, meta = llm_client.request_json('Connectivity check. Return {"ok": true}.', {})
            status["connectivity"] = {"ok": meta["live"] and output.get("ok") is True, "ai_meta": meta}
        return status

    @app.post("/api/ai/extract-form")
    def ai_extract_form(body: AIExtractRequest, tx: Reader):
        # The supplied filename is evidence. This endpoint always receives text.
        return template_io.parse_form_text(body.filename, body.text, tx)

    def template_path(request, template_id):
        candidate = request.app.state.template_paths.get(template_id)
        if candidate is None or not candidate.is_file():
            raise DomainError("模板文件不存在", 404)
        return candidate

    @app.get("/api/templates")
    def templates(request: Request):
        return [{"id": key, "filename": path.name, "file_type": path.suffix[1:],
                 "download_url": f"/api/templates/{key}/download"}
                for key, path in request.app.state.template_paths.items() if path.is_file()]

    @app.get("/api/templates/{template_id}/download")
    def download_template(template_id: str, request: Request):
        candidate = template_path(request, template_id)
        media_type = template_io.XLSX_TYPE if candidate.suffix == ".xlsx" else "application/pdf"
        return FileResponse(candidate, filename=candidate.name, media_type=media_type)

    @app.post("/api/templates/{template_id}/parse")
    def parse_template(template_id: str, request: Request, tx: Reader, body: ImportOptions | None = None):
        candidate = template_path(request, template_id)
        return template_io.parse_uploaded_file(candidate.name, candidate.read_bytes(), tx, (body or ImportOptions()).use_ai)

    @app.post("/api/ecns/import-file")
    async def import_file(request: Request, tx: Reader):
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type == "multipart/form-data":
            try:
                async with request.form(max_files=1, max_fields=4) as form:
                    upload = form.get("file")
                    if not isinstance(upload, UploadFile) or not upload.filename:
                        raise DomainError("请提供 file 文件", 422)
                    options = ImportOptions.model_validate({"use_ai": form.get("use_ai", True)})
                    content = await upload.read(template_io.MAX_IMPORT_SIZE + 1)
                    filename = upload.filename
            except AssertionError as exc:
                raise DomainError("此服务请使用 JSON 导入文件", 415) from exc
        elif media_type == "application/json" or media_type.endswith("+json"):
            try:
                options = ImportRequest.model_validate(await request.json())
                filename = options.filename
                if options.content_base64 is not None:
                    if len(options.content_base64) > 4 * ((template_io.MAX_IMPORT_SIZE + 2) // 3):
                        raise DomainError("文件超过 15 MiB", 413)
                    content = base64.b64decode(options.content_base64, validate=True)
                else:
                    content = options.text.encode("utf-8")
            except (json.JSONDecodeError, UnicodeError, binascii.Error) as exc:
                raise DomainError("无法读取 JSON 或 Base64 内容", 422) from exc
        else:
            raise DomainError("使用 JSON 或 multipart/form-data 导入文件", 415)
        return await anyio.to_thread.run_sync(template_io.parse_uploaded_file, filename, content, tx, options.use_ai)

    @app.post("/api/ecns", status_code=201, dependencies=HUMAN_ACTION)
    def create(body: CreateForm, person: Operator, tx: Writer):
        form = ECNForm.model_validate(body.model_dump(exclude={"ecn_id"}))
        return workflow.create_ecn(tx, form, body.ecn_id or f"ECN-{uuid4().hex}", *person)

    @app.get("/api/ecns/{ecn_id}")
    def get_ecn(ecn_id: str, tx: Reader, desensitize: bool = False):
        return view(tx, tx.ecn(ecn_id).model_dump(mode="json"), desensitize)

    @app.get("/api/ecns/{ecn_id}/export")
    def export_ecn(ecn_id: str, tx: Reader):
        content = view(tx, tx.ecn(ecn_id).model_dump(mode="json"), True)
        return JSONResponse(content, headers={"Content-Disposition": "attachment; filename=ecn.json"})

    @app.get("/api/ecns/{ecn_id}/export-xlsx")
    def export_xlsx(ecn_id: str, tx: Reader, desensitize: bool = False):
        data = view(tx, tx.ecn(ecn_id).model_dump(mode="json"), desensitize)
        filename = quote(f"{ecn_id}.xlsx", safe="")
        return Response(template_io.export_ecn_xlsx(data), media_type=template_io.XLSX_TYPE,
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})

    @app.get("/api/ecns/{ecn_id}/audit")
    def audit(ecn_id: str, tx: Reader, desensitize: bool = False):
        return view(tx, tx.audit_logs(ecn_id), desensitize)

    @app.patch("/api/ecns/{ecn_id}", dependencies=HUMAN_ACTION)
    def change_form(ecn_id: str, updates: dict[str, Any], person: Operator, tx: Writer):
        return workflow.update_draft(tx, tx.ecn(ecn_id), updates, *person)

    @app.post("/api/ecns/{ecn_id}/submit", dependencies=HUMAN_ACTION)
    def submit(ecn_id: str, person: Operator, tx: Writer):
        return workflow.submit_ecn(tx, tx.ecn(ecn_id), *person)

    @app.put("/api/ecns/{ecn_id}/inventory", dependencies=HUMAN_ACTION)
    def update_inventory(ecn_id: str, body: InventoryQuery, person: Operator, tx: Writer):
        return workflow.update_inventory(tx, tx.ecn(ecn_id), body, *person)

    @app.post("/api/ecns/{ecn_id}/reviews/{department}", dependencies=HUMAN_ACTION)
    def review(ecn_id: str, department: str, body: DepartmentReview, person: Operator, tx: Writer):
        return workflow.department_review(tx, tx.ecn(ecn_id), department, body.approved, body.opinion, body.details, *person)

    @app.post("/api/ecns/{ecn_id}/resubmission-diff")
    def revision_preview(ecn_id: str, updates: dict[str, Any], tx: Reader, desensitize: bool = False):
        _, result = workflow.resubmission_diff(tx.ecn(ecn_id), updates)
        return view(tx, result, desensitize)

    @app.post("/api/ecns/{ecn_id}/resubmit", dependencies=HUMAN_ACTION)
    def resubmit(ecn_id: str, updates: dict[str, Any], person: Operator, tx: Writer):
        record, result = workflow.resubmit_after_rejection(tx, tx.ecn(ecn_id), updates, *person)
        return {"ecn": record, **result}

    @app.get("/api/ecns/{ecn_id}/sla")
    def list_sla(ecn_id: str, tx: Reader, desensitize: bool = False):
        ecn = tx.ecn(ecn_id)
        switch_analysis = ai.compute_switch_plan(tx, ecn)
        return view(tx, {"events": ecn.sla_events, "delegations": ecn.delegations,
                         "old_stock_switch_plan": switch_analysis["steps"],
                         "supply_demand_analysis": switch_analysis,
                         **workflow.workflow_clock(ecn)}, desensitize)

    @app.post("/api/ecns/{ecn_id}/sla/check", dependencies=HUMAN_ACTION)
    def check_sla(ecn_id: str, person: Operator, tx: Writer, body: SLARequest | None = None):
        return workflow.check_sla_and_escalate(tx, tx.ecn(ecn_id), (body or SLARequest()).at, *person)

    @app.post("/api/ecns/{ecn_id}/delegations/{department}", status_code=201, dependencies=HUMAN_ACTION)
    def delegate(ecn_id: str, department: str, body: DelegationRequest, person: Operator, tx: Writer):
        return workflow.delegate_task(tx, tx.ecn(ecn_id), department, body.delegate_to, body.reason,
                                      body.effective_from, body.effective_until, *person)

    @app.post("/api/ecns/{ecn_id}/final-approval", dependencies=HUMAN_ACTION)
    def approve_final(ecn_id: str, body: FinalDecision, person: Operator, tx: Writer):
        return workflow.final_approval(tx, tx.ecn(ecn_id), body.decision, body.execution_mode,
                                       body.cost_borne_by_company, body.switch_condition_type,
                                       body.switch_condition_value, body.effective_at, *person)

    @app.post("/api/ecns/{ecn_id}/release", dependencies=HUMAN_ACTION)
    def release(ecn_id: str, person: Operator, tx: Writer, body: ReleaseRequest | None = None):
        return workflow.release_ecn(tx, tx.ecn(ecn_id), (body or ReleaseRequest()).model_dump(), *person)

    @app.post("/api/ecns/{ecn_id}/trigger", dependencies=HUMAN_ACTION)
    def trigger(ecn_id: str, body: EffectiveRequest, person: Operator, tx: Writer):
        return workflow.record_trigger(tx, tx.ecn(ecn_id), body.condition_value, body.actual_at, *person)

    @app.post("/api/ecns/{ecn_id}/effective", dependencies=HUMAN_ACTION)
    def activate(ecn_id: str, body: EffectiveRequest, person: Operator, tx: Writer):
        return workflow.record_effective(tx, tx.ecn(ecn_id), body.condition_value, body.actual_at, *person)

    @app.post("/api/ecns/{ecn_id}/signoffs/{department}", dependencies=HUMAN_ACTION)
    def signoff(ecn_id: str, department: str, person: Operator, tx: Writer, body: SignoffRequest | None = None):
        form = body or SignoffRequest()
        evidence = form.execution_evidence.model_dump() if form.execution_evidence else None
        return workflow.execution_signoff(tx, tx.ecn(ecn_id), department, form.execution_feedback, *person, evidence=evidence)

    @app.put("/api/ecns/{ecn_id}/dispositions/{item_id}", dependencies=HUMAN_ACTION)
    def disposition(ecn_id: str, item_id: str, body: DispositionRequest, person: Operator, tx: Writer):
        updates = body.model_dump(exclude_unset=True)
        updates.setdefault("status", body.status)
        return workflow.set_disposition(tx, tx.ecn(ecn_id), item_id, updates, *person)

    @app.post("/api/ecns/{ecn_id}/issues", status_code=201, dependencies=HUMAN_ACTION)
    def issue(ecn_id: str, body: IssueRequest, person: Operator, tx: Writer):
        return workflow.report_issue(tx, tx.ecn(ecn_id), body.department, body.description, *person)

    @app.post("/api/ecns/{ecn_id}/issues/{issue_id}/resolve", dependencies=HUMAN_ACTION)
    def resolve(ecn_id: str, issue_id: str, body: ResolveRequest, person: Operator, tx: Writer):
        return workflow.resolve_issue(tx, tx.ecn(ecn_id), issue_id, body.resolution, *person)

    @app.get("/api/ecns/{ecn_id}/closure")
    def check_closure(ecn_id: str, tx: Reader, desensitize: bool = False):
        return view(tx, workflow.closure_status(tx.ecn(ecn_id)), desensitize)

    @app.post("/api/ecns/{ecn_id}/close", dependencies=HUMAN_ACTION)
    def close(ecn_id: str, person: Operator, tx: Writer):
        return workflow.close_ecn(tx, tx.ecn(ecn_id), *person)

    @app.get("/api/ecns/{ecn_id}/assessments/{kind}")
    def read_assessment(ecn_id: str, kind: Assessment, tx: Reader, desensitize: bool = False):
        entry = tx.ecn(ecn_id).ai_assessments.get(kind)
        if not entry:
            raise DomainError("评估建议不存在", 404)
        return view(tx, entry, desensitize)

    @app.post("/api/ecns/{ecn_id}/assessments/{kind}")
    def assess(ecn_id: str, kind: Assessment, person: Operator, request: Request,
               desensitize: bool = False, use_live_ai: bool | None = None):
        store = request.app.state.store
        prepared = None
        if use_live_ai is not False and llm_client.get_ai_config()["live"]:
            with store.transaction() as tx:
                record = tx.ecn(ecn_id)
                basis = ai.assessment_basis(tx, record, kind)
            prepared = (record, ai.enrich_assessment(record, kind, basis))
        with store.transaction(write=True) as tx:
            return view(tx, ai.generate_assessment(tx, tx.ecn(ecn_id), kind, *person, prepared=prepared), desensitize)

    @app.post("/api/ecns/{ecn_id}/assessments/{kind}/review", dependencies=HUMAN_ACTION)
    def contextual_review(ecn_id: str, kind: Assessment, body: AIReviewRequest, person: Operator, tx: Writer):
        return ai.review_assessment(tx, tx.ecn(ecn_id), kind, body.decision, body.changes, body.opinion, *person)

    @app.get("/api/traceability")
    def traceability(tx: Reader, customer: str | None = None, product_code: str | None = None,
                     start: date | None = None, end: date | None = None, desensitize: bool = False):
        return view(tx, trace.trace_changes(tx, customer, product_code, start, end), desensitize)

    @app.get("/api/reports")
    def reports(tx: Reader, start: date | None = None, end: date | None = None, desensitize: bool = False):
        return view(tx, trace.statistics(tx, start, end), desensitize)

    @app.get("/api/factories/{factory_id}/routing")
    def get_config(factory_id: str, tx: Reader, change_type: str = "DEFAULT"):
        if not tx.get("factory", factory_id):
            raise DomainError("工厂不存在", 404)
        return trace.effective_config(tx, factory_id, [] if change_type == "DEFAULT" else [change_type])

    @app.put("/api/factories/{factory_id}/routing/{scope}", dependencies=HUMAN_ACTION)
    def configure(factory_id: str, scope: str, body: trace.RoutingConfig, person: Operator, tx: Writer):
        workflow.require_role(person[1], {"系统", "系统管理员", "副总经理"})
        return trace.save_config(tx, factory_id, scope, body, person[0])

    @app.post("/api/factories/{factory_id}/inventory/sync", dependencies=HUMAN_ACTION)
    def inventory_sync(factory_id: str, person: Operator, tx: Writer):
        return trace.sync_inventory(tx, factory_id, person[0])

    @app.post("/api/nlq")
    def nlq(body: NLQRequest, tx: Reader, desensitize: bool = False):
        return trace.natural_language_query(tx, body.query, body.as_of, desensitize=desensitize)

    @app.get("/api/supply-chain/bom/{item_id}")
    def bom(item_id: str, tx: Reader, factory_id: str = "CIXI-HQ"):
        return supply.analyze_bom_propagation(tx, item_id, factory_id)

    @app.get("/api/ecns/{ecn_id}/kitting")
    def kitting(ecn_id: str, tx: Reader):
        return supply.check_material_kitting(tx, tx.ecn(ecn_id))

    @app.get("/api/factories/{factory_id}/work-orders")
    def work_orders(factory_id: str, tx: Reader):
        if not tx.get("factory", factory_id):
            raise DomainError("工厂不存在", 404)
        return supply.factory_orders(tx, factory_id)

    @app.post("/api/ecns/{ecn_id}/schedule", status_code=201, dependencies=HUMAN_ACTION)
    def simulate(ecn_id: str, person: Operator, tx: Writer):
        return supply.simulate_schedule_reschedule(tx, tx.ecn(ecn_id), *person)

    @app.get("/api/ecns/{ecn_id}/schedule/{plan_id}")
    def schedule(ecn_id: str, plan_id: str, tx: Reader, desensitize: bool = False):
        plan = tx.get("schedule_plan", plan_id)
        if not plan or plan["ecn_id"] != ecn_id:
            raise DomainError("重排方案不存在", 404)
        return view(tx, supply.schedule_view(plan), desensitize)

    @app.post("/api/ecns/{ecn_id}/schedule/{plan_id}", dependencies=HUMAN_ACTION)
    def schedule_decision(ecn_id: str, plan_id: str, body: ScheduleRequest, person: Operator, tx: Writer):
        workflow.require_role(person[1], {"计划部", "副总经理"})
        return supply.confirm_or_rollback_schedule(tx, tx.ecn(ecn_id), plan_id, body.decision, *person)

    if (FRONTEND_DIR / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
