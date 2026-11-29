// Global client state: operator identity, desensitization switch, theme
import { ROLES } from './constants.js';

function load(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw == null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}
function save(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage disabled */ }
}

const listeners = new Set();

export const state = {
  role: load('pcic.role', ROLES[0]),
  desensitize: load('pcic.desens', false),
  theme: load('pcic.theme', 'light'),
  collapsed: load('pcic.collapsed', false),
  cache: {},
};

if (!state.role || !state.role.dept || !state.role.actor) state.role = ROLES[0];

export function on(fn) { listeners.add(fn); return () => listeners.delete(fn); }
function emit(type) { for (const fn of listeners) fn(type); }

export function setRole(role) {
  state.role = { dept: role.dept, actor: role.actor };
  save('pcic.role', state.role);
  emit('role');
}
export function setDesensitize(value) {
  state.desensitize = !!value;
  save('pcic.desens', state.desensitize);
  emit('desens');
}
export function setTheme(theme) {
  state.theme = theme;
  document.documentElement.dataset.theme = theme;
  save('pcic.theme', theme);
}
export function setCollapsed(value) {
  state.collapsed = value;
  save('pcic.collapsed', value);
}
export function isRole(...departments) { return departments.includes(state.role.dept); }

export function session(key, value) {
  const full = `pcic.${key}`;
  if (value === undefined) {
    try { return JSON.parse(sessionStorage.getItem(full)); } catch { return null; }
  }
  try {
    if (value === null) sessionStorage.removeItem(full);
    else sessionStorage.setItem(full, JSON.stringify(value));
  } catch { /* ignore */ }
  return value;
}
