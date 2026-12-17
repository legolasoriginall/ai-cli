# DZKJ PhoneRepairTools — offline web studio

A self-contained HTML/CSS/JS version of the DZKJ mobile-motherboard repair studio.
No build step, no server-side code: open `index.html` (or serve the folder) and the
whole app runs in the browser, storing its state in `localStorage`.

## What it does

- **BoardView catalog** — 31 devices across 11 brands, searchable by model, board
  number or SoC, filterable by brand and sortable by year/name.
- **Workbench** — canvas board renderer with pan, pinch/wheel zoom, rotate, mirror
  and three solder-mask colours; component list with filter; inspector showing the
  selected part, its package, position and pads; ratsnest lines between pads that
  share a net.
- **Repair cases + diagnosis** — ten curated cases; the diagnosis engine scores
  them against the symptoms you type (English or Persian keywords) and focuses the
  matching component on the board.
- **Notes** — per-device, per-component notes saved in `localStorage`.
- **Plans** — free / Pro monthly / VIP annual with a local mock gateway; a paid
  plan unlocks the VIP boards (e.g. Galaxy S23 Ultra).
- **Admin studio** — imports real BoardView text (`PARTS` / `PINS` / `NETS`
  sections) or a DZKJ CAD JSON bundle, using the same parser rules as the original
  Flask app, and opens the imported board immediately.
- **Bilingual** — English and Persian with a full RTL flip.

## Run

```sh
# any static server works
python3 -m http.server 8080 --bind 127.0.0.1 --directory dzkj-web
# then open http://127.0.0.1:8080/
```

Opening `dzkj-web/index.html` directly from disk also works, because every module
is loaded with `<script type="module">` from the same folder — but some browsers
block `file://` module loads, so the server above is the safe path.

## Layout

```
dzkj-web/
├── index.html        shell: top bar, four views, bottom tab bar
├── css/style.css     mobile-first theme (1 column → 3-column workbench)
└── js/
    ├── data.js       catalog, plans, repair cases, board builder, BoardView parser
    ├── cad.js        canvas BoardRenderer (DPR-aware, pinch zoom, hit testing)
    ├── store.js      localStorage: plan, notes, bookmarks, payments, imports
    ├── i18n.js       English/Persian strings
    └── app.js        routing and the four views
```

## Test

Open `http://127.0.0.1:8080/selftest.html`. It runs 23 checks with no framework:
catalog integrity, board-builder determinism and bounds, the BoardView parser
(text and JSON), diagnosis scoring in English and Persian, localStorage
round-trips, and a canvas pixel probe that proves the board actually paints.

## Data honesty

Boards for iPhone 14 Pro, Galaxy S23 Ultra and Redmi Note 12 Pro 5G are
hand-authored demo layouts. Every other board is generated deterministically and
labelled **illustrative layout** on the canvas — it is training data, not a
verified schematic. Repair cases are general field knowledge, not a service manual.

## Relationship to the Flask app

This folder is a standalone front end. It mirrors the domain model and payload
shape of `legolasoriginall/DZKJ-PhoneRepairTools` (`device` / `components` / `nets`
/ `pads`), so the two can be kept in sync, but it shares no code with it and needs
no Python runtime.
