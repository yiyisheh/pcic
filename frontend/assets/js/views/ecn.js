// YL-RD4-001 结构化数字变更单详情：表头/库存/七方会签/核准发布/执行签收/审计时间轴（AI、规则、供应链见子模块）
import { GET, POST, PUT, PATCH, ecnUrl, enc, listEcns } from '../api.js';
import { state, isRole } from '../state.js';
import {
  STATES, SCENARIOS, SWITCH_TYPES, URGENCY, FACTORIES, INVENTORY_GROUPS, REVIEW_DEPTS, REVIEW_DETAIL_FIELDS,
  DETAIL_LABELS, DECISIONS, RELEASE_DOCS, DISPOSITION_METHODS, SIGNOFF_DEPT, AUDIT_ACTIONS, REVIEWERS,
  displayActor, displayDept,
} from '../constants.js';
import {
  html, raw, icon, mount, delegate, act, toast, openModal, opts, errorBox, empty, fmtTime, fmtDate, fmtNum,
  fmtPct, display, toIso, toLocalInput, isNum, readForm,
} from '../ui.js';
import {
  statusBadge, stepper, identity, triggerLabel, inventoryItems, fieldLabel, diffTable, gatesView, ruleChips, todosFor, meter,
  STOCK_STATES, returnRecipient, clockView,
} from '../components.js';
import { openEditModal } from './create.js';

const TABS = [
  ['form', '变更单 & 四方库存', 'file'],
  ['review', '七方会签 & 核准发布', 'users'],
  ['ai', 'AI 评估 Copilot', 'sparkles'],
  ['rules', '三条开放规则', 'shield'],
  ['exec', '签收 · 处置 · 异常', 'check'],
  ['supply', '齐套 & 排产联动', 'truck'],
  ['audit', '审计时间轴', 'history'],
];
const EVALUATING = ['INVENTORY_AND_EVALUATION', 'PENDING_FINAL_APPROVAL'];
const EXECUTING = ['ECN_RELEASED_SIGNING', 'QUALITY_TRACKING'];
const RV_STATUS = {
  PENDING: ['待审', 'amber', 'clock'], APPROVED: ['已同意', 'green', 'checkc'], REJECTED: ['一票否决', 'red', 'xcircle'],
  EXPIRED: ['已过期 EXPIRED', 'orange', 'history'], WAIVED: ['免审', 'slate', 'lock'],
};
const DISPOSITION_STATES = {
  PENDING: '待处置', ISOLATED: '已隔离，未完成处置',
  PARTIAL_DISPOSED: '部分处置', DISPOSED_COMPLETED: '已完成',
};

export async function render(root, params, ctx) {
  const id = params.id;
  let tab = TABS.some(([k]) => k === params.tab) ? params.tab : 'form';
  let ecn = null;
  let closure = null;
  let clock = null;

  async function load(silent = false) {
    if (!silent) mount(root, html`<div class="skeleton" style="height:140px"></div><div class="skeleton mt12" style="height:400px"></div>`);
    try {
      [ecn, closure, clock] = await Promise.all([
        GET(ecnUrl(id), { desens: true }),
        GET(ecnUrl(id, '/closure'), { desens: true }).catch(() => null),
        GET(ecnUrl(id, '/sla')).catch(() => null),
      ]);
    } catch (error) {
      mount(root, html`${errorBox(error)}<div class="mt12"><a href="#/">${icon('chevl')} 返回工作台</a></div>`);
      return;
    }
    draw();
  }

  const reload = async (msg) => {
    if (msg) toast(msg, 'success');
    await load(true);
    ctx.refreshNav();
  };
  /** Raw (non-desensitized) copy for prefilling editors so masked values are never written back. */
  const rawEcn = () => GET(ecnUrl(id));

  function header() {
    const ident = identity(ecn);
    const todos = todosFor(ecn);
    return html`
    <div class="page-h">
      <div>
        <div class="row wrap"><h1 class="mono">${ecn.ecn_id}</h1>${statusBadge(ecn.status, true)}
          <span class="badge lg b-outline">单据版本 ${ecn.version}</span>
          ${ecn.urgency === 'URGENT' ? html`<span class="badge lg b-red">${icon('zap')}紧急 4h SLA</span>` : html`<span class="badge lg b-slate">常规 24h SLA</span>`}
          ${ecn.source_pdf ? html`<span class="badge lg b-violet" title="${ecn.source_pdf}">${icon('file')}真实 PDF 导入</span>` : ''}</div>
        ${ecn.is_demo ? html`<span class="badge b-amber">中评模拟单</span>` : ''}
        <div class="sub">${ident.customer_name || '客户待识别'} · <span class="mono">${ident.product_code || '品号待识别'}</span>
          · ${SCENARIOS[ecn.change_scenario]} · ${FACTORIES[ecn.factory_id] || ecn.factory_id} · 申请 ${fmtDate(ecn.apply_date)}
          ${todos.length ? html` · <span class="c-accent">${icon('bell')} 您有待办：${todos.map((t) => t.kind).join('、')}</span>` : ''}</div>
        ${ecn.returned_to_actor ? html`<div class="mt8 c-red">${returnRecipient(ecn)}</div>` : ''}
      </div>
      <div class="actions">
        <button class="btn" data-act="print-form" title="生成标准《YL-RD4-001 工程变更申请/通知单》电子签章归档单（可打印/存 PDF）">${icon('stamp')}YL-RD4-001 电子签章单</button>
        ${xlsxExportLink(ecn)}
        <a class="btn" href="/api/ecns/${enc(ecn.ecn_id)}/export" download="${ecn.ecn_id}.json" title="导出对外脱敏 JSON">${icon('download')}脱敏导出</a>
        ${ecn.status === 'DRAFT' ? html`<button class="btn" data-act="edit">${icon('edit')}编辑表头</button>
          <button class="btn btn-primary" data-act="submit">${icon('send')}提交评估</button>` : ''}
        ${ecn.status === 'REJECTED_RETURNED' ? html`<button class="btn btn-warn" data-tab="rules">${icon('refresh')}修订重提</button>` : ''}
        <button class="btn btn-ghost" data-act="reload" title="刷新">${icon('refresh')}</button>
      </div>
    </div>
    <div class="card mb12"><div class="card-b">${stepper(ecn.status)}</div></div>
    <div class="tabs">${TABS.map(([key, label, ico]) => html`<a href="#/ecn/${enc(id)}/${key}" data-tab="${key}" class="${tab === key ? 'active' : ''}">${icon(ico)}${label}${tabCount(key)}</a>`)}</div>`;
  }

  function tabCount(key) {
    let n = 0;
    if (key === 'review') n = Object.values(ecn.feasibility_reviews || {}).filter((r) => r.required && r.approved == null).length;
    if (key === 'ai') n = Object.keys(ecn.ai_assessments || {}).length;
    if (key === 'exec') n = Object.values(ecn.issues || {}).filter((i) => i.status !== 'RESOLVED').length;
    if (key === 'rules') n = (ecn.sla_events || []).length;
    return n ? html`<span class="count">${n}</span>` : '';
  }

  async function draw() {
    if (!ctx.isCurrent()) return;
    ctx.setCrumb(`变更单 ${ecn.ecn_id}`);
    mount(root, html`${header()}<div id="tab-body"></div>`);
    const body = root.querySelector('#tab-body');
    const tctx = { ecn, closure, clock, reload, rawEcn, ctx, root: body };
    try {
      if (tab === 'form') renderForm(body, tctx);
      else if (tab === 'review') renderReview(body, tctx);
      else if (tab === 'exec') renderExec(body, tctx);
      else if (tab === 'audit') await renderAudit(body, tctx);
      else if (tab === 'ai') (await import('./ecn-ai.js')).render(body, tctx);
      else if (tab === 'rules') (await import('./ecn-rules.js')).render(body, tctx);
      else if (tab === 'supply') await (await import('./supply.js')).renderEcnSupply(body, tctx);
    } catch (error) {
      mount(body, errorBox(error));
    }
  }

  delegate(root, 'click', '[data-tab]', (event, el) => {
    event.preventDefault();
    tab = el.dataset.tab;
    history.replaceState(null, '', `#/ecn/${enc(id)}/${tab}`);
    draw();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
  delegate(root, 'click', '[data-act="reload"]', () => load());
  delegate(root, 'click', '[data-act="print-form"]', () => openOfficialFormModal(ecn));
  delegate(root, 'click', '[data-act="edit"]', async () => {
    const result = await openEditModal(await rawEcn(), state.cache.navEcns || await listEcns());
    if (result) reload('草稿表头已保存（FIELDS_UPDATED 已留痕）');
  });
  delegate(root, 'click', '[data-act="submit"]', async (e, btn) => {
    const result = await act(btn, () => POST(ecnUrl(id, '/submit')));
    if (result) reload(`已提交：${STATES[result.status]?.label || result.status}`);
  });

  await load();
}

/* =====================================================================
   Tab 1 · 变更单表头 + 变更前后对比 + 四方库存
   ===================================================================== */
function renderForm(root, { ecn, reload, rawEcn }) {
  const val = ecn.ai_assessments?.validation?.recommendation;
  const inferred = { ...(ecn.source_evidence?.ai_inferred_header || {}), ...(val?.header_candidates || {}) };
  const formNoMissing = ecn.source_evidence && Object.keys(ecn.source_evidence).length && !ecn.source_evidence.form_no_on_paper;
  const pf = (label, value, { key, span = '', mono = false, missing } = {}) => {
    const isMissing = missing ?? (key && (value === null || value === undefined || value === ''));
    return html`<div class="pf ${span} ${isMissing ? 'missing' : ''}"><div class="pf-k">${label}${isMissing ? html` <span class="badge b-red">原单留空</span>` : ''}</div>
      <div class="pf-v ${mono ? 'mono' : ''}">${display(value)}</div>
      ${isMissing && key && inferred[key] ? html`<span class="tiny dim">${icon('info')}AI 识别参考（待人工核对）：${inferred[key]}</span>` : ''}</div>`;
  };
  const srcEv = ecn.source_evidence || {};
  const hasRawSource = Boolean(ecn.source_pdf || Object.keys(srcEv).length);
  const editableInv = ecn.status === 'DRAFT' || (EVALUATING.includes(ecn.status) && !ecn.final_approval?.approved_at);
  const items = inventoryItems(ecn);
  mount(root, html`
  <div class="grid g-main">
    <div class="col gap12">
      <div class="paper">
        <div class="paper-h"><span class="title">工程变更申请(ECR) / 通知(ECN)</span><span class="chip">YL-RD4-001</span>
          <span class="ml-auto small dim">${ecn.source_pdf ? html`${icon('file')} ${ecn.source_pdf}` : '系统创建'}</span></div>
        <div class="paper-grid">
          ${pf('表单编号', ecn.form_code, { mono: true, missing: !!formNoMissing })}
          ${pf('单据版本', ecn.version, { mono: true })}
          ${pf('工厂', FACTORIES[ecn.factory_id] || ecn.factory_id)}
          ${pf('申请日期', fmtDate(ecn.apply_date), { mono: true })}
          ${pf('发起部门', displayDept(ecn.initiator_department))}
          ${pf('发起人', displayActor(ecn.initiator_actor))}
          ${pf('客户', ecn.customer_name, { key: 'customer_name', span: 'span2' })}
          ${pf('产品品号', ecn.product_code, { key: 'product_code', mono: true })}
          ${pf('客户料号', ecn.customer_part_no, { key: 'customer_part_no', mono: true })}
          ${pf('变更场景', SCENARIOS[ecn.change_scenario])}
          ${pf('关联父 ECN', ecn.parent_ecn_id, { mono: true })}
          ${pf('产品版本', ecn.product_version ? `${ecn.base_product_version || '—'} → ${ecn.product_version}` : null, { mono: true })}
          ${pf('切换条件', ecn.switch_condition_type ? `${SWITCH_TYPES[ecn.switch_condition_type]}：${ecn.switch_condition_value || '—'}` : null)}
          ${pf('变更原因', triggerLabel(ecn.change_trigger))}
          ${pf('变更类别', ecn.change_types)}
          ${pf('紧急度', URGENCY[ecn.urgency])}
          ${pf('订单量', ecn.order_qty == null ? '按 MES 工单汇总' : fmtNum(ecn.order_qty))}
          ${pf('价格处理', ecn.price_handling)}
          ${pf('费用承担', ecn.cost_bearer)}
          ${pf('变更物料', ecn.changed_material_codes, { mono: true })}
          ${pf('新增物料', ecn.added_material_codes, { mono: true })}
        </div>
      </div>
      <div class="card"><div class="card-h"><h3>${icon('diff')}变更前后对比</h3><span class="sub">变更原因：${triggerLabel(ecn.change_trigger)}</span></div>
        <div class="card-b"><div class="compare">
          <div class="side before"><h4>变更前状况</h4><div class="pre">${ecn.before_change || '—'}</div></div>
          <div class="arrow">${icon('arrow')}</div>
          <div class="side after"><h4>变更后状况</h4><div class="pre">${ecn.after_change || '—'}</div></div>
        </div>
        ${(ecn.source_evidence?.change_description?.handwritten_annotations || []).length ? html`<div class="callout info mt12">${icon('edit')}<div><b>手写批注识别：</b>${ecn.source_evidence.change_description.handwritten_annotations.join('；')}</div></div>` : ''}
        <div class="section-title mt12">${icon('link')}附件图纸 (${(ecn.attachments || []).length})</div>
        ${(ecn.attachments || []).length ? html`<div class="table-wrap"><table class="tbl compact"><thead><tr><th>页码</th><th>附件</th></tr></thead><tbody>
          ${ecn.attachments.map((a, i) => html`<tr><td class="mono">${a.page ?? i + 1}</td><td>${a.title || a.name || a.file || JSON.stringify(a)}</td></tr>`)}</tbody></table></div>` : html`<div class="dim small">无附件</div>`}
        </div></div>
      ${hasRawSource ? html`<div class="card">
        <div class="card-h"><h3>${icon('file')}原单原始数据留存 vs AI 提取参考对照（人工确认基线）</h3>
          <span class="sub">左侧为纸质/Excel 原单原始记录（不可篡改），右侧为 AI 辅助提取参考，最终值以人工核对确认为准</span></div>
        <div class="card-b">
          <div class="table-wrap"><table class="tbl compact">
            <thead><tr><th>核对维度</th><th>纸质/Excel 原单原始值（source_evidence）</th><th>AI 辅助提取/总结参考（仅供参考）</th><th>当前系统生效值（人工确认）</th></tr></thead>
            <tbody>
              <tr><td><b>来源单据</b></td><td class="mono">${ecn.source_pdf || srcEv.import_source_file || '系统内建单'}</td><td class="small dim">${inferred.inference_explanation || '结构化字段映射'}</td><td><span class="badge b-green">原单已留存</span></td></tr>
              <tr><td><b>表单编号</b></td><td class="mono">${srcEv.form_no_on_paper === '' ? html`<span class="badge b-red">原单留空</span>` : display(srcEv.form_no_on_paper || ecn.form_code)}</td><td class="mono">YL-RD4-001</td><td class="mono"><b>${ecn.form_code}</b></td></tr>
              <tr><td><b>客户名称</b></td><td>${srcEv.header_raw?.customer_on_paper ? srcEv.header_raw.customer_on_paper : html`<span class="badge b-red">原单表头留空</span>`}</td><td class="small">${inferred.customer_name || '—'}</td><td><b>${ecn.customer_name || html`<span class="c-amber">待人工核对录入</span>`}</b></td></tr>
              <tr><td><b>产品品号</b></td><td class="mono">${srcEv.header_raw?.product_code_on_paper ? srcEv.header_raw.product_code_on_paper : html`<span class="badge b-red">原单表头留空</span>`}</td><td class="mono">${inferred.product_code || '—'}</td><td class="mono"><b>${ecn.product_code || html`<span class="c-amber">待人工核对录入</span>`}</b></td></tr>
              <tr><td><b>客户料号</b></td><td class="mono">${srcEv.header_raw?.customer_part_no_on_paper ? srcEv.header_raw.customer_part_no_on_paper : html`<span class="badge b-red">原单表头留空</span>`}</td><td class="mono">${inferred.customer_part_no || '—'}</td><td class="mono"><b>${ecn.customer_part_no || html`<span class="c-amber">待人工核对录入</span>`}</b></td></tr>
              <tr><td><b>原单负责人批示</b></td><td>${srcEv.final_approval ? `${srcEv.final_approval.decision}（${srcEv.final_approval.execution_mode || ''}）` : '—'}</td><td class="small dim">历史纸质批示仅作存档，系统内须待七方会签通过后由变更总负责人重新核准</td><td><b>${ecn.final_approval?.approved_at ? ecn.final_approval.decision : '待系统内正式核准'}</b></td></tr>
            </tbody>
          </table></div>
          <details class="snap mt8"><summary class="small">查看完整原单原始 JSON 快照（source_evidence）</summary><pre class="pre small mt8">${JSON.stringify(srcEv, null, 2)}</pre></details>
        </div>
      </div>` : ''}
    </div>
    <div class="col gap12">
      <div class="card">
        <div class="card-h"><h3>${icon('database')}四方库存查询</h3><span class="sub">成品·半成品·材料(仓库)·材料(采购)</span>
          <span class="tools">${editableInv ? html`<button class="btn btn-sm" data-act="inv-edit">${icon('edit')}在线编辑</button>` : html`<span class="badge b-slate">${icon('lock')}已锁定</span>`}</span></div>
        <form class="card-b col gap12" id="inv-form">
          ${INVENTORY_GROUPS.map((g) => html`<div class="inv-card">
            <div class="inv-h"><span class="inv-ico">${icon(g.icon)}</span><div><b>${g.title}</b><div class="tiny dim">责任：${g.owner}</div></div></div>
            ${g.fields.map(([field, label, type]) => {
              const value = ecn.inventory_query?.[g.key]?.[field];
              const nz = type === 'number' && Number(value) > 0;
              const status = ecn.inventory_query?.[g.key]?.quantity_states?.[field];
              return html`<div class="inv-row"><span class="dim">${label}</span>
                <span class="v ${nz ? 'nz' : ''}" data-view>${type === 'number' ? fmtNum(value) : (field === 'pic_name' ? displayActor(value) : display(value))}
                  ${STOCK_STATES[status] ? html` <span class="badge ${status === 'PENDING_CHECK' ? 'b-amber' : 'b-slate'}">${STOCK_STATES[status]}</span>` : ''}</span>
                <input class="input hidden" data-edit name="${g.key}.${field}" ${raw(type === 'number' ? 'type="number" min="0"' : '')} value="${value ?? ''}" style="${raw(type === 'number' ? '' : 'width:180px;text-align:left')}"></div>`;
            })}</div>`)}
          <div class="row hidden" data-edit-bar><span class="small dim grow">${ecn.status === 'DRAFT' ? '草稿阶段保存为表单字段 (PATCH)' : 'PUT /inventory：更新后自动重算路由与处置清单'}</span>
            <button type="button" class="btn btn-ghost btn-sm" data-act="inv-cancel">取消</button>
            <button type="submit" class="btn btn-primary btn-sm">${icon('check')}保存库存</button></div>
        </form>
        <div class="card-f small">${icon('alert')}<span>非零存量 <b class="c-amber">${items.length}</b> 项${items.length ? `：${items.map(([k, q]) => `${fieldLabel(k)} ${q}`).join('；')}` : ''}，发布后须 100% 明确处置</span></div>
      </div>
      ${ecn.feasibility_reviews?.['业务部']?.details?.ai_warning ? html`<div class="callout warn">${icon('sparkles')}<div><b>纸质单 AI 预警：</b>${ecn.feasibility_reviews['业务部'].details.ai_warning}</div></div>` : ''}
    </div>
  </div>`);

  const form = root.querySelector('#inv-form');
  const toggle = (on) => {
    form.querySelectorAll('[data-view]').forEach((el) => el.classList.toggle('hidden', on));
    form.querySelectorAll('[data-edit],[data-edit-bar]').forEach((el) => el.classList.toggle('hidden', !on));
  };
  delegate(root, 'click', '[data-act="inv-edit"]', async () => {
    if (state.desensitize) {
      const fresh = await rawEcn();
      form.querySelectorAll('[data-edit]').forEach((input) => {
        const [g, f] = input.name.split('.');
        input.value = fresh.inventory_query?.[g]?.[f] ?? '';
      });
    }
    toggle(true);
  });
  delegate(root, 'click', '[data-act="inv-cancel"]', () => toggle(false));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const inventory = {};
    for (const g of INVENTORY_GROUPS) {
      inventory[g.key] = {};
      for (const [field, , type] of g.fields) {
        const v = form.elements[`${g.key}.${field}`].value.trim();
        inventory[g.key][field] = v === '' ? null : type === 'number' ? Number(v) : v;
      }
    }
    const btn = form.querySelector('button[type=submit]');
    const ok = await act(btn, () => (ecn.status === 'DRAFT'
      ? PATCH(ecnUrl(ecn.ecn_id), { inventory_query: inventory })
      : PUT(ecnUrl(ecn.ecn_id, '/inventory'), inventory)));
    if (ok) reload('四方库存已保存（INVENTORY_UPDATED 已留痕）');
  });
}

/* =====================================================================
   Tab 2 · 七方会签矩阵 + 副总核准 + 发布 + 生效
   ===================================================================== */
function detailSummary(details = {}) {
  const rows = Object.entries(details).filter(([k, v]) => v !== null && v !== undefined && v !== '' && k !== 'ai_warning' && !['original_price', 'current_price'].includes(k));
  if (!rows.length) return html`<span class="mute">—</span>`;
  return html`<div class="chips">${rows.map(([k, v]) => html`<span class="chip" title="${k}">${DETAIL_LABELS[k] || k}：${display(v)}</span>`)}</div>`;
}

function priceCell(details = {}) {
  const { original_price: o, current_price: c } = details;
  if (o === undefined && c === undefined) return html`<span class="mute">—</span>`;
  if (!isNum(o) || !isNum(c)) return html`<span class="price-delta">${display(o)} → ${display(c)}</span>`;
  const d = c - o;
  const pct = o ? (100 * d) / o : null;
  return html`<span class="price-delta">¥${o.toFixed(2)} → <b>¥${c.toFixed(2)}</b><br><span class="${d > 0 ? 'c-red' : d < 0 ? 'c-green' : 'dim'}">${d >= 0 ? '+' : ''}${d.toFixed(2)}${pct !== null ? ` (${fmtPct(pct, 2, true)})` : ' (新增)'}</span></span>`;
}

function activeDelegation(ecn, task) {
  const now = Date.now();
  return [...(ecn.delegations || [])].reverse().find((d) => d.task === task && d.version === ecn.version
    && new Date(d.effective_from).getTime() <= now && now < new Date(d.effective_until).getTime());
}

function renderReview(root, { ecn, clock, reload, rawEcn }) {
  const evaluating = EVALUATING.includes(ecn.status);
  const reviews = ecn.feasibility_reviews || {};
  const depts = [...REVIEW_DEPTS, ...Object.keys(reviews).filter((d) => !REVIEW_DEPTS.includes(d))];
  const routing = ecn.ai_assessments?.routing?.recommendation;
  const required = depts.filter((d) => reviews[d]?.required);
  const approved = required.filter((d) => reviews[d]?.approved === true).length;
  const predecessors = required.filter((d) => !['财务部', '财务总监'].includes(d));
  const readyCount = predecessors.filter((d) => reviews[d].status === 'APPROVED').length;
  const financeLocked = readyCount !== predecessors.length;
  const fa = ecn.final_approval || {};
  const rel = ecn.ecn_release || {};
  const paperFa = ecn.source_evidence?.final_approval;
  mount(root, html`
  <div class="card mb12">
    <div class="card-h"><h3>${icon('users')}七方可行性审核 · 一票否决会签矩阵</h3><span class="sub">YL-SL3-001 §5.3 · 必审部门全部同意后送变更总负责人核准；任一必审否决即退回</span>
      <span class="tools"><span class="badge lg ${approved === required.length ? 'b-green' : 'b-amber'}">${approved}/${required.length} 已同意</span></span></div>
    ${routing ? html`<div class="filter-bar"><span class="small dim">AI 路由阶段：</span><div class="flow">${(routing.stages || []).map((s, i) => html`${i ? html`<span class="arrow">${icon('arrow')}</span>` : ''}
      <div class="stage"><div class="st-mode">${s.mode === 'PARALLEL' ? '并行会签' : '串行'}</div><b>${s.departments.map(displayDept).join(' · ')}</b></div>`)}</div></div>` : ''}
    <div class="card-b flush table-wrap"><table class="tbl">
      <thead><tr><th>部门</th><th>必审</th><th>状态</th><th>会签人 / 时间</th><th>意见</th><th>评估明细</th><th>原价 → 现价</th><th class="right">操作</th></tr></thead>
      <tbody>${depts.map((d) => {
        const r = reviews[d] || {};
        const st = r.required === false ? 'WAIVED' : r.status || 'PENDING';
        const [label, color, ico] = RV_STATUS[st] || RV_STATUS.PENDING;
        const deleg = activeDelegation(ecn, d);
        const mine = state.role.dept === d;
        const canAct = evaluating && mine && (r.required || !fa.approved_at) && !(fa.approved_at && !r.required);
        return html`<tr class="${st === 'REJECTED' ? 'row-danger' : st === 'EXPIRED' ? 'row-warn' : ''}">
          <td><div class="matrix-dept"><span class="md-ico">${displayDept(d).slice(0, 1)}</span><div><b>${displayDept(d)}</b><div class="tiny dim">${REVIEWERS[d] || ''}</div></div></div></td>
          <td>${r.required ? html`<span class="badge b-cyan">必审</span>` : html`<span class="badge b-slate">可免</span>`}
            ${d === '财务部' ? html`<div class="tiny mt8"><span class="badge ${financeLocked ? 'b-amber' : 'b-green'}">末位核算节点</span>
              <div>需前序必审部门全部通过后解锁</div><b>前序 ${readyCount}/${predecessors.length} 已完成</b></div>` : ''}
            ${routing?.departments?.[d]?.rule_references?.some((x) => x.includes('B/0')) && r.required ? html`<div class="tiny c-violet mt8" title="${routing.departments[d].explanation}">B/0 强制</div>` : ''}</td>
          <td><span class="rv-status c-${color}">${icon(ico)}${label}</span>${deleg ? html`<div class="tiny c-amber">代办：${displayActor(deleg.delegate_to)}</div>` : ''}</td>
          <td>${displayActor(r.reviewer)}<div class="tiny mute mono">${fmtTime(r.reviewed_at)}</div></td>
          <td class="small" style="max-width:200px">${r.opinion || html`<span class="mute">—</span>`}</td>
          <td style="max-width:320px">${detailSummary(r.details)}</td>
          <td>${priceCell(r.details)}</td>
          <td class="right">${canAct ? html`<button class="btn btn-sm btn-primary" data-review="${d}">${icon('edit')}${d === '财务部' && financeLocked ? '仅可否决' : '会签'}</button>` : mine && !evaluating ? html`<span class="tiny mute">非评估阶段</span>` : ''}</td></tr>`;
      })}</tbody></table></div>
    ${(ecn.review_history || []).length ? html`<div class="card-f col" style="align-items:stretch"><div class="section-title">${icon('history')}会签历史（含重新核算）</div>
      <div class="review-log">${ecn.review_history.map((h) => html`<div class="rl"><span class="badge b-orange">${h.status}</span><b>${displayDept(h.department)}</b>
        <span class="dim">版本 ${h.version}</span><span>原会签人：${displayActor(h.previous_review?.reviewer)}</span><span class="dim">${h.reason || h.previous_review?.opinion || ''}</span>
        <span class="ml-auto mono tiny mute">${fmtTime(h.previous_review?.reviewed_at)}</span></div>`)}</div></div>` : ''}
  </div>

  <div class="grid g3">
    <div class="card ${ecn.status === 'PENDING_FINAL_APPROVAL' && !fa.approved_at ? 'glow' : ''}">
      <div class="card-h"><h3>${icon('stamp')}变更总负责人最终核准</h3><span class="tools">${fa.decision ? html`<span class="badge ${fa.decision === '同意变更' ? 'b-green' : 'b-red'}">${fa.decision}</span>` : html`<span class="badge b-slate">未核准</span>`}</span></div>
      <div class="card-b"><dl class="kv">
        <dt>决定</dt><dd>${fa.decision || '—'}</dd><dt>执行方式</dt><dd>${fa.execution_mode || '—'}</dd>
        <dt>公司承担费用</dt><dd>${display(fa.cost_borne_by_company)}</dd><dt>核准人</dt><dd>${displayActor(fa.approver)}</dd>
        <dt>送审时间</dt><dd class="mono">${fmtTime(fa.assigned_at)}</dd><dt>核准时间</dt><dd class="mono">${fmtTime(fa.approved_at)}</dd>
        <dt>切换条件</dt><dd>${ecn.switch_condition_type ? `${SWITCH_TYPES[ecn.switch_condition_type]} ${ecn.switch_condition_value || ''}` : html`<span class="c-amber">核准前需明确</span>`}</dd>
        <dt>计划生效</dt><dd class="mono">${fmtTime(fa.effective_at)}</dd></dl>
        ${paperFa ? html`<div class="callout mt12 small">${icon('file')}<div>纸质原单记录：${paperFa.decision} · ${paperFa.execution_mode || ''} · 费用${paperFa.cost_borne_by_company ? '公司承担' : '公司不承担'}（需系统内重新核准）</div></div>` : ''}
      </div>
      <div class="card-f">${ecn.status === 'PENDING_FINAL_APPROVAL' && !fa.approved_at
        ? (isRole('副总经理') ? html`<button class="btn btn-primary grow" data-act="final">${icon('stamp')}最终核准</button>` : html`<span class="small dim">${icon('lock')} 需切换为「变更总负责人-小方」</span>`)
        : html`<span class="small dim">${fa.approved_at ? '已核准' : '待必审部门全部同意后开放'}</span>`}</div>
    </div>

    <div class="card">
      <div class="card-h"><h3>${icon('send')}ECN 正式发行</h3><span class="tools">${rel.released_at ? html`<span class="badge b-green">已发行</span>` : html`<span class="badge b-slate">未发行</span>`}</span></div>
      <div class="card-b"><dl class="kv">
        <dt>修订文件</dt><dd>${(rel.documents_to_change || []).length ? html`<span class="chips">${rel.documents_to_change.map((d) => html`<span class="chip">${d}</span>`)}</span>` : '—'}</dd>
        <dt>执行规则</dt><dd>${display(rel.execution_rules)}</dd>
        <dt>核准图稿</dt><dd>${rel.approved_drawing_version || ecn.product_version || ecn.version}</dd>
        <dt>开发部核准</dt><dd>${displayActor(rel.dev_dept_approver)}</dd><dt>审核</dt><dd>${displayActor(rel.dev_dept_reviewer)}</dd>
        <dt>经办</dt><dd>${displayActor(rel.dev_dept_operator)}</dd><dt>发行时间</dt><dd class="mono">${fmtTime(rel.released_at)}</dd>
        <dt>通知部门</dt><dd>${display(ecn.required_signoffs)}</dd></dl></div>
      <div class="card-f">${ecn.status === 'PENDING_FINAL_APPROVAL' && fa.approved_at
        ? (isRole('开发部', '工程部') ? html`<button class="btn btn-success grow" data-act="release">${icon('send')}正式发布 ECN</button>` : html`<span class="small dim">${icon('lock')} 需切换为开发部 / 工程部</span>`)
        : html`<span class="small dim">${rel.released_at ? '已通知执行部门签收' : '总负责人核准后开放'}</span>`}</div>
    </div>

    <div class="card">
      <div class="card-h"><h3>${icon('zap')}实际生效登记</h3><span class="tools">${fa.actual_effective_at ? html`<span class="badge b-green">已生效</span>` : html`<span class="badge b-slate">未生效</span>`}</span></div>
      <div class="card-b"><dl class="kv"><dt>切换条件</dt><dd>${ecn.switch_condition_type ? `${SWITCH_TYPES[ecn.switch_condition_type]}：${ecn.switch_condition_value || '—'}` : '—'}</dd>
        <dt>条件触发</dt><dd class="mono">${fmtTime(clock?.switch_triggered_at)}</dd>
        <dt>实际生效</dt><dd class="mono">${fmtTime(fa.actual_effective_at)}</dd></dl>
        ${clock?.old_stock_switch_plan?.length ? html`<div class="tiny dim mt8">${clock.old_stock_switch_plan.map((step) => step.decision).join(' → ')}</div>` : ''}
        <div class="callout info mt12 small">${icon('info')}<div>按订单/批次切换需输入达成的订单号/批次号；按时间切换以实际日期 ≥ 切换日为准。</div></div></div>
      <div class="card-f">${EXECUTING.includes(ecn.status) && !fa.actual_effective_at
        ? (isRole('工程部', '计划部', '品质部', '副总经理') ? html`
          ${!clock?.switch_triggered_at ? html`<button class="btn" data-act="trigger">登记条件触发</button>` : ''}
          <button class="btn btn-primary grow" data-act="effective">${icon('zap')}登记生效</button>` : html`<span class="small dim">${icon('lock')} 工程/计划/品质/总负责人可登记</span>`)
        : html`<span class="small dim">${fa.actual_effective_at ? '已登记' : '发行后开放'}</span>`}</div>
    </div>
  </div>`);

  delegate(root, 'click', '[data-review]', async (e, btn) => {
    const dept = btn.dataset.review;
    const fresh = state.desensitize ? await rawEcn() : ecn;
    const r = fresh.feasibility_reviews?.[dept] || {};
    const fields = REVIEW_DETAIL_FIELDS[dept] || [];
    const locked = dept === '财务部' && financeLocked;
    const done = await openModal({
      title: `${dept} 可行性会签 · ${ecn.ecn_id}`, icon: 'users', submitText: '提交会签',
      body: html`
        <div class="radio-cards mb12">
          <label class="radio-card success"><input type="radio" name="approved" value="true" ${raw(locked ? 'disabled' : r.approved !== false ? 'checked' : '')}><span><b class="c-green">同意</b><small>${locked ? '前序必审尚未完成' : '本部门评估可满足'}</small></span></label>
          <label class="radio-card danger"><input type="radio" name="approved" value="false" ${raw(locked || r.approved === false ? 'checked' : '')}><span><b class="c-red">一票否决（不同意）</b><small>必审部门否决将整单退回</small></span></label>
        </div>
        <div class="form-grid">${fields.map((f) => {
          const v = r.details?.[f.key];
          let input;
          if (f.type === 'select') input = html`<select class="select" name="d.${f.key}">${opts(f.options, v, { empty: '—' })}</select>`;
          else if (f.type === 'bool') input = html`<select class="select" name="d.${f.key}" data-type="bool">${opts([['true', '是'], ['false', '否']], v == null ? '' : String(v), { empty: '—' })}</select>`;
          else if (f.type === 'number') input = html`<input class="input" type="number" step="0.01" min="0" name="d.${f.key}" value="${v ?? ''}">`;
          else input = html`<input class="input" name="d.${f.key}" value="${v ?? ''}">`;
          return html`<div class="field"><label>${f.label}</label>${input}</div>`;
        })}
        <div class="field full"><label>会签意见</label><textarea class="textarea" name="opinion" placeholder="否决时请写明原因">${r.opinion || ''}</textarea></div></div>
        ${dept === '采购部' ? html`<div class="callout warn mt12 small">${icon('dollar')}<div>修改原价/现价会触发成本重算，已同意的财务部/财务总监会签将自动 <b>EXPIRED</b> 并需重新会签。</div></div>` : ''}
        ${dept === '业务部' ? html`<div class="callout info mt12 small">${icon('info')}<div>价格处理 / 费用承担会同步回写表头商务字段。</div></div>` : ''}`,
      onSubmit: (data) => {
        const details = {};
        for (const [k, v] of Object.entries(data)) if (k.startsWith('d.') && v !== null) details[k.slice(2)] = v;
        const approvedFlag = data.approved !== 'false';
        if (!approvedFlag && !data.opinion) throw new Error('一票否决须填写否决意见');
        return POST(ecnUrl(ecn.ecn_id, `/reviews/${enc(dept)}`), { approved: approvedFlag, opinion: data.opinion, details });
      },
    });
    if (done) reload(`${dept}会签已提交 · 当前状态：${STATES[done.status]?.label || done.status}`);
  });

  delegate(root, 'click', '[data-act="final"]', async () => {
    const fresh = state.desensitize ? await rawEcn() : ecn;
    const paper = fresh.source_evidence?.final_approval || {};
    const done = await openModal({
      title: '变更总负责人最终核准', icon: 'stamp', submitText: '签署核准',
      body: html`<div class="radio-cards mb12" style="grid-template-columns:repeat(3,1fr)">${DECISIONS.map((d, i) => html`
          <label class="radio-card ${i === 1 ? 'danger' : i === 0 ? 'success' : ''}"><input type="radio" name="decision" value="${d}" ${raw(i === 0 ? 'checked' : '')}><span><b>${d}</b>
          <small>${i === 0 ? '进入 ECN 发行' : i === 1 ? '退回发起人修订' : '暂缓，等待客户确认'}</small></span></label>`)}</div>
        <div class="form-grid">
          <div class="field"><label>执行方式</label><input class="input" name="execution_mode" value="${fresh.final_approval?.execution_mode || paper.execution_mode || '按客户要求变更'}"></div>
          <div class="field"><label>费用由公司承担</label><select class="select" name="cost_borne_by_company" data-type="bool">${opts([['true', '是'], ['false', '否']], String(paper.cost_borne_by_company ?? false))}</select></div>
          <div class="field"><label>切换条件 <span class="req">*</span></label><select class="select" name="switch_condition_type">${opts(SWITCH_TYPES, fresh.switch_condition_type || 'BY_ORDER')}</select></div>
          <div class="field"><label>切换条件值 <span class="req">*</span></label><input class="input mono" name="switch_condition_value" value="${fresh.switch_condition_value || 'SO-001'}" placeholder="SO-001 / BATCH-001 / 2026-12-01"></div>
          <div class="field full"><label>计划生效时间（可选）</label><input class="input" type="datetime-local" name="effective_at"></div>
        </div>`,
      onSubmit: (data) => POST(ecnUrl(ecn.ecn_id, '/final-approval'), { ...data, effective_at: toIso(data.effective_at) }),
    });
    if (done) reload(`最终核准：${done.final_approval?.decision}`);
  });

  delegate(root, 'click', '[data-act="release"]', async () => {
    const fresh = state.desensitize ? await rawEcn() : ecn;
    const r = fresh.ecn_release || {};
    const done = await openModal({
      title: '正式发布 ECN', icon: 'send', submitText: '发布并通知签收', submitClass: 'btn-success',
      body: html`<div class="field mb12"><label>需修订的工程文件</label><div class="checks">${RELEASE_DOCS.map((d) => html`<label class="check"><input type="checkbox" data-multi name="documents_to_change" value="${d}" ${raw((r.documents_to_change || []).includes(d) ? 'checked' : '')}>${d}</label>`)}</div></div>
        <div class="form-grid g3">
          <div class="field"><label>开发部核准 <span class="req">*</span></label><input class="input" name="dev_dept_approver" value="${r.dev_dept_approver || '小陈'}"></div>
          <div class="field"><label>审核</label><input class="input" name="dev_dept_reviewer" value="${r.dev_dept_reviewer || ''}"></div>
          <div class="field"><label>经办 <span class="req">*</span></label><input class="input" name="dev_dept_operator" value="${r.dev_dept_operator || state.role.actor}"></div>
          <div class="field"><label>核准图稿版本</label><input class="input" name="approved_drawing_version" value="${r.approved_drawing_version || ecn.product_version || ecn.version}"></div>
          <div class="field full"><label>执行规则（每行一条）</label><textarea class="textarea" data-list name="execution_rules">${(r.execution_rules || []).join('\n') || '新旧物料分区隔离，标识清楚\n按切换条件导入新版本'}</textarea></div>
        </div><div class="callout info mt12 small">${icon('info')}<div>发布后自动按非零存量生成处置清单，并通知 ${display(fresh.required_signoffs)} 签收。</div></div>`,
      onSubmit: (data) => POST(ecnUrl(ecn.ecn_id, '/release'), data),
    });
    if (done) reload('ECN 已正式发行，已通知各部门签收');
  });

  delegate(root, 'click', '[data-act="effective"], [data-act="trigger"]', async (event, btn) => {
    const triggerOnly = btn.dataset.act === 'trigger';
    const action = triggerOnly ? '登记条件触发' : '登记实际生效';
    const byDate = ecn.switch_condition_type === 'BY_DATE';
    const done = await openModal({
      title: action, icon: 'zap', submitText: action,
      body: html`<div class="form-grid">
        ${byDate ? '' : html`<div class="field full"><label>达成的${SWITCH_TYPES[ecn.switch_condition_type] || '切换'}值 <span class="req">*</span></label>
          <input class="input mono" name="condition_value" value="${ecn.switch_condition_value || ''}"><span class="hint">须与核准的切换条件「${ecn.switch_condition_value || '—'}」一致</span></div>`}
        <div class="field full"><label>${action}时间（留空 = 当前时间）</label><input class="input" type="datetime-local" name="actual_at"></div></div>`,
      onSubmit: (data) => {
        const actual = toIso(data.actual_at);
        const body = { condition_value: data.condition_value ?? null };
        if (actual) body.actual_at = actual;
        return POST(ecnUrl(ecn.ecn_id, triggerOnly ? '/trigger' : '/effective'), body);
      },
    });
    if (done) reload(action + '成功');
  });
}

/* =====================================================================
   Tab 5 · 7 部门签收 / 存量处置 / 异常反馈闭环
   ===================================================================== */
function canSign(task) {
  const d = state.role.dept;
  return d === task || d === `${task}部` || (task === '品管' && d === '品质部') || SIGNOFF_DEPT[task] === d;
}

function renderExec(root, { ecn, closure, clock, reload, rawEcn }) {
  const executing = EXECUTING.includes(ecn.status);
  const signoffs = ecn.ecn_release?.department_signoffs || {};
  const items = inventoryItems(ecn);
  const issues = Object.values(ecn.issues || {});
  const suggestions = Object.fromEntries((ecn.ai_assessments?.copilot?.recommendation?.disposition_recommendations || []).map((r) => [r.item_id, r]));
  mount(root, html`
  ${clockView(clock)}
  ${ecn.is_demo && executing ? html`<div class="callout warn mb12">${icon('alert')}<div class="grow"><b>中评模拟 · 首单换版及报废对账</b>
    <div>仓库补齐累计 10 只的处置凭证。生产部为 DEMO-WO-001 登记正确图稿 DWG-B 与整改凭证，计划部登记实际生效时间，品质部复核并结案。</div></div></div>` : ''}
  ${!executing && ecn.status !== 'CLOSED_ARCHIVED' ? html`<div class="callout info mb12">${icon('info')}<div>当前阶段「${STATES[ecn.status]?.label}」：签收、处置、异常反馈在 <b>ECN 正式发行</b> 后开放。以下为预览。</div></div>` : ''}
  <div class="mb12">${gatesView(ecn, closure)}</div>
  ${ecn.status === 'QUALITY_TRACKING' && isRole('品质部', 'QC', '副总经理') ? html`<div class="row mb12"><button class="btn btn-success" data-act="close-exec">${icon('archive')}尝试品质结案</button></div>` : ''}
  <section class="card mb12">
    <div class="card-h"><h3>${icon('git')}新旧料供求关系与动态切换控制点</h3>
      ${clock?.supply_demand_analysis ? html`<span class="sub">推荐策略：<b>${clock.supply_demand_analysis.strategy_label}</b> · 首张适用工单：<b class="mono">${clock.supply_demand_analysis.first_applicable_work_order}</b></span>` : ''}</div>
    <div class="card-b">
      ${clock?.supply_demand_analysis ? html`<div class="callout ${clock.supply_demand_analysis.strategy === 'PROCURE_NEW_FIRST_THEN_STOP_OLD' ? 'warn' : clock.supply_demand_analysis.strategy === 'IMMEDIATE_FREEZE_AND_PROCURE' ? 'danger' : 'info'} mb12">
        ${icon('info')}<div class="grow"><div class="small">${clock.supply_demand_analysis.summary}</div>
        <div class="small mt4"><b>动态执行顺序：</b>${(clock.supply_demand_analysis.recommended_sequence || []).map((s, idx) => `${idx + 1}. ${s}`).join('  →  ')}</div></div></div>` : ''}
      <ol>${([...(clock?.old_stock_switch_plan || [])].sort((a, b) => (a.recommended_order || 99) - (b.recommended_order || 99))).map((step) => html`<li class="mb8">
      <b>${step.decision}</b> · ${step.owner} ${step.dynamic_note ? html`<span class="badge b-slate">${step.dynamic_note}</span>` : ''}<div class="small dim">${step.condition} · 凭证 ${step.evidence}</div></li>`)}</ol></div>
  </section>
  <div class="grid g2">
    <div class="card">
      <div class="card-h"><h3>${icon('users')}ECN 通知签收与执行反馈</h3><span class="sub">${(ecn.required_signoffs || []).length} 个通知岗位</span></div>
      <div class="card-b flush table-wrap"><table class="tbl">
        <thead><tr><th>部门</th><th>签收</th><th>签收人 / 时间</th><th>执行反馈</th><th>异常</th><th class="right">操作</th></tr></thead>
        <tbody>${(ecn.required_signoffs || []).map((task) => {
          const s = signoffs[task] || {};
          const complete = s.signed && (s.execution_feedback || '').trim();
          return html`<tr class="${complete ? 'row-ok' : ''}">
            <td><b>${task}</b><div class="tiny dim">${SIGNOFF_DEPT[task] || task}</div></td>
            <td>${s.signed ? html`<span class="badge b-green">${icon('check')}已签收</span>` : html`<span class="badge b-amber">待签收</span>`}</td>
            <td>${displayActor(s.signer)}<div class="tiny mono mute">${fmtTime(s.signed_at)}</div></td>
            <td class="small" style="max-width:220px">${s.execution_feedback || html`<span class="mute">—</span>`}
              ${s.execution_evidence ? html`<div class="tiny mono">${s.execution_evidence.work_order} · ${s.execution_evidence.actual_version} · ${s.execution_evidence.voucher_no}</div>` : ''}</td>
            <td>${s.issue_reported ? (s.issue_resolved ? html`<span class="badge b-green">已闭环</span>` : html`<span class="badge b-red">未闭环</span>`) : html`<span class="mute">—</span>`}</td>
            <td class="right">${executing && canSign(task) ? html`<button class="btn btn-sm ${s.signed ? '' : 'btn-primary'}" data-sign="${task}">${icon('check')}${s.signed ? '补充反馈' : '签收'}</button>` : ''}</td></tr>`;
        })}</tbody></table></div>
      <div class="card-f small dim">${icon('info')}<span>仓库签收需切换到「仓库-小苏」；品管由品质部-小王签收。全部签收并反馈后自动进入「品质追踪」。</span></div>
    </div>

    <div class="card">
      <div class="card-h"><h3>${icon('box')}非零存量处置执行</h3><span class="sub">改作它用 / 闲置 / 搁置 / 报废 / 返工</span></div>
      <div class="card-b flush table-wrap">${items.length ? html`<table class="tbl">
        <thead><tr><th>存量项</th><th class="num">数量</th><th>方式</th><th>责任人</th><th>状态</th><th class="right">操作</th></tr></thead>
        <tbody>${items.map(([itemId, qty]) => {
          const d = ecn.dispositions?.[itemId] || {};
          const sug = suggestions[itemId];
          const done = d.status === 'DISPOSED_COMPLETED';
          return html`<tr class="${done ? 'row-ok' : ''}">
            <td><b>${fieldLabel(itemId)}</b>${sug && !d.method ? html`<div class="tiny dim">AI 参考（待人工决定）：${sug.method} / ${displayActor(sug.disposition_pic)}</div>` : ''}
              <div class="tiny mono">${[d.batch_no, d.material_code, d.isolation_location].filter(Boolean).join(' · ')}</div></td>
            <td class="num">${fmtNum(qty)}
              ${d.approved_qty != null ? html`<div class="tiny">已批 ${d.approved_qty} · 已完成 ${d.completed_qty} · 未清 ${d.remaining_qty}</div>` : ''}</td>
            <td>${d.method || '—'}</td><td>${displayActor(d.disposition_pic)}</td>
            <td><span class="badge ${done ? 'b-green' : d.status === 'PARTIAL_DISPOSED' || d.status === 'ISOLATED' ? 'b-red' : 'b-amber'}">${DISPOSITION_STATES[d.status || 'PENDING']}</span>
              ${Object.entries(d.vouchers || {}).map(([voucher, qty]) => html`<div class="tiny mono">${voucher} · ${qty}</div>`)}</td>
            <td class="right nowrap">${executing && !done ? html`<button class="btn btn-sm" data-item="${itemId}">登记处置</button>` : ''}</td></tr>`;
        })}</tbody></table>` : empty('无非零存量，处置门禁自动满足', 'checkc')}</div>
    </div>
  </div>

  <div class="card mt12">
    <div class="card-h"><h3>${icon('alert')}执行期异常反馈 & 闭环</h3><span class="sub">异常须关联通知部门，100% 闭环方可结案</span>
      <span class="tools">${executing ? html`<button class="btn btn-sm btn-outline-danger" data-act="issue">${icon('plus')}反馈异常</button>` : ''}</span></div>
    <div class="card-b flush table-wrap">${issues.length ? html`<table class="tbl"><thead><tr><th>编号</th><th>部门</th><th>问题描述</th><th>状态</th><th>处理结果</th><th class="right">操作</th></tr></thead>
      <tbody>${issues.map((i) => html`<tr class="${i.status === 'RESOLVED' ? 'row-ok' : 'row-danger'}">
        <td class="mono">${i.issue_id.slice(0, 8)}</td><td>${displayDept(i.department)}${i.owner ? html`<div class="tiny">主责 ${displayActor(i.owner)}</div>` : ''}</td><td>${i.description}</td>
        <td>${i.status === 'RESOLVED' ? html`<span class="badge b-green">已闭环</span>` : html`<span class="badge b-red">OPEN</span>`}</td>
        <td>${i.resolution || '—'}</td>
        <td class="right">${executing && i.status !== 'RESOLVED' && (i.code !== 'WRONG_DRAWING_VERSION' || isRole('品质部', 'QC', '副总经理')) ? html`<button class="btn btn-sm btn-success" data-resolve="${i.issue_id}">${icon('check')}闭环</button>` : ''}</td></tr>`)}</tbody></table>`
      : empty('暂无执行异常', 'checkc')}</div>
  </div>`);

  delegate(root, 'click', '[data-sign]', async (e, btn) => {
    const task = btn.dataset.sign;
    const s = signoffs[task] || {};
    const done = await openModal({
      title: `${task} · ECN 签收与执行反馈`, icon: 'check', submitText: '签收并提交反馈',
      body: html`<div class="field"><label>执行反馈（结案门禁必需）</label><textarea class="textarea" name="execution_feedback" placeholder="如：已完成新旧物料隔离与切换验证">${s.execution_feedback || ''}</textarea>
        <span class="hint">留空则仅签收</span></div>
        ${task === '生产' ? html`<div class="form-grid mt12">
          <div class="field"><label>首张工单</label><input class="input" name="work_order" value="${s.execution_evidence?.work_order || ''}"></div>
          <div class="field"><label>实用图稿版本</label><input class="input" name="actual_version" value="${s.execution_evidence?.actual_version || ''}"></div>
          <div class="field"><label>执行或整改凭证号</label><input class="input" name="voucher_no" placeholder="工单、领用或首检凭证编号"></div>
          <div class="small dim">核准图稿 ${ecn.ecn_release?.approved_drawing_version || ecn.product_version || ecn.version}</div>
        </div>` : ''}`,
      onSubmit: ({ execution_feedback, work_order, actual_version, voucher_no }) => {
        const data = execution_feedback ? { execution_feedback } : {};
        if (voucher_no || (work_order || '') !== (s.execution_evidence?.work_order || '')
            || (actual_version || '') !== (s.execution_evidence?.actual_version || '')) {
          if (!(work_order && actual_version && voucher_no)) throw new Error('请填写工单、实用版本及凭证号');
          data.execution_evidence = { work_order, actual_version, voucher_no };
        }
        return POST(ecnUrl(ecn.ecn_id, `/signoffs/${enc(task)}`), data);
      },
    });
    if (done) reload(done.status === 'QUALITY_TRACKING' ? '全部部门签收完成，已进入品质追踪' : `${task}已签收`);
  });
  delegate(root, 'click', '[data-item]', async (e, btn) => {
    const id = btn.dataset.item;
    const fresh = state.desensitize ? await rawEcn() : ecn;
    const d = fresh.dispositions?.[id] || {};
    const qty = Object.fromEntries(items)[id];
    const suggested = fresh.ai_assessments?.copilot?.recommendation?.disposition_recommendations?.find((row) => row.item_id === id);
    const saved = await openModal({
      title: `人工登记处置 · ${fieldLabel(id)}`, icon: 'box', submitText: '确认人工处置决定',
      body: html`
        ${suggested ? html`<div class="callout info mb12 small">${icon('info')}<div><b>AI 辅助参考（仅供提示，系统不自动预填，须由责任人清醒选择）：</b>推荐「${suggested.method}」· 参考担当「${suggested.disposition_pic}」（依据：${suggested.explanation}）</div></div>` : ''}
        <div class="form-grid">
        <div class="field"><label>处置方式（人工必选） <span class="req">*</span></label><select class="select" name="method">${opts(DISPOSITION_METHODS, d.method, { empty: '— 请人工清醒选择 —' })}</select></div>
        <div class="field"><label>责任人（人工必填） <span class="req">*</span></label><input class="input" name="disposition_pic" value="${d.disposition_pic || ''}" placeholder="请手动输入处置责任人姓名"></div>
        <div class="field"><label>状态</label><select class="select" name="status">${opts(DISPOSITION_STATES, d.status || 'PENDING')}</select></div>
        <div class="field"><label>批次</label><input class="input" name="batch_no" value="${d.batch_no || ''}"></div>
        <div class="field"><label>物料</label><input class="input" name="material_code" value="${d.material_code || ''}"></div>
        <div class="field"><label>隔离位置</label><input class="input" name="isolation_location" value="${d.isolation_location || ''}"></div>
        <div class="field"><label>批准数量（存量 ${qty}）</label><input class="input" type="number" min="1" max="${qty}" name="approved_qty" value="${d.approved_qty ?? ''}"></div>
        <div class="field"><label>累计已处置数量</label><input class="input" type="number" min="${d.completed_qty ?? 0}" max="${qty}" name="completed_qty" value="${d.completed_qty ?? ''}"></div>
        <div class="field full"><label>本笔处置 / 过账凭证号</label><input class="input" name="voucher_no"><span class="hint">新增处置数量时请填写新的凭证号，系统自动核算未清差额。</span></div>
      </div>`,
      onSubmit: (data) => PUT(ecnUrl(ecn.ecn_id, `/dispositions/${enc(id)}`),
        Object.fromEntries(Object.entries(data).filter(([, value]) => value != null && value !== ''))),
    });
    if (saved) reload('处置记录已保存');
  });
  delegate(root, 'click', '[data-act="close-exec"]', async (event, btn) => {
    if (await act(btn, () => POST(ecnUrl(ecn.ecn_id, '/close')))) reload('已结案归档');
  });
  delegate(root, 'click', '[data-act="issue"]', async () => {
    const done = await openModal({
      title: '反馈执行异常', icon: 'alert', submitText: '提交异常', submitClass: 'btn-danger',
      body: html`<div class="form-grid"><div class="field"><label>关联通知部门</label><select class="select" name="department">${opts(ecn.required_signoffs || [], '品管')}</select></div>
        <div class="field full"><label>问题描述</label><textarea class="textarea" name="description" placeholder="如：新旧料隔离确认、新版纸箱耐破测试待验证"></textarea></div></div>`,
      onSubmit: (data) => POST(ecnUrl(ecn.ecn_id, '/issues'), data),
    });
    if (done) reload('异常已登记，结案门禁将等待闭环');
  });
  delegate(root, 'click', '[data-resolve]', async (e, btn) => {
    const done = await openModal({
      title: '异常闭环', icon: 'check', submitText: '确认闭环', submitClass: 'btn-success',
      body: html`<div class="field"><label>处理结果</label><textarea class="textarea" name="resolution" placeholder="如：已验证并隔离"></textarea></div>`,
      onSubmit: (data) => POST(ecnUrl(ecn.ecn_id, `/issues/${enc(btn.dataset.resolve)}/resolve`), data),
    });
    if (done) reload('异常已闭环');
  });
}

/* =====================================================================
   Tab 7 · 全程留痕审计时间轴
   ===================================================================== */
function flatten(obj, prefix = '', out = {}) {
  if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
    for (const [k, v] of Object.entries(obj)) flatten(v, prefix ? `${prefix}.${k}` : k, out);
  } else out[prefix] = obj;
  return out;
}
function snapshotDiff(before, after) {
  const a = flatten(before || {});
  const b = flatten(after || {});
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  const rows = [];
  for (const k of keys) {
    if (JSON.stringify(a[k]) !== JSON.stringify(b[k]) && !k.startsWith('ai_assessments') && !k.startsWith('source_evidence')) rows.push({ field: k, before: a[k], after: b[k] });
  }
  return rows;
}

async function renderAudit(root, { ecn }) {
  mount(root, html`<div class="skeleton" style="height:300px"></div>`);
  const logs = await GET(ecnUrl(ecn.ecn_id, '/audit'), { desens: true });
  let filter = 'ALL';
  const groups = { ALL: '全部', AI: 'AI 评估与复核', REVIEW: '会签核准', EXEC: '发行执行', OTHER: '其它' };
  const groupOf = (a) => (a.startsWith('AI_') ? 'AI' : ['DEPARTMENT_REVIEWED', 'VETO', 'READY_FOR_FINAL', 'FINAL_APPROVAL', 'RESUBMITTED', 'SUBMITTED', 'REVIEW_REQUIRED'].includes(a) ? 'REVIEW'
    : ['ECN_RELEASED', 'EFFECTIVE', 'SIGNED_OFF', 'EXECUTION_FEEDBACK', 'DISPOSITION_UPDATED', 'ISSUE_REPORTED', 'ISSUE_RESOLVED', 'QUALITY_TRACKING', 'CLOSED'].includes(a) ? 'EXEC' : 'OTHER');
  const draw = () => {
    const list = [...logs].reverse().filter((l) => filter === 'ALL' || groupOf(l.action) === filter);
    mount(root, html`<div class="card"><div class="card-h"><h3>${icon('history')}全程留痕审计时间轴</h3><span class="sub">append-only，数据库触发器禁止修改/删除 · 共 ${logs.length} 条</span></div>
      <div class="filter-bar"><div class="seg">${Object.entries(groups).map(([k, v]) => html`<button class="${filter === k ? 'active' : ''}" data-g="${k}">${v} <span class="n">${k === 'ALL' ? logs.length : logs.filter((l) => groupOf(l.action) === k).length}</span></button>`)}</div></div>
      <div class="card-b"><div class="timeline">${list.map((l) => {
        const [label, ico, color] = AUDIT_ACTIONS[l.action] || [l.action, 'info', 'slate'];
        const diff = l.action.startsWith('SCHEDULE') ? [] : snapshotDiff(l.before_snapshot, l.after_snapshot);
        return html`<div class="tl-item" style="--tl-c:var(--${color})"><span class="tl-dot">${icon(ico)}</span>
          <div class="tl-card"><div class="tl-h"><span class="badge b-${color}">${label}</span><b>${displayActor(l.actor)}</b><span class="dim">${displayDept(l.department)}</span>
            <span class="chip">${l.action}</span><span class="tl-time">${fmtTime(l.timestamp, { seconds: true })}</span></div>
            <div class="small text-2 mt8">${l.explanation}</div>
            ${diff.length ? html`<details class="snap"><summary>字段快照差异 (${diff.length})</summary><div class="mt8">${diffTable(diff.slice(0, 40))}</div></details>` : ''}
          </div></div>`;
      })}</div></div></div>`);
  };
  delegate(root, 'click', '[data-g]', (e, b) => { filter = b.dataset.g; draw(); });
  draw();
}

/* =====================================================================
   标准《YL-RD4-001 工程变更申请(ECR)通知(ECN)》电子签章归档单预览与打印
   ===================================================================== */
function xlsxExportLink(ecn, compact = false) {
  return html`<a class="btn ${compact ? 'btn-sm' : ''}" href="${ecnUrl(ecn.ecn_id, '/export-xlsx')}${state.desensitize ? '?desensitize=true' : ''}"
    download="${ecn.ecn_id}.xlsx" title="导出标准 YL-RD4-001 Excel 归档表 (.xlsx)">${icon('download')}导出 Excel (.xlsx)</a>`;
}

export function openOfficialFormModal(ecn) {
  const ident = identity(ecn);
  const inv = ecn.inventory_query || {};
  const reviews = ecn.feasibility_reviews || {};
  const fa = ecn.final_approval || {};
  const rel = ecn.ecn_release || {};
  const signoffs = rel.department_signoffs || ecn.signoffs || {};
  const disps = Object.values(ecn.dispositions || {});
  const triggerText = triggerLabel(ecn.change_trigger);
  const allTriggers = ['客户要求', '试产异常', '量产品质异常', '安规法规'];
  const allTypes = ['规格', '工艺', '物料', '标贴', '包装'];
  const stampFor = (r, dept) => {
    if (!r || !r.required) return html`<span class="e-stamp waived">免审节点</span>`;
    if (r.status === 'EXPIRED') return html`<span class="e-stamp expired">已失效 EXPIRED<small>${r.reviewer || ''} · 需重算</small></span>`;
    if (r.approved === true) return html`<span class="e-stamp approved">${dept === '财务部' ? '末位核算通过' : '电子会签同意'}<small>${displayActor(r.reviewer) || REVIEWERS[dept] || dept} · ${fmtDate(r.reviewed_at)}</small></span>`;
    if (r.approved === false) return html`<span class="e-stamp rejected">一票否决退回<small>${displayActor(r.reviewer) || REVIEWERS[dept] || dept}</small></span>`;
    return html`<span class="e-stamp pending">待会签<small>${REVIEWERS[dept] || dept}</small></span>`;
  };
  const stockTag = (group, field) => {
    const st = inv[group]?.quantity_states?.[field];
    if (st === 'CONFIRMED_ZERO') return html`<span class="s-tag zero">确认零库存</span>`;
    if (st === 'PENDING_CHECK') return html`<span class="s-tag pending">留空待盘点</span>`;
    if (st === 'HAS_STOCK' || st === 'RECORDED' || Number(inv[group]?.[field]) > 0) return html`<span class="s-tag has">有存量</span>`;
    return '';
  };

  return openModal({
    title: `标准受控电子表单预览 · ${ecn.ecn_id}（YL-RD4-001 A）`,
    icon: 'stamp',
    wide: true,
    cancelText: '关闭预览',
    submitText: '🖨️ 打印 / 导出 PDF',
    onSubmit: () => {
      window.print();
      return false;
    },
    body: html`
      <div class="official-toolbar mb12 row wrap between">
        <div class="row wrap gap8">
          <span class="badge lg b-green">${icon('shield')}受控电子签章单（取代纸质跑签）</span>
          <span class="small dim">表单标准：<b>YL-RD4-001 版本 A</b> · 制度依据：<b>YL-SL3-001 D/0</b></span>
          ${state.desensitize ? html`<span class="badge lg b-amber">${icon('eyeoff')}当前为对外脱敏视图</span>` : ''}
        </div>
        <div class="row wrap gap8">
          ${xlsxExportLink(ecn, true)}
          <a class="btn btn-sm" href="/api/ecns/${enc(ecn.ecn_id)}/export" download="${ecn.ecn_id}.json">${icon('download')}下载脱敏 JSON</a>
          <button type="button" class="btn btn-primary btn-sm" data-print-now>${icon('stamp')}立即打印 / 存为 PDF</button>
        </div>
      </div>

      <div class="yl-sheet" id="yl-printable-sheet">
        <div class="yl-head">
          <div class="yl-company">慈溪市甬联电子有限公司</div>
          <div class="yl-title">工程变更申请 (ECR) 通知 (ECN)</div>
          <div class="yl-meta-row">
            <span><b>受控表号：</b><code class="mono">${ecn.form_code || 'YL-RD4-001'}（版本 A）</code></span>
            <span><b>系统单号：</b><code class="mono">${ecn.ecn_id}</code>（修订 ${ecn.version}）</span>
            <span><b>工厂：</b>${FACTORIES[ecn.factory_id] || ecn.factory_id}</span>
            <span><b>申请日期：</b>${fmtDate(ecn.apply_date)}</span>
          </div>
          <div class="yl-top-seal ${ecn.status === 'CLOSED_ARCHIVED' ? 'closed' : ecn.status === 'REJECTED_RETURNED' ? 'veto' : ''}">
            ${STATES[ecn.status]?.label || ecn.status}
          </div>
        </div>

        <table class="yl-tbl">
          <tbody>
            <tr>
              <th width="11%">客户名称</th>
              <td width="24%"><b>${display(ident.customer_name)}</b></td>
              <th width="11%">产品品号</th>
              <td width="20%" class="mono"><b>${display(ident.product_code)}</b></td>
              <th width="11%">客户料号</th>
              <td width="23%" class="mono">${display(ident.customer_part_no)}</td>
            </tr>
            <tr>
              <th>发起单位/人</th>
              <td>${displayDept(ecn.initiator_department)} · ${displayActor(ecn.initiator_actor)}</td>
              <th>变更场景</th>
              <td>${SCENARIOS[ecn.change_scenario] || ecn.change_scenario}</td>
              <th>版本演进</th>
              <td class="mono">${ecn.base_product_version || '—'} → <b>${ecn.product_version || '—'}</b>${ecn.parent_ecn_id ? `（父单 ${ecn.parent_ecn_id}）` : ''}</td>
            </tr>
            <tr>
              <th>变更原因</th>
              <td colspan="2">
                ${allTriggers.map((t) => html`<span class="yl-chk ${triggerText.includes(t) ? 'on' : ''}">${triggerText.includes(t) ? '☑' : '☐'} ${t}</span>`)}
              </td>
              <th>变更类别</th>
              <td colspan="2">
                ${allTypes.map((t) => html`<span class="yl-chk ${(ecn.change_types || []).includes(t) ? 'on' : ''}">${(ecn.change_types || []).includes(t) ? '☑' : '☐'} ${t}</span>`)}
              </td>
            </tr>
            <tr>
              <th>变更前状况</th>
              <td colspan="2" class="pre">${display(ecn.before_change)}</td>
              <th>变更后状况</th>
              <td colspan="2" class="pre"><b>${display(ecn.after_change)}</b></td>
            </tr>
            <tr>
              <th>切换条件</th>
              <td colspan="2">${ecn.switch_condition_type ? `${SWITCH_TYPES[ecn.switch_condition_type]}：${ecn.switch_condition_value || '—'}` : '按核准切换条件执行'}</td>
              <th>图纸/附件</th>
              <td colspan="2">${(ecn.attachments || []).map((a) => a.title || a.name || a.file).join('；') || '无'}</td>
            </tr>
          </tbody>
        </table>

        <div class="yl-sec-bar">一、 四方库存盘点查询（严格区分：确认零库存 vs 留空待盘点 vs 有存量）</div>
        <table class="yl-tbl">
          <thead>
            <tr>
              <th width="18%">盘点维度（责任部门）</th>
              <th width="28%">库存数量 / 状态</th>
              <th width="28%">在制 / 在途明细</th>
              <th width="26%">备注 / 物料 / 担当</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><b>成品（业务部）</b></td>
              <td>库存：<b class="mono">${fmtNum(inv.finished_goods_sales?.stock_qty)}</b> ${stockTag('finished_goods_sales', 'stock_qty')}</td>
              <td>在制：<b class="mono">${display(inv.finished_goods_sales?.wip_qty_detail ?? inv.finished_goods_sales?.wip_qty_total)}</b> ${stockTag('finished_goods_sales', 'wip_qty_total')}</td>
              <td>${display(inv.finished_goods_sales?.stock_note)} · 担当：${displayActor(inv.finished_goods_sales?.pic_name)}</td>
            </tr>
            <tr>
              <td><b>半成品（计划部）</b></td>
              <td>库存：<b class="mono">${fmtNum(inv.semi_finished_pmc?.stock_qty)}</b> ${stockTag('semi_finished_pmc', 'stock_qty')}</td>
              <td>在制：<b class="mono">${fmtNum(inv.semi_finished_pmc?.wip_qty)}</b> ${stockTag('semi_finished_pmc', 'wip_qty')}</td>
              <td>担当：${displayActor(inv.semi_finished_pmc?.pic_name)}</td>
            </tr>
            <tr>
              <td><b>材料（仓库）</b></td>
              <td>材料：<span class="mono">${display(inv.material_warehouse?.material_name)}</span></td>
              <td>现存：<b class="mono">${fmtNum(inv.material_warehouse?.stock_qty)}</b> ${stockTag('material_warehouse', 'stock_qty')}</td>
              <td>担当：${displayActor(inv.material_warehouse?.pic_name)}</td>
            </tr>
            <tr>
              <td><b>材料（采购部）</b></td>
              <td>在途：<b class="mono">${fmtNum(inv.material_purchasing?.in_transit_qty)}</b> ${stockTag('material_purchasing', 'in_transit_qty')}</td>
              <td>已下单在制：<b class="mono">${fmtNum(inv.material_purchasing?.ordered_wip_qty)}</b> ${stockTag('material_purchasing', 'ordered_wip_qty')}</td>
              <td>${display(inv.material_purchasing?.material_name || inv.material_purchasing?.ordered_note)} · 担当：${displayActor(inv.material_purchasing?.pic_name)}</td>
            </tr>
          </tbody>
        </table>

        <div class="yl-sec-bar">二、 七方可行性审核与电子会签矩阵（一票否决制 · 财务部末位核算）</div>
        <table class="yl-tbl">
          <thead>
            <tr>
              <th width="14%">会签部门</th>
              <th width="36%">专业评估细项（技术/交期/成本/质量）</th>
              <th width="26%">会签意见</th>
              <th width="24%">电子签章 & 时间戳</th>
            </tr>
          </thead>
          <tbody>
            ${REVIEW_DEPTS.map((dept) => {
              const r = reviews[dept] || {};
              return html`<tr>
                <td><b>${dept}</b>${dept === '财务部' ? html`<div class="tiny c-amber">末位会签节点</div>` : ''}</td>
                <td>${detailSummary(r.details)} ${dept === '采购部' ? priceCell(r.details) : ''}</td>
                <td>${display(r.opinion)}</td>
                <td>${stampFor(r, dept)}</td>
              </tr>`;
            })}
          </tbody>
        </table>

        <div class="yl-sec-bar">三、 变更总负责人最终核准 & 开发部 ECN 正式发行</div>
        <table class="yl-tbl">
          <tbody>
            <tr>
              <th width="14%">总负责人核准</th>
              <td width="36%">
                决定：<b>${fa.decision || '待核准'}</b>
                ${fa.execution_mode ? ` · 执行方式：${fa.execution_mode}` : ''}
                ${fa.cost_borne_by_company != null ? ` · 公司承担费用：${fa.cost_borne_by_company ? '是' : '否'}` : ''}
              </td>
              <th width="14%">负责人电子签章</th>
              <td width="36%">
                ${fa.decision ? html`<span class="e-stamp ${fa.decision === '同意变更' ? 'approved' : 'rejected'}">${fa.decision}<small>${displayActor(fa.approver) || '小方（总负责人）'} · ${fmtDate(fa.approved_at)}</small></span>` : html`<span class="e-stamp pending">待总负责人核准</span>`}
              </td>
            </tr>
            <tr>
              <th>开发部发行</th>
              <td>
                变更文件：${RELEASE_DOCS.map((d) => html`<span class="yl-chk ${(rel.documents_to_change || []).includes(d) ? 'on' : ''}">${(rel.documents_to_change || []).includes(d) ? '☑' : '☐'} ${d}</span>`)}
                <div class="tiny mt4">受控图纸版本：<b class="mono">${display(rel.approved_drawing_version || ecn.product_version || ecn.version)}</b></div>
              </td>
              <th>开发部三级签章</th>
              <td>
                核准：<b>${displayActor(rel.dev_dept_approver)}</b> · 审核：<b>${displayActor(rel.dev_dept_reviewer)}</b> · 经办：<b>${displayActor(rel.dev_dept_operator)}</b>
                <div class="tiny dim">发行时间：${fmtTime(rel.released_at)}</div>
              </td>
            </tr>
          </tbody>
        </table>

        <div class="yl-sec-bar">四、 各单位通知签收 & 车间首张适用工单版本凭证</div>
        <table class="yl-tbl">
          <thead>
            <tr>
              <th width="16%">执行单位</th>
              <th width="22%">签收状态 / 签收人</th>
              <th width="34%">现场执行反馈</th>
              <th width="28%">首张适用工单 / 实产图号 / 凭证号</th>
            </tr>
          </thead>
          <tbody>
            ${(ecn.required_signoffs || []).map((unit) => {
              const s = signoffs[unit] || {};
              const ev = s.execution_evidence;
              return html`<tr>
                <td><b>${unit}</b>（${SIGNOFF_DEPT[unit] || unit}）</td>
                <td>${s.signed ? html`<span class="c-green">✔ ${displayActor(s.signer) || '已签收'}</span><div class="tiny mono">${fmtDate(s.signed_at)}</div>` : html`<span class="c-amber">待签收</span>`}</td>
                <td>${display(s.execution_feedback)}</td>
                <td>${ev ? html`<span class="mono">工单 <b>${ev.work_order}</b> · 图号 <b>${ev.actual_version}</b> · 凭证 <b>${ev.voucher_no}</b></span>` : html`<span class="dim tiny">—</span>`}</td>
              </tr>`;
            })}
          </tbody>
        </table>

        <div class="yl-sec-bar">五、 非零存量实物处置过账凭证台账（三个 100% 结案门禁）</div>
        <table class="yl-tbl">
          <thead>
            <tr>
              <th width="24%">存量项目 / 批次料号</th>
              <th width="16%">处置方式 / 责任人</th>
              <th width="18%">当前状态 / 隔离区</th>
              <th width="22%">已批 / 已完 / 未清差额</th>
              <th width="20%">库存过账凭证号</th>
            </tr>
          </thead>
          <tbody>
            ${disps.length ? disps.map((disp) => html`<tr>
              <td><b>${fieldLabel(disp.item_id)}</b><div class="tiny mono">${[disp.batch_no, disp.material_code].filter(Boolean).join(' · ') || '—'}</div></td>
              <td><b>${disp.method || '待定'}</b> · ${displayActor(disp.disposition_pic)}</td>
              <td><span class="${disp.status === 'DISPOSED_COMPLETED' ? 'c-green' : 'c-amber'}">${DISPOSITION_STATES[disp.status] || disp.status}</span>${disp.isolation_location ? html`<div class="tiny dim">${disp.isolation_location}</div>` : ''}</td>
              <td class="mono">已批 ${fmtNum(disp.approved_qty ?? disp.quantity)} / 已完 ${fmtNum(disp.completed_qty ?? (disp.status === 'DISPOSED_COMPLETED' ? disp.quantity : 0))} / 差额 <b>${fmtNum(disp.remaining_qty ?? (disp.status === 'DISPOSED_COMPLETED' ? 0 : disp.quantity))}</b></td>
              <td class="mono"><b>${display(disp.voucher_no || Object.entries(disp.vouchers || {}).map(([v, q]) => `${v}(${q})`).join(', '))}</b></td>
            </tr>`) : html`<tr><td colspan="5" class="center dim">本单无非零存量，处置门禁自动满足</td></tr>`}
          </tbody>
        </table>

        <div class="yl-foot">
          <span><b>电子防伪溯源：</b>全程 append-only 审计留痕 · 首单生效时间：${fmtTime(fa.actual_effective_at)}</span>
          <span><b>单据状态：</b>${STATES[ecn.status]?.label || ecn.status} · <b>结案时间：</b>${fmtTime(ecn.closed_at)}</span>
        </div>
      </div>`,
    onMount: (form) => {
      form.querySelector('[data-print-now]')?.addEventListener('click', () => window.print());
    },
  });
}

export { meter, ruleChips, readForm };
