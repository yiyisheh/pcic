// 历次变更与版本演进树：按客户 / 产品品号 / 日期追溯版本演化与字段 Diff（GET /api/traceability）
import { GET, reference } from '../api.js';
import { html, icon, mount, delegate, errorBox, empty, fmtDate, opts } from '../ui.js';
import { statusBadge, diffTable, triggerLabel } from '../components.js';

export async function render(root, params, ctx) {
  const filters = { customer: params.customer || '', product_code: params.product || '', start: '', end: '' };
  let data = null;
  let selected = null;
  const customers = (await reference().catch(() => ({}))).company?.major_customers || [];

  async function load() {
    mount(root.querySelector('#trace-body'), html`<div class="skeleton" style="height:300px"></div>`);
    try {
      data = await GET('/api/traceability', { query: filters, desens: true });
    } catch (error) {
      mount(root.querySelector('#trace-body'), errorBox(error));
      return;
    }
    if (!data.changes.some((c) => c.ecn_id === selected)) selected = [...data.changes].reverse().find((c) => c.parent_ecn_id)?.ecn_id || data.changes.at(-1)?.ecn_id;
    draw();
  }

  function chain(entries) {
    // order nodes by lineage: roots first, then children (supports branches)
    const children = {};
    const ids = new Set(entries.map((e) => e.ecn_id));
    for (const e of entries) {
      const parent = ids.has(e.parent_ecn_id) ? e.parent_ecn_id : null;
      (children[parent] = children[parent] || []).push(e);
    }
    const walk = (parent) => (children[parent] || []).map((node) => ({ node, next: walk(node.ecn_id) }));
    return walk(null);
  }
  function treeView(branches, latestIds) {
    return branches.map(({ node, next }, i) => html`${i ? html`<span style="width:16px"></span>` : ''}
      <div class="vnode ${node.ecn_id === selected ? 'sel' : ''} ${latestIds.has(node.ecn_id) ? 'latest' : ''}" data-sel="${node.ecn_id}">
        <div class="vv">${node.product_version}</div><div class="tiny dim">基于 ${node.base_product_version || '初始版本'}</div>
        <div class="small mono mt8 ellipsis" title="${node.ecn_id}">${node.ecn_id}</div></div>
      ${next.length ? html`<span class="vlink"></span>${next.length > 1 ? html`<div class="vbranch">${next.map((b) => html`<div class="vtree" style="padding:0">${treeView([b], latestIds)}</div>`)}</div>` : treeView(next, latestIds)}` : ''}`);
  }

  function draw() {
    const trees = Object.entries(data.version_trees || {});
    const sel = data.changes.find((c) => c.ecn_id === selected);
    mount(root.querySelector('#trace-body'), html`
      <div class="card mb12"><div class="card-h"><h3>${icon('git')}产品版本演进树</h3><span class="sub">${trees.length} 个产品 · 点击节点查看字段 Diff</span></div>
        <div class="card-b col gap16">${trees.length ? trees.map(([product, entries]) => {
          const hasChild = new Set(entries.map((e) => e.parent_ecn_id));
          const latest = new Set(entries.filter((e) => !hasChild.has(e.ecn_id)).map((e) => e.ecn_id));
          return html`<div><div class="row mb8"><b class="mono big">${product}</b><span class="badge b-violet">${entries.length} 个版本</span>
            <span class="dim small">${entries.map((e) => e.product_version).join(' → ')}</span></div>
            <div class="vtree">${treeView(chain(entries), latest)}</div></div>`;
        }) : empty('无版本演进数据')}</div></div>
      <div class="grid g-side">
        <div class="card"><div class="card-h"><h3>${icon('diff')}版本字段 Diff</h3>${sel ? html`<span class="sub mono">${sel.ecn_id}</span>` : ''}
          ${sel ? html`<span class="tools"><a class="btn btn-sm" href="#/ecn/${encodeURIComponent(sel.ecn_id)}">${icon('file')}打开</a></span>` : ''}</div>
          <div class="card-b">${sel ? html`<dl class="kv mb12"><dt>客户</dt><dd>${sel.customer_name || '—'}</dd><dt>产品</dt><dd class="mono">${sel.product_code || '—'}</dd>
            <dt>版本</dt><dd class="mono">${sel.base_product_version || '—'} → <b class="c-accent">${sel.product_version || '—'}</b></dd>
            <dt>父 ECN</dt><dd class="mono">${sel.parent_ecn_id || '—'}</dd><dt>状态</dt><dd>${statusBadge(sel.status)}</dd><dt>申请日</dt><dd class="mono">${fmtDate(sel.apply_date)}</dd></dl>
            ${diffTable(sel.diff)}
            ${(sel.revision_history || []).length ? html`<div class="section-title mt12">${icon('refresh')}单据内修订重审</div>${sel.revision_history.map((r) => html`<div class="small">${r.mode} · ${r.previous_version}→${r.new_version} · ${(r.diff || []).length} 项</div>`)}` : ''}`
            : empty('选择一个版本节点')}</div></div>
        <div class="card"><div class="card-h"><h3>${icon('list')}历次变更记录</h3><span class="sub">${data.changes.length} 条</span></div>
          <div class="card-b flush table-wrap"><table class="tbl"><thead><tr><th>申请日</th><th>ECN</th><th>客户</th><th>品号</th><th>版本</th><th>变更后</th><th>状态</th></tr></thead>
            <tbody>${[...data.changes].reverse().map((c) => html`<tr class="clickable ${c.ecn_id === selected ? 'row-ok' : ''}" data-sel="${c.ecn_id}">
              <td class="mono small">${fmtDate(c.apply_date)}</td><td class="mono small">${c.ecn_id}</td><td class="small">${c.customer_name || '—'}</td>
              <td class="mono">${c.product_code || '—'}</td><td class="mono small">${c.base_product_version || '—'}→${c.product_version || '—'}</td>
              <td class="small ellipsis" style="max-width:260px" title="${c.after_change}">${c.after_change || '—'}</td><td>${statusBadge(c.status)}</td></tr>`)}</tbody></table></div></div>
      </div>`);
  }

  mount(root, html`
    <div class="page-h"><div><h1>历次变更与版本追溯</h1><div class="sub">按客户、产品品号、时间范围追溯变更链（如 KT0469：V1.0 → V1.1 → V2.0）</div></div></div>
    <form class="card mb12" id="trace-filter"><div class="filter-bar" style="border:0">
      <span class="small dim">${icon('search')} 客户</span><input class="input sm" style="width:180px" name="customer" list="trace-cust" value="${filters.customer}" placeholder="名称 / 简称 / 编码">
      <datalist id="trace-cust">${customers.map((c) => html`<option value="${c.short_name}">${c.name}</option>`)}</datalist>
      <span class="small dim">品号</span><select class="select sm" style="width:160px" name="product_code">${opts(['KT0469', 'YL-CAT6-SZ380'], filters.product_code, { empty: '全部' })}</select>
      <span class="small dim">起</span><input class="input sm" type="date" style="width:150px" name="start"><span class="small dim">止</span><input class="input sm" type="date" style="width:150px" name="end">
      <button class="btn btn-sm btn-primary">${icon('search')}查询</button><button type="button" class="btn btn-sm btn-ghost" data-act="reset">重置</button>
      <span class="ml-auto small dim">变更原因示例：${triggerLabel('CUSTOMER_REQ')}</span></div></form>
    <div id="trace-body"></div>`);

  root.querySelector('#trace-filter').addEventListener('submit', (event) => {
    event.preventDefault();
    const f = event.target;
    Object.assign(filters, { customer: f.customer.value.trim(), product_code: f.product_code.value, start: f.start.value, end: f.end.value });
    load();
  });
  delegate(root, 'click', '[data-act="reset"]', () => {
    const f = root.querySelector('#trace-filter');
    f.reset();
    f.customer.value = '';
    f.product_code.value = '';
    Object.assign(filters, { customer: '', product_code: '', start: '', end: '' });
    load();
  });
  delegate(root, 'click', '[data-sel]', (e, el) => { selected = el.dataset.sel; draw(); });
  await load();
}
