// Reusable presentational components and domain helpers.
import { html, raw, icon, fmtNum, fmtPct, fmtTime, display, esc } from './ui.js';
import {
  STATES, MAIN_PATH, LEVELS, FIELD_LABELS, INVENTORY_ITEM_LABELS, SIGNOFF_DEPT, GATES, TRIGGERS,
  displayActor, displayDept,
} from './constants.js';
import { state } from './state.js';

/* ---------------- Status ---------------- */
export function statusBadge(status, lg = false) {
  const s = STATES[status] || { label: status, color: 'slate', icon: 'info' };
  return html`<span class="badge b-${s.color} ${lg ? 'lg' : ''}">${icon(s.icon)}${s.label}</span>`;
}
export function levelBadge(level) {
  const [label, color] = LEVELS[level] || [level || '—', 'slate'];
  return html`<span class="badge b-${color} b-dot">${label}</span>`;
}
export function triggerLabel(trigger) { return TRIGGERS[trigger] || trigger || '—'; }

const STEP_ORDER = ['DRAFT', 'INVENTORY_AND_EVALUATION', 'PENDING_FINAL_APPROVAL', 'REJECTED_RETURNED',
  'ECN_RELEASED_SIGNING', 'QUALITY_TRACKING', 'CLOSED_ARCHIVED'];

export function stepper(status) {
  const rejected = status === 'REJECTED_RETURNED';
  const mainIndex = MAIN_PATH.indexOf(status);
  return html`<div class="stepper">${STEP_ORDER.map((key, i) => {
    const s = STATES[key];
    let cls = '';
    if (key === 'REJECTED_RETURNED') {
      cls = rejected ? 'reject current' : 'reject skipped';
    } else if (rejected) {
      cls = MAIN_PATH.indexOf(key) <= 1 ? 'done' : '';
    } else {
      const idx = MAIN_PATH.indexOf(key);
      if (idx < mainIndex) cls = 'done';
      else if (idx === mainIndex) cls = status === 'CLOSED_ARCHIVED' ? 'done current' : 'current';
    }
    return html`<div class="step ${cls}"><div class="s-dot">${cls.includes('done') && !cls.includes('current') ? icon('check') : i + 1}</div>
      <div class="s-label">${s.label}</div><div class="s-sub">${key.split('_')[0]}</div></div>`;
  })}</div>`;
}

export function miniSteps(status) {
  const rejected = status === 'REJECTED_RETURNED';
  const idx = rejected ? 2 : MAIN_PATH.indexOf(status);
  return html`<span class="mini-steps" title="${STATES[status]?.label || status}">${MAIN_PATH.map((_, i) => {
    let cls = '';
    if (i < idx) cls = 'done';
    else if (i === idx) cls = rejected ? 'rej' : (status === 'CLOSED_ARCHIVED' ? 'done' : 'cur');
    return html`<i class="${cls}"></i>`;
  })}</span>`;
}

/* ---------------- Metrics ---------------- */
export function meter(pct, color = '', lg = false) {
  const v = Math.max(0, Math.min(100, Number(pct) || 0));
  return html`<div class="meter ${color} ${lg ? 'lg' : ''}"><span style="width:${v}%"></span></div>`;
}
export function conf(value) {
  const v = Math.round((Number(value) || 0) * 100);
  const color = v >= 90 ? 'green' : v >= 75 ? '' : 'amber';
  return html`<span class="conf" title="AI 置信度 (Confidence)">置信度 ${meter(v, color)}<b>${v}%</b></span>`;
}
export function ring(pct, { size = 64, stroke = 7, color = 'var(--accent)', label } = {}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(100, Number(pct) || 0));
  return html`<span class="ring" style="width:${size}px;height:${size}px">
    <svg width="${size}" height="${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="var(--panel-3)" stroke-width="${stroke}" fill="none"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="${color}" stroke-width="${stroke}" fill="none" stroke-linecap="round"
      stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - v / 100)}" style="transition:stroke-dashoffset .8s"/></svg>
    <span class="ring-v" style="font-size:${size / 4.6}px">${label ?? `${Math.round(v)}%`}</span></span>`;
}
export function kpi(label, value, { unit = '', foot = '', ico = 'chart', color = 'var(--accent)' } = {}) {
  return html`<div class="card kpi" style="--kpi-c:${raw(color)}">${icon(ico, 'k-icon')}
    <div class="k-label">${label}</div><div class="k-value">${value}${unit ? html`<small>${unit}</small>` : ''}</div>
    ${foot ? html`<div class="k-foot">${foot}</div>` : ''}</div>`;
}

/* ---------------- Explainability ---------------- */
export function aiEngineBadge(meta) {
  if (!meta?.provider) return '';
  const providers = {
    deepseek: ['DeepSeek', 'b-cyan'],
    codex: ['Codex CLI', 'b-violet'],
    deterministic: ['制度规则引擎', 'b-slate'],
    rule_fallback: ['制度规则引擎', 'b-slate'],
  };
  const [label, color] = providers[meta.provider] || [meta.provider, 'b-slate'];
  const model = meta.model && !['rules', 'codex-cli'].includes(meta.model) ? ` (${meta.model})` : '';
  return html`<span class="badge ${color}">${icon('sparkles')}${label}${model}</span>`;
}

export function ruleChips(refs = []) {
  return html`<span class="chips">${(refs || []).map((r) =>
    html`<span class="chip ${/YL-SL3|§|B\/0/.test(r) ? 'rule' : 'data'}">${r}</span>`)}</span>`;
}
export function explain(item, { label = '推理依据' } = {}) {
  if (!item) return '';
  return html`<div class="explain">
    <div class="ex-row"><span class="ex-k">置信度</span><span class="ex-v">${conf(item.confidence)}</span></div>
    <div class="ex-row"><span class="ex-k">${label}</span><span class="ex-v">${item.explanation || '—'}</span></div>
    <div class="ex-row"><span class="ex-k">引用条款</span><span class="ex-v">${ruleChips(item.rule_references)}</span></div>
  </div>`;
}

/* ---------------- Charts ---------------- */
const PALETTE = ['var(--accent)', 'var(--violet)', 'var(--amber)', 'var(--green)', 'var(--blue)', 'var(--orange)', 'var(--red)', 'var(--slate)'];
export function hbars(rows, { fmt = (v) => fmtNum(v), color } = {}) {
  const max = Math.max(1, ...rows.map((r) => Math.abs(Number(r.value) || 0)));
  return html`<div class="hbar">${rows.map((r, i) => html`
    <div class="hb-label" title="${r.label}">${r.label}</div>
    <div class="hb-track"><div class="hb-fill" style="width:${(Math.abs(Number(r.value) || 0) / max) * 100}%;${raw(color ? `background:${typeof color === 'function' ? color(r, i) : color}` : '')}"></div></div>
    <div class="hb-val">${fmt(r.value, r)}</div>`)}</div>`;
}
export function donut(rows, { size = 150, stroke = 26, center } = {}) {
  const total = rows.reduce((s, r) => s + (Number(r.value) || 0), 0) || 1;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  let offset = 0;
  const arcs = rows.map((row, i) => {
    const len = ((Number(row.value) || 0) / total) * c;
    const arc = `<circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${PALETTE[i % PALETTE.length]}" stroke-width="${stroke}"
      stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}"><title>${esc(row.label)}: ${row.value}</title></circle>`;
    offset += len;
    return arc;
  }).join('');
  return html`<div class="donut-wrap"><span class="ring" style="width:${size}px;height:${size}px">
    <svg width="${size}" height="${size}">${raw(arcs)}</svg><span class="ring-v" style="font-size:20px">${center ?? total}</span></span>
    <div class="donut-legend">${rows.map((row, i) => html`<div class="dl"><i style="background:${raw(PALETTE[i % PALETTE.length])}"></i>
      <span class="grow">${row.label}</span><b class="mono">${row.value}</b>${row.extra ? html`<span class="dim small">${row.extra}</span>` : ''}</div>`)}</div></div>`;
}
export function columns(rows, { fmt = (v) => fmtNum(v) } = {}) {
  const max = Math.max(1, ...rows.map((r) => Number(r.value) || 0));
  return html`<div class="cols">${rows.map((r, i) => html`<div class="c"><span class="c-val">${fmt(r.value)}</span>
    <div class="c-bar" style="height:${Math.max(4, ((Number(r.value) || 0) / max) * 140)}px;${raw(i % 2 ? 'background:linear-gradient(180deg,var(--violet),var(--accent-2))' : '')}"></div></div>`)}</div>
    <div class="cols-labels">${rows.map((r) => html`<span title="${r.label}">${r.label}</span>`)}</div>`;
}

/* ---------------- Diff ---------------- */
export function fieldLabel(field) {
  if (!field) return '';
  if (FIELD_LABELS[field]) return FIELD_LABELS[field];
  if (INVENTORY_ITEM_LABELS[field]) return INVENTORY_ITEM_LABELS[field];
  const parts = field.split('.');
  return parts.map((p, i) => (i === 0 ? FIELD_LABELS[p] || p : p)).join(' › ');
}
export function diffTable(rows = []) {
  if (!rows.length) return html`<div class="dim small">无字段差异</div>`;
  return html`<div class="table-wrap"><table class="tbl compact diff-tbl"><thead><tr><th>字段</th><th>修改前</th><th>修改后</th></tr></thead>
    <tbody>${rows.map((r) => html`<tr><td class="nowrap">${fieldLabel(r.field)}<div class="tiny mute">${r.field}</div></td>
      <td><span class="diff-before">${display(r.before)}</span></td><td><span class="diff-after">${display(r.after)}</span></td></tr>`)}</tbody></table></div>`;
}

/* ---------------- Domain helpers ---------------- */
export function inventoryItems(ecn) {
  const out = [];
  for (const [group, values] of Object.entries(ecn?.inventory_query || {})) {
    for (const [field, amount] of Object.entries(values || {})) {
      if ((field.endsWith('_qty') || field.endsWith('_qty_total')) && amount) out.push([`${group}.${field}`, amount]);
    }
  }
  return out;
}

export function identity(ecn) {
  const inferred = ecn?.source_evidence?.ai_inferred_header || {};
  return {
    customer_name: ecn?.customer_name || inferred.customer_name || null,
    product_code: ecn?.product_code || inferred.product_code || null,
    customer_part_no: ecn?.customer_part_no || inferred.customer_part_no || null,
  };
}

export const STOCK_STATES = { BLANK: '空白', PENDING_CHECK: '待盘点核实', CONFIRMED_ZERO: '已确认零库存' };

export function returnRecipient(ecn) {
  return ecn.returned_to_actor ? html`<span>退回 ${displayActor(ecn.returned_to_actor)} · ${displayDept(ecn.returned_to_department)}${ecn.notify_sales_on_return ? ' · 涉客抄送业务部' : ''}</span>` : '';
}

export function clockView(clock) {
  if (!clock?.clock_category) return '';
  const labels = {
    APPROVAL_WAIT: '等待部门审批',
    APPROVED_CONSUMING_OLD_STOCK: '合理等待旧料耗尽 / 待复核',
    EXECUTION_AFTER_TRIGGER: '触发后现场执行',
  };
  return html`<div class="row wrap mb12">
    <span class="badge b-cyan">${labels[clock.clock_category]}</span>
    ${clock.clock_elapsed_hours != null ? html`<span class="small dim">已计时 ${clock.clock_elapsed_hours} 小时</span>` : ''}
    ${clock.clock_deadline ? html`<span class="small dim">截止 ${fmtTime(clock.clock_deadline)}</span>` : ''}
    ${clock.execution_overdue ? html`<span class="badge b-red">执行逾期</span>` : ''}
    ${clock.wrong_version ? html`<span class="badge b-red">错版报警</span>` : ''}
  </div>`;
}

export function gateSummary(ecn, closure) {
  const reasons = closure?.reasons || [];
  const required = ecn.required_signoffs || [];
  const signoffs = ecn.ecn_release?.department_signoffs || {};
  const signedOk = required.filter((t) => signoffs[t]?.signed && (signoffs[t]?.execution_feedback || '').trim()
    && (t !== '生产' || !ecn.ecn_release?.approved_drawing_version || signoffs[t]?.execution_evidence)).length;
  const items = inventoryItems(ecn);
  const dispOk = items.filter(([id, qty]) => {
    const d = ecn.dispositions?.[id];
    return d && d.quantity === qty && d.method && (d.disposition_pic || '').trim() && d.status === 'DISPOSED_COMPLETED' && !d.remaining_qty;
  }).length;
  const issues = Object.values(ecn.issues || {});
  const issuesOk = issues.filter((i) => i.status === 'RESOLVED').length;
  const by = (gate) => reasons.filter((r) => r.gate === gate);
  return [
    { key: 'SIGNOFF_AND_FEEDBACK', done: signedOk, total: required.length, reasons: by('SIGNOFF_AND_FEEDBACK') },
    { key: 'DISPOSITION', done: dispOk, total: items.length, reasons: by('DISPOSITION') },
    { key: 'ISSUES', done: issuesOk, total: issues.length, reasons: by('ISSUES') },
  ].map((g) => ({ ...g, ...GATES[g.key], pct: g.total ? Math.round((100 * g.done) / g.total) : 100, ok: !g.reasons.length }));
}

export function gatesView(ecn, closure) {
  const executing = ['ECN_RELEASED_SIGNING', 'QUALITY_TRACKING', 'CLOSED_ARCHIVED'].includes(ecn.status);
  return html`<div class="gates">${gateSummary(ecn, closure).map((g) => {
    const cls = !executing ? 'na' : g.ok ? 'ok' : '';
    return html`<div class="gate ${cls}">
      <div class="row"><span class="light"></span><b>${g.title}</b><span class="ml-auto dim">${icon(g.icon)}</span></div>
      <div class="g-pct">${g.pct}%<small class="dim small"> ${g.done}/${g.total}</small></div>
      ${meter(g.pct, g.ok ? 'green' : 'red')}
      <div class="tiny mute mt8">${g.sub}</div>
      ${g.reasons.length ? html`<ul>${g.reasons.map((r) => html`<li>${r.department ? `[${r.department}] ` : ''}${r.item_id ? `[${fieldLabel(r.item_id)}] ` : ''}${r.issue_id ? `[异常 ${r.issue_id.slice(0, 6)}] ` : ''}${r.reason}</li>`)}</ul>` : ''}
    </div>`;
  })}</div>`;
}

/** Pending actions for the current operator on one ECN. */
export function todosFor(ecn, dept = state.role.dept) {
  const out = [];
  const st = ecn.status;
  if (st === 'DRAFT' && (ecn.initiator_department === dept || ['业务部', '工程部', '品质部'].includes(dept))) out.push({ kind: '补全并提交', ico: 'edit', color: 'slate', tab: 'form' });
  if (['INVENTORY_AND_EVALUATION', 'PENDING_FINAL_APPROVAL'].includes(st)) {
    const review = ecn.feasibility_reviews?.[dept];
    if (review?.required && review.approved == null && review.assigned_at && !ecn.final_approval?.approved_at) out.push({ kind: '可行性会签', ico: 'users', color: 'blue', tab: 'review' });
  }
  if (st === 'PENDING_FINAL_APPROVAL' && dept === '副总经理' && !ecn.final_approval?.approved_at) out.push({ kind: '最终核准', ico: 'stamp', color: 'violet', tab: 'review' });
  if (st === 'PENDING_FINAL_APPROVAL' && ecn.final_approval?.approved_at && ['开发部', '工程部'].includes(dept)) out.push({ kind: '发布 ECN', ico: 'send', color: 'green', tab: 'review' });
  if (['ECN_RELEASED_SIGNING', 'QUALITY_TRACKING'].includes(st)) {
    for (const task of ecn.required_signoffs || []) {
      const so = ecn.ecn_release?.department_signoffs?.[task];
      if (SIGNOFF_DEPT[task] === dept && !(so?.signed && so?.execution_feedback)) out.push({ kind: `${task}签收反馈`, ico: 'check', color: 'amber', tab: 'exec' });
    }
    const open = Object.values(ecn.issues || {}).filter((i) => i.status !== 'RESOLVED').length;
    if (open && dept === '品质部') out.push({ kind: `${open} 项异常待闭环`, ico: 'alert', color: 'red', tab: 'exec' });
  }
  if (st === 'QUALITY_TRACKING' && ['品质部', '副总经理'].includes(dept)) out.push({ kind: '结案门禁复核', ico: 'archive', color: 'cyan', tab: 'rules' });
  if (st === 'REJECTED_RETURNED' && (ecn.returned_to_department === dept || (!ecn.returned_to_department && ['业务部', '工程部'].includes(dept)))) {
    out.push({ kind: '退回修订重提', ico: 'refresh', color: 'orange', tab: 'rules' });
  } else if (st === 'REJECTED_RETURNED' && ecn.notify_sales_on_return && dept === '业务部') {
    out.push({ kind: '涉客退回抄送', ico: 'bell', color: 'orange', tab: 'rules' });
  }
  return out;
}

export function timeAgo(value) {
  if (!value) return '';
  const diff = (Date.now() - new Date(value).getTime()) / 1000;
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)} 天前`;
  return fmtTime(value).slice(0, 10);
}

export { fmtPct };
