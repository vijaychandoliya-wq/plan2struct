# Stambh3D

**Architectural floor plans in, Indian Standard structural design out.**
Stambh3D reads the architect's DXF plans of a building. It then works out a column and beam scheme, loads it, analyses it in 3D and designs every member to IS 456 / IS 13920 / IS 1893 / IS 875. It hands the structural engineer:
- schedules and a bar bending schedule (BBS);
- quantities;
- DXF drawings;
- a full design report;
- an interactive 3D viewer.

> **Status: Phase 0 prototype (v0.1.0).** Every output is a *draft* for review, completion and signature by a registered structural engineer. Code tables were transcribed for this prototype and are marked `VERIFY` in `engine/p2s/codes/`. Check them against licensed BIS copies before any real use.

> **Name.** The product is Stambh3D. The code keeps its first identifiers so existing files and scripts still work: the Python package and CLI are `p2s`, the Rust crates are `p2s-*`, and file schemas are `plan2struct/…@N`.

**New here? Read the [user guide](docs/user-guide.md):** how to draw a plan, frame it, pick member types, design, and read the results, with every command.

## What Phase 0 does

| Stage | What happens | Code |
|---|---|---|
| Ingest | Pairs wall face lines into centre-line walls and joins runs across door and window symbols. Reads room labels and zones (balcony, stair, lift, parking, plot). | `p2s/ingest/dxf_plan.py` |
| Scheme | Columns at wall junctions and at span limits; tee-junction columns too close together are pruned. Beams on walls, with frame-completion beams between aligned columns and secondary beams. Slab panels, balcony cantilevers, plinth beams, grids. | `p2s/scheme.py` |
| Loads | IS 875 dead and imposed loads from room names, wall line loads with openings deducted, sunken toilets, stair, lift, water tank and parapet. | `p2s/analysis/build.py` |
| Analysis | 3D frame, 12 DOF per element, rigid diaphragms. Gross sections for gravity, cracked sections for lateral loads. Modal analysis, then response spectrum (CQC) scaled to the static base shear per IS 1893. Accidental torsion, drift, static wind. | `p2s/analysis/` |
| Design | **Beams:** flexure (singly or doubly reinforced), shear, torsion, capacity-design shear over continuous beam lines, L/d. **Columns:** biaxial interaction, slenderness, strong-column/weak-beam, confinement. **Slabs:** Annex D two-way, one-way, cantilever. **Footings:** isolated pads with bearing, punching, one-way shear and bending. | `p2s/design/` |
| Iterate | Re-sizes failing members, re-analyses and repeats until nothing changes. The open/stilt storey is detected and its seismic forces amplified (IS 1893 cl 7.10). | `p2s/pipeline.py` |
| Outputs | `results.json`, 4 schedules, BBS (IS 2502), BOQ, DXF sheets S-101…S-108, HTML report. | `p2s/outputs/` |
| Web | Local FastAPI server: run a sample or upload your own project, download outputs, open the viewer. | `p2s/api.py`, `viewer/` |

The bundled sample is a 16 × 12 m G+4 residential block with a stilt parking floor, in zone III on type II soil. It converges in 7 iterations, about 10 s, and every member passes:
- 24 columns, 241 beam designs and 30 lintel designs (114 over the levels);
- T1 = 1.23 s;
- VB = 593 kN;
- maximum drift 0.0021.

## Quick start

```bash
cd plan2struct
uv venv .venv && uv pip install --python .venv/bin/python -e "engine[dev]"
```

Design the sample and write everything to `out/`:

```bash
.venv/bin/python -m p2s run samples/g4-residential --out out
```

Start the local web app at http://127.0.0.1:8765. It serves the viewer too, if `viewer/dist` is built.

```bash
.venv/bin/python -m p2s serve
```

Run the tests: codes, a solver check against PyNite, ingest, pipeline, outputs and API.

```bash
cd engine && ../.venv/bin/python -m pytest -q
```

Build the viewer (see `viewer/README.md`):

```bash
cd viewer && npm install && npm run build
```

## Preparing a project

A project folder holds `project.json` and one DXF per distinct floor plan. See `samples/g4-residential/` and `samples/make_sample.py`.

- **Units:** metres or millimetres, taken from `$INSUNITS`.
- **Walls:** pairs of parallel face lines on layer `A-WALL` (or `WALL` / `WALLS`). Wall thickness 90–400 mm; walls must be orthogonal in Phase 0.
- **Doors and windows:** blocks or lines on `A-DOOR` / `DOOR` and `A-GLAZ` / `A-WIND` / `WINDOW`, inside the wall gaps. A plain gap of 2 m or less is read as an opening too.
- **Room names:** TEXT/MTEXT on `A-ANNO-ROOM` (or `ROOM`, `ROOM-NAME`, `A-AREA-IDEN`) inside each room. They choose the imposed load (bedroom, kitchen, toilet, balcony, stair, parking…).
- **Zones:** closed rectangles on `A-BALC`, `A-STAIR`, `A-LIFT`, `A-PARK`, `A-PLOT`.
- **`project.json`:** the levels and which sheet stands on each, the structure sheet, the parapet and tank. Optional `basis` overrides: zone, soil, SBC, concrete grades, covers…

Every input is turned into one **project document** (schema `plan2struct/project@2`): the basis, the
levels, and each sheet as a wall graph of nodes, walls, openings, room names and zones. Each run writes
it as `project.p2s.json`, and it runs on its own, with no DXF:
`python -m p2s run out/project.p2s.json`. Its JSON Schema is `engine/p2s/doc/project-2.schema.json`
and the viewer's types are generated from the same models (`python -m p2s schema`). The document's
`defaults` pick a member type per family (footing, column, beam, slab) or `auto`; `GET /api/catalog`
lists every type, designed or planned. See `docs/plan-member-types-and-plan-editor.md`.

The document can also carry the **structure** itself (`structure`: columns, beams, slab panels and
footings, each with a type and the parameters the user fixed). `POST /api/frame` frames a plan into one,
`POST /api/check` checks it, and a design run then uses it as it is: sizes set to `auto` are sized by
the engine, fixed ones are only checked. Regenerating keeps every member marked `locked`. In the viewer
this is the **Frame** workspace, between Draw and Results.

## Outputs

| File | Content |
|---|---|
| `report.html` | Design basis, input summary, scheme plan, loads, modal / seismic / drift / wind, member design tables and checks, quantities, notes, limitations, sign-off block |
| `results.json` | Everything above as data: schema `plan2struct/results@2` (results@1 plus each member's type, why it was chosen, its parameters and 3D geometry), read by the viewer |
| `project.p2s.json` | The input as a project@2 document |
| `schedule-*.csv` | Column types per storey, beams per level, slab panels, footing types |
| `bbs.csv` | Bar marks with shape, diameter, number, cutting length and weight |
| `boq.csv` | Excavation, PCC, RCC by member, steel by member, formwork, backfill |
| `drawings/*.dxf` | S-101 column layout, S-102 foundation plan, S-103 plinth beams, S-104… framing plans (1:100 on A1, DRAFT title block) |

## Known limitations (Phase 0)

The full list is printed in every report; the main ones:
- rigid diaphragms;
- no joint shear check and no rigid end zones;
- infill is modelled as load only;
- rectangular beams with no T-beam action;
- no pattern loading;
- static wind only;
- isolated footings only (combined and raft footings are flagged);
- stairs, lift and tank structures are not designed;
- deflection by L/d ratios.

## Rust core

`core/` is the start of the Rust analysis kernel from the suite plan. It ports the 3D frame
solver, matches the Python engine within 1e-12 on the sample building, passes 22
closed-form verification problems and runs 27 to 57 times faster. When the `p2s_core`
extension is installed the engine uses the Rust analysis and IS 456 kernels by default;
without it, the pure Python solver runs. Set `P2S_SOLVER=python` or `P2S_SOLVER=rust` to
force one. All tests pass on both, the designs are the same, and the G+4 pipeline runs 13
times faster. See `core/README.md`.

## Roadmap

1. **Phase 1, the engineer's loop.**
   - Edit the scheme in the viewer (move or add columns, change sizes) and re-run.
   - Type rationalisation for columns and footings.
   - Pattern loading; joint shear.
   - Combined and raft footings; stair design.
   - PDF report.
2. **Phase 2, more inputs.** Non-orthogonal walls, IFC import, PDF plans via vectorisation, G+10 with shear walls.
3. **Phase 3, desktop.** Windows wrapper (Tauri) bundling the engine and the viewer, project files, licensing.
4. **Steel and other materials.** IS 800 steel members, building on [SteelDesign_IS800](https://github.com/jukti3742/SteelDesign_IS800) and [Osdag](https://github.com/osdag-admin/Osdag).
