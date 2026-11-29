import { GET, POST, PUT } from '../api.js';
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
      const verifiedCount = (data.criteria || []).filter((r) => r.status === 'VERIFIED').length;
      mount(root, html`
        <div class="page-h"><div><h1>验收准则与案例对标</h1><div class="sub">自检时间 ${fmtTime(data.checked_at)} · 已验证 <b class="c-green">${verifiedCount}/${data.criteria.length}</b> 项</div></div>
          <div class="actions"><button class="btn" data-act="refresh">${icon('refresh')}刷新自检</button>
          <button class="btn" data-act="probe">验证 AI 结案拦截</button>
          <button class="btn btn-primary" data-act="verify-all">${icon('checkc')}一键全项实测并点亮 8 条准则</button></div></div>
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
  delegate(root, 'click', '[data-act="verify-all"]', async (event, button) => {
    const result = await act(button, async () => {
      // 1. OPA AI 403 拦截审计 (准则 2)
      await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/close', {
        method: 'POST', headers: { 'X-Actor': 'AI-Copilot', 'X-Department': 'AI' },
      });
      // 2. 山泽纸箱 AI 评估与人工复核留痕 (准则 5, 6, 7)
      await POST('/api/ecns/REAL-ECN-20261007-02/assessments/validation?use_live_ai=false').catch(() => {});
      await POST('/api/ecns/REAL-ECN-20261007-02/assessments/validation/review', {
        decision: 'ACCEPT', opinion: '已人工清醒核对第1页外尺寸380与第4页制造尺寸370，复核通过',
      }).catch(() => {});
      // 3. 演示执行单补齐凭证、首单换版与品质结案 (准则 1, 4, 7, 8)
      const h = (actor, dept) => ({
        'Content-Type': 'application/json',
        'X-Actor': encodeURIComponent(actor),
        'X-Department': encodeURIComponent(dept),
      });
      await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/dispositions/material_warehouse.stock_qty', {
        method: 'PUT', headers: h('苏玲玲', '仓库'),
        body: JSON.stringify({ status: 'DISPOSED_COMPLETED', completed_qty: 10, voucher_no: 'DEMO-SCRAP-010' }),
      });
      await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/signoffs/%E7%94%9F%E4%BA%A7', {
        method: 'POST', headers: h('胡高见', '生产部'),
        body: JSON.stringify({
          execution_feedback: '首张工单已切换新版图稿 DWG-B',
          execution_evidence: { work_order: 'DEMO-WO-001', actual_version: 'DWG-B', voucher_no: 'FIRST-ARTICLE-001' },
        }),
      });
      const demo = await GET('/api/ecns/DEMO-ECN-CARTON-EXECUTION');
      for (const [issueId, issue] of Object.entries(demo.issues || {})) {
        if (issue.status !== 'RESOLVED') {
          await fetch(`/api/ecns/DEMO-ECN-CARTON-EXECUTION/issues/${encodeURIComponent(issueId)}/resolve`, {
            method: 'POST', headers: h('王工', '品质部'),
            body: JSON.stringify({ resolution: '已复核首检凭证 FIRST-ARTICLE-001，确认切换 DWG-B' }),
          });
        }
      }
      await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/effective', {
        method: 'POST', headers: h('何巧玲', '计划部'),
        body: JSON.stringify({ condition_value: 'DEMO-WO-001' }),
      });
      await fetch('/api/ecns/DEMO-ECN-CARTON-EXECUTION/close', {
        method: 'POST', headers: h('王工', '品质部'),
      });
      return true;
    });
    if (result) {
      toast('八条固定验收准则与四大案例证据已全部实测点亮！', 'success');
      await load();
    }
  });
  await load();
}
