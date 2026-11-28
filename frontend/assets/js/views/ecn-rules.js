// 三条开放设计规则：① 退回修改重审 Diff ② SLA 超时升级与代办授权 ③ 三个 100% 结案门禁
import { GET, POST, ecnUrl, enc, rules } from '../api.js';
import { state, isRole } from '../state.js';
import { CHANGE_TYPES, REVIEWERS, STATES, TRIGGER_OPTIONS, TRIGGERS, displayActor, displayDept } from '../constants.js';
import { html, raw, icon, mount, delegate, act, openModal, opts, fmtTime, toLocalInput, toIso, empty, toast } from '../ui.js';
import { diffTable, gatesView, clockView } from '../components.js';

const EVALUATING = ['INVENTORY_AND_EVALUATION', 'PENDING_FINAL_APPROVAL'];

function pendingTasks(ecn) {
  const tasks = Object.entries(ecn.feasibility_reviews || {})
    .filter(([, r]) => r.required && r.approved == null && r.assigned_at).map(([k, r]) => [k, r.assigned_at]);
  const fa = ecn.final_approval || {};
  if (ecn.status === 'PENDING_FINAL_APPROVAL' && !fa.approved_at && fa.assigned_at) tasks.push(['副总经理', fa.assigned_at]);
  return tasks;
}

export async function render(root, { ecn, closure, clock, reload, rawEcn }) {
  const cfg = await rules().catch(() => ({}));
  const rejected = ecn.status === 'REJECTED_RETURNED';
  const evaluating = EVALUATING.includes(ecn.status);
  const slaHours = ecn.urgency === 'URGENT' ? cfg.sla?.urgent_hours ?? 4 : cfg.sla?.normal_hours ?? 24;
  const tasks = pendingTasks(ecn);
  const canClose = closure?.can_close && isRole(...(cfg.closure?.authorized_roles || ['品质部', 'QC', '副总经理']));

  mount(root, html`
  <section class="card mb12 ${rejected ? 'glow' : ''}">
    <div class="card-h"><h3>${icon('refresh')}规则 1 · 一票否决退回 → 修改重审 Diff 预览与重提</h3>
      <span class="sub">仅修改商务字段（${(cfg.resubmission?.targeted_fields || ['cost_bearer', 'price_handling']).join('、')}）→ 业务和财务重审（含适用的加签）；涉及技术字段 → 全量重审</span></div>
    <div class="card-b">
      ${rejected ? html`<form id="resub" class="form-grid g3">
          <div class="field"><label>价格处理 <span class="chip">商务</span></label><select class="select" name="price_handling">${opts(['维持原价', '重报'], null, { empty: '加载中…' })}</select></div>
          <div class="field"><label>费用承担 <span class="chip">商务</span></label><select class="select" name="cost_bearer">${opts(['客户承担', '客户不承担', '公司承担', '双方分摊'], null, { empty: '加载中…' })}</select></div>
          <div class="field"><label>变更原因</label><select class="select" name="change_trigger">${opts(TRIGGER_OPTIONS, null)}</select></div>
          <div class="field full"><label>变更类别 <span class="chip">技术</span></label><div class="checks">${CHANGE_TYPES.map((t) => html`<label class="check"><input type="checkbox" data-multi name="change_types" value="${t}">${t}</label>`)}</div></div>
          <div class="field"><label>产品品号 <span class="chip">技术</span></label><input class="input mono" name="product_code"></div>
          <div class="field span2"><label>变更前状况 <span class="chip">技术</span></label><textarea class="textarea" name="before_change"></textarea></div>
          <div class="field full"><label>变更后状况 <span class="chip">技术</span></label><textarea class="textarea" name="after_change"></textarea></div>
          <div class="full row"><button type="button" class="btn" data-act="r1-preview">${icon('diff')}预览 Diff（resubmission-diff）</button>
            <button type="button" class="btn btn-warn" data-act="r1-submit">${icon('send')}一键重提（resubmit）</button>
            <span class="small dim ml-auto">当前版本 ${ecn.version} · 退回原因见会签矩阵 / 审计时间轴</span></div>
        </form><div id="r1-result" class="mt12"></div>`
      : html`<div class="callout info">${icon('info')}<div>当前状态「${STATES[ecn.status]?.label}」。当 ECN 被必审部门一票否决或副总判退进入 <b>一票否决退回</b> 后，可在此修订并预览重审范围。</div></div>`}
      ${(ecn.revision_history || []).length ? html`<div class="section-title mt16">${icon('history')}修订重审历史</div>
        ${ecn.revision_history.map((r) => html`<div class="tl-card mb8"><div class="tl-h"><span class="badge ${r.mode === 'TARGETED' ? 'b-amber' : 'b-red'}">${r.mode === 'TARGETED' ? '局部重审' : '全量重审'}</span>
          <b class="mono">${r.previous_version} → ${r.new_version}</b><span class="dim">重置：${(r.reset_departments || []).join('、')}</span></div><div class="mt8">${diffTable(r.diff)}</div></div>`)}` : ''}
    </div>
  </section>

  <section class="card mb12">
    <div class="card-h"><h3>${icon('bell')}规则 2 · SLA 超时催办 / 逐级升级 & 不在岗授权代办</h3>
      <span class="sub">${ecn.urgency === 'URGENT' ? '紧急' : '常规'} SLA ${slaHours}h：≥75% 催办 → 超时 1 级升级（主管 + PMC）→ 超 2 倍升级对应人类负责人（变更总负责人）；后台每 60s 自动扫描</span></div>
    <div class="card-b">${clockView(clock)}</div>
    <div class="card-b grid g2">
      <div class="col">
        <div class="section-title">${icon('clock')}待处理必审节点</div>
        ${tasks.length ? html`<table class="tbl compact"><thead><tr><th>节点</th><th>处理人</th><th>派发</th><th>截止</th><th>进度</th></tr></thead><tbody>
          ${tasks.map(([t, at]) => {
            const deadline = new Date(new Date(at).getTime() + slaHours * 3600e3);
            const pct = Math.min(300, ((Date.now() - new Date(at).getTime()) / (slaHours * 3600e3)) * 100);
            return html`<tr><td><b>${displayDept(t)}</b></td><td>${displayActor(REVIEWERS[t] || t)}</td><td class="mono tiny">${fmtTime(at)}</td><td class="mono tiny">${fmtTime(deadline)}</td>
              <td><span class="badge ${pct > 100 ? 'b-red' : pct >= 75 ? 'b-amber' : 'b-green'}">${pct.toFixed(0)}%</span></td></tr>`;
          })}</tbody></table>` : empty(evaluating ? '无待处理节点' : '审批计时已结束', 'clock')}
        <form class="row wrap mt8" id="sla-form"><span class="small dim">模拟检查时间 = 现在 +</span>
          <input class="input sm" type="number" name="hours" value="${slaHours * 1.2}" step="0.5" style="width:80px"><span class="small dim">小时</span>
          <button class="btn btn-sm btn-warn" ${raw(evaluating ? '' : 'disabled')}>${icon('zap')}触发 SLA 检查</button>
          <button type="button" class="btn btn-sm" data-act="delegate" ${raw(evaluating && tasks.length ? '' : 'disabled')}>${icon('user')}新增代办授权</button></form>
      </div>
      <div class="col">
        <div class="section-title">${icon('bell')}催办 / 升级事件 (${(ecn.sla_events || []).length})</div>
        ${(ecn.sla_events || []).length ? html`<div class="table-wrap"><table class="tbl compact"><thead><tr><th>节点</th><th>类型</th><th>级别</th><th>通知</th><th>处理人</th><th>截止</th></tr></thead><tbody>
          ${[...ecn.sla_events].reverse().map((e) => html`<tr class="${e.level >= 2 ? 'row-danger' : e.level ? 'row-warn' : ''}"><td><b>${displayDept(e.task)}</b><div class="tiny mute">v${e.version}</div></td>
            <td><span class="badge ${e.type === 'REMINDER' ? 'b-amber' : 'b-red'}">${e.type === 'REMINDER' ? '催办' : '升级'}</span></td><td class="mono">L${e.level}</td>
            <td class="small">${(e.recipients || []).map((r) => (r === '副总经理' ? '变更总负责人（对应业务线负责人）' : r)).join('、')}</td><td>${displayActor(e.assignee)}</td><td class="mono tiny">${fmtTime(e.deadline)}</td></tr>`)}</tbody></table></div>` : empty('暂无 SLA 事件', 'bell')}
        <div class="section-title mt12">${icon('user')}代办授权 (${(ecn.delegations || []).length})</div>
        ${(ecn.delegations || []).length ? html`<table class="tbl compact"><thead><tr><th>节点</th><th>原处理人 → 代办人</th><th>原因</th><th>有效期</th></tr></thead><tbody>
          ${ecn.delegations.map((d) => html`<tr><td><b>${displayDept(d.task)}</b></td><td>${displayActor(d.original_assignee)} → <b class="c-accent">${displayActor(d.delegate_to)}</b></td><td class="small">${d.reason}</td>
            <td class="mono tiny">${fmtTime(d.effective_from)}<br>${fmtTime(d.effective_until)}</td></tr>`)}</tbody></table>
          <div class="tiny mute mt8">代办人须通过右上角「自定义身份」以本人姓名 + 原部门登录处理。</div>` : html`<div class="dim small">无</div>`}
      </div>
    </div>
  </section>

  <section class="card">
    <div class="card-h"><h3>${icon('target')}规则 3 · 三个 100% 结案门禁</h3><span class="sub">${cfg.closure?.rule_reference || 'YL-SL3-001 §5.6'} · 授权：${(cfg.closure?.authorized_roles || ['品质部', 'QC', '副总经理']).map(displayDept).join(' / ')}</span>
      <span class="tools">${closure?.can_close ? html`<span class="badge lg b-green">门禁全部通过</span>` : html`<span class="badge lg b-red">未满足</span>`}</span></div>
    <div class="card-b">${gatesView(ecn, closure)}
      ${(closure?.reasons || []).some((r) => r.gate === 'WORKFLOW_STATE') ? html`<div class="callout warn mt12">${icon('alert')}<div>尚未进入品质追踪阶段。</div></div>` : ''}</div>
    <div class="card-f">${ecn.status === 'CLOSED_ARCHIVED' ? html`<span class="badge b-green">${icon('archive')}已于 ${fmtTime(ecn.closed_at)} 结案归档</span>`
      : html`<button class="btn btn-success" data-act="close" ${raw(canClose ? '' : 'disabled')}>${icon('archive')}品质部一键结案归档</button>
        <span class="small dim">${closure?.can_close && !canClose ? '需切换为品质部 / 变更总负责人' : ''}</span>`}</div>
  </section>`);

  /* ---- Rule 1 ---- */
  const form = root.querySelector('#resub');
  let original = null;
  if (form) {
    original = await rawEcn();
    form.price_handling.innerHTML = String(opts(['维持原价', '重报'], original.price_handling, { empty: '—' }));
    form.cost_bearer.innerHTML = String(opts(['客户承担', '客户不承担', '公司承担', '双方分摊'], original.cost_bearer, { empty: '—' }));
    form.change_trigger.value = TRIGGERS[original.change_trigger] || original.change_trigger || '';
    form.product_code.value = original.product_code || '';
    form.before_change.value = original.before_change || '';
    form.after_change.value = original.after_change || '';
    form.querySelectorAll('[name=change_types]').forEach((c) => { c.checked = (original.change_types || []).includes(c.value); });
  }
  const updates = () => {
    const data = {};
    const read = (k) => (form.elements[k].value.trim() || null);
    for (const k of ['price_handling', 'cost_bearer', 'product_code', 'before_change', 'after_change']) {
      if ((read(k) ?? null) !== (original[k] ?? null)) data[k] = read(k);
    }
    const trig = read('change_trigger');
    if (trig && trig !== (TRIGGERS[original.change_trigger] || original.change_trigger)) data.change_trigger = trig;
    const types = [...form.querySelectorAll('[name=change_types]:checked')].map((c) => c.value);
    if (JSON.stringify([...types].sort()) !== JSON.stringify([...(original.change_types || [])].sort())) data.change_types = types;
    return data;
  };
  const showResult = (r, done = false) => mount(root.querySelector('#r1-result'), html`<div class="callout ${r.mode === 'TARGETED' ? 'warn' : 'danger'}">${icon(r.mode === 'TARGETED' ? 'target' : 'refresh')}
    <div class="grow"><b>${r.mode === 'TARGETED' ? '局部重审 TARGETED' : '全量重审 FULL'}</b> · 版本 ${r.previous_version} → <b>${r.new_version}</b> · 将重置：${(r.reset_departments || []).join('、')}
    ${done ? html` · <span class="c-green">已重提</span>` : ''}<div class="mt8">${diffTable(r.diff)}</div></div></div>`);
  delegate(root, 'click', '[data-act="r1-preview"]', async (e, btn) => {
    const body = updates();
    if (!Object.keys(body).length) { toast('请先修改至少一个字段', 'warn'); return; }
    const r = await act(btn, () => POST(ecnUrl(ecn.ecn_id, '/resubmission-diff'), body, { desens: true }));
    if (r) showResult(r);
  });
  delegate(root, 'click', '[data-act="r1-submit"]', async (e, btn) => {
    const body = updates();
    if (!Object.keys(body).length) { toast('重提需要修改表单字段', 'warn'); return; }
    const r = await act(btn, () => POST(ecnUrl(ecn.ecn_id, '/resubmit'), body));
    if (r) reload(`${r.mode === 'TARGETED' ? '局部' : '全量'}重审已发起，版本 ${r.new_version}`);
  });

  /* ---- Rule 2 ---- */
  root.querySelector('#sla-form')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const hours = Number(event.target.hours.value) || 0;
    const at = new Date(Date.now() + hours * 3600e3).toISOString();
    const r = await act(event.target.querySelector('button'), () => POST(ecnUrl(ecn.ecn_id, '/sla/check'), { at }));
    if (r) reload(r.new_events.length ? `新增 ${r.new_events.length} 条催办/升级事件` : '未触发新的催办/升级（未到阈值或已记录）');
  });
  delegate(root, 'click', '[data-act="delegate"]', async () => {
    const done = await openModal({
      title: '不在岗授权代办', icon: 'user', submitText: '授权',
      body: html`<div class="callout info mb12 small">${icon('info')}<div>须由节点所属部门本人或变更总负责人发起；当前身份：${displayDept(state.role.dept)} · ${displayActor(state.role.actor)}</div></div>
        <div class="form-grid"><div class="field"><label>审批节点</label><select class="select" name="task">${opts(tasks.map(([t]) => [t, displayDept(t)]), tasks.find(([t]) => t === state.role.dept)?.[0])}</select></div>
        <div class="field"><label>代办人</label><input class="input" name="delegate_to" placeholder="如 张代理"></div>
        <div class="field"><label>生效</label><input class="input" type="datetime-local" name="from" value="${toLocalInput(new Date())}"></div>
        <div class="field"><label>截止</label><input class="input" type="datetime-local" name="until" value="${toLocalInput(new Date(Date.now() + 48 * 3600e3))}"></div>
        <div class="field full"><label>授权原因</label><input class="input" name="reason" value="出差不在岗"></div></div>`,
      onSubmit: (d) => {
        const from = new Date(toIso(d.from));
        const body = { delegate_to: d.delegate_to, reason: d.reason, effective_until: toIso(d.until) };
        if (from.getTime() > Date.now()) body.effective_from = from.toISOString();
        return POST(ecnUrl(ecn.ecn_id, `/delegations/${enc(d.task)}`), body);
      },
    });
    if (done) reload(`已授权 ${done.delegate_to} 代办 ${done.task}`);
  });

  /* ---- Rule 3 ---- */
  delegate(root, 'click', '[data-act="close"]', async (e, btn) => {
    const r = await act(btn, () => POST(ecnUrl(ecn.ecn_id, '/close')));
    if (r) reload('三个 100% 门禁通过，已结案归档');
  });
  return GET;
}
