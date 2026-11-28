// 新建 ECR / 返单变更弹窗 + 草稿表头编辑（POST /api/ecns, PATCH /api/ecns/{id}）
import { POST, PATCH, ecnUrl, reference, listEcns } from '../api.js';
import {
  CHANGE_TYPES, TRIGGER_OPTIONS, TRIGGERS, SWITCH_TYPES, URGENCY, FACTORIES, SCENARIOS, displayActor, displayDept,
} from '../constants.js';
import { html, raw, icon, openModal, opts, toast } from '../ui.js';
import { state } from '../state.js';

const today = () => new Date().toISOString().slice(0, 10);

export const IMPORT_PRESETS = {
  'erp-repeat': {
    label: 'ERP 返单 Excel 样表（三拓 KT0469 V2.1）',
    source: 'ERP_返单变更导出_KT0469_V2.1.xlsx',
    data: {
      factory_id: 'CIXI-HQ',
      customer_name: '三拓科技',
      customer_id: 'CUST-SANTUO',
      product_code: 'KT0469',
      customer_part_no: 'KT0469-ST-2026',
      change_trigger: '客户要求',
      urgency: 'URGENT',
      change_scenario: 'REPEAT_ORDER',
      parent_ecn_id: 'REAL-ECN-20261027-01',
      base_product_version: 'V2.0',
      product_version: 'V2.1',
      switch_condition_type: 'BY_ORDER',
      switch_condition_value: 'SO-20261128-88',
      order_qty: 3000,
      change_types: ['包装', '标贴', '物料'],
      before_change: '沿用 V2.0 双色合格证（3304843 黄 / 3304911 黑），外袋未加印欧盟 REACH 环保追溯二维码。',
      after_change: '返单升级 V2.1：合格证背面加印 REACH SVHC 240 项环保批次二维码，并同步更新外箱环保标贴。',
      changed_material_codes: ['3304843', '3304911'],
      added_material_codes: ['LBL-REACH-QR01'],
      attachments: ['KT0469_V2.1_客户返单受控规范.pdf', 'REACH_QR标贴刀模图_RevB.dwg'],
      price_handling: '维持原价',
      cost_bearer: '客户承担',
    },
  },
  'cust-pack': {
    label: '客户包装变更 Excel（山泽 CAT6 纸箱防潮覆膜）',
    source: '客户变更通知单_山泽基业_SZ380.csv',
    data: {
      factory_id: 'CIXI-HQ',
      customer_name: '深圳山泽基业科技有限公司',
      customer_id: 'CUST-SAMZHE',
      product_code: 'YL-CAT6-SZ380',
      customer_part_no: 'SAMZHE-BOX-380B',
      change_trigger: '客户要求',
      urgency: 'NORMAL',
      change_scenario: 'IN_PRODUCTION',
      base_product_version: 'V1.1',
      product_version: 'V1.2',
      switch_condition_type: 'BY_BATCH',
      switch_condition_value: 'LOT-202612-01',
      order_qty: 2000,
      change_types: ['包装', '规格'],
      before_change: '380×380×280mm 五层瓦楞纸箱（边压≥6000N/m、耐破≥1400KPa），表面普通水印。',
      after_change: '外箱尺寸 380×380×280mm 保持不变（展开图制造尺寸 370×370×270mm），外层增加防潮哑光覆膜与防伪条码。',
      changed_material_codes: ['BOX-SZ-380'],
      added_material_codes: [],
      attachments: ['山泽380纸箱防潮覆膜技术规范书.xlsx'],
      price_handling: '重报',
      cost_bearer: '客户承担',
    },
  },
};

const CSV_FIELD_MAP = {
  ecn_id: 'ecn_id', 'ECN编号': 'ecn_id', '变更单号': 'ecn_id',
  factory_id: 'factory_id', '工厂': 'factory_id',
  apply_date: 'apply_date', '申请日期': 'apply_date',
  customer_name: 'customer_name', '客户': 'customer_name', '客户名称': 'customer_name',
  customer_id: 'customer_id', '客户编码': 'customer_id',
  product_code: 'product_code', '产品品号': 'product_code', '品号': 'product_code',
  customer_part_no: 'customer_part_no', '客户料号': 'customer_part_no',
  change_trigger: 'change_trigger', '变更原因': 'change_trigger',
  urgency: 'urgency', '紧急度': 'urgency',
  change_scenario: 'change_scenario', '变更场景': 'change_scenario',
  parent_ecn_id: 'parent_ecn_id', '关联父ECN': 'parent_ecn_id', '父ECN': 'parent_ecn_id',
  base_product_version: 'base_product_version', '原产品版本': 'base_product_version',
  product_version: 'product_version', '新产品版本': 'product_version',
  switch_condition_type: 'switch_condition_type', '切换条件': 'switch_condition_type',
  switch_condition_value: 'switch_condition_value', '切换条件值': 'switch_condition_value',
  order_qty: 'order_qty', '订单量': 'order_qty',
  change_types: 'change_types', '变更类别': 'change_types',
  before_change: 'before_change', '变更前状况': 'before_change', '变更前': 'before_change',
  after_change: 'after_change', '变更后状况': 'after_change', '变更后': 'after_change',
  changed_material_codes: 'changed_material_codes', '变更物料': 'changed_material_codes',
  added_material_codes: 'added_material_codes', '新增物料': 'added_material_codes',
  attachments: 'attachments', '附件图纸': 'attachments', '附件': 'attachments',
  price_handling: 'price_handling', '价格处理': 'price_handling',
  cost_bearer: 'cost_bearer', '费用承担': 'cost_bearer',
};

function parseCsvLine(line) {
  const out = [];
  let cur = '';
  let inQuotes = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') { cur += '"'; i += 1; }
      else inQuotes = !inQuotes;
    } else if ((ch === ',' || ch === '\t') && !inQuotes) {
      out.push(cur.trim());
      cur = '';
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

export function parseImportedText(text) {
  const trimmed = (text || '').replace(/^\uFEFF/, '').trim();
  if (!trimmed) throw new Error('导入文件内容为空');
  if (trimmed.startsWith('{')) {
    return JSON.parse(trimmed);
  }
  const lines = trimmed.split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith('#'));
  if (!lines.length) throw new Error('未识别到有效行');
  const firstCols = parseCsvLine(lines[0]);
  const mappedFirst = firstCols.map((c) => CSV_FIELD_MAP[c.replace(/\s+/g, '')] || CSV_FIELD_MAP[c]);
  // Mode A: Header row + Data row
  if (lines.length >= 2 && mappedFirst.filter(Boolean).length >= 3) {
    const vals = parseCsvLine(lines[1]);
    const obj = {};
    mappedFirst.forEach((key, idx) => {
      if (key && vals[idx] !== undefined && vals[idx] !== '') obj[key] = vals[idx];
    });
    return obj;
  }
  // Mode B: 2-column Key,Value pairs
  const obj = {};
  for (const line of lines) {
    const [rawKey, ...rest] = parseCsvLine(line);
    const val = rest.join(', ').trim();
    const key = CSV_FIELD_MAP[(rawKey || '').replace(/\s+/g, '')] || CSV_FIELD_MAP[rawKey];
    if (key && val) obj[key] = val;
  }
  if (!Object.keys(obj).length) throw new Error('未匹配到标准 YL-RD4-001 字段，请使用标准模板');
  return obj;
}

export function fillFormWithImport(form, rawData) {
  const d = { ...rawData };
  const listFields = ['changed_material_codes', 'added_material_codes', 'attachments'];
  for (const lf of listFields) {
    if (Array.isArray(d[lf])) d[lf] = d[lf].map((x) => (typeof x === 'object' ? (x.name || x.title || x.file) : x)).join(', ');
  }
  const types = Array.isArray(d.change_types)
    ? d.change_types
    : String(d.change_types || '').split(/[,，、;；/|]/).map((s) => s.trim()).filter(Boolean);

  let count = 0;
  for (const [k, v] of Object.entries(d)) {
    if (v === undefined || v === null || k === 'change_types') continue;
    if (k === 'change_scenario') {
      const radio = form.querySelector(`input[name="change_scenario"][value="${v}"]`);
      if (radio) { radio.checked = true; count += 1; }
      continue;
    }
    const el = form.elements[k];
    if (el && 'value' in el) {
      el.value = String(v);
      el.classList.add('import-flash');
      setTimeout(() => el.classList.remove('import-flash'), 1200);
      count += 1;
    }
  }
  if (types.length) {
    form.querySelectorAll('input[name="change_types"]').forEach((cb) => {
      cb.checked = types.includes(cb.value);
    });
    count += 1;
  }
  form.parent_ecn_id?.dispatchEvent(new Event('change'));
  form.customer_name?.dispatchEvent(new Event('change'));
  return count;
}

function downloadCsvTemplate() {
  const headers = [
    '工厂', '客户名称', '客户编码', '产品品号', '客户料号', '变更原因', '紧急度', '变更场景',
    '关联父ECN', '原产品版本', '新产品版本', '切换条件', '切换条件值', '订单量', '变更类别',
    '变更前状况', '变更后状况', '变更物料', '新增物料', '附件图纸', '价格处理', '费用承担',
  ];
  const sample = [
    'CIXI-HQ', '三拓科技', 'CUST-SANTUO', 'KT0469', 'KT0469-ST-2026', '客户要求', 'URGENT', 'REPEAT_ORDER',
    'REAL-ECN-20261027-01', 'V2.0', 'V2.1', 'BY_ORDER', 'SO-20261128-88', '3000', '包装、标贴、物料',
    '沿用V2.0合格证，无REACH二维码', '返单升级V2.1：加印欧盟REACH环保批次二维码', '3304843, 3304911', 'LBL-REACH-QR01',
    'KT0469_V2.1_客户返单受控规范.pdf', '维持原价', '客户承担',
  ];
  const csv = `\uFEFF${headers.join(',')}\r\n${sample.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')}\r\n`;
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'YL-RD4-001_工程变更Excel导入模板.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 500);
}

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
    <div class="field"><label>关联父 ECN（若有历史 ECN 则选填）</label><select class="select" name="parent_ecn_id">${opts(parents.map((e) => [e.ecn_id, `${e.ecn_id} · ${e.product_code || ''} ${e.product_version}`]), v.parent_ecn_id, { empty: '无（首次从存量老品基线返单）' })}</select></div>
    <div class="field"><label>原产品版本（返单必填）</label><input class="input mono" name="base_product_version" value="${v.base_product_version || ''}" placeholder="如 V1.0（选择父 ECN 自动带出）"></div>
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
    body: html`
      <div class="import-bar mb12">
        <div class="row wrap between">
          <div class="row gap8">
            <span class="badge lg b-cyan">${icon('download')}结构化导入建单</span>
            <span class="small text-2">支持上传 <b>Excel (CSV/TSV) / ERP 导出表</b> 或一键载入标准变更样表，自动映射 YL-RD4-001 字段</span>
          </div>
          <div class="row wrap gap8">
            <label class="btn btn-sm" style="cursor:pointer">
              ${icon('file')}上传 Excel / CSV
              <input type="file" accept=".csv,.tsv,.txt,.json" data-import-file class="hidden">
            </label>
            <button type="button" class="btn btn-sm" data-import-preset="erp-repeat" title="从 ERP 导出表自动带出三拓 KT0469 返单变更">
              ${icon('sparkles')}导入 ERP 返单样表 (KT0469 V2.1)
            </button>
            <button type="button" class="btn btn-sm" data-import-preset="cust-pack" title="从客户变更通知表导入山泽纸箱防潮覆膜变更">
              ${icon('box')}导入客户包装变更表
            </button>
            <button type="button" class="btn btn-ghost btn-sm" data-import-tpl="download" title="下载标准 UTF-8 CSV 模板（Excel 直接打开）">
              ${icon('download')}下载 Excel 模板
            </button>
          </div>
        </div>
        <div class="import-status hidden mt8" data-import-msg></div>
      </div>
      <div class="callout info mb12">${icon('info')}<div>发起人 <b>${displayActor(state.role.actor)} · ${displayDept(state.role.dept)}</b>。各部门均可发起。涉客变更提交前须核对客户与料号，返单变更须关联父 ECN 与原产品版本。</div></div>
      ${ecnFormBody({}, { ecns: list, customers, isNew: true })}`,
    onMount: (form) => {
      wireParent(form, list);
      const msgBox = form.querySelector('[data-import-msg]');
      const showImportStatus = (sourceName, count, rawSnapshot) => {
        form._importEvidence = {
          import_source_file: sourceName,
          imported_at: new Date().toISOString(),
          raw_snapshot: rawSnapshot,
          header_raw: {
            customer_on_paper: rawSnapshot.customer_name || '',
            product_code_on_paper: rawSnapshot.product_code || '',
            customer_part_no_on_paper: rawSnapshot.customer_part_no || '',
            apply_date: rawSnapshot.apply_date || today(),
          },
        };
        if (!msgBox) return;
        msgBox.className = 'import-status mt8 callout success';
        msgBox.innerHTML = String(html`${icon('checkc')}<div>已从 <b>${sourceName}</b> 自动解析并映射 <b>${count}</b> 项 YL-RD4-001 结构化字段，<b>原表原始快照已留存备查</b>（人工核对确认后创建草稿）。</div>`);
      };
      form.querySelectorAll('[data-import-preset]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const preset = IMPORT_PRESETS[btn.dataset.importPreset];
          if (!preset) return;
          const count = fillFormWithImport(form, preset.data);
          showImportStatus(preset.source, count, preset.data);
          toast(`已导入 ${preset.source}（共填充 ${count} 项字段，原表已留存）`, 'success');
        });
      });
      form.querySelector('[data-import-tpl="download"]')?.addEventListener('click', () => {
        downloadCsvTemplate();
        toast('已下载 YL-RD4-001 工程变更 Excel 导入模板 (.csv)', 'info');
      });
      form.querySelector('[data-import-file]')?.addEventListener('change', async (ev) => {
        const file = ev.target.files?.[0];
        if (!file) return;
        try {
          const text = await file.text();
          const parsed = parseImportedText(text);
          const count = fillFormWithImport(form, parsed);
          showImportStatus(file.name, count, parsed);
          toast(`成功从 ${file.name} 导入 ${count} 项字段（原表快照已留存）`, 'success');
        } catch (err) {
          toast(`导入解析失败：${err.message || err}`, 'error');
        } finally {
          ev.target.value = '';
        }
      });
    },
    onSubmit: (data, form) => {
      const payload = normalizeForm(data);
      if (form?._importEvidence) {
        payload.source_pdf = form._importEvidence.import_source_file;
        payload.source_evidence = form._importEvidence;
      }
      return POST('/api/ecns', payload);
    },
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
