// 多工厂动态路由规则配置（GET / PUT /api/factories/{id}/routing）+ WMS 库存实时同步 + 制度/工作流规则参考
import { GET, PUT, POST, enc, reference, rules as loadRules } from '../api.js';
import { isRole } from '../state.js';
import { FACTORIES, CHANGE_TYPES, REVIEW_DEPTS, SIGNOFFS, ECN_FORM_FIELDS } from '../constants.js';
import { html, raw, icon, mount, delegate, act, opts, errorBox, fmtTime, fmtNum, display } from '../ui.js';
import { aiEngineBadge, fieldLabel } from '../components.js';

const AI_PROVIDERS = [['deepseek', 'DeepSeek'], ['codex', 'Codex CLI'], ['deterministic', '制度规则引擎']];

export async function render(root) {
  let factory = 'CIXI-HQ';
  let scope = 'DEFAULT';
  const [ref, wf] = await Promise.all([reference().catch(() => ({})), loadRules().catch(() => ({}))]);
  const canEdit = isRole('系统管理员', '系统', '副总经理');

  mount(root, html`
    <div class="page-h"><div><h1>规则配置 & 数据同步</h1><div class="sub">多工厂 × 变更类别动态审批路由 · WMS/ERP 外部库存同步 · YL-SL3-001 制度基线</div></div></div>
    <div class="grid g-main">
      <div class="card"><div class="card-h"><h3>${icon('settings')}动态审批路由配置</h3><span class="sub">DEFAULT + 变更类别逐层叠加</span>
        <span class="tools"><select class="select sm" style="width:150px" data-act="factory">${opts(FACTORIES, factory)}</select>
          <select class="select sm" style="width:120px" data-act="scope">${opts([['DEFAULT', 'DEFAULT 默认'], ...CHANGE_TYPES.map((t) => [t, t])], scope)}</select></span></div>
        <div class="card-b" id="cfg"></div></div>
      <div class="col gap12">
        <div class="card"><div class="card-h"><h3>${icon('sparkles')}AI 引擎配置与连通性状态</h3><span class="sub">DeepSeek Flash / Codex</span></div>
          <div class="card-b" data-ai-config><div class="small dim">正在读取 AI 配置…</div></div></div>
        <div class="card"><div class="card-h"><h3>${icon('database')}WMS 库存实时同步</h3><span class="sub">POST /factories/{id}/inventory/sync</span></div>
          <div class="card-b"><div class="row mb12"><span class="dim small grow">从外部 WMS/ERP 快照拉取 ${FACTORIES[factory]} 库存，校验后写入并记录审计。</span>
            <button class="btn btn-primary" data-act="sync">${icon('refresh')}立即同步</button></div><div id="sync-result"></div></div></div>
        <div class="card"><div class="card-h"><h3>${icon('shield')}工作流开放规则参数</h3><span class="sub">GET /api/rules</span></div>
          <div class="card-b"><dl class="kv">
            <dt>局部重审字段</dt><dd>${(wf.resubmission?.targeted_fields || []).map(fieldLabel).join('、')}</dd>
            <dt>局部重置部门</dt><dd>${display(wf.resubmission?.targeted_departments)}</dd>
            <dt>技术字段</dt><dd>${(wf.resubmission?.technical_fields || []).map(fieldLabel).join('、')}</dd>
            <dt>SLA</dt><dd>紧急 ${wf.sla?.urgent_hours}h / 常规 ${wf.sla?.normal_hours}h · ${(wf.sla?.reminder_fraction_elapsed || 0) * 100}% 催办</dd>
            <dt>升级</dt><dd>${Object.entries(wf.sla?.escalation_levels || {}).map(([l, r]) => `L${l}: ${r.join('、')}`).join('；')}</dd>
            <dt>结案门禁</dt><dd>${display(wf.closure?.gates)} · ${wf.closure?.required_percentage}% · ${wf.closure?.rule_reference || ''}</dd>
            <dt>结案授权</dt><dd>${display(wf.closure?.authorized_roles)}</dd></dl></div></div>
        <div class="card"><div class="card-h"><h3>${icon('file')}制度基线 ${ref.standard?.doc_code || ''} ${ref.standard?.version || ''}</h3><span class="sub">生效 ${ref.standard?.effective_date || ''}</span></div>
          <div class="card-b"><div class="timeline">${(ref.standard?.revision_history || []).map((r) => html`<div class="tl-item" style="--tl-c:var(--${r.version.startsWith('B') ? 'amber' : 'accent'})"><span class="tl-dot">${icon('file')}</span>
            <div class="tl-card"><div class="tl-h"><b class="mono">${r.version}</b><span class="tl-time">${r.date}</span></div><div class="small text-2">${r.summary}</div></div></div>`)}</div></div></div>
        <div class="card"><div class="card-h"><h3>${icon('factory')}工厂与产线</h3></div>
          <div class="card-b flush table-wrap"><table class="tbl compact"><thead><tr><th>产线</th><th class="num">台数</th><th class="num">m/min</th><th>工序</th></tr></thead>
            <tbody>${(ref.company?.equipment_lines || []).map((l) => html`<tr><td><b>${l.name}</b><div class="tiny mono mute">${l.line_id}</div></td><td class="num">${l.count}</td><td class="num">${fmtNum(l.speed_m_per_min)}</td><td class="small">${l.process}</td></tr>`)}</tbody></table></div>
          <div class="card-f small dim">${(ref.company?.factories || []).map((f) => `${f.name}（${f.location}）`).join(' · ')}</div></div>
      </div>
    </div>`);

  async function loadConfig() {
    const el = root.querySelector('#cfg');
    mount(el, html`<div class="skeleton" style="height:300px"></div>`);
    let cfg;
    try { cfg = await GET(`/api/factories/${enc(factory)}/routing`, { query: { change_type: scope } }); } catch (error) { mount(el, errorBox(error)); return; }
    const mode = (d) => (cfg.required_departments.includes(d) ? 'required' : cfg.optional_departments.includes(d) ? 'optional' : 'inherit');
    mount(el, html`<form id="cfg-form">
      <div class="callout info mb12 small">${icon('info')}<div>预填为 <b>${FACTORIES[factory]} · ${scope}</b> 的当前生效配置（DEFAULT ∪ ${scope === 'DEFAULT' ? '—' : scope}）。保存写入作用域 <span class="mono">${factory}/${scope}</span>。
        制度硬规则（新增物料/价格变动时财务、采购必审 B/0）不受可选配置影响。</div></div>
      <div class="section-title">${icon('users')}审批部门</div>
      <table class="tbl compact mb12"><thead><tr><th>部门</th><th class="center">必审</th><th class="center">可选（可免审）</th><th class="center">继承默认</th></tr></thead>
        <tbody>${REVIEW_DEPTS.map((d) => html`<tr><td><b>${d}</b></td>${['required', 'optional', 'inherit'].map((m) => html`<td class="center"><input type="radio" name="dept.${d}" value="${m}" ${raw(mode(d) === m ? 'checked' : '')} ${raw(canEdit ? '' : 'disabled')}></td>`)}</tr>`)}</tbody></table>
      <div class="section-title">${icon('list')}提交必填字段</div>
      <div class="checks mb12">${ECN_FORM_FIELDS.map((f) => html`<label class="check"><input type="checkbox" data-multi name="required_fields" value="${f}" ${raw(cfg.required_fields.includes(f) ? 'checked' : '')} ${raw(canEdit ? '' : 'disabled')}>${fieldLabel(f)}</label>`)}</div>
      <div class="section-title">${icon('bell')}ECN 通知签收部门（不选 = 继承）</div>
      <div class="checks mb12">${SIGNOFFS.map((s) => html`<label class="check"><input type="checkbox" data-multi name="notification_departments" value="${s}" ${raw((cfg.notification_departments || []).includes(s) ? 'checked' : '')} ${raw(canEdit ? '' : 'disabled')}>${s}</label>`)}</div>
      <div class="form-grid"><div class="field"><label>财务总监加签成本阈值（元，留空不启用）</label>
        <input class="input" type="number" min="0" step="0.01" name="finance_director_cost_threshold" value="${cfg.finance_director_cost_threshold ?? ''}" ${raw(canEdit ? '' : 'disabled')}></div>
        <div class="field" style="justify-content:flex-end">${canEdit ? html`<button class="btn btn-primary">${icon('check')}保存配置 (PUT)</button>`
          : html`<span class="small dim">${icon('lock')} 仅「系统管理员」或「变更总负责人」可修改配置</span>`}</div></div>
    </form>`);
    el.querySelector('#cfg-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.target;
      const body = { required_departments: [], optional_departments: [], required_fields: [], notification_departments: null, finance_director_cost_threshold: null };
      for (const d of REVIEW_DEPTS) {
        const m = form.querySelector(`input[name="dept.${d}"]:checked`)?.value;
        if (m === 'required') body.required_departments.push(d);
        if (m === 'optional') body.optional_departments.push(d);
      }
      body.required_fields = [...form.querySelectorAll('[name=required_fields]:checked')].map((c) => c.value);
      const notify = [...form.querySelectorAll('[name=notification_departments]:checked')].map((c) => c.value);
      body.notification_departments = notify.length ? notify : null;
      const t = form.finance_director_cost_threshold.value.trim();
      body.finance_director_cost_threshold = t === '' ? null : Number(t);
      const ok = await act(form.querySelector('button'), () => PUT(`/api/factories/${enc(factory)}/routing/${enc(scope)}`, body), `已保存 ${factory}/${scope} 路由配置（CONFIG_UPDATED 已留痕）`);
      if (ok) loadConfig();
    });
  }

  delegate(root, 'change', '[data-act="factory"]', (e, s) => { factory = s.value; loadConfig(); });
  delegate(root, 'change', '[data-act="scope"]', (e, s) => { scope = s.value; loadConfig(); });
  delegate(root, 'click', '[data-act="sync"]', async (e, btn) => {
    const r = await act(btn, () => POST(`/api/factories/${enc(factory)}/inventory/sync`), (x) => `已同步 ${x.synced_count} 条库存`);
    if (!r) return;
    const label = { NO_ON_HAND_STOCK: ['零现存', 'b-red'], STOCK_CHANGED: ['库存变动', 'b-amber'] };
    mount(root.querySelector('#sync-result'), html`<div class="row mb8"><span class="badge b-green">${icon('check')}同步 ${r.synced_count} 条</span><span class="mono tiny dim">${fmtTime(r.synced_at, { seconds: true })}</span>
      <span class="badge b-amber ml-auto">${r.warnings.length} 项风险</span></div>
      ${r.warnings.length ? html`<div class="chips">${r.warnings.map((w) => html`<span class="badge ${label[w.risk]?.[1] || 'b-slate'}">${w.item_id} · ${label[w.risk]?.[0] || w.risk}${w.difference ? ` ${w.difference > 0 ? '+' : ''}${w.difference}` : ''}</span>`)}</div>` : ''}`);
  });
  await Promise.all([loadConfig(), loadAIConfig(root.querySelector('[data-ai-config]'))]);
}

async function loadAIConfig(el) {
  function draw(status) {
    const connectivity = status.connectivity;
    mount(el, html`
      <div class="row wrap gap8 mb12">${aiEngineBadge(status)}
        <span class="badge ${status.live ? 'b-green' : 'b-slate'}">${status.live ? '在线调用已启用' : '离线模式'}</span></div>
      <dl class="kv mb12"><dt>提供方</dt><dd class="mono">${status.provider}</dd>
        <dt>模型</dt><dd class="mono">${status.model}</dd>
        <dt>DeepSeek API Key</dt><dd class="mono">${status.api_key_masked || '未配置'}</dd></dl>
      <form class="col gap8">
        <label class="field"><span>选择 AI 引擎</span><select class="select" name="provider">${opts(AI_PROVIDERS, status.provider)}</select></label>
        <div class="row wrap gap8">
          <button class="btn" type="submit" value="save">${icon('check')}保存引擎</button>
          <button class="btn btn-primary" type="submit" value="test">${icon('refresh')}测试 AI 连通性</button>
        </div>
      </form>
      ${connectivity ? html`<div class="callout ${connectivity.ok ? 'success' : 'warn'} mt8" role="status">
        ${icon(connectivity.ok ? 'checkc' : 'alert')}<div>
          ${connectivity.ok ? 'AI 连通性测试通过' : status.provider === 'deterministic' ? '制度规则引擎在本地运行' : 'AI 连通性测试未通过'}
          <div class="mt8">${aiEngineBadge(connectivity.ai_meta)}</div>
        </div></div>` : ''}`);
    el.querySelector('form').addEventListener('submit', async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const select = form.elements.namedItem('provider');
      if (select.disabled) return;
      const provider = select.value;
      const test = event.submitter?.value === 'test';
      const controls = [...form.elements];
      controls.forEach((control) => { control.disabled = true; });
      try {
        const updated = await act(event.submitter, () => POST('/api/ai/config', {
          provider, model: provider === status.provider ? status.model : null, test,
        }), test ? undefined : '已保存 AI 引擎');
        if (updated) draw(updated);
      } finally {
        controls.forEach((control) => { control.disabled = false; });
      }
    });
  }

  try {
    draw(await GET('/api/ai/status'));
  } catch (error) {
    mount(el, errorBox(error));
  }
}
