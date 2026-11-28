// PCIC application shell: sidebar navigation, top bar (role switcher, desensitization switch, theme), hash router.
import { state, on, setRole, setDesensitize, setTheme, setCollapsed } from './state.js';
import { ROLES, EXTRA_ROLES, SEED, STATES, displayActor, displayDept, DEPT_PERMISSIONS } from './constants.js';
import { GET, reference, listEcns } from './api.js';
import { html, raw, icon, mount, toast, errorBox, fmtTime, delegate } from './ui.js';

const ROUTES = {
  dashboard: { title: '工作台 · 全流程协同', loader: () => import('./views/dashboard.js') },
  ecn: { title: '变更单详情', loader: () => import('./views/ecn.js') },
  supply: { title: '供应链 & MES 排产沙盘', loader: () => import('./views/supply.js') },
  trace: { title: '版本追溯', loader: () => import('./views/trace.js') },
  reports: { title: '统计分析看板', loader: () => import('./views/reports.js') },
  config: { title: '规则配置 & WMS 同步', loader: () => import('./views/config.js') },
  acceptance: { title: '验收准则与案例对标', loader: () => import('./views/acceptance.js') },
  nlq: { title: '自然语言查询助手', loader: () => import('./views/nlq.js') },
};

const NAV = [
  { label: '第一层 · 流程与数据基线', items: [
    { route: 'dashboard', href: '#/', ico: 'home', text: '工作台 / 待办看板' },
  ] },
  { label: '第二层 · 智能评估与执行', items: [
    { route: 'supply', href: '#/supply', ico: 'truck', text: '供应链 & 排产沙盘' },
  ] },
  { label: '第三层 · 追溯与洞察', items: [
    { route: 'trace', href: '#/trace', ico: 'git', text: '版本追溯树' },
    { route: 'reports', href: '#/reports', ico: 'chart', text: '统计报表' },
    { route: 'nlq', href: '#/nlq', ico: 'message', text: 'NLQ 智能问答' },
    { route: 'config', href: '#/config', ico: 'settings', text: '规则配置 / WMS' },
    { route: 'acceptance', href: '#/acceptance', ico: 'shield', text: '验收准则 / 案例对标' },
  ] },
];

let current = { name: null, params: {}, cleanup: null };
let shell;

export function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, query = ''] = raw.split('?');
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
  const params = Object.fromEntries(new URLSearchParams(query));
  const name = parts[0] && ROUTES[parts[0]] ? parts[0] : (parts[0] === 'ecns' ? 'dashboard' : 'dashboard');
  if (name === 'ecn') { params.id = parts[1]; params.tab = parts[2] || params.tab; }
  return { name, params };
}

/* ---------------- Shell ---------------- */
function shellView() {
  return html`
  <div class="shell ${state.collapsed ? 'collapsed' : ''}">
    <aside class="sidebar">
      <div class="brand"><div class="brand-logo">PC</div>
        <div class="brand-text"><div class="brand-name">PCIC</div><div class="brand-sub">生产变更智能协同系统</div></div></div>
      <nav class="nav" id="nav"></nav>
      <div class="side-foot"><div>慈溪市甬联电子有限公司</div><div>制度 <b>YL-SL3-001 D/0</b> · 表单 <b>YL-RD4-001</b></div></div>
    </aside>
    <div class="main">
      <header class="topbar">
        <button class="icon-btn" data-act="collapse" title="折叠侧栏">${icon('menu')}</button>
        <div class="crumbs" id="crumbs"></div>
        <form class="top-search" id="search" autocomplete="off">${icon('search')}
          <input class="input" name="q" placeholder="ECN 编号 / 料号，回车跳转" list="ecn-ids"><datalist id="ecn-ids"></datalist></form>
        <div class="top-right">
          <span class="health" id="health"><span class="dot"></span><span>连接中</span></span>
          <span class="clock" id="clock"></span>
          <label class="desens ${state.desensitize ? 'on' : ''}" id="desens" title="对外数据脱敏开关：开启后所有查询附带 desensitize=true">
            <span class="switch"><input type="checkbox" ${raw(state.desensitize ? 'checked' : '')}><span></span></span>
            ${icon(state.desensitize ? 'eyeoff' : 'eye')}<span>${state.desensitize ? '脱敏中' : '对外脱敏'}</span></label>
          <button class="icon-btn" data-act="theme" title="切换明暗主题">${icon(state.theme === 'dark' ? 'sun' : 'moon')}</button>
          <div style="position:relative" id="role-wrap">
            <button class="role-btn" data-act="role" title="切换当前操作角色 / 部门（写入 X-Actor / X-Department）">
              <span class="avatar">${displayActor(state.role.actor).slice(0, 1)}</span>
              <span class="role-meta"><small>当前角色 · ${displayDept(state.role.dept)}</small><b>${displayActor(state.role.actor)}</b></span>${icon('chevron')}
            </button>
          </div>
        </div>
      </header>
      <div class="callout info" style="margin:8px 20px 0;padding:7px 14px;border-radius:8px;font-size:12.5px">
        ${icon('shield')}<div><b>权限隔离视图 · ${displayDept(state.role.dept)} · ${displayActor(state.role.actor)}</b>：${DEPT_PERMISSIONS[state.role.dept] || '系统按当前部门与岗位权限动态渲染待办、会签字段与操作按钮'}</div>
      </div>
      ${state.desensitize ? html`<div class="desens-banner">${icon('eyeoff')} 对外脱敏模式已开启：人员、客户、客户料号、单价等敏感字段在查询结果中已掩码（desensitize=true）</div>` : ''}
      <main id="page"></main>
    </div>
  </div>`;
}

function roleDropdown() {
  const all = [...ROLES, ...EXTRA_ROLES];
  return html`<div class="dropdown" id="role-dd">
    <div class="section-title">${icon('users')} 一键切换角色 / 部门（请求头 X-Actor / X-Department）</div>
    <div class="role-grid">${all.map((r, i) => html`
      <button type="button" class="role-opt ${r.dept === state.role.dept && r.actor === state.role.actor ? 'active' : ''}" data-role="${i}">
        <span class="avatar sm">${r.actor.slice(0, 1)}</span><span><b>${displayDept(r.dept)}-${displayActor(r.actor)}</b><small>${r.desc}</small></span></button>`)}</div>
    <hr><div class="section-title">${icon('edit')} 自定义身份（不在岗代办人等）</div>
    <form class="row" id="role-custom"><input class="input sm" name="dept" placeholder="部门" value="${state.role.dept}">
      <input class="input sm" name="actor" placeholder="姓名" value="${state.role.actor}"><button class="btn btn-sm btn-primary">应用</button></form>
  </div>`;
}

async function renderNav() {
  const nav = document.getElementById('nav');
  if (!nav) return;
  const { name, params } = current;
  let ecns = [];
  try { ecns = state.cache.navEcns || []; } catch { /* ignore */ }
  const active = (route) => (route === name ? 'active' : '');
  mount(nav, html`${NAV.map((group, gi) => html`<div class="nav-group"><div class="nav-label">${group.label}</div>
    ${group.items.map((item) => html`<a href="${item.href}" class="${active(item.route)}" title="${item.text}">${icon(item.ico)}<span>${item.text}</span></a>`)}
    ${gi === 0 ? html`<div class="nav-sub">${ecns.slice(0, 9).map((e) => html`
      <a href="#/ecn/${encodeURIComponent(e.ecn_id)}" class="${name === 'ecn' && params.id === e.ecn_id ? 'active' : ''}" title="${e.ecn_id}">
        <span class="dot" style="background:var(--${STATES[e.status]?.color || 'slate'})"></span><span class="ellipsis">${e.ecn_id}</span></a>`)}</div>` : ''}
  </div>`)}`);
}

async function refreshNavData() {
  try {
    const rows = await listEcns();
    const pin = [SEED.CERTIFICATE, SEED.CARTON];
    rows.sort((a, b) => (pin.indexOf(b.ecn_id) - pin.indexOf(a.ecn_id)) || String(b.apply_date).localeCompare(String(a.apply_date)));
    state.cache.navEcns = rows;
    const list = document.getElementById('ecn-ids');
    if (list) mount(list, html`${rows.map((r) => html`<option value="${r.ecn_id}">`)}`);
    renderNav();
  } catch { /* backend unreachable; health indicator will show */ }
}

function renderCrumbs(extra) {
  const el = document.getElementById('crumbs');
  if (!el) return;
  const r = ROUTES[current.name];
  mount(el, html`<span>PCIC</span>${icon('chevl', '')}<b>${extra || r?.title || ''}</b>`);
  el.querySelector('svg').style.transform = 'rotate(180deg)';
}

async function checkHealth() {
  const el = document.getElementById('health');
  if (!el) return;
  try {
    const h = await GET('/health');
    el.className = 'health ok';
    el.lastElementChild.textContent = h.seeded ? '后端在线 · 已加载基线' : '后端在线';
  } catch {
    el.className = 'health bad';
    el.lastElementChild.textContent = '后端离线';
  }
}

function tickClock() {
  const el = document.getElementById('clock');
  if (el) el.textContent = fmtTime(new Date(), { seconds: true });
}

/* ---------------- Router ---------------- */
async function route() {
  const { name, params } = parseHash();
  if (typeof current.cleanup === 'function') { try { current.cleanup(); } catch { /* ignore */ } }
  current = { name, params, cleanup: null };
  renderNav();
  renderCrumbs(name === 'ecn' && params.id ? `变更单 ${params.id}` : null);
  const page = document.getElementById('page');
  const token = Symbol('route');
  page.dataset.token = '';
  route.token = token;
  mount(page, html`<div class="page"><div class="skeleton" style="height:120px"></div></div>`);
  try {
    const mod = await ROUTES[name].loader();
    if (route.token !== token) return;
    const container = document.createElement('div');
    container.className = 'page';
    page.replaceChildren(container);
    const ctx = { navigate, refreshNav: refreshNavData, setCrumb: renderCrumbs, isCurrent: () => route.token === token };
    current.cleanup = await mod.render(container, params, ctx);
  } catch (error) {
    console.error(error);
    mount(page, html`<div class="page">${errorBox(error)}</div>`);
  }
}

function rerender() {
  // Re-render shell (top bar reflects new role/desens) and current route.
  const page = document.getElementById('page');
  const scroll = window.scrollY;
  boot(false);
  route().then(() => window.scrollTo(0, scroll));
  return page;
}

function bindShell() {
  const root = document.getElementById('app');
  delegate(root, 'click', '[data-act="collapse"]', () => {
    setCollapsed(!state.collapsed);
    root.querySelector('.shell').classList.toggle('collapsed', state.collapsed);
  });
  delegate(root, 'click', '[data-act="theme"]', (e, btn) => {
    setTheme(state.theme === 'dark' ? 'light' : 'dark');
    mount(btn, icon(state.theme === 'dark' ? 'sun' : 'moon'));
  });
  delegate(root, 'click', '[data-act="role"]', (event) => {
    event.stopPropagation();
    const wrap = document.getElementById('role-wrap');
    const existing = document.getElementById('role-dd');
    if (existing) { existing.remove(); return; }
    wrap.insertAdjacentHTML('beforeend', String(roleDropdown()));
  });
  delegate(root, 'click', '[data-role]', (event, btn) => {
    const role = [...ROLES, ...EXTRA_ROLES][Number(btn.dataset.role)];
    setRole(role);
  });
  delegate(root, 'submit', '#role-custom', (event, form) => {
    event.preventDefault();
    const dept = form.dept.value.trim();
    const actor = form.actor.value.trim();
    if (dept && actor) setRole({ dept, actor });
  });
  delegate(root, 'change', '#desens input', (event, input) => setDesensitize(input.checked));
  delegate(root, 'submit', '#search', (event, form) => {
    event.preventDefault();
    const q = form.q.value.trim();
    if (!q) return;
    const ids = state.cache.ecnIds || [];
    const hit = ids.find((id) => id.toLowerCase() === q.toLowerCase()) || ids.find((id) => id.toLowerCase().includes(q.toLowerCase()));
    if (hit) navigate(`#/ecn/${encodeURIComponent(hit)}`);
    else navigate(`#/supply?item=${encodeURIComponent(q)}`);
    form.q.value = '';
  });
  document.addEventListener('click', (event) => {
    const dd = document.getElementById('role-dd');
    if (dd && !dd.contains(event.target) && !event.target.closest('[data-act="role"]')) dd.remove();
  });
}

function boot(first = true) {
  const root = document.getElementById('app');
  mount(root, shellView());
  if (first) bindShell();
  renderNav();
  checkHealth();
  tickClock();
  refreshNavData();
}

on((type) => {
  if (type === 'role') toast(`已切换为 ${displayDept(state.role.dept)} · ${displayActor(state.role.actor)}`, 'info', 2200);
  if (type === 'desens') toast(state.desensitize ? '对外脱敏已开启：查询结果附带 desensitize=true' : '已关闭脱敏，显示内部原始数据', 'warn', 2600);
  rerender();
});

window.addEventListener('hashchange', route);
boot(true);
route();
reference().catch(() => {});
setInterval(tickClock, 1000);
setInterval(checkHealth, 30000);
window.PCIC = { navigate, state };
