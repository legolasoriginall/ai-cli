// Browser smoke test for the studio's non-visual logic plus a canvas draw probe.
// Open /selftest.html and read the PASS/FAIL list. No test framework needed.

import { DEVICES, BRANDS, CASES, buildBoard, parseBoardView } from './data.js';
import { scoreCases } from './diagnose.js';
import { BoardRenderer } from './cad.js';
import * as store from './store.js';

const out = [];
let failed = 0;

function check(name, fn) {
  try {
    const result = fn();
    if (result === true) {
      out.push(`PASS  ${name}`);
    } else {
      failed += 1;
      out.push(`FAIL  ${name} — ${result}`);
    }
  } catch (err) {
    failed += 1;
    out.push(`FAIL  ${name} — threw ${err.message}`);
  }
}

const SAMPLE = `PARTS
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

/* ---------------------------------------------------------------- data */

check('catalog has 31 devices', () => (DEVICES.length === 31 ? true : `got ${DEVICES.length}`));
check('catalog has 11 brands', () => (BRANDS.length === 11 ? true : `got ${BRANDS.length}`));
check('every device has a unique id', () => {
  const ids = new Set(DEVICES.map((d) => d.id));
  return ids.size === DEVICES.length ? true : 'duplicate ids';
});
check('every device has a tier of free/vip', () =>
  DEVICES.every((d) => d.tier === 'free' || d.tier === 'vip') ? true : 'bad tier'
);

/* --------------------------------------------------------------- boards */

const iphone = DEVICES.find((d) => d.model === 'iPhone 14 Pro');
const samsung = DEVICES.find((d) => d.model === 'Galaxy S23 Ultra');
const pixel = DEVICES.find((d) => d.model === 'Pixel 8 Pro');

check('iPhone 14 Pro board is hand-authored', () => {
  const b = buildBoard(iphone);
  if (b.source !== 'authored') return `source ${b.source}`;
  if (b.components.length !== 15) return `components ${b.components.length}`;
  if (!b.pads.length) return 'no pads';
  if (!b.nets.length) return 'no nets';
  return true;
});

check('Galaxy S23 Ultra board is hand-authored', () => {
  const b = buildBoard(samsung);
  return b.source === 'authored' && b.components.length === 16 ? true : `components ${b.components.length}`;
});

check('generated board is deterministic', () => {
  const a = JSON.stringify(buildBoard(pixel).components);
  const b = JSON.stringify(buildBoard(pixel).components);
  return a === b ? true : 'two builds differ';
});

check('generated boards stay inside the board outline', () => {
  const b = buildBoard(pixel);
  const bad = b.components.filter(
    (c) => c.x_mm < 0 || c.y_mm < 0 || c.x_mm > b.device.board_width_mm || c.y_mm > b.device.board_height_mm
  );
  return bad.length === 0 ? true : `${bad.length} outside the outline`;
});

check('every pad belongs to a component', () => {
  const b = buildBoard(iphone);
  const ids = new Set(b.components.map((c) => c.id));
  const orphans = b.pads.filter((p) => !ids.has(p.component_id));
  return orphans.length === 0 ? true : `${orphans.length} orphan pads`;
});

check('GND net is categorised as ground', () => {
  const b = buildBoard(iphone);
  const gnd = b.nets.find((n) => n.name === 'GND');
  return gnd && gnd.category === 'ground' ? true : 'GND missing or mislabelled';
});

/* -------------------------------------------------------------- parser */

check('BoardView parser reads the sample', () => {
  const r = parseBoardView(SAMPLE);
  if (r.components.length !== 5) return `components ${r.components.length}`;
  if (r.nets.length !== 6) return `nets ${r.nets.length}`;
  if (r.pads.length !== 9) return `pads ${r.pads.length}`;
  const u1000 = r.components.find((c) => c.ref_des === 'U1000');
  if (!u1000) return 'U1000 missing';
  if (u1000.x_mm !== 30 || u1000.y_mm !== 34) return `U1000 at ${u1000.x_mm},${u1000.y_mm}`;
  return true;
});

check('BoardView parser links pads to components', () => {
  const r = parseBoardView(SAMPLE);
  const ids = new Set(r.components.map((c) => c.id));
  return r.pads.every((p) => ids.has(p.component_id)) ? true : 'unlinked pad';
});

check('BoardView parser rejects junk', () => {
  try {
    parseBoardView('hello world');
    return 'did not throw';
  } catch {
    return true;
  }
});

check('BoardView parser accepts a CAD JSON bundle', () => {
  const bundle = JSON.stringify({
    parts: [{ ref_des: 'U1', name: 'SoC', x_mm: 10, y_mm: 10, width_mm: 5, height_mm: 5 }],
    nets: [{ name: 'GND' }],
    pins: [{ ref_des: 'U1', pin_number: '1', net_name: 'GND', rel_x_mm: 0, rel_y_mm: 0 }],
  });
  const r = parseBoardView(bundle);
  return r.components.length === 1 && r.pads.length === 1 ? true : 'bundle not parsed';
});

/* ----------------------------------------------------------- diagnosis */

const iphoneRefs = new Set(buildBoard(iphone).components.map((c) => c.ref_des));

check('diagnosis finds the dead-board case', () => {
  const hits = scoreCases(CASES, 'no power, dead board', iphoneRefs);
  if (!hits.length) return 'no match';
  return hits[0].c.id === 'c1' ? true : `top was ${hits[0].c.id}`;
});

check('diagnosis finds the charge case', () => {
  const hits = scoreCases(CASES, 'no charge, no current on vbus', iphoneRefs);
  return hits.length && hits[0].c.id === 'c2' ? true : 'wrong top case';
});

check('diagnosis understands Persian symptoms', () => {
  const hits = scoreCases(CASES, 'شارژ نمی‌شود', iphoneRefs);
  return hits.length && hits[0].c.id === 'c2' ? true : 'no Persian match';
});

check('diagnosis returns nothing for empty input', () => {
  return scoreCases(CASES, '   ', iphoneRefs).length === 0 ? true : 'matched empty text';
});

check('diagnosis caps the result list', () => {
  const hits = scoreCases(CASES, 'no power no charge no display no audio no camera', iphoneRefs, 3);
  return hits.length <= 3 ? true : `${hits.length} results`;
});

/* --------------------------------------------------------------- store */

check('store exposes a valid plan', () => {
  const plan = store.currentPlan();
  return ['free', 'pro', 'vip'].includes(plan) ? true : `plan ${plan}`;
});

check('notes round-trip through localStorage', () => {
  store.setNote(999999, '__selftest__', 'hello');
  const got = store.getNote(999999, '__selftest__');
  store.setNote(999999, '__selftest__', '');
  const after = store.getNote(999999, '__selftest__');
  if (got !== 'hello') return `read back "${got}"`;
  return after === '' ? true : 'note not cleared';
});

check('bookmarks toggle on and off', () => {
  const first = store.toggleBookmark(999999);
  const second = store.toggleBookmark(999999);
  return first !== second ? true : 'toggle did not flip';
});

/* -------------------------------------------------------------- canvas */

check('renderer draws a board without throwing', () => {
  const canvas = document.getElementById('probe');
  const r = new BoardRenderer(canvas);
  r.setData(buildBoard(iphone));
  r.rotate();
  r.toggleMirror();
  r.setMask('#20252b');
  r.fit();
  if (!(canvas.width > 0 && canvas.height > 0)) return 'canvas has no backing store';
  const ctx = canvas.getContext('2d');
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  let painted = 0;
  for (let i = 3; i < data.length; i += 4) if (data[i] > 0) painted += 1;
  return painted > 1000 ? true : `only ${painted} painted pixels`;
});

/* ---------------------------------------------------------------- done */

const el = document.getElementById('out');
const failures = out.filter((line) => line.startsWith('FAIL'));
el.textContent = failures.length
  ? `${failures.join('\n')}\n\n${failed} of ${out.length} checks FAILED`
  : `ALL PASS — ${out.length} checks`;
el.className = failed === 0 ? 'ok' : 'bad';
document.title = failed === 0 ? 'selftest OK' : `selftest ${failed} failed`;
