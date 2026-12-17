// Canvas BoardView renderer.
//
// Port of the original static/js/cad-engine.js with three additions:
//   * device-pixel-ratio aware sizing, so lines stay crisp on phones
//   * pinch-to-zoom and double-tap zoom for touch screens
//   * centerOn(refdes) so a diagnosis result can focus a component
//
// The transform chain is T · R · S(zoom, mirror) · S(scale) · T(-board/2);
// pick() inverts exactly that chain, so hit testing matches what is drawn.

const MIN_ZOOM = 0.35;
const MAX_ZOOM = 6;

export class BoardRenderer {
  constructor(canvas, { onSelect = null } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.zoom = 1;
    this.pan = { x: 0, y: 0 };
    this.rotation = 0;
    this.mirror = false;
    this.mask = '#176b55';
    this.data = null;
    this.selected = null;
    this.onSelect = onSelect;
    this.dpr = 1;
    this.cssW = 0;
    this.cssH = 0;
    this._pointers = new Map();
    this._pinch = null;

    this._bindPointer();
    this._bindWheel();
    this._observeSize();
  }

  /* ---------------------------------------------------------- lifecycle */

  _observeSize() {
    const resize = () => this.resize();
    if (typeof ResizeObserver === 'function') {
      this._ro = new ResizeObserver(resize);
      this._ro.observe(this.canvas.parentElement || this.canvas);
    } else {
      window.addEventListener('resize', resize);
    }
    resize();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    if (this.cssW === w && this.cssH === h && this.dpr === dpr) return;
    this.cssW = w;
    this.cssH = h;
    this.dpr = dpr;
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.draw();
  }

  setData(data) {
    this.data = data;
    this.selected = null;
    this.fit();
  }

  /* ------------------------------------------------------------- input */

  _bindWheel() {
    this.canvas.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
        this._zoomAt(factor, e.clientX, e.clientY);
      },
      { passive: false }
    );
  }

  _bindPointer() {
    const canvas = this.canvas;

    canvas.addEventListener('pointerdown', (e) => {
      canvas.setPointerCapture(e.pointerId);
      this._pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (this._pointers.size === 2) {
        const [a, b] = [...this._pointers.values()];
        this._pinch = { dist: Math.hypot(a.x - b.x, a.y - b.y), zoom: this.zoom };
        this._drag = null;
        return;
      }
      this._drag = { x: e.clientX, y: e.clientY, pan: { ...this.pan }, moved: 0 };
    });

    canvas.addEventListener('pointermove', (e) => {
      if (!this._pointers.has(e.pointerId)) return;
      this._pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

      if (this._pinch && this._pointers.size === 2) {
        const [a, b] = [...this._pointers.values()];
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        const target = this._pinch.zoom * (dist / Math.max(1, this._pinch.dist));
        const factor = target / this.zoom;
        this._zoomAt(factor, mid.x, mid.y);
        return;
      }

      if (!this._drag) return;
      const dx = e.clientX - this._drag.x;
      const dy = e.clientY - this._drag.y;
      this._drag.moved = Math.max(this._drag.moved, Math.abs(dx) + Math.abs(dy));
      this.pan = { x: this._drag.pan.x + dx, y: this._drag.pan.y + dy };
      this.draw();
    });

    const release = (e) => {
      this._pointers.delete(e.pointerId);
      if (this._pointers.size < 2) this._pinch = null;
      if (this._drag && this._drag.moved < 6) this.pick(e);
      this._drag = null;
    };

    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);

    canvas.addEventListener('dblclick', (e) => {
      this._zoomAt(1.4, e.clientX, e.clientY);
    });
  }

  _zoomAt(factor, clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    const before = this.zoom;
    const after = clamp(before * factor, MIN_ZOOM, MAX_ZOOM);
    if (after === before) return;
    // Keep the point under the cursor fixed.
    const cx = clientX - rect.left - (this.cssW / 2 + this.pan.x);
    const cy = clientY - rect.top - (this.cssH / 2 + this.pan.y);
    const k = after / before;
    this.pan = {
      x: this.pan.x + cx * (1 - k),
      y: this.pan.y + cy * (1 - k),
    };
    this.zoom = after;
    this.draw();
  }

  /* ------------------------------------------------------------- draw */

  scale() {
    if (!this.data) return 1;
    if (this.cssW < 40 || this.cssH < 40) return 1; // hidden or not laid out yet
    const d = this.data.device;
    return (
      Math.min(
        (this.cssW - 56) / d.board_width_mm,
        (this.cssH - 56) / d.board_height_mm
      ) || 1
    );
  }

  draw() {
    const c = this.ctx;
    if (!c) return;
    c.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    c.clearRect(0, 0, this.cssW, this.cssH);
    if (!this.data) return;

    const d = this.data.device;
    const sc = this.scale();
    const bw = d.board_width_mm;
    const bh = d.board_height_mm;

    c.save();
    c.translate(this.cssW / 2 + this.pan.x, this.cssH / 2 + this.pan.y);
    c.rotate((this.rotation * Math.PI) / 180);
    c.scale(this.zoom * (this.mirror ? -1 : 1), this.zoom);
    c.scale(sc, sc);
    c.translate(-bw / 2, -bh / 2);

    // board body
    c.fillStyle = this.mask;
    c.strokeStyle = '#9eb8a8';
    c.lineWidth = 0.25;
    c.beginPath();
    roundRect(c, 0, 0, bw, bh, 3);
    c.fill();
    c.stroke();

    // mounting holes + board label
    c.fillStyle = 'rgba(0,0,0,0.35)';
    for (const [hx, hy] of [[5, 5], [bw - 5, 5], [5, bh - 5], [bw - 5, bh - 5]]) {
      c.beginPath();
      c.arc(hx, hy, 1.6, 0, Math.PI * 2);
      c.fill();
    }
    c.fillStyle = 'rgba(255,255,255,0.28)';
    c.font = '2.4px ui-monospace, monospace';
    c.textAlign = 'center';
    c.fillText(d.board || d.model, bw / 2, bh - 3.2);
    c.textAlign = 'start';

    // pads
    const comps = new Map(this.data.components.map((x) => [x.id, x]));
    const netById = new Map((this.data.nets || []).map((n) => [n.id, n]));
    const netByName = new Map((this.data.nets || []).map((n) => [n.name, n]));
    const padPoints = [];

    for (const p of this.data.pads || []) {
      const comp = comps.get(p.component_id);
      if (!comp) continue;
      const x = comp.x_mm + p.rel_x_mm;
      const y = comp.y_mm + p.rel_y_mm;
      padPoints.push({ p, x, y });
      const net = p.net_id ? netById.get(p.net_id) : netByName.get(p.net_name);
      c.fillStyle = net && net.category === 'ground' ? '#8a8f95' : '#d7bf75';
      c.beginPath();
      c.arc(x, y, Math.max(0.16, (p.diameter_mm || 0.3) / 2), 0, Math.PI * 2);
      c.fill();
    }

    // ratsnest: connect consecutive pads sharing a net
    const groups = new Map();
    for (const q of padPoints) {
      const key = q.p.net_id || q.p.net_name;
      if (!key) continue;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(q);
    }
    c.save();
    c.setLineDash([0.6, 0.6]);
    c.strokeStyle = 'rgba(235,235,190,0.45)';
    c.lineWidth = 0.12;
    for (const group of groups.values()) {
      for (let i = 1; i < group.length; i += 1) {
        c.beginPath();
        c.moveTo(group[i - 1].x, group[i - 1].y);
        c.lineTo(group[i].x, group[i].y);
        c.stroke();
      }
    }
    c.restore();

    // components
    for (const comp of this.data.components) {
      c.save();
      c.translate(comp.x_mm, comp.y_mm);
      c.rotate(((comp.rotation_deg || 0) * Math.PI) / 180);
      const w = comp.width_mm;
      const h = comp.height_mm;
      const isSel = this.selected === comp.ref_des;
      c.fillStyle =
        comp.package_type === 'BGA'
          ? '#101419'
          : comp.package_type === 'FPC'
            ? '#c9a94a'
            : comp.package_type === 'TESTPOINT'
              ? '#e0d27a'
              : '#39424b';
      c.strokeStyle = isSel ? '#ffe66d' : '#c6d1da';
      c.lineWidth = isSel ? 0.3 : 0.14;
      c.fillRect(-w / 2, -h / 2, w, h);
      c.strokeRect(-w / 2, -h / 2, w, h);
      if (isSel) {
        c.strokeStyle = 'rgba(255,230,109,0.35)';
        c.lineWidth = 0.5;
        c.strokeRect(-w / 2 - 0.6, -h / 2 - 0.6, w + 1.2, h + 1.2);
      }
      c.fillStyle = isSel ? '#ffe66d' : 'rgba(255,255,255,0.85)';
      c.font = '1.9px ui-monospace, monospace';
      c.fillText(comp.ref_des, -w / 2, -h / 2 - 0.7);
      c.restore();
    }

    c.restore();

    if (this.data.source === 'generated') {
      c.fillStyle = 'rgba(127,147,168,0.55)';
      c.font = '10px ui-monospace, monospace';
      c.fillText('illustrative layout', 10, this.cssH - 10);
    }
  }

  /* ------------------------------------------------------------- picking */

  pick(e) {
    if (!this.data) return;
    const rect = this.canvas.getBoundingClientRect();
    const px = e.clientX - rect.left - (this.cssW / 2 + this.pan.x);
    const py = e.clientY - rect.top - (this.cssH / 2 + this.pan.y);
    const a = (-this.rotation * Math.PI) / 180;
    const rx = px * Math.cos(a) - py * Math.sin(a);
    const ry = px * Math.sin(a) + py * Math.cos(a);
    const sc = this.zoom * this.scale();
    const mx = this.mirror ? -1 : 1;
    const d = this.data.device;
    const x = rx / (sc * mx) + d.board_width_mm / 2;
    const y = ry / sc + d.board_height_mm / 2;

    let target = null;
    for (const p of this.data.pads || []) {
      const comp = this.data.components.find((c) => c.id === p.component_id);
      if (!comp) continue;
      const dx = x - (comp.x_mm + p.rel_x_mm);
      const dy = y - (comp.y_mm + p.rel_y_mm);
      const r = Math.max(0.5, (p.diameter_mm || 0.3) / 2 + 0.35);
      if (Math.hypot(dx, dy) <= r) {
        target = { ...comp, pad: p };
        break;
      }
    }
    if (!target) {
      target =
        this.data.components.find(
          (c) =>
            Math.abs(x - c.x_mm) <= c.width_mm / 2 + 0.4 &&
            Math.abs(y - c.y_mm) <= c.height_mm / 2 + 0.4
        ) || null;
    }
    if (!target) return;
    this.select(target.ref_des);
  }

  select(refDes) {
    this.selected = refDes;
    this.draw();
    const comp = (this.data?.components || []).find((c) => c.ref_des === refDes);
    if (comp && this.onSelect) this.onSelect(comp);
  }

  /* ------------------------------------------------------------- view */

  fit() {
    this.pan = { x: 0, y: 0 };
    this.zoom = 1;
    this.rotation = 0;
    this.draw();
  }

  rotate() {
    this.rotation = (this.rotation + 90) % 360;
    this.draw();
  }

  toggleMirror() {
    this.mirror = !this.mirror;
    this.draw();
  }

  setMask(color) {
    this.mask = color;
    this.draw();
  }

  centerOn(refDes) {
    const comp = (this.data?.components || []).find((c) => c.ref_des === refDes);
    if (!comp) return;
    const d = this.data.device;
    const sc = this.scale();
    this.zoom = 2.2;
    this.pan = {
      x: -(comp.x_mm - d.board_width_mm / 2) * sc * this.zoom,
      y: -(comp.y_mm - d.board_height_mm / 2) * sc * this.zoom,
    };
    this.select(refDes);
  }
}

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function roundRect(c, x, y, w, h, r) {
  if (typeof c.roundRect === 'function') {
    c.roundRect(x, y, w, h, r);
    return;
  }
  c.moveTo(x + r, y);
  c.arcTo(x + w, y, x + w, y + h, r);
  c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r);
  c.arcTo(x, y, x + w, y, r);
  c.closePath();
}
