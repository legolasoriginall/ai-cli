// Local persistence. The original app keeps this in SQLite behind Flask; here the
// same records live in localStorage so the studio works with no server at all.

const KEY = 'dzkj.studio.v1';

const DEFAULTS = {
  lang: 'en',
  plan: 'free',
  planExpiry: null,
  notes: {},
  bookmarks: [],
  payments: [],
  imports: [],
};

let state = null;

function read() {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return { ...DEFAULTS };
    const parsed = JSON.parse(raw);
    return { ...DEFAULTS, ...parsed };
  } catch {
    return { ...DEFAULTS };
  }
}

export function getState() {
  if (!state) state = read();
  return state;
}

export function save() {
  try {
    localStorage.setItem(KEY, JSON.stringify(getState()));
  } catch {
    /* storage full or blocked — the session still works in memory */
  }
  return getState();
}

/* ------------------------------------------------------------------ plan */

export function planActive() {
  const s = getState();
  if (s.plan === 'free') return false;
  if (!s.planExpiry) return true;
  return s.planExpiry > Date.now();
}

export function currentPlan() {
  const s = getState();
  return planActive() ? s.plan : 'free';
}

export function activatePlan(code, days) {
  const s = getState();
  s.plan = code;
  s.planExpiry = days ? Date.now() + days * 86400000 : null;
  save();
  return s;
}

export function recordPayment(plan) {
  const s = getState();
  s.payments.unshift({
    code: plan.code,
    amount: plan.price_irr,
    status: 'approved',
    date: new Date().toISOString().slice(0, 16).replace('T', ' '),
  });
  s.payments = s.payments.slice(0, 20);
  save();
  return s.payments;
}

/* ------------------------------------------------------------ bookmarks */

export function toggleBookmark(deviceId) {
  const s = getState();
  const id = Number(deviceId);
  const i = s.bookmarks.indexOf(id);
  if (i >= 0) s.bookmarks.splice(i, 1);
  else s.bookmarks.push(id);
  save();
  return s.bookmarks.includes(id);
}

export function isBookmarked(deviceId) {
  return getState().bookmarks.includes(Number(deviceId));
}

/* ---------------------------------------------------------------- notes */

export function setNote(deviceId, refDes, text) {
  const s = getState();
  const key = String(deviceId);
  if (!s.notes[key]) s.notes[key] = {};
  if (text.trim()) s.notes[key][refDes] = text;
  else delete s.notes[key][refDes];
  save();
  return s.notes[key];
}

export function getNote(deviceId, refDes) {
  const bucket = getState().notes[String(deviceId)] || {};
  return bucket[refDes] || '';
}

export function noteCount() {
  return Object.values(getState().notes).reduce((n, b) => n + Object.keys(b).length, 0);
}

/* -------------------------------------------------------------- imports */

export function addImport(device, bundle) {
  const s = getState();
  const id = 10000 + s.imports.length + 1;
  const record = {
    id,
    device: { ...device, id, tier: 'free', brandName: device.brandName || 'Imported' },
    bundle,
  };
  s.imports.push(record);
  save();
  return record;
}

export function getImports() {
  return getState().imports;
}

export function findImport(id) {
  return getState().imports.find((r) => r.id === Number(id)) || null;
}

/* ---------------------------------------------------------------- misc */

export function setLangPref(lang) {
  const s = getState();
  s.lang = lang;
  save();
}

export function resetAll() {
  state = { ...DEFAULTS, notes: {}, bookmarks: [], payments: [], imports: [] };
  save();
  return state;
}
