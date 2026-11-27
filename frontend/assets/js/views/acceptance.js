import { GET } from '../api.js';
import { act, delegate, errorBox, fmtTime, html, icon, mount, toast } from '../ui.js';

function evidence(records) {
  return records.map((record) => html`<div class="col gap8 mb12">
    <div class="row wrap"><b class="grow">${record.label}</b>
      <a class="btn btn-sm" href="${record.href}">查看场景 ${icon('arrow')}</a></div>
    <div class="small dim">${record.role} · ${record.steps}</div>
    <details><summary class="small">查看自检结果</summary>
      <div class="mono tiny mt8">${record.api}</div><pre class="pre">${JSON.stringify(record.observed, null, 2)}</pre></details>
  </div>`);
}

export async function render(root, params, ctx) {
  async function load() {
    mount(root, html`<div class="skeleton" style="height:140px"></div>`);
    try {
      const data = await GET('/api/acceptance-criteria', { desens: true });
      if (!ctx.isCurrent()) return;
      mount(root, html`
        <div class="page-h"><div><h1>验收准则与案例对标</h1><div class="sub">自检时间 ${fmtTime(data.checked_at)}</div></div>
          <div class="actions"><button class="btn" data-act="refresh">${icon('refresh')}刷新自检</button>
          <button class="btn btn-primary" data-act="probe">验证 AI 结案拦截</button></div></div>
        <div class="grid g2 mb12">
          ${data.criteria.map((row) => html`<section class="card">
            <div class="card-h"><h3>${row.id}. ${row.title}</h3>
              <span class="badge ${row.status === 'VERIFIED' ? 'b-green' : 'b-amber'}">${row.status === 'VERIFIED' ? '已有自检证据' : '待验证'}</span></div>
            <div class="card-b">${row.scope ? html`<div class="small dim mb12">${row.scope}</div>` : ''}${evidence(row.evidence)}</div>
          </section>`)}
        </div>
        <h2>案例对照</h2>
        <div class="grid g2 mt12">
          ${data.case_studies.map((row) => html`<section class="card">
            <div class="card-h"><h3>${row.name}</h3></div><div class="card-b"><div class="dim mb12">${row.mapping}</div>${evidence(row.evidence)}</div>
          </section>`)}
        </div>`);
    } catch (error) {
      if (ctx.isCurrent()) mount(root, errorBox(error));
    }
  }
  delegate(root, 'click', '[data-act="refresh"]', load);
  delegate(root, 'click', '[data-act="probe"]', async (event, button) => {
    const result = await act(button, async () => {
      const response = await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/close', {
        method: 'POST', headers: { 'X-Actor': 'AI-Copilot', 'X-Department': 'AI' },
      });
      if (response.status !== 403) throw new Error(`预期返回 HTTP 403，实际返回 HTTP ${response.status}`);
      return true;
    });
    if (result) {
      toast('HTTP 403 · 已记录安全审计', 'success');
      await load();
    }
  });
  await load();
}
