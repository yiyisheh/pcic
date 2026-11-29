// AI 智能评估与风险 Copilot：validation / routing / copilot 三类评估 + ACCEPT / MODIFY / OVERRIDE 人工复核
import { POST, ecnUrl } from '../api.js';
import { state } from '../state.js';
import { WARNING_LABELS, RISKS, CHANGE_TYPES, DISPOSITION_METHODS, REVIEW_DEPTS, REVIEWERS, displayActor } from '../constants.js';
import { html, raw, icon, mount, delegate, act, openModal, opts, fmtNum, fmtMoney, fmtPct, display, empty, toast } from '../ui.js';
import { aiEngineBadge, explain, conf, levelBadge, ruleChips, fieldLabel, STOCK_STATES } from '../components.js';

const KINDS = {
  validation: { n: 1, title: '缺漏校验与存量自动归集', sub: '表头漏填推理 · WMS/ERP/MES 存量归集 · 合规预警', ico: 'search', draftOnly: true },
  routing: { n: 2, title: '变更类型识别与制度驱动动态路由', sub: '简单/复杂判定 · 必审部门推荐 · YL-SL3-001 条款引用', ico: 'git', draftOnly: true },
  copilot: { n: 3, title: '四维风险量化与存量处置建议', sub: '交期 · 成本 · 质量与检测设备 · 物料齐套 · 处置责任人', ico: 'target', draftOnly: false },
};
const DECISION_STYLE = { ACCEPT: ['人工确认录入', 'b-green', 'check'], MODIFY: ['人工核对并修正录入', 'b-amber', 'edit'], OVERRIDE: ['人工驳回并手写决定', 'b-red', 'xcircle'] };

export function render(root, { ecn, reload, rawEcn }) {
  const closed = ecn.status === 'CLOSED_ARCHIVED';
  mount(root, html`
    <div class="ai-hero">
      <h2>${icon('sparkles')}AI 辅助评估参考（人工清醒决策 · 责任在人）</h2>
      <p>AI 基于 YL-SL3-001 制度条款、真实 PDF/Excel 原单、WMS/ERP/MES 数据给出<b>非侵入式辅助参考</b>。为杜绝“盲目一键采纳”引发质量事故，系统<b>已禁用无脑一键采纳</b>：
        业务人员必须在清醒核对后点击<b>「人工核对并录入决定」</b>或<b>「驳回 AI 参考并手写意见」</b>，且必须签署复核理由，最终责任归属签核人。</p>
      <div class="principles"><span>${icon('eye')}可解释：Confidence · Explanation · Rule References</span><span>${icon('user')}禁绝一键橡皮图章：强制人工核对与手写意见</span>
        <span>${icon('lock')}制度硬规则（B/0 财务末位必审）不可免除</span><span>${icon('history')}原单快照 vs 人工最终决定全程留痕</span></div>
    </div>
    ${Object.entries(KINDS).map(([kind, meta]) => panel(ecn, kind, meta, closed))}`);

  delegate(root, 'click', '[data-gen]', async (e, btn) => {
    const kind = btn.dataset.gen;
    const ok = await act(btn, () => POST(ecnUrl(ecn.ecn_id, `/assessments/${kind}`), undefined, { desens: true }));
    if (ok) reload(`${KINDS[kind].title}：AI 辅助参考已生成`);
  });

  delegate(root, 'click', '[data-decide]', async (e, btn) => {
    const [kind, decision] = btn.dataset.decide.split(':');
    const bar = btn.closest('.decision-bar');
    const opinion = bar.querySelector('textarea').value.trim() || null;
    if (decision === 'OVERRIDE' && !opinion) {
      toast('驳回 AI 参考必须手写业务判断意见', 'warn');
      bar.querySelector('textarea').focus();
      return;
    }
    if (decision === 'MODIFY') {
      const fresh = state.desensitize ? await rawEcn() : ecn;
      const done = await modifyModal(fresh, kind, opinion);
      if (done) reload('已完成人工清醒核对并录入决定（审计已留痕）');
      return;
    }
    const ok = await act(btn, () => POST(ecnUrl(ecn.ecn_id, `/assessments/${kind}/review`), { decision, opinion }));
    if (ok) reload('已驳回 AI 参考并记录人工决定（AI_OVERRIDE 已留痕）');
  });
}

function panel(ecn, kind, meta, closed) {
  const entry = ecn.ai_assessments?.[kind];
  const rec = entry?.recommendation;
  const effective = entry?.effective_review;
  const current = entry?.current_review;
  const notDraft = meta.draftOnly && ecn.status !== 'DRAFT';
  return html`<section class="ai-panel">
    <div class="ai-h row wrap"><span class="ai-num">${meta.n}</span>
      <div class="grow"><h3>${meta.title}</h3><div class="sub">${meta.sub} · <span class="mono">POST /assessments/${kind}</span></div></div>
      ${aiEngineBadge(rec?.ai_engine)}
      ${rec ? conf(rec.confidence) : ''}
      ${current ? decisionBadge(current) : rec ? html`<span class="badge b-slate">仅供参考 · 待人工核对</span>` : ''}
      <button class="btn btn-sm" data-gen="${kind}" ${raw(closed ? 'disabled' : '')}>${icon(rec ? 'refresh' : 'sparkles')}${rec ? '重新生成参考' : '生成 AI 参考'}</button>
    </div>
    <div class="ai-body">${rec ? html`${body(kind, rec, ecn)}${engineInsight(rec.ai_engine)}<div class="mt12">${explain(rec, { label: '总体依据' })}</div>`
      : empty(closed ? '归档单不可新增评估' : '尚未生成，点击右上角「生成 AI 参考」', 'sparkles')}</div>
    ${rec ? html`<div class="decision-bar">
      <div class="dec-label">人工清醒决策<b>${effective ? DECISION_STYLE[effective.decision][0] : '未复核'}</b>${effective?.actor ? html`<span>责任人：${displayActor(effective.actor)}</span>` : ''}</div>
      <div class="opinion"><textarea class="textarea" placeholder="请手工输入含“通过”的核对依据或驳回理由（必填，确保责任在人）"></textarea></div>
      <button class="btn btn-warn" data-decide="${kind}:MODIFY" ${raw(closed || notDraft ? 'disabled' : '')} title="${notDraft ? '表头及路由建议应在提交前复核' : '打开人工逐项核对弹窗'}">${icon('edit')}人工逐项核对并录入决定</button>
      <button class="btn btn-outline-danger" data-decide="${kind}:OVERRIDE" ${raw(closed ? 'disabled' : '')} title="驳回 AI 参考并手写意见 (OVERRIDE)">${icon('xcircle')}驳回参考并手写决定</button>
      ${notDraft ? html`<div class="tiny mute" style="flex-basis:100%">${icon('lock')} 单据已提交：表头 / 路由参考仅可驳回留痕（录入须在草稿阶段）</div>` : ''}
    </div>` : ''}
    ${(entry?.human_reviews || []).length ? html`<div class="ai-body" style="border-top:1px solid var(--border)"><div class="section-title">${icon('history')}人工复核责任记录</div>
      <div class="review-log">${entry.human_reviews.map((r) => html`<div class="rl">${decisionBadge(r)}<b>${displayActor(r.actor)}</b>
        <span class="dim">${r.opinion || '—'}</span>
        ${Object.keys(r.applied || {}).length ? html`<span class="chips ml-auto">${Object.entries(r.applied).map(([k, v]) => html`<span class="chip data">${fieldLabel(k)}=${display(typeof v === 'object' && !Array.isArray(v) ? Object.values(v).join('/') : v)}</span>`)}</span>` : ''}</div>`)}</div></div>` : ''}
  </section>`;
}

function engineInsight(engine) {
  const { ai_insight: insight, risk_insights: risks, reasoning_summary: reasoning } = engine || {};
  if (!insight && !risks?.length && !reasoning) return '';
  const engineName = engine.model === 'deepseek-flash' ? 'DeepSeek Flash' : engine.model || engine.provider;
  return html`<div class="callout info mt12">${icon('sparkles')}<div>
    <b>AI 深度推理洞察${engineName ? ` (${engineName})` : ''}</b>
    ${insight ? html`<div class="mt8">${insight}</div>` : ''}
    ${risks?.length ? html`<ul class="mt8">${risks.map((risk) => html`<li>${risk}</li>`)}</ul>` : ''}
    ${reasoning ? html`<div class="small text-2 mt8">${reasoning}</div>` : ''}
  </div></div>`;
}

function decisionBadge(review) {
  const [label, cls, ico] = DECISION_STYLE[review.decision] || [review.decision, 'b-slate', 'info'];
  return html`<span class="badge ${cls}">${icon(ico)}${label}</span>`;
}

function body(kind, rec, ecn) {
  if (kind === 'validation') return validationBody(rec);
  if (kind === 'routing') return routingBody(rec, ecn);
  return copilotBody(rec);
}

/* ---------------- 1 · validation ---------------- */
function validationBody(rec) {
  const candidates = Object.entries(rec.header_candidates || {});
  const ci = rec.cost_impact || {};
  return html`<div class="grid g2">
    <div class="col">
      <div class="section-title">${icon('alert')}表头漏填 (${(rec.missing_fields || []).length})</div>
      <div class="chips">${(rec.missing_fields || []).length ? rec.missing_fields.map((f) => html`<span class="badge b-red">${f}</span>`) : html`<span class="badge b-green">表头完整</span>`}</div>
      <div class="section-title mt12">${icon('sparkles')}AI 推理候选值（来自正文 / 图纸 / 客户主数据）</div>
      ${candidates.length ? html`<table class="tbl compact"><tbody>${candidates.map(([k, v]) => html`<tr><td class="dim">${fieldLabel(k)}</td><td><b class="mono c-violet">${v}</b></td></tr>`)}</tbody></table>`
        : html`<div class="dim small">无需推理补全</div>`}
      ${(rec.suppliers || []).length ? html`<div class="section-title mt12">${icon('truck')}附件识别供应商</div><div class="chips">${rec.suppliers.map((s) => html`<span class="chip data">${s}</span>`)}</div>` : ''}
      <div class="section-title mt12">${icon('dollar')}成本快照</div>
      <div class="kv"><dt>单价变动</dt><dd class="mono">${fmtMoney(ci.unit_delta_rmb)} ${ci.increase_pct != null ? html`(<span class="c-red">${fmtPct(ci.increase_pct, 2, true)}</span>)` : ''}</dd>
        <dt>潜在呆滞</dt><dd class="mono">${fmtMoney(ci.potential_scrap_rmb)}</dd><dt>合计影响</dt><dd class="mono bold">${fmtMoney(ci.total_rmb)}</dd></div>
    </div>
    <div class="col">
      <div class="section-title">${icon('shield')}合规预警 (${(rec.warnings || []).length})</div>
      ${(rec.warnings || []).length ? rec.warnings.map((w) => {
        const [label, sev] = WARNING_LABELS[w.code] || [w.code, 'mid'];
        return html`<div class="warn-item ${sev === 'high' ? 'sev-high' : ''}"><span class="w-ico">${icon('alert')}</span>
          <div class="grow"><div class="row wrap"><b>${label}</b><span class="chip">${w.code}</span><span class="ml-auto">${conf(w.confidence)}</span></div>
          <div class="small text-2 mt8">${w.explanation}</div><div class="mt8">${ruleChips(w.rule_references)}</div></div></div>`;
      }) : empty('未发现合规风险', 'checkc')}
    </div>
  </div>
  ${rec.supply_demand_analysis ? html`<div class="section-title mt16">${icon('git')}新旧料供求关系与动态切换顺序分析</div>
    <div class="callout ${rec.supply_demand_analysis.strategy === 'PROCURE_NEW_FIRST_THEN_STOP_OLD' ? 'warn' : rec.supply_demand_analysis.strategy === 'IMMEDIATE_FREEZE_AND_PROCURE' ? 'danger' : 'info'}">
      ${icon('alert')}
      <div class="grow">
        <div class="row wrap"><b>推荐策略：${rec.supply_demand_analysis.strategy_label}</b>
          <span class="badge b-slate mono">首张适用工单：${rec.supply_demand_analysis.first_applicable_work_order}</span>
          <span class="badge b-slate">旧料可撑 ${rec.supply_demand_analysis.old_stock_runout_days} 天 vs 新料周期 ${rec.supply_demand_analysis.new_material_lead_time_days} 天</span></div>
        <div class="small mt8">${rec.supply_demand_analysis.summary}</div>
        <div class="small mt8"><b>动态执行顺序：</b>${(rec.supply_demand_analysis.recommended_sequence || []).map((s, idx) => `${idx + 1}. ${s}`).join('  →  ')}</div>
      </div>
    </div>` : ''}
  ${(rec.inventory_checks || []).length ? html`<div class="section-title mt16">四方库存核查</div>
    <div class="table-wrap"><table class="tbl compact"><thead><tr><th>库存字段</th><th>数量</th><th>核查状态</th></tr></thead>
      <tbody>${rec.inventory_checks.map((row) => html`<tr><td>${fieldLabel(row.item_id)}</td><td>${fmtNum(row.quantity)}</td>
        <td>${STOCK_STATES[row.status] || '已记录'}${row.paper_status === 'BLANK' ? ' · 原单留空' : ''}</td></tr>`)}</tbody></table></div>` : ''}
  <div class="section-title mt16">${icon('database')}WMS / ERP / MES 存量自动归集候选</div>
  <div class="table-wrap"><table class="tbl compact"><thead><tr><th>料号</th><th>类别</th><th class="num">WMS 现存</th><th class="num">在制</th><th class="num">采购在途</th><th class="num">已下单在制</th><th class="num">MES 排产</th><th>PO</th><th>依据</th></tr></thead>
    <tbody>${(rec.inventory_candidates || []).map((c) => html`<tr class="${c.stock_status === 'PENDING_CHECK' ? 'row-warn' : ''}">
      <td class="mono bold">${c.item_id}</td><td><span class="badge ${c.category === 'FINISHED' ? 'b-green' : c.category === 'SEMI_FINISHED' ? 'b-blue' : 'b-slate'}">${{ FINISHED: '成品', SEMI_FINISHED: '半成品', RAW_MATERIAL: '原材料/包材' }[c.category] || c.category}</span></td>
      <td class="num">${fmtNum(c.stock_qty)}${STOCK_STATES[c.stock_status] ? html`<div class="tiny dim">${STOCK_STATES[c.stock_status]}</div>` : ''}</td><td class="num">${fmtNum(c.wip_qty)}</td><td class="num">${fmtNum(c.in_transit_qty)}</td>
      <td class="num">${fmtNum(c.ordered_wip_qty)}</td><td class="num">${fmtNum(c.scheduled_qty)}</td>
      <td class="tiny mono">${(c.purchase_orders || []).map((p) => p.po_id).join(', ') || '—'}</td><td>${ruleChips(c.rule_references)}</td></tr>`)}</tbody></table></div>`;
}

/* ---------------- 2 · routing ---------------- */
function routingBody(rec, ecn) {
  const depts = Object.entries(rec.departments || {});
  return html`<div class="row wrap mb12">
      <span class="badge lg ${rec.complexity === 'COMPLEX' ? 'b-red' : 'b-green'}">${rec.complexity === 'COMPLEX' ? '复杂变更 COMPLEX' : '简单变更 SIMPLE'}</span>
      <span class="dim">识别变更类别：</span><span class="chips">${(rec.change_types || []).map((t) => html`<span class="chip rule">${t}</span>`)}</span>
      <span class="dim ml-auto">当前单据类别：</span><span class="chips">${(ecn.change_types || []).map((t) => html`<span class="chip">${t}</span>`)}</span></div>
    <div class="flow mb12">${(rec.stages || []).map((s, i) => html`${i ? html`<span class="arrow">${icon('arrow')}</span>` : ''}
      <div class="stage"><div class="st-mode">${s.mode === 'PARALLEL' ? '并行会签 PARALLEL' : '串行 SERIAL'}</div><b>${s.departments.join(' · ')}</b></div>`)}</div>
    <div class="grid g4">${depts.map(([name, n]) => html`<div class="sugg ${n.required ? (n.rule_references.some((r) => r.includes('B/0')) ? 'lv-HIGH' : 'lv-MEDIUM') : 'lv-LOW'}">
      <div class="s-head"><b class="s-title">${name}</b><span class="ml-auto badge ${n.required ? 'b-cyan' : 'b-slate'}">${n.required ? '必审' : '可免审'}</span></div>
      <div class="small text-2">${n.explanation}</div><div class="mt8">${ruleChips(n.rule_references)}</div></div>`)}</div>
    <div class="grid g2 mt12">
      <div><div class="section-title">${icon('list')}工厂配置必填字段</div><div class="chips">${(rec.required_fields || []).length ? rec.required_fields.map((f) => html`<span class="chip">${fieldLabel(f)}</span>`) : html`<span class="dim small">无额外必填</span>`}</div></div>
      <div><div class="section-title">${icon('bell')}ECN 通知签收部门</div><div class="chips">${(rec.notification_departments || []).map((d) => html`<span class="chip">${d}</span>`)}</div></div>
    </div>`;
}

/* ---------------- 3 · copilot ---------------- */
function riskMetric(key, r) {
  if (key === 'delivery') return html`<div class="s-metric">${r.impact_days}<small class="dim small"> 天</small></div>
    <div class="small dim">最大采购周期 ${r.max_lead_time_days} 天 · 返工 ${r.rework_hours} h</div>
    ${(r.missing_supply_eta || []).length ? html`<div class="small c-red mt8">无到货承诺：${r.missing_supply_eta.join('、')}</div>` : ''}`;
  if (key === 'cost') return html`<div class="s-metric">${fmtMoney(r.total_rmb)}</div>
    <div class="small">单价 ${display(r.original_price)} → ${display(r.current_price)} 元 · 涨幅 <b class="c-red">${r.increase_pct != null ? fmtPct(r.increase_pct, 2, true) : '新增'}</b></div>
    <div class="small dim">订单量 ${fmtNum(r.order_qty)} · 潜在呆滞 <b class="c-amber">${fmtMoney(r.potential_scrap_rmb)}</b> · 返工 ${fmtMoney(r.estimated_rework_rmb)}</div>`;
  if (key === 'quality_compliance') return html`<div class="s-metric">${r.matched_equipment_count}/${r.requirement_count}<small class="dim small"> 设备匹配</small></div>
    ${(r.checks || []).length ? html`<table class="tbl compact mt8"><tbody>${r.checks.map((c) => html`<tr><td><b>${c.requirement}</b></td>
      <td>${c.equipment ? html`<span class="c-green">${icon('check')}${c.equipment}</span>` : html`<span class="c-red">${icon('alert')}需外部认证/送检</span>`}</td></tr>`)}</tbody></table>`
      : html`<div class="small dim">未识别认证/测试指标</div>`}`;
  return html`<div class="s-metric">${(r.zero_stock_items || []).length}/${r.checked_item_count}<small class="dim small"> 零库存</small></div>
    <div class="chips mt8">${(r.zero_stock_items || []).map((i) => html`<span class="badge b-red">${i}</span>`)}</div>`;
}

function copilotBody(rec) {
  const risks = rec.risks || {};
  return html`<div class="grid g4">${Object.entries(RISKS).map(([key, meta]) => {
    const r = risks[key];
    if (!r) return '';
    return html`<div class="sugg lv-${r.level}">
      <div class="s-head">${icon(meta.icon)}<b class="s-title">${meta.title}</b><span class="ml-auto">${levelBadge(r.level)}</span></div>
      ${riskMetric(key, r)}
      ${r.calculation ? html`<div class="s-calc">${r.calculation}</div>` : ''}
      <div class="mt8">${explain(r)}</div></div>`;
  })}</div>
  <div class="section-title mt16">${icon('box')}AI 推荐存量处置方式与责任人</div>
  ${(rec.disposition_recommendations || []).length ? html`<div class="table-wrap"><table class="tbl compact"><thead><tr><th>存量项</th><th class="num">数量</th><th>推荐方式</th><th>责任人</th><th>置信度</th><th>推理依据</th><th>引用</th></tr></thead>
    <tbody>${rec.disposition_recommendations.map((d) => html`<tr><td><b>${fieldLabel(d.item_id)}</b></td><td class="num">${fmtNum(d.quantity)}</td>
      <td><span class="badge b-violet">${d.method}</span></td><td>${d.disposition_pic}</td><td>${conf(d.confidence)}</td><td class="small">${d.explanation}</td><td>${ruleChips(d.rule_references)}</td></tr>`)}</tbody></table></div>`
    : empty('无非零存量，无需处置', 'checkc')}`;
}

/* ---------------- MODIFY editors ---------------- */
async function modifyModal(ecn, kind, opinion) {
  const rec = ecn.ai_assessments?.[kind]?.recommendation || {};
  let bodyView;
  if (kind === 'validation') {
    const c = rec.header_candidates || {};
    bodyView = html`<div class="callout info mb12 small">${icon('info')}<div>以 AI 候选值为基础修改；仅提交与候选不同的字段（MODIFY changes），其余候选值同时采纳。</div></div>
      <div class="form-grid">${['customer_name', 'customer_id', 'product_code', 'customer_part_no'].map((k) => html`<div class="field"><label>${fieldLabel(k)}</label>
        <input class="input mono" name="${k}" value="${c[k] ?? ecn[k] ?? ''}" data-orig="${c[k] ?? ''}"></div>`)}</div>`;
  } else if (kind === 'routing') {
    bodyView = html`<div class="callout info mb12 small">${icon('info')}<div>可人工修正变更分类；必审部门由制度与工厂配置决定，<b>B/0 财务必审不可被免除</b>。</div></div>
      <div class="checks">${CHANGE_TYPES.map((t) => html`<label class="check"><input type="checkbox" data-multi name="change_types" value="${t}" ${raw((rec.change_types || []).includes(t) ? 'checked' : '')}>${t}</label>`)}</div>`;
  } else {
    const rows = rec.disposition_recommendations || [];
    if (!rows.length) { toast('无可修改的处置建议', 'warn'); return null; }
    bodyView = html`<table class="tbl compact"><thead><tr><th>存量项</th><th class="num">数量</th><th>处置方式</th><th>责任人</th></tr></thead><tbody>
      ${rows.map((d) => html`<tr><td>${fieldLabel(d.item_id)}</td><td class="num">${fmtNum(d.quantity)}</td>
        <td><select class="select sm" name="m::${d.item_id}" data-orig="${d.method}">${opts(DISPOSITION_METHODS, d.method)}</select></td>
        <td><input class="input sm" name="p::${d.item_id}" value="${d.disposition_pic}" data-orig="${d.disposition_pic}" list="pic-list"></td></tr>`)}
      </tbody></table><datalist id="pic-list">${REVIEW_DEPTS.map((d) => html`<option value="${REVIEWERS[d]}">${d}</option>`)}</datalist>`;
  }
  return openModal({
    title: `人工清醒核对并录入决定 · ${KINDS[kind].title}`, icon: 'edit', wide: kind === 'copilot', submitText: '确认人工核对决定', submitClass: 'btn-warn',
    body: html`${bodyView}<div class="field mt12"><label>人工核对依据 / 责任签署意见（须手工输入“通过”） <span class="req">*</span></label><textarea class="textarea" name="opinion" placeholder="请手工输入含“通过”的核对结论，如：已核对原单图纸第2页，复核通过">${opinion || ''}</textarea></div>`,
    onSubmit: (data, form) => {
      const text = (data.opinion || '').trim();
      if (!text) throw new Error('必须填写人工核对依据/签署意见，确保责任在人');
      if (!text.includes('通过')) throw new Error('为确保清醒决策、杜绝盲从，复核意见必须由员工手工输入“通过”字样');
      let changes = {};
      if (kind === 'validation') {
        for (const k of ['customer_name', 'customer_id', 'product_code', 'customer_part_no']) {
          const input = form.elements[k];
          if (data[k] && data[k] !== input.dataset.orig) changes[k] = data[k];
        }
      } else if (kind === 'routing') {
        changes = { change_types: data.change_types || [] };
        if (JSON.stringify([...changes.change_types].sort()) === JSON.stringify([...(rec.change_types || [])].sort())) changes = {};
      } else {
        for (const el of form.elements) {
          if (!el.name || !el.name.includes('::') || el.value === el.dataset.orig) continue;
          const [p, item] = el.name.split('::');
          changes[item] = { ...(changes[item] || {}), [p === 'm' ? 'method' : 'disposition_pic']: el.value.trim() };
        }
      }
      const decision = Object.keys(changes).length ? 'MODIFY' : 'ACCEPT';
      const payload = decision === 'MODIFY' ? { decision, changes, opinion: data.opinion } : { decision, opinion: data.opinion };
      return POST(ecnUrl(ecn.ecn_id, `/assessments/${kind}/review`), payload);
    },
  });
}
