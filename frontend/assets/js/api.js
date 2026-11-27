// REST client for the PCIC FastAPI backend.
// All write endpoints read the operator identity from X-Actor / X-Department (URL-encoded).
import { state } from './state.js';
import { FIELD_LABELS, GATES } from './constants.js';

export class ApiError extends Error {
  constructor(status, detail) {
    super(formatDetail(detail, status));
    this.status = status;
    this.detail = detail;
  }
}

export function formatDetail(detail, status) {
  if (detail == null || detail === '') return status ? `请求失败 (HTTP ${status})` : '请求失败';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((e) => {
      const loc = (e.loc || []).filter((x) => x !== 'body' && x !== 'query').join('.');
      const label = FIELD_LABELS[loc] || loc;
      return label ? `${label}：${e.msg}` : e.msg;
    }).join('；');
  }
  if (typeof detail === 'object') {
    const message = detail.message || '操作被拦截';
    if (Array.isArray(detail.fields)) {
      return `${message}：${detail.fields.map((f) => FIELD_LABELS[f] || f).join('、')}`;
    }
    if (Array.isArray(detail.reasons)) {
      const rows = detail.reasons.map((r) => {
        const gate = GATES[r.gate]?.title || r.gate;
        const target = r.department || r.item_id || (r.issue_id ? `异常 ${r.issue_id.slice(0, 6)}` : '');
        return `${gate}${target ? `[${target}]` : ''} ${r.reason}`;
      });
      return `${message}：${rows.join('；')}`;
    }
    return detail.message || JSON.stringify(detail);
  }
  return String(detail);
}

export async function api(method, path, { body, desens = false, query, raw = false } = {}) {
  const url = new URL(path, window.location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
    }
  }
  if (desens && state.desensitize) url.searchParams.set('desensitize', 'true');
  const headers = {
    Accept: 'application/json',
    'X-Actor': encodeURIComponent(state.role.actor),
    'X-Department': encodeURIComponent(state.role.dept),
  };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch (error) {
    throw new ApiError(0, `无法连接 PCIC 后端服务：${error.message}`);
  }
  if (raw && response.ok) return response;
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!response.ok) {
    const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : data;
    throw new ApiError(response.status, detail);
  }
  return data;
}

export const GET = (path, options) => api('GET', path, options);
export const POST = (path, body, options = {}) => api('POST', path, { ...options, body });
export const PUT = (path, body, options = {}) => api('PUT', path, { ...options, body });
export const PATCH = (path, body, options = {}) => api('PATCH', path, { ...options, body });

export const enc = encodeURIComponent;
export const ecnUrl = (id, route = '') => `/api/ecns/${enc(id)}${route}`;

// Cached reference data (company profile, management standard, workflow rules)
export async function reference() {
  if (!state.cache.reference) state.cache.reference = await GET('/api/reference');
  return state.cache.reference;
}
export async function rules() {
  if (!state.cache.rules) state.cache.rules = await GET('/api/rules');
  return state.cache.rules;
}
export async function listEcns() {
  const rows = await GET('/api/ecns', { desens: true });
  state.cache.ecnIds = rows.map((r) => r.ecn_id);
  return rows;
}
