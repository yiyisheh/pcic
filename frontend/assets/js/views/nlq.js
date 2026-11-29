// 自然语言交互查询助手（POST /api/nlq）：预设高频问题 + 结构化结果渲染
import { POST } from '../api.js';
import { state, session } from '../state.js';
import { NLQ_PRESETS, RISKS } from '../constants.js';
import { html, icon, mount, delegate, errMsg, fmtMoney, fmtPct, fmtNum, fmtDate } from '../ui.js';
import { aiEngineBadge, hbars, levelBadge, diffTable, statusBadge, kpi, fieldLabel, STOCK_STATES } from '../components.js';

const INTENT = {
  CUSTOMER_FREQUENCY: '客户变更频次', CHANGE_RISK: '变更成本与风险',
  PRODUCT_HISTORY: '产品变更历史', AI_INSIGHT: '变更数据洞察',
};
const INSIGHT_FIELDS = {
  as_of: '统计日期', ecn_count: '变更单总数', status_counts: '变更状态分布',
  pending_approvals: '待审批单据', inventory_state_counts: '库存核实状态',
  disposition_status_counts: '存量处置状态', inventory_records: '库存与处置记录',
  departments: '待审批部门', ecn_id: '变更单号', dispositions: '存量处置',
  suppliers: '供应商', bill_of_materials: '物料清单', sla_event_count: 'SLA 事件数',
  RECORDED: '已记录库存', ...STOCK_STATES,
};

export async function render(root, params, ctx) {
  const history = session('nlq.history') || [];
  mount(root, html`
    <div class="page-h"><div><h1>自然语言查询助手</h1><div class="sub">用业务语言提问：产品变更历史、单价涨幅与风险、客户变更频次 · 回答附结构化数据与引用单据</div></div>
      <div class="actions"><button class="btn btn-ghost" data-act="clear">${icon('x')}清空对话</button></div></div>
    <div class="card"><div class="chat">
      <div class="chat-log" id="log"></div>
      <div style="padding:0 12px 10px"><div class="presets">${NLQ_PRESETS.map((q) => html`<button class="preset" data-q="${q}">${icon('sparkles')} ${q}</button>`)}</div></div>
      <form class="chat-input" id="ask"><input class="input" name="q" placeholder="例如：查一下KT0469近半年改过几次、改了什么" autocomplete="off">
        <button class="btn btn-primary btn-lg">${icon('send')}提问</button></form>
    </div></div>`);
  const log = root.querySelector('#log');

  const push = (item) => {
    history.push(item);
    session('nlq.history', history.slice(-30));
  };
  const bubble = (item) => (item.role === 'user'
    ? html`<div class="msg user"><span class="who">${icon('user')}</span><div class="bubble">${item.text}<div class="tiny mute mt8">${item.who}</div></div></div>`
    : html`<div class="msg"><span class="who">${icon('sparkles')}</span><div class="bubble">${item.error
      ? html`<div class="c-red">${icon('alert')} ${item.error}</div><div class="small dim mt8">可尝试：输入产品品号（KT0469）、"单价 / 风险"、"各客户变更频次"。</div>`
      : answer(item.data, ctx)}</div></div>`);
  const draw = () => {
    mount(log, html`${history.length ? history.map(bubble) : html`<div class="msg"><span class="who">${icon('sparkles')}</span><div class="bubble">
      您好，我是 PCIC 变更数据助手。可以问我：<b>某产品改过几次、改了什么</b>；<b>某单采购单价涨了多少、有哪些风险</b>；<b>各客户的变更频次</b>。点击下方预设问题快速体验。
      ${state.desensitize ? html`<div class="small c-amber mt8">${icon('eyeoff')} 对外脱敏已开启，回答中的人员 / 客户 / 单价将被掩码。</div>` : ''}</div></div>`}`);
    log.scrollTop = log.scrollHeight;
  };

  async function ask(query) {
    if (!query) return;
    push({ role: 'user', text: query, who: `${state.role.dept} · ${state.role.actor}` });
    draw();
    log.insertAdjacentHTML('beforeend', '<div class="msg" id="typing"><span class="who"></span><div class="bubble typing"><span></span><span></span><span></span></div></div>');
    log.scrollTop = log.scrollHeight;
    try {
      const data = await POST('/api/nlq', { query }, { desens: true });
      push({ role: 'bot', data });
    } catch (error) {
      push({ role: 'bot', error: errMsg(error) });
    }
    draw();
  }

  root.querySelector('#ask').addEventListener('submit', (event) => {
    event.preventDefault();
    const q = event.target.q.value.trim();
    event.target.q.value = '';
    ask(q);
  });
  delegate(root, 'click', '[data-q]', (e, b) => ask(b.dataset.q));
  delegate(root, 'click', '[data-act="clear"]', () => { history.length = 0; session('nlq.history', null); draw(); });
  draw();
  if (params.q) ask(params.q);
}

function refs(list = []) {
  return html`<div class="row wrap mt12"><span class="tiny mute">引用单据：</span>${list.map((id) => html`<a class="chip" href="#/ecn/${encodeURIComponent(id)}">${id}</a>`)}</div>`;
}

function insightValue(value) {
  if (Array.isArray(value)) {
    return value.length ? html`<ul>${value.map((item) => html`<li>${insightValue(item)}</li>`)}</ul>` : '无记录';
  }
  if (value && typeof value === 'object') {
    const fields = Object.entries(value);
    return fields.length ? html`<dl class="kv">${fields.map(([key, item]) =>
      html`<dt>${INSIGHT_FIELDS[key] || fieldLabel(key)}</dt><dd>${insightValue(item)}</dd>`)}</dl>` : '无记录';
  }
  if (typeof value === 'boolean') return value ? '是' : '否';
  return value ?? '—';
}

function answer(data) {
  const head = html`<div class="row wrap gap8 mb8"><span class="badge b-violet">${INTENT[data.intent] || data.intent}</span>${aiEngineBadge(data.ai_meta)}</div>
    <div class="mb8"><b>${data.summary}</b></div>
    ${data.ai_analysis && data.ai_analysis !== data.summary ? html`<div class="callout info mb12">${icon('sparkles')}${data.ai_analysis}</div>` : ''}`;
  if (data.intent === 'AI_INSIGHT') {
    const { inventory_records: inventory, bill_of_materials: bom, ...summary } = data.answer || {};
    const details = [[INSIGHT_FIELDS.inventory_records, inventory], [INSIGHT_FIELDS.bill_of_materials, bom]];
    return html`${head}${insightValue(Array.isArray(data.answer) ? data.answer : summary)}
      ${details.map(([label, rows]) => rows?.length ? html`<details class="snap"><summary>${label}（${rows.length}）</summary>
        <div class="mt8">${insightValue(rows)}</div></details>` : '')}
      ${refs(data.references)}`;
  }
  if (data.intent === 'CUSTOMER_FREQUENCY') {
    return html`${head}<div style="min-width:420px">${hbars(data.answer.map((r) => ({ label: r.customer_name || r.customer_id || '未识别', value: r.count })), { fmt: (v) => `${v} 次` })}</div>${refs(data.references)}`;
  }
  if (data.intent === 'CHANGE_RISK') {
    const c = data.answer.cost || {};
    const risks = data.answer.risks || {};
    return html`${head}
      <div class="grid g4 mt8" style="min-width:640px">
        ${kpi('单价', html`${c.original_price ?? '—'}→${c.current_price ?? '—'}`, { ico: 'dollar', foot: `每件 ${fmtMoney(c.unit_delta_rmb)}` })}
        ${kpi('涨幅', c.increase_pct == null ? '新增' : fmtPct(c.increase_pct, 2, true), { ico: 'chart', color: 'var(--red)' })}
        ${kpi('潜在呆滞', fmtMoney(c.potential_scrap_rmb), { ico: 'box', color: 'var(--amber)', foot: `旧料 ${fmtNum(c.old_material_qty)}` })}
        ${kpi('合计影响', fmtMoney(c.total_rmb), { ico: 'alert', color: 'var(--violet)', foot: `订单量 ${fmtNum(c.order_qty)}` })}
      </div>
      <div class="grid g2 mt12">${Object.entries(RISKS).map(([k, meta]) => risks[k] ? html`<div class="sugg lv-${risks[k].level}">
        <div class="s-head">${icon(meta.icon)}<b class="s-title">${meta.title}</b><span class="ml-auto">${levelBadge(risks[k].level)}</span></div>
        <div class="small text-2">${risks[k].explanation}</div>${risks[k].calculation ? html`<div class="s-calc">${risks[k].calculation}</div>` : ''}
        ${k === 'quality_compliance' && risks[k].checks?.length ? html`<div class="chips">${risks[k].checks.map((x) => html`<span class="chip">${x.requirement} → ${x.equipment || '外部送检'}</span>`)}</div>` : ''}
        ${k === 'material_kitting' && risks[k].zero_stock_items?.length ? html`<div class="chips">${risks[k].zero_stock_items.map((x) => html`<span class="badge b-red">${x}</span>`)}</div>` : ''}</div>` : '')}</div>
      ${refs(data.references)}`;
  }
  if (data.intent === 'PRODUCT_HISTORY') {
    const changes = data.answer.changes || [];
    return html`${head}<div class="timeline mt8" style="min-width:520px">${changes.map((c) => html`<div class="tl-item"><span class="tl-dot">${icon('git')}</span>
      <div class="tl-card"><div class="tl-h"><b class="mono">${c.base_product_version || '初始'} → ${c.product_version || '—'}</b>${statusBadge(c.status)}
        <a class="mono small" href="#/ecn/${encodeURIComponent(c.ecn_id)}">${c.ecn_id}</a><span class="tl-time">${fmtDate(c.apply_date)}</span></div>
        <div class="small text-2 mt8">${c.before_change || '—'} <span class="c-accent">→</span> ${c.after_change || '—'}</div>
        ${c.diff?.length ? html`<details class="snap"><summary>字段 Diff (${c.diff.length})</summary><div class="mt8">${diffTable(c.diff)}</div></details>` : ''}</div></div>`)}</div>
      ${refs(data.references)}`;
  }
  return html`${head}<pre class="pre small">${JSON.stringify(data.answer, null, 2)}</pre>`;
}
