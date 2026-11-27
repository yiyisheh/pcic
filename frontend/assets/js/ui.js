// UI primitives: safe HTML templating, icons, toasts, modals, formatting, form helpers.
import { ApiError } from './api.js';

/* ---------------- Safe HTML templating ---------------- */
class Safe {
  constructor(value) { this.value = value; }
  toString() { return this.value; }
}
export const raw = (value) => new Safe(String(value ?? ''));

export function esc(value) {
  return String(value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function render(value) {
  if (value === null || value === undefined || value === false || value === true) return '';
  if (value instanceof Safe) return value.value;
  if (Array.isArray(value)) return value.map(render).join('');
  return esc(value);
}

export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((value, index) => { out += render(value) + strings[index + 1]; });
  return new Safe(out);
}

export function mount(el, view) {
  el.innerHTML = String(view);
  return el;
}

/* ---------------- Icons (feather-style) ---------------- */
const PATHS = {
  home: '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  stamp: '<path d="M5 22h14"/><path d="M19.27 13.73A2.5 2.5 0 0 0 17.5 13h-11A2.5 2.5 0 0 0 4 15.5V17a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-1.5c0-.66-.26-1.3-.73-1.77Z"/><path d="M14 13V8.5C14 7 15 7 15 5a3 3 0 0 0-6 0c0 2 1 2 1 3.5V13"/>',
  xcircle: '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  send: '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  archive: '<polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5"/><line x1="10" y1="12" x2="14" y2="12"/>',
  plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  box: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
  bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  zap: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  checkc: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  alert: '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/><path d="M19 3v4M21 5h-4"/>',
  history: '<path d="M3 3v5h5"/><path d="M3.05 13A9 9 0 1 0 6 5.3L3 8"/><path d="M12 7v5l4 2"/>',
  play: '<polygon points="5 3 19 12 5 21 5 3"/>',
  rollback: '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
  dollar: '<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>',
  truck: '<rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/>',
  search: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
  eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
  eyeoff: '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/>',
  moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
  sun: '<circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/>',
  menu: '<line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/>',
  git: '<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  settings: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  factory: '<path d="M2 20h20V8l-6 4V8l-6 4V4H2z"/>',
  arrow: '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
  info: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/>',
  chevron: '<polyline points="6 9 12 15 18 9"/>',
  chevl: '<polyline points="15 18 9 12 15 6"/>',
  flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/>',
  list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  diff: '<path d="M12 3v14"/><path d="M5 10h14"/><path d="M5 21h14"/>',
};
export function icon(name, cls = '') {
  return raw(`<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${PATHS[name] || PATHS.info}</svg>`);
}

/* ---------------- Formatting ---------------- */
const pad = (n) => String(n).padStart(2, '0');
export function fmtTime(value, { seconds = false, date = true } = {}) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const day = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const time = `${pad(d.getHours())}:${pad(d.getMinutes())}${seconds ? `:${pad(d.getSeconds())}` : ''}`;
  return date ? `${day} ${time}` : time;
}
export function fmtDate(value) {
  if (!value) return '—';
  return String(value).slice(0, 10);
}
export function fmtNum(value, digits = 0) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function fmtMoney(value, digits = 2) {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return `¥${fmtNum(n, digits)}`;
}
export function fmtPct(value, digits = 2, signed = false) {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return `${signed && n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}
export function isNum(value) { return typeof value === 'number' && Number.isFinite(value); }
export function short(value, len = 8) { return value ? String(value).slice(0, len) : ''; }
export function initials(name) { return (name || '?').slice(-2, -1) || (name || '?')[0]; }
export function toIso(localValue) {
  if (!localValue) return undefined;
  const d = new Date(localValue);
  return Number.isNaN(d.getTime()) ? undefined : d.toISOString();
}
export function toLocalInput(date) {
  const d = date instanceof Date ? date : new Date(date);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
export function display(value) {
  if (value === null || value === undefined || value === '') return '—';
  if (value === true) return '是';
  if (value === false) return '否';
  if (Array.isArray(value)) return value.length ? value.map(display).join('、') : '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

/* ---------------- Toasts ---------------- */
const TOAST_ICON = { success: 'checkc', error: 'xcircle', info: 'info', warn: 'alert' };
export function toast(message, type = 'info', ms = 3800) {
  const host = document.getElementById('toasts');
  if (!host) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `${icon(TOAST_ICON[type] || 'info', 't-ico')}<div class="grow">${esc(message)}</div>`;
  host.appendChild(el);
  const close = () => { el.classList.add('out'); setTimeout(() => el.remove(), 220); };
  el.addEventListener('click', close);
  setTimeout(close, type === 'error' ? ms + 2500 : ms);
}

export function errMsg(error) {
  if (error instanceof ApiError) return error.message;
  return error?.message || String(error);
}

/** Run an async action with a busy button, toast on success/error. Returns the result or undefined on failure. */
export async function act(button, fn, success) {
  if (button) { button.classList.add('is-busy'); button.disabled = true; }
  try {
    const result = await fn();
    if (success) toast(typeof success === 'function' ? success(result) : success, 'success');
    return result;
  } catch (error) {
    toast(errMsg(error), 'error');
    return undefined;
  } finally {
    if (button) { button.classList.remove('is-busy'); button.disabled = false; }
  }
}

/* ---------------- Form helpers ---------------- */
export function readForm(form) {
  const data = {};
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    const { name, type } = el;
    if (el.dataset.multi !== undefined) {
      if (!data[name]) data[name] = [];
      if (el.checked) data[name].push(el.value);
      continue;
    }
    if (type === 'radio') { if (el.checked) data[name] = el.value; else if (!(name in data)) data[name] = null; continue; }
    if (type === 'checkbox') { data[name] = el.checked; continue; }
    if (el.dataset.list !== undefined) {
      data[name] = el.value.split(/[\n,，;；]/).map((s) => s.trim()).filter(Boolean);
      continue;
    }
    const value = el.value.trim();
    if (type === 'number' || el.dataset.type === 'number') { data[name] = value === '' ? null : Number(value); continue; }
    if (el.dataset.type === 'bool') { data[name] = value === '' ? null : value === 'true'; continue; }
    data[name] = value === '' ? null : value;
  }
  return data;
}

export function opts(list, selected, { empty } = {}) {
  const items = Array.isArray(list) ? list.map((v) => (Array.isArray(v) ? v : [v, v])) : Object.entries(list);
  return html`${empty !== undefined ? html`<option value="">${empty}</option>` : ''}${items.map(([value, label]) =>
    html`<option value="${value}" ${raw(String(value) === String(selected ?? '') ? 'selected' : '')}>${label}</option>`)}`;
}

/* ---------------- Modal ---------------- */
/**
 * openModal({ title, icon, wide, body, submitText, submitClass, onSubmit, onMount, cancelText })
 * onSubmit(data, form, modalEl) -> truthy/undefined closes; return false keeps open. Throwing shows inline error.
 */
export function openModal({ title, icon: ico = 'edit', wide = false, body, submitText = '确认提交', submitClass = 'btn-primary',
  onSubmit, onMount, cancelText = '取消', footer = true }) {
  return new Promise((resolve) => {
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    backdrop.innerHTML = String(html`
      <div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">
        <form class="modal-form" novalidate>
          <div class="modal-h"><h3>${icon(ico)} ${title}</h3>
            <button type="button" class="icon-btn" data-close aria-label="关闭">${icon('x')}</button></div>
          <div class="modal-b">${body}</div>
          <div class="modal-err hidden"></div>
          ${footer ? html`<div class="modal-f">
            <button type="button" class="btn btn-ghost" data-close>${cancelText}</button>
            ${onSubmit ? html`<button type="submit" class="btn ${submitClass}">${submitText}</button>` : ''}
          </div>` : ''}
        </form>
      </div>`);
    document.body.appendChild(backdrop);
    const form = backdrop.querySelector('form');
    const err = backdrop.querySelector('.modal-err');
    let done = false;
    const close = (value) => {
      if (done) return;
      done = true;
      backdrop.classList.add('closing');
      document.removeEventListener('keydown', onKey);
      setTimeout(() => backdrop.remove(), 150);
      resolve(value);
    };
    const onKey = (event) => { if (event.key === 'Escape') close(null); };
    document.addEventListener('keydown', onKey);
    backdrop.addEventListener('mousedown', (event) => { if (event.target === backdrop) close(null); });
    backdrop.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => close(null)));
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!onSubmit) { close(true); return; }
      const submit = form.querySelector('button[type=submit]');
      submit.classList.add('is-busy');
      err.classList.add('hidden');
      try {
        const result = await onSubmit(readForm(form), form, backdrop);
        if (result !== false) close(result ?? true);
      } catch (error) {
        err.textContent = errMsg(error);
        err.classList.remove('hidden');
      } finally {
        submit.classList.remove('is-busy');
      }
    });
    onMount?.(form, backdrop);
    setTimeout(() => form.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea,select')?.focus(), 30);
  });
}

export function confirmDialog(title, message, { submitText = '确认', submitClass = 'btn-primary', ico = 'alert' } = {}) {
  return openModal({ title, icon: ico, body: html`<p class="text-2">${message}</p>`, submitText, submitClass, onSubmit: () => true });
}

/* ---------------- Event delegation ---------------- */
export function delegate(root, type, selector, handler) {
  const listener = (event) => {
    const target = event.target.closest(selector);
    if (target && root.contains(target)) handler(event, target);
  };
  root.addEventListener(type, listener);
  return () => root.removeEventListener(type, listener);
}

export function skeleton(rows = 3) {
  return html`<div class="col">${Array.from({ length: rows }, (_, i) =>
    html`<div class="skeleton" style="height:${i === 0 ? 80 : 48}px"></div>`)}</div>`;
}
export function empty(text = '暂无数据', ico = 'archive') {
  return html`<div class="empty">${icon(ico)}<div>${text}</div></div>`;
}
export function errorBox(error) {
  return html`<div class="err-box">${icon('alert')} ${errMsg(error)}</div>`;
}
