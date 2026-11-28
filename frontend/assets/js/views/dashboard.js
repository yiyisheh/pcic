// 工作台：KPI、当前角色待办、真实 PDF 种子单聚焦卡、全部 ECN 进度看板
import { listEcns, reference } from '../api.js';
import { state } from '../state.js';
import { STATES, SEED, SCENARIOS, FACTORIES, URGENCY, displayActor, displayDept } from '../constants.js';
import { html, icon, mount, delegate, errorBox, empty, fmtDate } from '../ui.js';
import { statusBadge, miniSteps, kpi, todosFor, identity, triggerLabel, stepper, timeAgo, returnRecipient } from '../components.js';
import { openCreateModal } from './create.js';

export async function render(root, params, ctx) {
  let filter = params.status || 'ALL';
  let keyword = '';
  let rows = [];
  let company = null;

  async function load() {
    mount(root, html`<div class="skeleton" style="height:110px"></div>`);
    try {
      [rows, company] = await Promise.all([listEcns(), reference().then((r) => r.company).catch(() => null)]);
    } catch (error) {
      mount(root, errorBox(error));
      return;
    }
    draw();
  }

  function countBy(status) { return rows.filter((r) => r.status === status).length; }

  function draw() {
    const todos = rows.flatMap((ecn) => todosFor(ecn).map((t) => ({ ...t, ecn })));
    const seeds = [SEED.CERTIFICATE, SEED.CARTON].map((id) => rows.find((r) => r.ecn_id === id)).filter(Boolean);
    const demo = rows.find((r) => r.is_demo);
    const evaluating = countBy('INVENTORY_AND_EVALUATION') + countBy('PENDING_FINAL_APPROVAL');
    const executing = countBy('ECN_RELEASED_SIGNING') + countBy('QUALITY_TRACKING');
    mount(root, html`
      <div class="page-h"><div><h1>工作台 · 全流程协同看板</h1>
        <div class="sub">YL-SL3-001 七阶段状态机 · 当前角色 <b>${displayDept(state.role.dept)} · ${displayActor(state.role.actor)}</b>
        ${company ? html` · ${company.name}（${company.business_mode || ''}）` : ''}</div></div>
        <div class="actions"><button class="btn" data-act="reload">${icon('refresh')}刷新</button>
          <button class="btn btn-primary" data-act="create">${icon('plus')}新建 ECR / 返单变更</button></div></div>

      <div class="grid g6 mb12">
        ${kpi('变更单总数', rows.length, { ico: 'file', foot: '含真实 PDF 导入与历史返单链' })}
        ${kpi('草稿 / 待校验', countBy('DRAFT'), { ico: 'edit', color: 'var(--slate)', foot: 'AI 缺漏校验后提交' })}
        ${kpi('评估 / 待核准', evaluating, { ico: 'users', color: 'var(--blue)', foot: '七方会签 + 副总核准' })}
        ${kpi('一票否决退回', countBy('REJECTED_RETURNED'), { ico: 'xcircle', color: 'var(--red)', foot: '规则 1：局部 / 全量重审' })}
        ${kpi('签收执行 / 品质追踪', executing, { ico: 'send', color: 'var(--amber)', foot: '规则 3：三个 100% 门禁' })}
        ${kpi('结案归档', countBy('CLOSED_ARCHIVED'), { ico: 'archive', color: 'var(--green)', foot: '全程审计留痕' })}
      </div>

      ${demo ? html`<div class="card mb12">
        <div class="card-h"><h3>中评演示 · 首张工单错版与报废差额</h3>${statusBadge(demo.status)}</div>
        <div class="card-b row wrap"><span class="grow">查看签收后的图稿与库存证据，尝试结案并补齐整改。</span>
          <a class="btn btn-primary" href="#/ecn/${demo.ecn_id}/exec">进入执行演示</a>
          <a class="btn" href="#/acceptance">验收准则与案例对标</a></div>
      </div>` : ''}

      <div class="grid g-main mb12">
        <div class="card">
          <div class="card-h"><h3>${icon('sparkles')}真实 PDF 种子单（路演主线）</h3><span class="sub">从纸质 ECR/ECN 结构化导入</span></div>
          <div class="card-b grid g2">${seeds.length ? seeds.map(spotCard) : empty('未找到种子单')}</div>
        </div>
        <div class="card">
          <div class="card-h"><h3>${icon('bell')}我的待办（部门专属）</h3><span class="sub">${displayDept(state.role.dept)} · ${displayActor(state.role.actor)}</span>
            <span class="tools"><span class="badge b-cyan">${todos.length}</span></span></div>
          <div class="card-b col" style="max-height:330px;overflow:auto">
            ${todos.length ? todos.map((t) => html`<div class="todo" data-go="${t.ecn.ecn_id}" data-tab="${t.tab}">
              <span class="td-ico b-${t.color}">${icon(t.ico)}</span>
              <div class="grow"><b>${t.kind}</b><div class="small dim ellipsis">${t.ecn.ecn_id} · ${identity(t.ecn).product_code || '—'} · ${STATES[t.ecn.status]?.label}</div></div>
              ${icon('arrow')}</div>`) : empty('当前角色暂无待办，可在右上角切换角色体验各部门视角', 'checkc')}
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>${icon('list')}ECN 变更单进度看板</h3><span class="sub">点击行进入 YL-RD4-001 数字变更单</span></div>
        <div class="filter-bar">
          <div class="seg">
            <button class="${filter === 'ALL' ? 'active' : ''}" data-filter="ALL">全部 <span class="n">${rows.length}</span></button>
            ${Object.entries(STATES).map(([key, s]) => html`<button class="${filter === key ? 'active' : ''}" data-filter="${key}">${s.short} <span class="n">${countBy(key)}</span></button>`)}
          </div>
          <input class="input sm ml-auto" style="width:220px" placeholder="搜索编号 / 客户 / 品号" data-act="kw" value="${keyword}">
        </div>
        <div class="card-b flush table-wrap" id="ecn-table">${table()}</div>
      </div>`);
  }

  function spotCard(ecn) {
    const id = identity(ecn);
    return html`<div class="spot" data-go="${ecn.ecn_id}">
      <span class="spot-tag">${statusBadge(ecn.status)}</span>
      <div class="small dim">${ecn.source_pdf ? html`${icon('file')} ${ecn.source_pdf}` : ''}</div>
      <div class="bold big mt8 mono">${ecn.ecn_id}</div>
      <div class="mt8">${id.customer_name || '客户待识别'} · <b class="mono">${id.product_code || '品号待识别'}</b>
        ${ecn.product_version ? html` · <span class="badge b-violet">${ecn.base_product_version || '?'} → ${ecn.product_version}</span>` : ''}</div>
      <div class="small text-2 mt8 ellipsis" title="${ecn.after_change}">变更后：${ecn.after_change || '—'}</div>
      <div class="mt12" style="transform:scale(.92);transform-origin:left">${stepper(ecn.status)}</div>
    </div>`;
  }

  function table() {
    const kw = keyword.toLowerCase();
    const list = rows.filter((r) => (filter === 'ALL' || r.status === filter) && (!kw || JSON.stringify([r.ecn_id, identity(r), r.customer_id]).toLowerCase().includes(kw)));
    if (!list.length) return empty('没有符合条件的变更单');
    return html`<table class="tbl"><thead><tr><th>ECN 编号</th><th>客户 / 产品</th><th>场景 · 类别</th><th>原因</th><th>版本</th><th>进度</th><th>状态</th><th>会签</th><th>申请日</th></tr></thead>
      <tbody>${list.map((r) => {
        const id = identity(r);
        const reviews = Object.values(r.feasibility_reviews || {}).filter((v) => v.required);
        const ok = reviews.filter((v) => v.approved === true).length;
        const veto = reviews.some((v) => v.approved === false);
        return html`<tr class="clickable ${r.status === 'REJECTED_RETURNED' ? 'row-danger' : ''}" data-go="${r.ecn_id}">
          <td><b class="mono">${r.ecn_id}</b>${r.source_pdf ? html` <span class="badge b-violet" title="${r.source_pdf}">PDF</span>` : ''}
            ${r.urgency === 'URGENT' ? html` <span class="badge b-red" title="${URGENCY.URGENT}">紧急</span>` : ''}
            <div class="tiny mute">${FACTORIES[r.factory_id] || r.factory_id}</div></td>
          <td>${id.customer_name || html`<span class="c-red">客户漏填</span>`}<div class="tiny mono dim">${id.product_code || '—'}</div></td>
          <td>${SCENARIOS[r.change_scenario] || r.change_scenario}<div class="chips mt8">${(r.change_types || []).map((t) => html`<span class="chip">${t}</span>`)}</div></td>
          <td>${triggerLabel(r.change_trigger)}</td>
          <td class="mono">${r.version}${r.product_version ? html`<div class="tiny dim">${r.base_product_version || '—'}→${r.product_version}</div>` : ''}</td>
          <td>${miniSteps(r.status)}</td>
          <td>${statusBadge(r.status)}${r.returned_to_actor ? html`<div class="tiny mt8">${returnRecipient(r)}</div>` : ''}</td>
          <td class="mono">${veto ? html`<span class="c-red">否决</span>` : html`${ok}/${reviews.length}`}</td>
          <td class="mono small">${fmtDate(r.apply_date)}<div class="tiny mute">${timeAgo(r.closed_at || '')}</div></td></tr>`;
      })}</tbody></table>`;
  }

  delegate(root, 'click', '[data-go]', (e, el) => ctx.navigate(`#/ecn/${encodeURIComponent(el.dataset.go)}${el.dataset.tab ? `/${el.dataset.tab}` : ''}`));
  delegate(root, 'click', '[data-filter]', (e, el) => { filter = el.dataset.filter; draw(); });
  delegate(root, 'input', '[data-act="kw"]', (e, el) => { keyword = el.value; mount(root.querySelector('#ecn-table'), table()); });
  delegate(root, 'click', '[data-act="reload"]', () => load());
  delegate(root, 'click', '[data-act="create"]', async () => {
    const created = await openCreateModal(rows);
    if (created?.ecn_id) { ctx.refreshNav(); ctx.navigate(`#/ecn/${encodeURIComponent(created.ecn_id)}`); }
  });
  await load();
}
