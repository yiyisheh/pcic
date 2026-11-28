// 供应链与 MES 排产联动沙盘：BOM 上下游传导拓扑 · 物料齐套率 · 产线排程重算 / 确认 / 一键回退
import { GET, POST, ecnUrl, enc, listEcns, reference } from '../api.js';
import { state, isRole, session } from '../state.js';
import { ITEMS, FACTORIES, STATES, displayActor } from '../constants.js';
import { html, raw, icon, mount, delegate, act, opts, errorBox, empty, fmtNum, fmtMoney, fmtTime, esc, skeleton } from '../ui.js';
import { kpi, meter, explain, ring, hbars, identity, statusBadge } from '../components.js';

const COLORS = ['#22d3ee', '#a78bfa', '#f59e0b', '#22c55e', '#60a5fa', '#fb923c', '#f43f5e', '#94a3b8'];

/* =====================================================================
   Page
   ===================================================================== */
export async function render(root, params, ctx) {
  let item = params.item || 'BOX-SZ-380';
  let factory = params.factory || 'CIXI-HQ';
  let ecns = [];
  try { ecns = await listEcns(); } catch { /* shown later */ }
  const candidates = ecns.filter((e) => !['REJECTED_RETURNED'].includes(e.status) && (e.added_material_codes?.length || e.changed_material_codes?.length));
  let ecnId = params.ecn || candidates.find((e) => e.ecn_id === 'REAL-ECN-20261007-02')?.ecn_id || candidates[0]?.ecn_id;

  mount(root, html`
    <div class="page-h"><div><h1>供应链 & MES 排产联动沙盘</h1>
      <div class="sub">变更料号 → BOM 上下游传导 → 工单齐套 → 产线排程重算 → 计划部/副总确认或一键回退</div></div>
      <div class="actions"><select class="select" data-act="factory" style="width:180px">${opts(FACTORIES, factory)}</select></div></div>
    <div class="card mb12">
      <div class="card-h"><h3>${icon('git')}BOM 上下游传导拓扑</h3><span class="sub">GET /api/supply-chain/bom/{item_id} · 点击节点继续追溯</span>
        <form class="tools" id="bom-form"><input class="input sm mono" name="item" value="${item}" style="width:150px" list="item-list">
          <datalist id="item-list">${ITEMS.map((i) => html`<option value="${i.id}">${i.name}</option>`)}</datalist>
          <button class="btn btn-sm btn-primary">${icon('search')}追溯</button></form></div>
      <div class="filter-bar"><div class="seg">${ITEMS.map((i) => html`<button data-item="${i.id}" class="${i.id === item ? 'active' : ''}">${i.id} <span class="n">${i.name}</span></button>`)}</div></div>
      <div class="card-b" id="bom"></div>
    </div>
    <div class="card">
      <div class="card-h"><h3>${icon('factory')}MES 排产沙盘</h3><span class="sub">选择变更单进行齐套校验与排程重算</span>
        <span class="tools"><select class="select sm" data-act="ecn" style="width:320px">${opts(candidates.map((e) => [e.ecn_id, `${e.ecn_id} · ${identity(e).product_code || ''} · ${STATES[e.status]?.short}`]), ecnId)}</select></span></div>
      <div class="card-b" id="sandbox"></div>
    </div>`);

  const loadBom = async () => {
    const el = root.querySelector('#bom');
    mount(el, skeleton(2));
    try {
      const data = await GET(`/api/supply-chain/bom/${enc(item)}`, { query: { factory_id: factory } });
      mount(el, bomView(data));
    } catch (error) { mount(el, errorBox(error)); }
    root.querySelectorAll('[data-item]').forEach((b) => b.classList.toggle('active', b.dataset.item === item));
    root.querySelector('#bom-form').item.value = item;
  };
  const loadSandbox = async () => {
    const el = root.querySelector('#sandbox');
    if (!ecnId) { mount(el, empty('暂无涉及物料变更的 ECN')); return; }
    const ecn = await GET(ecnUrl(ecnId), { desens: true });
    await sandbox(el, ecn, () => loadSandbox());
  };

  delegate(root, 'click', '[data-item],[data-node]', (e, el) => { item = el.dataset.item || el.dataset.node; loadBom(); });
  delegate(root, 'submit', '#bom-form', (e, f) => { e.preventDefault(); item = f.item.value.trim() || item; loadBom(); });
  delegate(root, 'change', '[data-act="factory"]', (e, s) => { factory = s.value; loadBom(); });
  delegate(root, 'change', '[data-act="ecn"]', (e, s) => { ecnId = s.value; loadSandbox(); });
  await Promise.all([loadBom(), loadSandbox()]);
}

/** Embedded in the ECN detail page (tab: supply). */
export async function renderEcnSupply(root, { ecn, reload, ctx }) {
  const materials = [...(ecn.added_material_codes || []), ...(ecn.changed_material_codes || [])];
  mount(root, html`<div class="card mb12"><div class="card-h"><h3>${icon('git')}变更物料 BOM 传导</h3>
      <span class="tools">${materials.map((m) => html`<button class="btn btn-sm" data-bom="${m}">${m}</button>`)}
      <a class="btn btn-sm btn-ghost" href="#/supply?ecn=${enc(ecn.ecn_id)}">${icon('arrow')}打开完整沙盘</a></span></div>
      <div class="card-b" id="bom">${materials.length ? '' : empty('本单未涉及新增/变更物料')}</div></div>
    <div class="card"><div class="card-h"><h3>${icon('factory')}齐套校验 & MES 排产沙盘</h3></div><div class="card-b" id="sandbox"></div></div>`);
  const loadBom = async (m) => {
    const el = root.querySelector('#bom');
    mount(el, skeleton(1));
    try { mount(el, bomView(await GET(`/api/supply-chain/bom/${enc(m)}`, { query: { factory_id: ecn.factory_id } }))); } catch (error) { mount(el, errorBox(error)); }
  };
  delegate(root, 'click', '[data-bom],[data-node]', (e, b) => loadBom(b.dataset.bom || b.dataset.node));
  if (materials.length) loadBom(materials[0]);
  await sandbox(root.querySelector('#sandbox'), ecn, () => reload());
}

/* =====================================================================
   BOM graph
   ===================================================================== */
function bomView(data) {
  const byId = Object.fromEntries((data.graph?.nodes || []).filter(Boolean).map((n) => [n.item_id, n]));
  const col = { [data.item_id]: 0 };
  for (const p of data.upstream_paths || []) p.forEach((n, i) => { if (!(n in col)) col[n] = -i; });
  for (const p of data.downstream_paths || []) p.forEach((n, i) => { if (!(n in col)) col[n] = i; });
  const nodes = Object.keys(col).map((id) => ({ id, col: col[id], kind: id === data.item_id ? 'sel' : col[id] < 0 ? 'up' : 'down', title: byId[id]?.name || id, sub: id }));
  const minCol = Math.min(0, ...nodes.map((n) => n.col));
  const maxCol = Math.max(0, ...nodes.map((n) => n.col));
  const suppliers = [...new Set(nodes.map((n) => byId[n.id]?.supplier).filter(Boolean))];
  suppliers.forEach((s) => nodes.push({ id: `S:${s}`, col: minCol - 1, kind: 'supp', title: s, sub: '供应商' }));
  const batches = (data.customer_order_batches || []).slice(0, 6);
  batches.forEach((b) => nodes.push({ id: `C:${b.work_order_id}`, col: maxCol + 1, kind: 'cust', title: `${b.customer_order} · ${b.batch}`, sub: `${b.work_order_id} · ${b.quantity} pcs`, product: b.product_code }));
  const cols = [...new Set(nodes.map((n) => n.col))].sort((a, b) => a - b);
  const W = 170; const H = 46; const GX = 70; const GY = 18;
  const perCol = Object.fromEntries(cols.map((c) => [c, nodes.filter((n) => n.col === c)]));
  const maxRows = Math.max(...Object.values(perCol).map((l) => l.length));
  const height = Math.max(160, maxRows * (H + GY) + 50);
  const pos = {};
  cols.forEach((c, ci) => perCol[c].forEach((n, ri) => {
    const total = perCol[c].length * (H + GY) - GY;
    pos[n.id] = { x: 10 + ci * (W + GX), y: 36 + (height - 46 - total) / 2 + ri * (H + GY) };
  }));
  const width = cols.length * (W + GX) - GX + 20;
  const edges = [];
  for (const e of data.graph?.edges || []) if (pos[e.from] && pos[e.to]) {
    const [a, b] = pos[e.from].x < pos[e.to].x ? [e.from, e.to] : [e.to, e.from];
    edges.push({ a, b, cls: e.from === data.item_id || e.to === data.item_id ? 'hot' : '', label: `×${e.quantity_per_unit}` });
  }
  nodes.filter((n) => n.kind === 'supp').forEach((s) => nodes.filter((n) => byId[n.id]?.supplier === s.title).forEach((n) => edges.push({ a: s.id, b: n.id, cls: 'sup' })));
  nodes.filter((n) => n.kind === 'cust').forEach((c) => pos[c.product] && edges.push({ a: c.product, b: c.id, cls: 'cus' }));
  const path = (e) => {
    const p = pos[e.a]; const q = pos[e.b];
    const x1 = p.x + W; const y1 = p.y + H / 2; const x2 = q.x; const y2 = q.y + H / 2; const mx = (x1 + x2) / 2;
    return `<path class="gedge ${e.cls}" d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}"/>${e.label ? `<text class="glabel" x="${mx}" y="${(y1 + y2) / 2 - 4}" text-anchor="middle">${esc(e.label)}</text>` : ''}`;
  };
  const colTitle = (c) => (c === minCol - 1 && suppliers.length ? '供应商' : c === maxCol + 1 && batches.length ? '客户订单批次' : c < 0 ? `上游 L${-c}` : c > 0 ? `下游 L${c}` : '变更料号');
  const svg = `<svg width="${width}" height="${height}">
    ${cols.map((c, ci) => `<text class="gcol" x="${10 + ci * (W + GX) + W / 2}" y="18" text-anchor="middle">${esc(colTitle(c))}</text>`).join('')}
    ${edges.map(path).join('')}
    ${nodes.map((n) => { const p = pos[n.id]; const clickable = byId[n.id];
      return `<g class="gnode ${n.kind}" ${clickable ? `data-node="${esc(n.id)}"` : 'style="cursor:default"'} transform="translate(${p.x},${p.y})"><rect width="${W}" height="${H}" rx="9"/>
        <text x="12" y="19">${esc(n.title.length > 13 ? `${n.title.slice(0, 13)}…` : n.title)}</text><text class="sub" x="12" y="35">${esc(n.sub)}</text></g>`; }).join('')}</svg>`;
  return html`<div class="graph-wrap">${raw(svg)}</div>
    <div class="legend mt8"><span><i style="background:var(--violet)"></i>上游组件 / 供应商</span><span><i style="background:var(--accent)"></i>变更料号</span>
      <span><i style="background:var(--amber)"></i>下游半成品 / 成品</span><span><i style="background:var(--green)"></i>客户交付批次</span></div>
    <div class="grid g3 mt12">
      <div><div class="section-title">${icon('truck')}向上追溯：供应商 & 采购 PO</div>
        ${(data.purchase_orders || []).length ? html`<table class="tbl compact"><thead><tr><th>PO</th><th>供应商</th><th class="num">数量</th><th>状态</th><th>ETA</th></tr></thead><tbody>
          ${data.purchase_orders.map((p) => html`<tr><td class="mono tiny">${p.po_id}</td><td>${p.supplier}</td><td class="num">${fmtNum(p.quantity)}</td>
            <td><span class="badge ${p.state === 'IN_TRANSIT' ? 'b-cyan' : 'b-amber'}">${p.state === 'IN_TRANSIT' ? '在途' : '已下单在制'}</span>${p.version === 'OLD' ? html` <span class="badge b-red">旧版</span>` : ''}</td>
            <td class="mono tiny">${fmtTime(p.eta)}</td></tr>`)}</tbody></table>` : html`<div class="dim small">无采购单</div>`}
        <div class="chips mt8">${(data.suppliers || []).map((s) => html`<span class="chip data">${s}</span>`)}</div></div>
      <div><div class="section-title">${icon('layers')}向下传导：半成品 / 成品</div>
        <div class="kv"><dt>受影响组件</dt><dd>${(data.affected_components || []).join('、') || '—'}</dd>
          <dt>受影响成品</dt><dd><b>${(data.affected_products || []).join('、') || '—'}</b></dd></div></div>
      <div><div class="section-title">${icon('users')}客户交付订单批次</div>
        ${(data.customer_order_batches || []).length ? html`<table class="tbl compact"><thead><tr><th>工单</th><th>订单/批次</th><th>品号</th><th class="num">数量</th><th>交期</th></tr></thead><tbody>
          ${data.customer_order_batches.map((b) => html`<tr><td class="mono">${b.work_order_id}</td><td>${b.customer_order}<div class="tiny mute">${b.batch}</div></td><td class="mono">${b.product_code}</td>
            <td class="num">${fmtNum(b.quantity)}</td><td class="mono tiny">${fmtTime(b.due)}</td></tr>`)}</tbody></table>` : html`<div class="dim small">无在排工单</div>`}</div>
    </div>`;
}

/* =====================================================================
   Kitting + Schedule sandbox
   ===================================================================== */
async function sandbox(el, ecn, refresh) {
  mount(el, skeleton(3));
  const [kitting, orders, ref] = await Promise.all([
    GET(ecnUrl(ecn.ecn_id, '/kitting')).catch((e) => ({ error: e })),
    GET(`/api/factories/${enc(ecn.factory_id)}/work-orders`).catch(() => []),
    reference().catch(() => ({})),
  ]);
  const lineNames = Object.fromEntries((ref.company?.equipment_lines || []).map((l) => [l.line_id, l.name]));
  const planKey = `plan.${ecn.ecn_id}`;
  let plan = null;
  const saved = session(planKey);
  if (saved) plan = await GET(ecnUrl(ecn.ecn_id, `/schedule/${enc(saved)}`), { desens: true }).catch(() => null);
  const canDecide = isRole('计划部', '副总经理');

  const draw = () => {
    const wos = kitting.work_orders || [];
    mount(el, html`
      <div class="row wrap mb12"><b class="mono">${ecn.ecn_id}</b>${statusBadge(ecn.status)}<span class="dim">版本 ${ecn.version} · 切换条件 ${ecn.switch_condition_type || '未定'} ${ecn.switch_condition_value || ''}</span>
        <span class="ml-auto"></span>
        <button class="btn btn-primary" data-sb="simulate">${icon('play')}模拟变更重排</button>
        ${plan ? html`<button class="btn btn-success" data-sb="CONFIRM" ${raw(canDecide && plan.status === 'PROPOSED' ? '' : 'disabled')} title="计划部 / 变更总负责人专属">${icon('check')}确认应用排程 (CONFIRM)</button>
          <button class="btn btn-outline-warn" data-sb="ROLLBACK" ${raw(canDecide && plan.status === 'CONFIRMED' ? '' : 'disabled')} title="计划部 / 变更总负责人专属">${icon('rollback')}一键回退排程 (ROLLBACK)</button>` : ''}</div>
      ${!canDecide && plan ? html`<div class="callout warn mb12 small">${icon('lock')}<div>确认 / 回退为计划部、变更总负责人专属操作，请在右上角切换角色。</div></div>` : ''}
      <div class="section-title">${icon('layers')}受影响工单物料齐套率（GET /kitting）</div>
      ${kitting.error ? errorBox(kitting.error) : wos.length ? html`<div class="grid g4 mb12">${wos.map((w) => html`<div class="sugg ${w.kitting_rate_pct >= 100 ? 'lv-LOW' : w.kitting_rate_pct >= 60 ? 'lv-MEDIUM' : 'lv-HIGH'}">
          <div class="row">${ring(w.kitting_rate_pct, { size: 58, color: w.kitting_rate_pct >= 100 ? 'var(--green)' : 'var(--amber)' })}
            <div class="grow"><b class="mono">${w.work_order_id}</b><div class="small dim mono">${w.product_code}</div></div></div>
          <div class="small mt8">即时齐套 ${w.immediate_kitting_rate_pct}% ${meter(w.immediate_kitting_rate_pct, 'violet')}</div>
          <div class="small mt8">含在途 ${w.projected_kitting_rate_pct}% ${meter(w.projected_kitting_rate_pct, 'green')}</div>
          ${w.shortage_list.map((s) => html`<div class="warn-item mt8 ${s.remaining_after_planned_receipts ? 'sev-high' : ''}"><span class="w-ico">${icon('alert')}</span><div class="grow small">
            <b class="mono">${s.item_id}</b> 缺 <b class="c-red">${fmtNum(s.shortage_qty)}</b> / 需 ${fmtNum(s.required_qty)}<div class="tiny mute">需求时点 ${fmtTime(s.required_by)}</div>
            <div class="chips mt8">${s.recommendations.map((r) => html`<span class="chip ${r.action === '替代料' ? 'data' : 'rule'}" title="${JSON.stringify(r)}">${r.action}${r.item_id ? ` ${r.item_id}` : ''}${r.quantity ? ` ×${r.quantity}` : ''}${r.work_order_ids ? ` ${r.work_order_ids.join(',')}` : ''}</span>`)}</div></div></div>`)}
        </div>`)}</div>${explain(kitting)}` : empty('当前切换条件下无受影响工单', 'checkc')}
      ${plan ? planView(plan, lineNames) : html`<div class="section-title mt16">${icon('factory')}当前产线排程（GET /work-orders）</div>${gantt(orders, null, lineNames, new Set(wos.map((w) => w.work_order_id)))}`}`);
  };

  delegate(el, 'click', '[data-sb]', async (e, btn) => {
    const op = btn.dataset.sb;
    if (op === 'simulate') {
      const r = await act(btn, () => POST(ecnUrl(ecn.ecn_id, '/schedule'), undefined), '已生成变更重排方案（PROPOSED）');
      if (r) { plan = r; session(planKey, r.plan_id); draw(); }
      return;
    }
    const r = await act(btn, () => POST(ecnUrl(ecn.ecn_id, `/schedule/${enc(plan.plan_id)}`), { decision: op }),
      op === 'CONFIRM' ? '排程已确认并写入 MES' : '排程已一键回退至原计划');
    if (r) { plan = r; draw(); }
  });
  draw();
  return refresh;
}

function planView(plan, lineNames) {
  const rows = plan.order_schedule_Comparison || [];
  const util = Object.entries(plan.line_utilization_diff || {});
  const statusCls = { PROPOSED: 'b-amber', CONFIRMED: 'b-green', ROLLED_BACK: 'b-slate' }[plan.status];
  const before = rows.map((r) => ({ work_order_id: r.work_order_id, operations: r.original_operations }));
  const after = rows.map((r) => ({ work_order_id: r.work_order_id, operations: r.new_operations }));
  const shiftH = (a, b) => (new Date(b) - new Date(a)) / 3600e3;
  return html`
    <div class="row mt16 mb8"><div class="section-title" style="margin:0">${icon('play')}重排方案 <span class="mono">${plan.plan_id.slice(0, 8)}</span></div>
      <span class="badge ${statusCls}">${plan.status}</span>${plan.decision_actor ? html`<span class="small dim">by ${displayActor(plan.decision_actor)} · ${fmtTime(plan.decision_at)}</span>` : ''}</div>
    <div class="grid g4 mb12">
      ${kpi('延期订单数', html`${plan.delayed_orders_count.before} → <span class="${plan.delayed_orders_count.after > plan.delayed_orders_count.before ? 'c-red' : 'c-green'}">${plan.delayed_orders_count.after}</span>`, { ico: 'clock', color: 'var(--red)', foot: '完工晚于交期的工单' })}
      ${kpi('换线 / 返工切换成本', fmtMoney(plan.switching_cost_rmb), { ico: 'dollar', color: 'var(--amber)', foot: `换线 ${plan.assumptions?.setup_minutes_per_affected_order}min/¥${plan.assumptions?.setup_cost_rmb} · 返工 ¥${plan.assumptions?.rework_unit_cost_rmb}/件` })}
      ${kpi('受影响工单', rows.filter((r) => r.affected_by_ecn).length, { unit: `/ ${rows.length}`, ico: 'layers', foot: '红框标识' })}
      ${kpi('无到货承诺缺口', (plan.unresolved_supply || []).length, { ico: 'alert', color: 'var(--violet)', foot: `按延后 ${plan.assumptions?.unconfirmed_supply_delay_days} 天模拟` })}
    </div>
    <div class="grid g-main">
      <div><div class="section-title">${icon('factory')}产线甘特图（虚线 = 重排前，实色 = 重排后）</div>${gantt(after, before, lineNames, new Set(rows.filter((r) => r.affected_by_ecn).map((r) => r.work_order_id)))}</div>
      <div><div class="section-title">${icon('chart')}产线负荷变化 (pp)</div>
        ${hbars(util.map(([id, u]) => ({ label: u.name || lineNames[id] || id, value: u.difference_pp, u })), { fmt: (v, r) => `${r.u.before_pct.toFixed(1)}→${r.u.after_pct.toFixed(1)}%`, color: (r) => (r.value > 0 ? 'var(--amber)' : 'var(--green)') })}
        <div class="mt12">${explain(plan)}</div></div>
    </div>
    <div class="section-title mt16">${icon('list')}各工单重排前后时间对比</div>
    <div class="table-wrap"><table class="tbl compact"><thead><tr><th>工单</th><th>客户订单</th><th>原开工</th><th>原完工</th><th>新开工</th><th>新完工</th><th class="num">偏移</th><th>交期</th><th>状态</th></tr></thead><tbody>
      ${rows.map((r) => { const late = r.new_end > r.due; const d = shiftH(r.original_end, r.new_end);
        return html`<tr class="${late ? 'row-danger' : r.affected_by_ecn ? 'row-warn' : ''}"><td class="mono"><b>${r.work_order_id}</b>${r.affected_by_ecn ? html` <span class="badge b-red">受影响</span>` : ''}</td><td>${r.customer_order}</td>
          <td class="mono tiny">${fmtTime(r.original_start)}</td><td class="mono tiny">${fmtTime(r.original_end)}</td><td class="mono tiny">${fmtTime(r.new_start)}</td><td class="mono tiny">${fmtTime(r.new_end)}</td>
          <td class="num ${d > 0 ? 'c-red' : ''}">${d > 0 ? '+' : ''}${d.toFixed(1)}h</td><td class="mono tiny">${fmtTime(r.due)}</td><td>${late ? html`<span class="badge b-red">延期</span>` : html`<span class="badge b-green">准时</span>`}</td></tr>`; })}
    </tbody></table></div>`;
}

function gantt(orders, ghost, lineNames, affected = new Set()) {
  const all = [...(orders || []), ...(ghost || [])].flatMap((o) => o.operations || []);
  if (!all.length) return empty('无工单');
  const t0 = Math.min(...all.map((o) => new Date(o.start).getTime()));
  const t1 = Math.max(...all.map((o) => new Date(o.end).getTime()));
  const span = Math.max(1, t1 - t0);
  const lines = [...new Set(all.map((o) => o.line_id))];
  const color = Object.fromEntries([...new Set((orders || []).map((o) => o.work_order_id))].map((id, i) => [id, COLORS[i % COLORS.length]]));
  const pct = (t) => ((new Date(t).getTime() - t0) / span) * 100;
  const tickCount = Math.min(10, Math.ceil(span / 3600e3 / 4));
  const ticks = Array.from({ length: tickCount + 1 }, (_, i) => t0 + (span * i) / tickCount);
  const now = (Date.now() - t0) / span * 100;
  const bars = (list, isGhost) => (list || []).flatMap((o) => (o.operations || []).map((op) => ({ ...op, wo: o.work_order_id, isGhost })));
  return html`<div class="gantt">
    <div class="gantt-axis"><div class="gantt-label"><small>产线 \\ 时间</small></div><div class="ticks">${ticks.map((t) => html`<span class="tick" style="left:${((t - t0) / span) * 100}%">${fmtTime(new Date(t)).slice(5)}</span>`)}</div></div>
    ${lines.map((line) => html`<div class="gantt-row"><div class="gantt-label"><b>${lineNames[line] || line}</b><small class="mono">${line}</small></div>
      <div class="gantt-track" style="--tick:${100 / tickCount}%">
        ${[...bars(ghost, true), ...bars(orders, false)].filter((b) => b.line_id === line).map((b) => html`<div class="bar ${b.isGhost ? 'ghost' : ''} ${!b.isGhost && affected.has(b.wo) ? 'affected' : ''}"
          style="left:${pct(b.start)}%;width:${Math.max(0.6, pct(b.end) - pct(b.start))}%;${raw(b.isGhost ? '' : `background:${color[b.wo]}`)}"
          title="${b.wo} ${fmtTime(b.start)} → ${fmtTime(b.end)}">${b.wo}</div>`)}
        ${now >= 0 && now <= 100 ? html`<span class="now-line" style="left:${now}%"></span>` : ''}</div></div>`)}
  </div><div class="legend mt8">${Object.entries(color).map(([id, c]) => html`<span><i style="background:${raw(c)}"></i>${id}</span>`)}<span><i style="border:1.5px dashed var(--mute)"></i>重排前</span><span><i style="outline:2px solid var(--red)"></i>受 ECN 影响</span></div>`;
}
