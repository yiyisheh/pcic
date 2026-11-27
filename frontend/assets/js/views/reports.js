// 统计分析看板：客户变更频次、变更原因分布、产品版本数、累计成本影响（GET /api/reports）
import { GET } from '../api.js';
import { html, icon, mount, errorBox, fmtMoney, fmtPct, fmtNum, empty } from '../ui.js';
import { kpi, hbars, donut, columns } from '../components.js';

export async function render(root) {
  const filters = { start: '', end: '' };
  mount(root, html`
    <div class="page-h"><div><h1>统计分析看板</h1><div class="sub">客户变更频次 · 变更原因分布 · 版本演进 · 累计成本影响（支持对外脱敏）</div></div>
      <form class="actions row" id="rep-filter"><span class="small dim">起</span><input class="input sm" type="date" name="start" style="width:150px">
        <span class="small dim">止</span><input class="input sm" type="date" name="end" style="width:150px"><button class="btn btn-sm btn-primary">${icon('search')}统计</button></form></div>
    <div id="rep-body"></div>`);
  const body = root.querySelector('#rep-body');

  async function load() {
    mount(body, html`<div class="skeleton" style="height:360px"></div>`);
    let data;
    try { data = await GET('/api/reports', { query: filters, desens: true }); } catch (error) { mount(body, errorBox(error)); return; }
    const freq = data.customer_frequency || [];
    const triggers = data.trigger_distribution || [];
    const versions = Object.entries(data.product_version_statistics || {});
    const costs = data.cost_impact?.by_ecn || [];
    const total = freq.reduce((s, r) => s + r.count, 0);
    const maxCost = costs.reduce((m, c) => (Math.abs(c.total_rmb) > Math.abs(m?.total_rmb ?? 0) ? c : m), null);
    mount(body, html`
      <div class="grid g4 mb12">
        ${kpi('统计期变更单', total, { ico: 'file', foot: `${freq.length} 个客户` })}
        ${kpi('累计成本影响', fmtMoney(data.cost_impact?.cumulative_rmb), { ico: 'dollar', color: 'var(--amber)', foot: '价差×订单量 + 呆滞 + 返工' })}
        ${kpi('版本演进产品数', versions.length, { ico: 'git', color: 'var(--violet)', foot: versions.map(([p, n]) => `${p}:${n}`).join(' · ') || '—' })}
        ${kpi('单笔最大成本影响', maxCost ? fmtMoney(maxCost.total_rmb) : '—', { ico: 'alert', color: 'var(--red)', foot: maxCost?.ecn_id || '' })}
      </div>
      <div class="grid g3 mb12">
        <div class="card"><div class="card-h"><h3>${icon('users')}客户变更频次排行</h3></div>
          <div class="card-b">${freq.length ? hbars(freq.map((r) => ({ label: r.customer_name || r.customer_id || '未识别', value: r.count })), { fmt: (v) => `${v} 次` }) : empty()}</div></div>
        <div class="card"><div class="card-h"><h3>${icon('target')}变更原因分布</h3></div>
          <div class="card-b">${triggers.length ? donut(triggers.map((t) => ({ label: t.trigger, value: t.count, extra: fmtPct(t.percentage, 1) })), { center: total }) : empty()}</div></div>
        <div class="card"><div class="card-h"><h3>${icon('git')}产品版本数</h3></div>
          <div class="card-b">${versions.length ? columns(versions.map(([p, n]) => ({ label: p, value: n }))) : empty()}</div></div>
      </div>
      <div class="card"><div class="card-h"><h3>${icon('dollar')}逐单成本影响明细</h3><span class="sub">AI cost_impact 口径，可下钻至变更单</span></div>
        <div class="card-b grid g-side">
          <div>${costs.length ? hbars(costs.filter((c) => c.total_rmb).map((c) => ({ label: c.ecn_id, value: c.total_rmb })), { fmt: (v) => fmtMoney(v, 0), color: 'linear-gradient(90deg,var(--amber),var(--red))' }) : ''}
            ${costs.every((c) => !c.total_rmb) ? empty('暂无成本变动') : ''}</div>
          <div class="table-wrap"><table class="tbl compact"><thead><tr><th>ECN</th><th class="num">原价</th><th class="num">现价</th><th class="num">涨幅</th><th class="num">订单量</th><th class="num">增量</th><th class="num">潜在呆滞</th><th class="num">返工</th><th class="num">合计</th></tr></thead>
            <tbody>${costs.map((c) => html`<tr class="clickable" onclick="location.hash='#/ecn/${encodeURIComponent(c.ecn_id)}'">
              <td class="mono small">${c.ecn_id}</td><td class="num">${c.original_price ?? '—'}</td><td class="num">${c.current_price ?? '—'}</td>
              <td class="num ${Number(c.increase_pct) > 0 ? 'c-red' : ''}">${c.increase_pct == null ? '—' : fmtPct(c.increase_pct, 2, true)}</td><td class="num">${fmtNum(c.order_qty)}</td>
              <td class="num">${fmtMoney(c.incremental_rmb)}</td><td class="num c-amber">${fmtMoney(c.potential_scrap_rmb)}</td><td class="num">${fmtMoney(c.estimated_rework_rmb)}</td>
              <td class="num bold">${fmtMoney(c.total_rmb)}</td></tr>`)}</tbody></table></div>
        </div></div>`);
  }
  root.querySelector('#rep-filter').addEventListener('submit', (event) => {
    event.preventDefault();
    filters.start = event.target.start.value;
    filters.end = event.target.end.value;
    load();
  });
  await load();
}
