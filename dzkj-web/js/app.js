import { BRANDS, DEVICES, PLANS, CASES, buildBoard, parseBoardView } from './data.js';
import { setLang, getLang, t, isRTL } from './i18n.js';
import * as store from './store.js';
import { BoardRenderer } from './cad.js';
import { scoreCases } from './diagnose.js';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

let renderer = null;
let activeDevice = null;
let selectedRef = null;
let catalogFilter = { q: '', brand: '', sort: 'new' };
let pendingPlan = null;

/* ------------------------------------------------------------- helpers */

function allDevices() {
  return [...DEVICES, ...store.getImports().map((r) => r.device)];
}

function deviceById(id) {
  return allDevices().find((d) => d.id === Number(id)) || null;
}

function boardFor(device) {
  const imported = store.findImport(device.id);
  if (imported) {
    const b = imported.bundle;
    return {
      source: 'authored',
      device: {
        ...device,
        board_width_mm: Math.max(40, ...b.components.map((c) => c.x_mm + c.width_mm)) + 8,
        board_height_mm: Math.max(40, ...b.components.map((c) => c.y_mm + c.height_mm)) + 8,
      },
      components: b.components,
      nets: b.nets,
      pads: b.pads.map((p) => ({ ...p, net_id: (b.nets.find((n) => n.name === p.net_name) || {}).id })),
    };
  }
  return buildBoard(device);
}

function money(n) {
  return `${n.toLocaleString('en-US')} IRR`;
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]);
}

function applyI18n() {
  const lang = getLang();
  document.documentElement.lang = lang;
  document.documentElement.dir = isRTL() ? 'rtl' : 'ltr';
  for (const el of $$('[data-i18n]')) el.textContent = t(el.dataset.i18n);
  for (const el of $$('[data-i18n-placeholder]')) el.placeholder = t(el.dataset.i18nPlaceholder);
  $('#lang-toggle').textContent = lang === 'fa' ? 'English' : 'فارسی';
  const search = $('#search');
  if (search) search.placeholder = t('catalog.search');
  const partFilter = $('#part-filter');
  if (partFilter) partFilter.placeholder = t('wb.filterParts');
  const note = $('#note');
  if (note) note.placeholder = t('wb.symptomsHint');
}

function refreshPlanChip() {
  const chip = $('#plan-chip');
  const plan = store.currentPlan();
  chip.textContent = plan === 'free' ? 'Free' : plan.toUpperCase();
  chip.classList.toggle('is-vip', plan !== 'free');
}

/* ------------------------------------------------------------- routing */

function route() {
  const hash = location.hash.replace(/^#\/?/, '');
  const [head, arg] = hash.split('/');
  if (head === 'device' && arg) return renderWorkbench(Number(arg));
  if (head === 'plans') return renderPricing();
  if (head === 'admin') return renderAdmin();
  return renderCatalog();
}

function show(viewId, tab) {
  for (const v of $$('.view')) v.hidden = v.id !== viewId;
  for (const b of $$('.tab')) b.classList.toggle('is-on', b.dataset.nav === tab);
  window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
}

/* ------------------------------------------------------------- catalog */

function renderCatalog() {
  show('view-catalog', 'catalog');

  const brandSelect = $('#brand-filter');
  brandSelect.innerHTML =
    `<option value="">${t('catalog.allBrands')}</option>` +
    BRANDS.map((b) => `<option value="${b.slug}">${esc(b.name)}</option>`).join('');
  brandSelect.value = catalogFilter.brand;

  const chips = $('#brand-chips');
  chips.innerHTML =
    `<button class="chip ${catalogFilter.brand ? '' : 'is-on'}" data-brand="">${t('catalog.allBrands')}</button>` +
    BRANDS.map(
      (b) =>
        `<button class="chip ${catalogFilter.brand === b.slug ? 'is-on' : ''}" data-brand="${b.slug}">${esc(b.name)}</button>`
    ).join('');

  const sort = $('#sort');
  sort.innerHTML = `
    <option value="new">${t('catalog.sortNew')}</option>
    <option value="old">${t('catalog.sortOld')}</option>
    <option value="az">${t('catalog.sortAz')}</option>`;
  sort.value = catalogFilter.sort;

  paintCards();
}

function filteredDevices() {
  const q = catalogFilter.q.trim().toLowerCase();
  let list = allDevices().filter((d) => {
    if (catalogFilter.brand && d.brand !== catalogFilter.brand) return false;
    if (!q) return true;
    return [d.model, d.board, d.soc, d.codename, d.brandName]
      .filter(Boolean)
      .some((v) => String(v).toLowerCase().includes(q));
  });

  const sort = catalogFilter.sort;
  list = list.sort((a, b) => {
    if (sort === 'old') return a.year - b.year;
    if (sort === 'az') return a.model.localeCompare(b.model);
    return b.year - a.year;
  });
  return list;
}

function paintCards() {
  const grid = $('#device-grid');
  const list = filteredDevices();
  $('#empty-state').hidden = list.length > 0;

  grid.innerHTML = list
    .map((d) => {
      const marked = store.isBookmarked(d.id);
      return `
      <article class="device-card" data-device="${d.id}" tabindex="0" role="button">
        <div class="card-top">
          <div>
            <p class="card-brand">${esc(d.brandName)}</p>
            <h2 class="card-model">${esc(d.model)}</h2>
          </div>
          <button class="bookmark-btn ${marked ? 'is-on' : ''}" data-bookmark="${d.id}"
                  aria-label="${t('card.bookmark')}" aria-pressed="${marked}">${marked ? '★' : '☆'}</button>
        </div>
        <div class="card-meta">
          <span>${d.year}</span>
          <span>${esc(d.radio)}</span>
          <code>${esc(d.board || '—')}</code>
        </div>
        <div class="card-meta"><span>${esc(d.soc)}</span></div>
        <div class="card-foot">
          <span class="badge ${d.tier}">${t(`badge.${d.tier}`)}</span>
          <span class="hint">${t('card.open')} →</span>
        </div>
      </article>`;
    })
    .join('');
}

/* ----------------------------------------------------------- workbench */

function renderWorkbench(id) {
  const device = deviceById(id);
  if (!device) return renderCatalog();
  activeDevice = device;
  selectedRef = null;
  show('view-workbench', 'catalog');

  $('#wb-eyebrow').textContent = `${device.brandName} / ${device.board || device.codename || '—'}`;
  $('#wb-title').textContent = device.model;
  const badge = $('#wb-badge');
  badge.textContent = t(`badge.${device.tier}`);
  badge.className = `badge ${device.tier}`;

  const locked = device.tier === 'vip' && !store.planActive();
  const layout = $('.wb-layout');

  if (locked) {
    delete layout.dataset.built;
    layout.innerHTML = `
      <section class="panel" style="grid-column:1/-1">
        <h2>${t('wb.locked')}</h2>
        <p class="hint">${esc(device.model)} — ${esc(device.soc)}</p>
        <button class="btn primary" id="unlock-btn" type="button">${t('wb.unlock')}</button>
      </section>`;
    $('#unlock-btn').addEventListener('click', () => navigate('#/plans'));
    return;
  }

  if (!layout.dataset.built) {
    layout.innerHTML = `
      <aside class="panel wb-parts">
        <input class="field" id="part-filter" type="search" placeholder="${t('wb.filterParts')}">
        <div class="list" id="part-list"></div>
        <h3>${t('wb.cases')}</h3>
        <div class="list" id="case-list"></div>
      </aside>
      <section class="panel wb-board">
        <div class="cad-toolbar">
          <button class="chip is-on" data-mode="board" type="button">Board</button>
          <button class="chip" data-mode="schematic" type="button">Schematic</button>
          <button class="chip" id="cad-fit" type="button">Fit</button>
          <button class="chip" id="cad-rotate" type="button">Rotate</button>
          <button class="chip" id="cad-mirror" type="button">Mirror</button>
          <select class="chip select" id="cad-mask">
            <option value="#176b55">Green</option>
            <option value="#20252b">Black</option>
            <option value="#164e73">Blue</option>
          </select>
        </div>
        <div class="canvas-wrap"><canvas id="board-canvas"></canvas></div>
        <div class="schematic" id="schematic" hidden></div>
      </section>
      <aside class="panel wb-inspector">
        <h3>${t('wb.inspector')}</h3>
        <pre id="inspector">${t('wb.selectHint')}</pre>
        <label class="label" for="note">${t('wb.symptoms')}</label>
        <textarea class="field" id="note" rows="4"></textarea>
        <button class="btn" id="save-note" type="button">${t('wb.save')}</button>
        <p class="hint" id="wb-status"></p>
        <button class="btn primary" id="diagnose" type="button">${t('wb.diagnose')}</button>
        <div class="diagnose-results" id="diagnose-results"></div>
      </aside>`;
    layout.dataset.built = '1';
    renderer = null; // the old canvas was just replaced; drop its renderer
    wireWorkbench();
  }

  const board = boardFor(device);
  if (!renderer) {
    renderer = new BoardRenderer($('#board-canvas'), { onSelect: showInspector });
  }
  renderer.setData(board);

  paintParts(board);
  paintCases(board);
  $('#inspector').textContent = t('wb.selectHint');
  $('#diagnose-results').innerHTML = '';
  const status = $('#wb-status');
  if (status) status.textContent = '';
  $('#note').value = store.getNote(device.id, 'general');
  paintSchematic(board);
}

function paintParts(board) {
  $('#part-list').innerHTML = board.components
    .map(
      (c) => `<button class="part-item" data-ref="${esc(c.ref_des)}" type="button">
        <code>${esc(c.ref_des)}</code> <span>${esc(c.name)}</span></button>`
    )
    .join('');
}

function paintCases(board) {
  const refs = new Set(board.components.map((c) => c.ref_des));
  const relevant = CASES.filter((c) => c.refs.some((r) => refs.has(r)));
  const list = relevant.length ? relevant : CASES;
  $('#case-list').innerHTML = list
    .map(
      (c) => `<button class="case-item" data-case="${c.id}" type="button">
        <strong>${esc(getLang() === 'fa' ? c.title_fa : c.title_en)}</strong>
        <span>${esc(getLang() === 'fa' ? c.snippet_fa : c.snippet_en)}</span>
      </button>`
    )
    .join('');
}

function paintSchematic(board) {
  const byComp = new Map(board.components.map((c) => [c.id, c]));
  const lines = [];
  lines.push(`# ${board.device.model} — ${board.device.board || 'board'}`);
  lines.push(`# board ${board.device.board_width_mm} x ${board.device.board_height_mm} mm`);
  lines.push('');
  for (const net of board.nets) {
    const pads = board.pads.filter((p) => p.net_name === net.name);
    lines.push(`${net.name}  [${net.category}]  ${pads.length} pad(s)`);
    for (const p of pads.slice(0, 12)) {
      const comp = byComp.get(p.component_id);
      lines.push(`    ${(comp ? comp.ref_des : p.ref_des || '?').padEnd(8)} pin ${String(p.pin_number).padEnd(3)} ${p.pin_name}`);
    }
    if (pads.length > 12) lines.push(`    … ${pads.length - 12} more`);
    lines.push('');
  }
  $('#schematic').textContent = lines.join('\n');
}

function showInspector(comp) {
  selectedRef = comp.ref_des;
  const board = renderer?.data;
  const pads = (board?.pads || []).filter((p) => p.component_id === comp.id);
  const payload = {
    ref_des: comp.ref_des,
    name: comp.name,
    ic_code: comp.ic_code,
    package_type: comp.package_type,
    side: comp.side,
    position_mm: [comp.x_mm, comp.y_mm],
    size_mm: [comp.width_mm, comp.height_mm],
    pads: pads.map((p) => ({ pin: p.pin_number, net: p.net_name, dia: p.diameter_mm })),
  };
  $('#inspector').textContent = JSON.stringify(payload, null, 2);
  $('#note').value = store.getNote(activeDevice.id, comp.ref_des) || store.getNote(activeDevice.id, 'general');
  for (const el of $$('.part-item')) el.classList.toggle('is-on', el.dataset.ref === comp.ref_des);
}

function wireWorkbench() {
  $('#part-filter').addEventListener('input', (e) => {
    const q = e.target.value.toLowerCase();
    for (const el of $$('.part-item')) {
      el.hidden = !el.textContent.toLowerCase().includes(q);
    }
  });

  $('#part-list').addEventListener('click', (e) => {
    const btn = e.target.closest('.part-item');
    if (!btn) return;
    renderer?.centerOn(btn.dataset.ref);
  });

  $('#case-list').addEventListener('click', (e) => {
    const btn = e.target.closest('.case-item');
    if (!btn) return;
    const c = CASES.find((x) => x.id === btn.dataset.case);
    if (!c) return;
    const ref = c.refs.find((r) => renderer?.data?.components.some((x) => x.ref_des === r));
    if (ref) renderer?.centerOn(ref);
    $('#note').value = getLang() === 'fa' ? c.snippet_fa : c.snippet_en;
  });

  $('#cad-fit').addEventListener('click', () => renderer?.fit());
  $('#cad-rotate').addEventListener('click', () => renderer?.rotate());
  $('#cad-mirror').addEventListener('click', () => renderer?.toggleMirror());
  $('#cad-mask').addEventListener('change', (e) => renderer?.setMask(e.target.value));

  for (const btn of $$('[data-mode]')) {
    btn.addEventListener('click', () => {
      for (const b of $$('[data-mode]')) b.classList.toggle('is-on', b === btn);
      const schematic = btn.dataset.mode === 'schematic';
      $('#schematic').hidden = !schematic;
      $('.canvas-wrap').hidden = schematic;
      if (!schematic) renderer?.resize();
    });
  }

  $('#save-note').addEventListener('click', () => {
    const ref = selectedRef || 'general';
    store.setNote(activeDevice.id, ref, $('#note').value);
    const status = $('#wb-status');
    if (status) status.textContent = t('wb.noteSaved', { ref });
  });

  $('#diagnose').addEventListener('click', () => runDiagnosis());
}

/* ----------------------------------------------------------- diagnosis */

function runDiagnosis() {
  const out = $('#diagnose-results');
  const text = $('#note').value.trim();
  if (!text) {
    out.innerHTML = `<p class="hint warn">${t('wb.diagEmpty')}</p>`;
    return;
  }

  const board = renderer?.data;
  const refs = new Set((board?.components || []).map((c) => c.ref_des));
  const scored = scoreCases(CASES, text, refs);

  if (!scored.length) {
    out.innerHTML = `<p class="hint">${t('wb.diagNoMatch')}</p>`;
    return;
  }

  out.innerHTML =
    `<p class="hint">${t('wb.diagFound', { n: scored.length })}</p>` +
    scored
      .map(
        ({ c, score, hits }) => `
      <div class="diagnose-card" data-ref="${esc(hits[0] || '')}">
        <span class="diagnose-score">${score}</span>
        <strong>${esc(getLang() === 'fa' ? c.title_fa : c.title_en)}</strong>
        <p>${esc(getLang() === 'fa' ? c.snippet_fa : c.snippet_en)}</p>
        ${hits.length ? `<p class="hint">${hits.join(' · ')}</p>` : ''}
      </div>`
      )
      .join('');

  for (const card of $$('.diagnose-card', out)) {
    card.addEventListener('click', () => {
      const ref = card.dataset.ref;
      if (ref) renderer?.centerOn(ref);
    });
  }
}

/* ------------------------------------------------------------- pricing */

function renderPricing() {
  show('view-pricing', 'plans');
  const view = $('#view-pricing');
  const active = store.currentPlan();
  const payments = store.getState().payments;

  view.innerHTML = `
    <div class="hero">
      <p class="eyebrow">${t('plans.mock')}</p>
      <h1>${t('plans.title')}</h1>
      <p class="lede">${t('plans.lede')}</p>
    </div>
    <div class="plans">
      ${PLANS.map((p) => {
        const isActive = p.code === active;
        const perks = getLang() === 'fa' ? p.perks_fa : p.perks_en;
        return `
        <article class="plan-card ${isActive ? 'is-active' : ''}">
          <h2>${esc(getLang() === 'fa' ? p.name_fa : p.name_en)}</h2>
          <p class="price">${p.price_irr ? money(p.price_irr) : '0'} <small>${p.days ? t('plans.days', { n: p.days }) : t('plans.forever')}</small></p>
          <ul>${perks.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
          ${
            isActive
              ? `<button class="btn" disabled>${t('plans.active')}</button>`
              : p.code === 'free'
                ? `<button class="btn" disabled>${t('plans.free')}</button>`
                : `<button class="btn primary" data-plan="${p.code}">${t('plans.choose')}</button>`
          }
        </article>`;
      }).join('')}
    </div>
    <div id="checkout-slot"></div>
    <h2>${t('plans.history')}</h2>
    ${
      payments.length
        ? `<table class="table">
            <thead><tr><th>${t('plans.plan')}</th><th>${t('plans.amount')}</th><th>${t('plans.status')}</th><th>${t('plans.date')}</th></tr></thead>
            <tbody>${payments
              .map(
                (p) =>
                  `<tr><td><code>${esc(p.code)}</code></td><td>${money(p.amount)}</td><td>${t('plans.approved')}</td><td>${esc(p.date)}</td></tr>`
              )
              .join('')}</tbody>
          </table>`
        : `<p class="hint">${t('plans.empty')}</p>`
    }`;

  for (const btn of $$('[data-plan]', view)) {
    btn.addEventListener('click', () => openCheckout(btn.dataset.plan));
  }
}

function openCheckout(code) {
  const plan = PLANS.find((p) => p.code === code);
  if (!plan) return;
  pendingPlan = plan;
  const slot = $('#checkout-slot');
  slot.innerHTML = `
    <div class="panel" style="margin-block-end:16px">
      <h3>${t('plans.mock')}</h3>
      <p><strong>${esc(getLang() === 'fa' ? plan.name_fa : plan.name_en)}</strong> — ${money(plan.price_irr)}</p>
      <p class="hint">${t('plans.days', { n: plan.days })}</p>
      <button class="btn primary" id="pay-confirm" type="button">${t('plans.confirm')}</button>
      <button class="btn ghost" id="pay-cancel" type="button">${t('plans.cancel')}</button>
    </div>`;
  slot.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

  $('#pay-confirm').addEventListener('click', () => {
    store.recordPayment(pendingPlan);
    store.activatePlan(pendingPlan.code, pendingPlan.days);
    refreshPlanChip();
    renderPricing();
    const note = document.createElement('p');
    note.className = 'hint';
    note.textContent = t('plans.paid', {
      plan: getLang() === 'fa' ? pendingPlan.name_fa : pendingPlan.name_en,
    });
    $('#view-pricing').prepend(note);
    pendingPlan = null;
  });

  $('#pay-cancel').addEventListener('click', () => {
    pendingPlan = null;
    slot.innerHTML = '';
  });
}

/* --------------------------------------------------------------- admin */

const SAMPLE_BOARDVIEW = `PARTS
U1000  SoC-A16        APL1W10   30 34 7 7
U2700  Main-PMIC      338S00843 44 42 6 6
U3300  Charging-IC    SN2611A0  16 78 5 5
J4200  Battery-conn             14 96 9 4
TP100  VBUS-TP                  20 88 2 2

NETS
PP_VCC_MAIN
PP1V8
VBUS
GND
I2C_SCL
I2C_SDA

PINS
U1000 1 PP_VCC_MAIN -2 0 0.35
U1000 2 GND 0 2 0.35
U2700 1 PP_VCC_MAIN -2 0 0.35
U2700 2 PP1V8 2 0 0.35
U3300 1 VBUS -1.5 0 0.3
U3300 2 PP_VCC_MAIN 1.5 0 0.3
J4200 1 GND -3 0 0.4
J4200 2 PP_VCC_MAIN 3 0 0.4
TP100 1 VBUS 0 0 0.6
`;

function renderAdmin() {
  show('view-admin', 'admin');
  const view = $('#view-admin');
  const state = store.getState();

  view.innerHTML = `
    <div class="hero">
      <p class="eyebrow">DZKJ</p>
      <h1>${t('admin.title')}</h1>
      <p class="lede">${t('admin.lede')}</p>
    </div>
    <div class="admin-grid">
      <section class="admin-box">
        <h3>${t('admin.import')}</h3>
        <p class="hint">${t('admin.importHint')}</p>
        <textarea class="field" id="import-text" spellcheck="false"></textarea>
        <button class="btn primary" id="import-btn" type="button">${t('admin.importBtn')}</button>
        <button class="btn ghost" id="sample-btn" type="button">${t('admin.sample')}</button>
        <div id="import-status"></div>
      </section>
      <section class="admin-box">
        <h3>${t('admin.stats')}</h3>
        <dl class="kv">
          <dt>${t('admin.devices')}</dt><dd>${allDevices().length}</dd>
          <dt>${t('admin.imported')}</dt><dd>${state.imports.length || t('admin.none')}</dd>
          <dt>${t('admin.notes')}</dt><dd>${store.noteCount()}</dd>
          <dt>${t('admin.bookmarks')}</dt><dd>${state.bookmarks.length}</dd>
          <dt>${t('admin.plan')}</dt><dd>${store.currentPlan()}</dd>
        </dl>
        <button class="btn ghost" id="reset-btn" type="button">${t('admin.reset')}</button>
      </section>
    </div>`;

  $('#sample-btn').addEventListener('click', () => {
    $('#import-text').value = SAMPLE_BOARDVIEW;
  });

  $('#import-btn').addEventListener('click', () => {
    const status = $('#import-status');
    try {
      const parsed = parseBoardView($('#import-text').value);
      const device = {
        id: 0,
        brand: 'imported',
        brandName: 'Imported',
        model: `Imported board ${store.getState().imports.length + 1}`,
        board: 'BOARDVIEW',
        codename: '',
        year: new Date().getFullYear(),
        radio: '—',
        soc: `${parsed.components.length} parts`,
        tier: 'free',
        w: 80,
        h: 100,
      };
      const record = store.addImport(device, parsed);
      status.innerHTML = `<p class="hint">${t('admin.importOk', {
        parts: parsed.components.length,
        nets: parsed.nets.length,
        pads: parsed.pads.length,
      })}</p>`;
      navigate(`#/device/${record.id}`);
    } catch (err) {
      status.innerHTML = `<p class="hint error">${t('admin.importErr', { msg: esc(err.message) })}</p>`;
    }
  });

  $('#reset-btn').addEventListener('click', () => {
    if (!window.confirm(t('admin.resetConfirm'))) return;
    store.resetAll();
    refreshPlanChip();
    renderAdmin();
  });
}

/* ---------------------------------------------------------------- boot */

function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function wireShell() {
  $('#lang-toggle').addEventListener('click', () => {
    const next = getLang() === 'fa' ? 'en' : 'fa';
    setLang(next);
    store.setLangPref(next);
    applyI18n();
    refreshPlanChip();
    route();
  });

  $('#plan-chip').addEventListener('click', () => navigate('#/plans'));
  $('#wb-back').addEventListener('click', () => navigate('#/catalog'));

  for (const tab of $$('.tab')) {
    tab.addEventListener('click', () => navigate(`#/${tab.dataset.nav}`));
  }

  $('#search').addEventListener('input', (e) => {
    catalogFilter.q = e.target.value;
    paintCards();
  });

  $('#brand-filter').addEventListener('change', (e) => {
    catalogFilter.brand = e.target.value;
    for (const chip of $$('#brand-chips .chip')) {
      chip.classList.toggle('is-on', chip.dataset.brand === catalogFilter.brand);
    }
    paintCards();
  });

  $('#brand-chips').addEventListener('click', (e) => {
    const chip = e.target.closest('[data-brand]');
    if (!chip) return;
    catalogFilter.brand = chip.dataset.brand;
    $('#brand-filter').value = catalogFilter.brand;
    for (const c of $$('#brand-chips .chip')) c.classList.toggle('is-on', c === chip);
    paintCards();
  });

  $('#sort').addEventListener('change', (e) => {
    catalogFilter.sort = e.target.value;
    paintCards();
  });

  $('#device-grid').addEventListener('click', (e) => {
    const mark = e.target.closest('[data-bookmark]');
    if (mark) {
      e.stopPropagation();
      const on = store.toggleBookmark(mark.dataset.bookmark);
      mark.classList.toggle('is-on', on);
      mark.textContent = on ? '★' : '☆';
      mark.setAttribute('aria-pressed', String(on));
      return;
    }
    const card = e.target.closest('[data-device]');
    if (card) navigate(`#/device/${card.dataset.device}`);
  });

  $('#device-grid').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('[data-device]');
    if (!card) return;
    e.preventDefault();
    navigate(`#/device/${card.dataset.device}`);
  });

  window.addEventListener('hashchange', route);
}

function boot() {
  setLang(store.getState().lang || 'en');
  wireShell();
  applyI18n();
  refreshPlanChip();
  route();
}

boot();
