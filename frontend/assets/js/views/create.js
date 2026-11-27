// 新建 ECR / 返单变更弹窗 + 草稿表头编辑（POST /api/ecns, PATCH /api/ecns/{id}）
import { POST, PATCH, ecnUrl, reference, listEcns } from '../api.js';
import {
  CHANGE_TYPES, TRIGGER_OPTIONS, TRIGGERS, SWITCH_TYPES, URGENCY, FACTORIES, SCENARIOS,
} from '../constants.js';
import { html, raw, icon, openModal, opts } from '../ui.js';
import { state } from '../state.js';

const today = () => new Date().toISOString().slice(0, 10);

export function ecnFormBody(v = {}, { ecns = [], customers = [], isNew = true } = {}) {
  const trigger = TRIGGERS[v.change_trigger] || v.change_trigger || '';
  const parents = ecns.filter((e) => e.product_version && e.ecn_id !== v.ecn_id);
  const types = v.change_types || [];
  return html`
  <div class="form-grid g3">
    ${isNew ? html`<div class="field"><label>ECN 编号</label><input class="input" name="ecn_id" placeholder="留空自动生成" pattern="[A-Za-z0-9_.-]+" value="${v.ecn_id || ''}">
      <span class="hint">仅字母、数字、_ . -</span></div>` : ''}
    <div class="field"><label>工厂</label><select class="select" name="factory_id">${opts(FACTORIES, v.factory_id || 'CIXI-HQ')}</select></div>
    <div class="field"><label>申请日期</label><input class="input" type="date" name="apply_date" value="${(v.apply_date || today()).slice(0, 10)}"></div>
    ${isNew ? '' : html`<div class="field"><label>紧急度</label><select class="select" name="urgency">${opts(URGENCY, v.urgency || 'NORMAL')}</select></div>`}
    <div class="field"><label>客户 <span class="req">*</span></label>
      <input class="input" name="customer_name" list="cust-list" value="${v.customer_name || ''}" placeholder="如 三拓科技">
      <datalist id="cust-list">${customers.map((c) => html`<option value="${c.name}">${c.short_name}</option>`)}</datalist></div>
    <div class="field"><label>客户编码</label><select class="select" name="customer_id">${opts(customers.map((c) => [c.customer_id, `${c.customer_id} · ${c.short_name}`]), v.customer_id, { empty: '—' })}</select></div>
    <div class="field"><label>产品品号 <span class="req">*</span></label><input class="input mono" name="product_code" value="${v.product_code || ''}" placeholder="如 KT0469"></div>
    <div class="field"><label>客户料号 <span class="req">*</span></label><input class="input mono" name="customer_part_no" value="${v.customer_part_no || ''}"></div>
    <div class="field"><label>变更原因 <span class="req">*</span></label><select class="select" name="change_trigger">${opts(TRIGGER_OPTIONS, trigger, { empty: '请选择' })}</select></div>
    ${isNew ? html`<div class="field"><label>紧急度</label><select class="select" name="urgency">${opts(URGENCY, v.urgency || 'NORMAL')}</select></div>` : ''}
    <div class="field full"><label>变更场景</label><div class="radio-cards">
      ${Object.entries(SCENARIOS).map(([key, label]) => html`<label class="radio-card"><input type="radio" name="change_scenario" value="${key}" ${raw((v.change_scenario || 'IN_PRODUCTION') === key ? 'checked' : '')}>
        <span><b>${label}</b><small>${key === 'REPEAT_ORDER' ? '必须关联原产品、历史 ECN 与原产品版本，形成版本演进链' : '量产过程中的设计/工艺/包装变更'}</small></span></label>`)}</div></div>
    <div class="field"><label>关联父 ECN（返单必填）</label><select class="select" name="parent_ecn_id">${opts(parents.map((e) => [e.ecn_id, `${e.ecn_id} · ${e.product_code || ''} ${e.product_version}`]), v.parent_ecn_id, { empty: '无' })}</select></div>
    <div class="field"><label>原产品版本</label><input class="input mono" name="base_product_version" value="${v.base_product_version || ''}" placeholder="选择父 ECN 自动带出"></div>
    <div class="field"><label>新产品版本</label><input class="input mono" name="product_version" value="${v.product_version || ''}" placeholder="如 V2.1"></div>
    <div class="field"><label>切换条件</label><select class="select" name="switch_condition_type">${opts(SWITCH_TYPES, v.switch_condition_type, { empty: '未定' })}</select></div>
    <div class="field"><label>切换条件值</label><input class="input mono" name="switch_condition_value" value="${v.switch_condition_value || ''}" placeholder="订单号 / 批次号 / YYYY-MM-DD"></div>
    <div class="field"><label>订单量</label><input class="input" type="number" min="0" name="order_qty" value="${v.order_qty ?? ''}"></div>
    <div class="field full"><label>变更类别</label><div class="checks">${CHANGE_TYPES.map((t) => html`<label class="check"><input type="checkbox" data-multi name="change_types" value="${t}" ${raw(types.includes(t) ? 'checked' : '')}>${t}</label>`)}</div></div>
    <div class="field full"><label>变更前状况 <span class="req">*</span></label><textarea class="textarea" name="before_change">${v.before_change || ''}</textarea></div>
    <div class="field full"><label>变更后状况 <span class="req">*</span></label><textarea class="textarea" name="after_change">${v.after_change || ''}</textarea></div>
    <div class="field"><label>变更物料（逗号分隔）</label><input class="input mono" data-list name="changed_material_codes" value="${(v.changed_material_codes || []).join(', ')}" placeholder="BOX-SZ-380"></div>
    <div class="field"><label>新增物料（逗号分隔）</label><input class="input mono" data-list name="added_material_codes" value="${(v.added_material_codes || []).join(', ')}" placeholder="3304843, 3304911"></div>
    <div class="field"><label>附件图纸（逗号分隔）</label><input class="input" data-list name="attachments" value="${(v.attachments || []).map((a) => a.name || a.file || a.title || JSON.stringify(a)).join(', ')}"></div>
    <div class="field"><label>价格处理</label><select class="select" name="price_handling">${opts(['维持原价', '重报'], v.price_handling, { empty: '—' })}</select></div>
    <div class="field"><label>费用承担</label><select class="select" name="cost_bearer">${opts(['客户承担', '客户不承担', '公司承担', '双方分摊'], v.cost_bearer, { empty: '—' })}</select></div>
  </div>`;
}

export function normalizeForm(data, original = {}) {
  const body = { ...data };
  const prev = original.attachments || [];
  body.attachments = (data.attachments || []).map((name) => prev.find((a) => (a.name || a.file || a.title) === name) || { name });
  body.change_types = data.change_types || [];
  for (const key of ['customer_name', 'customer_id', 'product_code', 'customer_part_no', 'parent_ecn_id', 'base_product_version',
    'product_version', 'switch_condition_type', 'switch_condition_value', 'change_trigger', 'before_change', 'after_change',
    'price_handling', 'cost_bearer']) {
    if (body[key] === undefined) body[key] = null;
  }
  if (!body.ecn_id) delete body.ecn_id;
  return body;
}

function wireParent(form, ecns) {
  form.parent_ecn_id.addEventListener('change', () => {
    const parent = ecns.find((e) => e.ecn_id === form.parent_ecn_id.value);
    if (!parent) return;
    form.base_product_version.value = parent.product_version || '';
    if (!form.product_code.value) form.product_code.value = parent.product_code || '';
    if (!form.customer_name.value) form.customer_name.value = parent.customer_name || '';
    if (parent.customer_id) form.customer_id.value = parent.customer_id;
    const m = /^V?(\d+)\.(\d+)$/i.exec(parent.product_version || '');
    if (m && !form.product_version.value) form.product_version.value = `V${m[1]}.${Number(m[2]) + 1}`;
    const repeat = form.querySelector('input[name=change_scenario][value=REPEAT_ORDER]');
    if (repeat) repeat.checked = true;
  });
  form.customer_name.addEventListener('change', () => {
    const opt = [...form.customer_id.options].find((o) => o.textContent.includes(form.customer_name.value.slice(0, 2)));
    if (opt && !form.customer_id.value) form.customer_id.value = opt.value;
  });
}

export async function openCreateModal(ecns) {
  const [list, ref] = await Promise.all([ecns ? Promise.resolve(ecns) : listEcns(), reference().catch(() => ({}))]);
  const customers = ref.company?.major_customers || [];
  return openModal({
    title: '新建 ECR 工程变更申请（YL-RD4-001）', icon: 'plus', wide: true, submitText: '创建草稿',
    body: html`<div class="callout info mb12">${icon('info')}<div>发起人 <b>${state.role.actor} · ${state.role.dept}</b>。各部门均可发起。涉客变更提交前须核对客户与料号，返单变更须关联父 ECN 与原产品版本。</div></div>
      ${ecnFormBody({}, { ecns: list, customers, isNew: true })}`,
    onMount: (form) => wireParent(form, list),
    onSubmit: (data) => POST('/api/ecns', normalizeForm(data)),
  });
}

export async function openEditModal(ecn, ecns) {
  const [list, ref] = await Promise.all([ecns ? Promise.resolve(ecns) : listEcns(), reference().catch(() => ({}))]);
  const customers = ref.company?.major_customers || [];
  return openModal({
    title: `编辑草稿表头 · ${ecn.ecn_id}`, icon: 'edit', wide: true, submitText: '保存修改 (PATCH)',
    body: ecnFormBody(ecn, { ecns: list, customers, isNew: false }),
    onMount: (form) => wireParent(form, list),
    onSubmit: (data) => {
      const body = normalizeForm(data, ecn);
      if (body.change_trigger && TRIGGERS[ecn.change_trigger] === body.change_trigger) body.change_trigger = ecn.change_trigger;
      const changed = Object.fromEntries(Object.entries(body).filter(([k, val]) => JSON.stringify(val ?? null) !== JSON.stringify(ecn[k] ?? null)));
      if (!Object.keys(changed).length) return true;
      return PATCH(ecnUrl(ecn.ecn_id), changed);
    },
  });
}
