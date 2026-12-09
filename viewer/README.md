# plan2struct viewer

Read-only web viewer for the plan2struct engine output (`plan2struct/results@1`).
Vite + React + TypeScript + three.js. It has no UI kit and no server code.

## Develop

```sh
npm install
npm run dev          # http://localhost:5173/
npm run typecheck    # tsc only
```

## Build

```sh
npm run build        # tsc --noEmit, then vite build -> dist/
npx vite preview --port 4317   # serve dist/ locally to check it
```

`vite.config.ts` sets `base: './'`, so every asset URL in `dist/` is relative and the folder
can be served from any sub-path (e.g. FastAPI `StaticFiles` mounted at `/viewer/`).

## Design system and theme

Light mode follows the C-Raksha design system (`/Users/vijaychandoliya/CLAUDE.md`). Dark mode follows Ant Design's dark
algorithm with Vercel's Geist dark scales. Both palettes live in `src/theme/palette.ts`, with the Light values taken from
`colors.ts`. Every colour is a semantic role (`page`, `surface`, `text`, `accent`, `valid`, `warn`, `error`, `utilHigh`,
`planWall`, …). `applyTheme(mode)` writes them as `--c-<role>` custom properties, and the SVG plan, three.js scene and
charts read the same roles through `usePalette()`. Sizes, weights, spacing, radii and shadows come from the other files
in `src/theme/`. Change a value in the TS file, not in the CSS or in a component.

The header switch picks Light, Dark or System (default). The choice is stored under the key `plan2struct-theme`, which
the home page also reads. Status colours always come with a text label or icon, never colour alone.

## How data is loaded

1. `?results=<url>`: fetched at start-up, e.g. `/viewer/?results=/api/jobs/42/results.json`.
   Relative URLs resolve against the page.
2. Default: `./sample/results.json` (copied from `out/results.json`, served from `public/sample/`).
3. **Open results.json…** (tabs bar) or drop a file anywhere on the page to load a local file.

The file is checked lightly. A different `schema` string shows a warning but still loads.
Optional keys (`schedules`, `quantities`, `bbs_summary`, `panel_loads`) are used when they are present.
Types for the whole document are in `src/types.ts`.

## Views

- **Plan**: level selector; SVG plan with pan (drag), zoom (wheel, +/−, Fit). It draws the architectural
  walls of the level's sheet, grids with bubbles, columns at true size, beams as double lines at width b,
  slab panels (id · D), and footings on Foundation. Layers can be switched off. Click a member to inspect it.
- **3D**: columns/beams/footings as true-size boxes, slabs as translucent plates, orbit controls,
  click to select. **Mode shapes** animates modes 1–3 on the `model3d` line frame and shows each period.
- **Analysis**: design basis, seismic parameters (X/Y), modal table, storey forces/shears, drift
  (limit 0.004), wind, gravity balance, open storey and strong-column/weak-beam summary.
- **Schedules**: sortable, filterable tables of column storeys, beam levels, slabs and footings, plus
  **Quantities** (BOQ, steel by diameter and member type). Click a row to select the member.
- **Notes**: notes by severity, failing and advisory checks grouped by text, limitations, iteration history.
- **Inspector** (right): the full design of the selection: per storey or per level, governing
  combination, checks with ✓ / ! / ✗. **Locate on plan** jumps to the member.

## Colour and status

- *Utilisation* mode: columns use `util` (biaxial interaction). Beams use `section_util`
  = max(Mu/Mu,lim, τv/0.9τc,max). Bins: ≤ 0.6, 0.6–0.8, 0.8–1.0, and > 1.0 in amber
  ("doubly reinforced / near shear limit"). Red is reserved for members whose status is not `ok`.
  Beam `util` (steel required/provided) appears in the inspector and schedules but is not used for colour.
- *Status* mode: pass / pass with advisories (`ok: false, warn: true` checks) / fail.
- Failing members carry a ✗ marker and members with advisory checks carry a ! marker in both modes,
  so status never depends on colour alone.

The persistent amber banner reads "DRAFT – for review and signature by a registered structural engineer".
