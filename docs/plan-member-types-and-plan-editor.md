# Stambh3D: member types and a draw-from-scratch plan editor

**Plan v1, 10 Dec 2026.** Status: phases A, B and C built (see section 12). Branch at time of writing: `viewer-cad-workspace` (57aaf13).

This plan covers two features:

1. **Member types.** The engineer picks the type of every footing, column, beam and slab. The analysis model, design checks, detailing, schedules, BBS, drawings and the 3D view all follow the choice. Sizes can be left to the engine (*design* mode) or fixed by the user (*check* mode).
2. **Draw from scratch.** A user with no architect's DXF draws the building in the browser: walls, doors, windows, rooms, zones, levels and grids. The same editor also opens a DXF that was read in, so a misread drawing can be fixed instead of being a dead end.

It is based on:
- a reading of the current engine, Rust core and viewer (section 2);
- a survey of the open-source floor-plan editors, CAD/BIM/DXF/IFC libraries and structural-design libraries the brief named, plus others found while searching (sections 7 and 9, appendix A);
- the Indian Standard clauses each member type brings in (section 6 and appendix B).

Every output stays a **draft for a registered structural engineer to review and sign**, as today.

---

## 1. Summary

**What the user gets.**
- A **Type** picker on every footing, column, beam and slab, plus project defaults. The catalog has about 45 variants (appendix C), each marked *designed*, *checked*, *flagged* or *planned*, so nobody mistakes an unsupported type for a designed one.
- Each parameter is **auto** (the engine sizes it) or **fixed** (the engine checks it).
- Classifications such as short/slender, uniaxial/biaxial, one-way/two-way and continuous/simply supported are shown, not picked.
- A **Draft** workspace to draw walls, doors, windows, rooms, zones, levels and grids from a blank page, a template or a traced DXF. A **Frame** workspace edits the generated structure and assigns types. Today's viewer becomes the **Results** workspace.

**How it is built.**
1. **One project document** (`plan2struct/project@2`), made of a wall graph per sheet plus an optional structure with types. It is produced by both the DXF reader and the editor, so a misread DXF can now be fixed by hand.
2. **A type registry** in the engine drives the UI forms, the design dispatch, schedules, BBS, drawings and 3D. Today's four designers become its first entries, with the sample's results unchanged.
3. **One new engine kernel:** a Rust polygon-section solver (IS 456 strain compatibility on any shape, modelled on `structuralcodes`, Apache-2.0). It unlocks circular, helical, L and T columns and flanged beams.
4. **Rafts and flat slabs** ship first with the code methods: IS 2950 rigid and strip methods; IS 456 cl 31 direct design, equivalent frame and punching. PyNite (MIT, already our test oracle) supplies plate models as a later cross-check.
5. **The editor is our own,** inside the CAD shell we already have. The brief's suggestions are stale: react-planner last released in 2019 on React 16 and three 0.94, blueprint3d last changed in 2016, and Archilogic's engine is not public. We borrow ideas from **Pascal Editor** (MIT, 26k★, React 19 + three 0.187, the strongest repo found), OpenCalque and react-planner, and spend 3 days testing whether Pascal's geometry core can be used directly.

**Licence traps found and avoided:**
- `ezdxf[draw]` pulls in AGPL PyMuPDF.
- `three-dxf` depends on a GPL-3.0 package.
- `pycba` is AGPL.
- OpenSees is non-commercial.
- Sweet Home 3D, LibreCAD and LibreDWG are GPL.

None of these is needed.

**Timeline (two developers in parallel):**
- **About 17 weeks** for the editor MVP, Frame mode, footings tier 1 (sloped, stepped, combined, strap, strip), circular, helical, L and T columns, and beam types (releases, flanges, patterns, spandrels, lintels).
- **About 30 weeks** to add raft, piles, flat slab and ribbed or waffle slabs.

Steel, composite, precast, prestressed, masonry and timber are selectable but *not designed* until phase I.

**Eight decisions are needed from you** (section 14). The main ones are the licence model, the editor base and the engine order.

---

## 2. Where the code is today

### 2.1 Pipeline

| Stage | Code | What it does now | What limits the new features |
|---|---|---|---|
| Project | `engine/p2s/project.py` | `project.json` plus one DXF per sheet gives `Project(levels, plans, basis, plot, tank)` | Input must be DXF; there is no JSON plan path |
| Ingest | `engine/p2s/ingest/dxf_plan.py` | Pairs face lines into centre-line `Wall(x1,y1,x2,y2,t, openings)`; reads labels and zone rectangles | Orthogonal walls only; zones are rectangles only |
| Scheme | `engine/p2s/scheme.py` | `generate(project)` places columns at wall junctions and span limits, then beams, panels and grids | Always automatic; no user edits, no member types |
| Model | `engine/p2s/analysis/build.py` | 3D frame; fixed supports at the foundation level; rigid diaphragms; loads | Columns are `rect_section(b, d)` only; supports are always fixed |
| Analysis | `engine/p2s/analysis/run.py`, Rust `p2s-analysis` | Linear static, modal and response spectrum (CQC) | Rust already has **end releases** and **partial restraints**. It has no springs, no plate/shell elements and no non-rectangular sections |
| Design | `engine/p2s/design/*.py`, Rust `p2s-codes` | Rectangular RC beams and columns; Annex D, one-way and cantilever slabs; isolated pad footings | One design path per family |
| Iterate | `engine/p2s/pipeline.py` | Re-sizes failing beams, columns and slab depths; re-analyses until no size changes | Re-sizing rules are rectangle-specific (`c.b += 0.05`) |
| Outputs | `engine/p2s/outputs/` | `results.json` (schema `plan2struct/results@1`), schedules, BBS, BOQ, DXF sheets and the report | Every writer assumes the four rectangular families |
| Web | `engine/p2s/api.py`, `viewer/` | FastAPI jobs; the viewer reads `results.json` only | There is no project editing, project storage or catalog endpoint |

The current limits recorded in `pipeline.LIMITATIONS`, all of which this plan addresses:
- T-beam action is ignored.
- Pattern loading is not run.
- Footings are fixed at the top of the footing, with no soil-structure interaction.
- Only isolated pads are designed; combined, strap and raft footings are flagged.

### 2.2 The seams to build on

Three seams in the engine let both features land without a rewrite.

1. **`Plan`** (`model.py`): `walls[]`, `labels[]` and `rects{}`.
   - An editor that emits this structure feeds the current scheme generator unchanged.
   - The editor MVP therefore needs only a JSON reader next to `read_plan()`.
2. **`Scheme`**: `columns[]`, `beams[]`, `panels[]` and grids.
   - If the user edits the structure, the engine skips `generate()` and builds the model from the stored scheme.
3. **Design dispatch**: `design_beams`, `design_columns`, `design_slabs` and `design_footings` each loop over members of one family.
   - Each becomes a dispatcher over a **type registry**, with the existing code as one registered designer per family: `rc.rect` beam, `rc.tied.rect` column, `slab.annex_d` and `fdn.isolated.pad`.

The Rust core already has most of what the analysis changes need:
- `Releases` (6 + 6 booleans per element), condensed in `p2s-fem::Release::condense`, gives simply supported and cantilever beams and pinned precast joints.
- `Restraint { node, dofs: [bool; 6] }` gives pinned bases.

It still needs:
- a `Spring` support, for raft and pile modelling;
- `Section` built from any polygon, for circular, L, T, I and box shapes;
- a plate/shell element, later, for raft and flat-slab finite element models.

The Python `Frame` (`analysis/frame3d.py`) supports fixed supports only and no releases. New features should run on the Rust path (`P2S_SOLVER=rust`), which should become the default.

---

## 3. Principles

1. **One project document.** The DXF importer and the editor both produce the same `plan2struct/project@2` JSON. The engine reads only that. A DXF becomes an editable plan rather than a one-shot input.
2. **Types are data.** Every member type lives in one registry (`engine/p2s/types/`). It records the type's parameters, defaults, limits, allowed combinations, clause references and status. The UI builds its pickers and forms from `GET /api/catalog` and hard-codes no type list. Schedules, BBS, BOQ, drawings and 3D read the same registry.
3. **Every parameter is *auto* or *fixed*.** When a footing's `Bx` is auto, the engine sizes it (design mode). When the user types 2.4 m, the engine checks 2.4 m and reports pass or fail (check mode). The re-sizing loop only touches auto parameters, so the engineer's decisions are never silently overridden.
4. **Auto-selection is explained.** With a type left on `auto`, the engine picks one and records why. For example: "combined: pads of C4 and C5 overlap by 0.4 m"; "raft: pads cover 58 % of the footprint"; "strap: C1 is 0.1 m from the plot line". The rule is in `type_reason`, shown in the inspector and the report.
5. **Classifications are results, not inputs.** Short/slender, axial/uniaxial/biaxial, one-way/two-way and continuous/simply supported follow from geometry and analysis. The UI shows them. The user overrides only the inputs behind them: effective-length factor, braced/sway, end releases, slab support edges.
6. **Unsupported means flagged, never faked.** A type the engine cannot yet design (for example, prestressed columns) can still be selected and drawn. Its loads and stiffness are carried, and it is reported as *not designed: specialist design required*, as combined footings are today.
7. **Every check cites its clause.** Each check row has `{ok, text, clause, value, limit}`, so the report and inspector can link to the clause index (appendix B).

---

## 4. The canonical project model, `plan2struct/project@2`

Lengths are always stored in metres. The UI may show millimetres. IDs are stable strings, so edits, undo and diffs work.

```jsonc
{
  "schema": "plan2struct/project@2",
  "id": "prj_8f3a2c", "name": "G+4 residential", "revision": 12,
  "basis": { /* DesignBasis as today, plus: */
    "defaults": { "footing": "auto", "column": "col.rc.tied", "beam": "beam.rc", "slab": "auto" }
  },
  "site": { "plot": [[0,0],[16,0],[16,12],[0,12]], "sbc": 200, "soil": 2,
            "water_table": null, "pile_data": null },
  "levels": [
    { "id": "L0", "name": "Plinth", "z": 0.0, "kind": "plinth", "sheet": "stilt" },
    { "id": "L1", "name": "First",  "z": 3.0, "kind": "floor",  "sheet": "typical" }
  ],
  "sheets": { "stilt": PlanGraph, "typical": PlanGraph, "terrace": PlanGraph },
  "structure": StructureDoc | null,          // null = generate the scheme at design time
  "underlays": [ { "id": "u1", "sheet": "typical", "file": "arch.dxf", "layers": ["A-WALL"],
                   "offset": [0,0], "rotation": 0, "scale": 0.001, "opacity": 0.4 } ]
}
```

### 4.1 `PlanGraph`: the architecture of one sheet

This is a wall graph: walls are edges between shared nodes, which is the model every editor in the survey uses (section 7). Openings hang off walls. Rooms are faces of the graph.

```jsonc
{
  "nodes":    { "n1": { "x": 0.0, "y": 0.0 }, "n2": { "x": 4.2, "y": 0.0 } },
  "walls":    { "w1": { "a": "n1", "b": "n2", "t": 0.23, "justify": "centre",   // centre | left | right
                        "material": "brick", "height": null,                     // null = storey height
                        "structural": "auto" } },                                // auto | yes | no
  "openings": { "o1": { "wall": "w1", "kind": "door", "offset": 1.2, "width": 0.9,
                        "sill": 0.0, "head": 2.1, "hinge": "a", "swing": "in", "tag": "D1" } },
  "rooms":    { "r1": { "seed": [2.1, 3.0], "name": "Bedroom 1", "occupancy": "res.bedroom",
                        "sunk": 0.0, "finish": null } },
  "zones":    { "z1": { "kind": "balcony", "poly": [[0,-1.2],[3,-1.2],[3,0],[0,0]] } },
  "grids":    { "x": [["1", 0.0], ["2", 4.2]], "y": [["A", 0.0]] },             // optional
  "dims":     [ { "a": [0,0], "b": [4.2,0], "off": -0.8 } ]                       // annotation only
}
```

- `zones.kind` is one of: `balcony`, `stair`, `lift`, `parking`, `shaft`, `void`, `sunken`, `plot`, `tank`.
- **Rooms are derived.** The room polygon is the graph face that contains `seed`, recomputed after every edit. The stored record holds only what a user typed, so a name survives wall edits. If the seed falls outside every face, the room is shown as orphaned and the user reattaches it.
- **Mapping to the current engine**, with no engine change for the MVP:
  - Each wall gives `Wall(x1, y1, x2, y2, t)`.
  - Each opening gives `Opening(kind, start = offset, end = offset + width, sill, head)`.
  - Each room gives `Label(text = name, x, y)` at the face's pole of inaccessibility.
  - Zone polygons give `rects[layer]`, using the bounding rectangle until the engine reads polygons.
- **Orthogonality.** The engine reads orthogonal walls only (`ingest/dxf_plan.py`), so the editor draws in ortho mode by default. A skewed wall is allowed but marked *non-structural (skew)* until the engine supports skew framing.

### 4.2 `StructureDoc`: the structural scheme with types

```jsonc
{
  "source": "auto+edits",                 // auto | auto+edits | manual
  "generated_from": 11,                   // project revision of the last auto run
  "grids": { "x": [["1",0.0]], "y": [["A",0.0]] },
  "columns": [{
    "id": "C4", "x": 4.2, "y": 0.0, "angle": 0, "locked": true,
    "type": "col.rc.tied",                // registry key
    "shape": { "kind": "rect", "b": 0.30, "d": 0.45 },   // rect | circle{D} | L{…} | T{…} | steel{designation}
    "stack": [ { "from": "Foundation", "to": "Second", "shape": { "kind": "rect", "b": 0.30, "d": 0.60 } } ],
    "k": { "x": "auto", "y": "auto" },    // effective-length factors, or numbers
    "base": "fixed"                       // fixed | pinned (precast or steel)
  }],
  "beams": [{
    "id": "B12", "a": [0,0], "b": [4.2,0], "levels": ["First","Second","Third","Fourth"],
    "type": "beam.rc", "section": { "kind": "rect", "b": 0.23, "D": 0.45 },
    "flange": "auto",                     // auto | none | T | L  (cl 23.1)
    "ends": { "a": "auto", "b": "auto" }, // auto (rigid) | pinned | free
    "role": "floor", "locked": false      // floor | plinth | lintel | tie | spandrel
  }],
  "slabs": [{
    "id": "S3", "poly": [[0,0],[4.2,0],[4.2,3.6],[0,3.6]], "levels": ["First"],
    "type": "auto", "params": { "t": "auto", "sunk": 0.0 }
  }],
  "footings": [{
    "id": "F4", "type": "auto", "columns": ["C4"],
    "params": { "Bx": "auto", "By": "auto", "D": "auto", "Df": "auto" }, "locked": false
  }],
  "piles": []
}
```

**Auto plus edits.** When the user changes the structure, the edited members get `locked: true`. **Regenerate** re-runs `scheme.generate()` against the current architecture but keeps every locked member. New auto members avoid locked ones. Auto members that clash with a locked member are dropped, and the drop is reported.

### 4.3 Result additions (`plan2struct/results@2`)

Each member result adds:
- `type`, plus `type_source` (`user` | `default` | `auto`) and `type_reason`;
- `shape`, with full geometry: circle, L, T and steel designation, not only `b × d`;
- `params`, each with `{value, mode: "auto" | "fixed"}`;
- `geometry3d`, a drawing-agnostic description: an extrusion profile plus height, or for footings a frustum, steps or a slab with piles. The viewer draws this, so 3D needs no per-type code.
- `classification`, for example `{slender: true, loading: "biaxial"}` for a column, `{spanning: "two-way", case: 4}` for a slab, `{continuity: "continuous", flange: "T", bf: 1.45}` for a beam.

The `results@1` reader in the viewer stays, so old `results.json` files still open.

---

## 5. Member type registry

### 5.1 Shape of a type

```python
# engine/p2s/types/registry.py
@dataclass(frozen=True)
class Param:
    name: str            # "Bx"
    label: str           # "Width along X"
    unit: str            # "m" | "mm" | "-" | "kN/m2"
    default: float | str | None   # "auto" allowed
    min: float | None = None
    max: float | None = None
    choices: tuple = ()  # for enums: ("fixed", "pinned")
    help: str = ""
    clause: str = ""     # "IS 456 cl 34.1.2"

@dataclass(frozen=True)
class MemberType:
    key: str             # "fdn.isolated.sloped"
    family: str          # footing | column | beam | slab
    label: str           # "Isolated, sloped"
    group: str           # menu grouping: "Isolated", "Combined", ...
    params: tuple[Param, ...]
    shapes: tuple[str, ...] = ()      # allowed shape kinds
    requires: tuple[str, ...] = ()    # rule keys, see 5.3
    status: str = "designed"          # designed | checked | flagged | planned
    codes: tuple[str, ...] = ()       # ("IS 456:2000 cl 34",)
    analysis: str = "frame"           # frame | releases | springs | plate | none
    designer: str = ""                # dotted path to the design function
    icon: str = ""                    # viewer icon key
```

`GET /api/catalog` returns all types as JSON. The viewer renders the picker (grouped, with status badges) and the parameter form from it.

### 5.2 Designer interface

Every designer has the same signature, so the pipeline, outputs and viewer stay generic:

```python
def design(member, ctx: DesignContext) -> MemberResult: ...

@dataclass
class MemberResult:
    id: str; type: str; status: str                 # ok | fail | flagged
    params: dict[str, ParamValue]                    # resolved value and auto/fixed
    resize: dict | None                              # proposals for auto params only
    checks: list[Check]                              # {ok, text, clause, value, limit}
    bars: list[BarMark]                              # feeds BBS (IS 2502 shape codes)
    quantities: dict                                 # concrete m3, formwork m2, steel kg by dia
    geometry3d: dict                                 # see 4.3
    drawing: list[Primitive]                         # plan symbol plus section sketch for DXF/SVG
    classification: dict
    notes: list[Note]
```

The existing functions become the first four designers with no change in behaviour, and the current `results.json` must stay byte-identical; the golden test guards this. They are:
- `design/beams.py::design_beam` becomes `beam.rc` with `section.rect`;
- `design/columns.py` becomes `col.rc.tied` with `rect`;
- `design/slabs.py` becomes `slab.auto`, `slab.one_way`, `slab.two_way` and `slab.cantilever`;
- `design/footings.py` becomes `fdn.isolated.pad`.

### 5.3 Compatibility rules

These rules are enforced in the UI (options are disabled with a reason) and re-checked by the engine.

| Rule | Why |
|---|---|
| `col.rc.helical` only with `circle` (or octagon) shape | IS 456 cl 39.4: helical enhancement applies to circular cores |
| `slab.flat_*` means no beams on that slab's panel edges inside the building; edge beams optional | A flat slab rests on columns, IS 456 cl 31 |
| `slab.flat_*` needs at least 3 continuous spans each way for the direct design method, otherwise the equivalent frame method | IS 456 cl 31.4.1 |
| `beam` with `flange: T/L` needs a monolithic RC slab on that side | IS 456 cl 23.1.1 |
| `fdn.combined.*` needs 2 or more columns; `fdn.strap` needs exactly 2 columns and a strap beam | Definitions |
| `fdn.raft.*` takes every column of the building (or of a zone) | Definition |
| `fdn.pile.cap` needs `site.pile_data` (capacity per pile, or soil layers to compute it) | IS 2911 |
| A steel or timber member next to an RC member needs a stated connection type (pinned or fixed) | Sets the end releases |
| Precast column or beam ends default to pinned | Precast joints are usually not moment connections (IS 15916) |

### 5.4 What the analysis model must learn

| Capability | Needed by | Rust core (`core/crates`) | Python builder (`analysis/build.py`) | Effort |
|---|---|---|---|---|
| **End releases** | Simply supported, cantilever and precast beams; pinned steel connections | Already there: `Releases`, `Release::condense` | Pass `releases` per element from `beam.ends` / `column.base` | 2–3 d |
| **Partial restraints** | Pinned bases (steel, precast), sliding bearings | Already there: `Restraint{dofs}` | Base type per column | 1 d |
| **Springs** | Raft on Winkler soil, pile heads, optional soil-structure interaction | New `Spring{node, k:[f64;6]}` added to the K diagonal in `assemble`; mass unchanged | Subgrade modulus from SBC or the user; pile stiffness from the pile design | 3–4 d with tests |
| **Any section** | Circular, L, T, flanged beams, steel I/H/C/box, composite | `Section::from_polygon(outer, holes)` (A, Iy, Iz about the centroid, principal angle, approximate J). Add `roll` (β angle) to `Element` so L/T columns can sit on their principal axes | `shape` to polygon (`p2s/sections.py`), shared with the design kernels | 1 wk |
| **Rigid end offsets** | L/T columns whose centroid is off the grid node; spandrel beams flush with the column face | `offset_start/offset_end: [f64;3]` per element, rigid-link transform | Offsets from shape and justification | 1 wk (phase E) |
| **Pattern loading** | Continuous beams and slabs (IS 456 cl 22.4.1) | Already cheap: factor once, solve 3–6 extra load cases | Generate LL patterns per level: all spans; alternate spans; adjacent spans for each support | 1 wk incl. envelopes |
| **Beam on elastic foundation** | Strip, combined and strap footings; raft strips | Frame elements on springs (above) | Mesh a footing into 0.25 m elements with nodal springs | inside footing work |
| **Plate/shell element** | Raft (FE method), flat slab and waffle (FE cross-check) | **Not at first.** PyNite (MIT, 3.2.2, already our test-time solver oracle) has DKMQ plates, meshing with openings, compression-only springs and a `MatFoundation` helper. Use it from Python for these models. Port a plate element to Rust only if speed requires it (4–6 wk then) | Slab/raft mesh, load mapping, Wood–Armer design moments from Mx, My, Mxy | 2–3 wk per use on PyNite |
| **Tension-only springs** | Uplift under a raft or footing | Iterative: drop springs in tension, re-solve (PyNite has this built in for its plate models) | — | 3 d (later) |

**Order of work:** releases and restraints first, since they are almost free. Then springs, sections and pattern loading. Plates come last, and on PyNite: raft and flat slab first ship with the code methods (IS 2950 conventional rigid raft; IS 456 cl 31.4 direct design and 31.5 equivalent frame). The PyNite plate model then becomes an option that cross-checks them.

**Foundations in the loop.** Today footings are designed once, after the superstructure converges, on fixed bases. With springs (raft or piles) the support stiffness changes the frame forces, so the pipeline becomes two passes:
1. converge the superstructure on fixed bases, then size the foundation;
2. re-analyse on springs from that foundation, then re-check superstructure and foundation together.

If a member changes in pass 2, run one more pass. This is capped at 3 passes and reported.

**Type-aware re-sizing.** `pipeline.run` today grows `b` and `D` by hand-written rules. Instead, each designer returns `resize` proposals for its *auto* parameters only. The pipeline applies them and respects each parameter's `max` from the registry, then iterates as now. A member whose fixed parameters fail stays failed and is reported. Its size is never changed behind the user's back.

---

## 6. Member types: what changes in the engineering

**How to read this section.** Each type lists:
- what the user sets;
- how the analysis model changes;
- the design checks with clauses;
- detailing;
- the target status and phase (section 12).

Clauses were checked against the code text unless marked **(u)**:
- IS 456:2000, IS 2911 (Part 1/Sec 2):2010, IS 2950 (Part 1):1981 and IS 1904:1986, from the public texts on law.resource.org;
- IS 13920:2016 through the IITGN worked examples;
- IS 800:2007 through Osdag's clause-named functions.

Clauses marked (u) come from secondary sources. They must be checked against a licensed BIS copy before that type moves to *designed*. No free text was found for IS 1893:2016, IS 1343, IS 15916, IS 11384, IS 1905 or IS 883.

**Classifications are outputs** (principle 5). Short/slender, axial/uniaxial/biaxial, one-way/two-way and continuous/simply supported are computed and shown, not picked. The user changes the *inputs* behind them: effective-length factors, braced/sway, end conditions and support edges.

### 6.1 Footings (`fdn.*`)

**Auto-selection** (`type: auto`, the default). Each decision is written to `type_reason`; thresholds are parameters in the defaults dialog.

| Order | Rule | Picks |
|---|---|---|
| 1 | Masonry load-bearing wall with no column under it | `fdn.strip.wall` |
| 2 | Every column starts as a pad | `fdn.isolated.pad` |
| 3 | Pad crosses the plot line (it cannot be centred on its column) and an interior column is within 6 m | `fdn.strap` with that column; otherwise `fdn.combined.*` |
| 4 | Two pads overlap, or their clear gap is under 0.3 m | `fdn.combined.rect`; `trapezoidal` if a rectangle would cross the plot line |
| 5 | Three or more pads in a line overlap | `fdn.strip.column` (continuous footing under a column line) |
| 6 | Total pad area over 50 % of the footprint (rule of thumb, not a code clause) | `fdn.raft.flat`, flagged *raft recommended* for the user to confirm |
| — | Piles are **never** picked automatically | A note says "SBC too low for shallow footings: consider piles" when rule 6 fires with SBC under 100 kN/m² |

Sloped and stepped shapes are a user choice for economy. A later option, `shape: auto`, could pick flat, sloped or stepped by the lowest concrete volume.

| Type | User sets | Model | Checks (clauses) | Detailing | Status / phase |
|---|---|---|---|---|---|
| `fdn.isolated.pad` (today) | Bx, By, D (auto/fixed), Df, pedestal | Fixed base at the top of the footing | Bearing (net SBC; +25 % seismic, engineer to confirm); bending at the column face 34.2.3.2; one-way shear at d 34.2.4.1(a); punching at d/2 31.6; bearing at the column base 0.45 fck √(A1/A2), ≤ 2, 34.4 | Edge ≥ 150 mm 34.1.2; bars both ways; IS 2502 shape codes | designed (exists) |
| `fdn.isolated.sloped` | + edge depth De (≥ 150 mm), slope start (column face + 75 mm offset) | Same | As the pad, with the effective depth at each critical section taken on the sloped profile. The compression zone is limited to concrete above the neutral plane, and the footing acts as a unit (34.1.1) | Edge ≥ 150 mm 34.1.2; no formwork on the slope ≤ about 30° (practice) | designed / D |
| `fdn.isolated.stepped` | + step count (2–3), step heights and widths | Same | Checks at every step face with the reduced depth (34.1.1, 34.2.4) | Steps poured monolithic; top-step bars | designed / D |
| `fdn.combined.rect` | L, B, D (auto/fixed); projection limits; the columns | Rigid-beam statics: centroid on the load resultant so pressure is uniform under service loads. Long footings (λL > about 1.75, as in IS 2950 App. C) use a beam on Winkler springs | Bearing at every combination, including eccentric seismic ones; longitudinal sagging and hogging flexure; transverse beams under each column; one-way shear at d 34.2.4.1(a); punching at each column 31.6; column bearing 34.4 | Top steel between columns; transverse steel in column bands (band width about d/2–0.75 d each side, practice (u)); edge ≥ 150 mm 34.1.2 | designed / D |
| `fdn.combined.trapezoidal` | + B1, B2 (auto) | As rectangular, with B1 and B2 solved so the trapezoid centroid sits on the resultant | Same | Same | designed / D |
| `fdn.strap` | The two columns, setback to the plot line, strap b × D | Two pads plus a rigid strap that does not bear on the soil: R1 = P1·l/(l − e) | Exterior pad as a one-way strip; interior pad as a pad; strap as a beam (cl 22, 23, 40). IS 456 has no strap clause | Strap depth ≥ footing depth; continuous strap top bars; strap kept off the soil (compressible fill below) | designed / D |
| `fdn.strip.wall` | Width B (auto), D, wall t | 1 m strip cantilevering from the wall face | Bending at the face 34.2.3.2(a) (masonry-wall variant half-way to the centre (u)); one-way shear | Distribution steel 0.12 %; minimum depth 50 cm (IS 1904 cl 7.2) | designed / D |
| `fdn.strip.column` | Width, D; the column line | Inverted continuous T or rectangular beam on Winkler springs | Longitudinal flexure and shear as a beam; transverse as a cantilever strip; punching at the columns | As a combined footing | designed / G |
| `fdn.raft.flat` / `fdn.raft.beam_slab` | Outline, openings, thickness zones, ks or soil layers, water table, beams (for `beam_slab`) | Method from IS 2950: **rigid (conventional)** if relative stiffness K > 0.5 or column spacing < 1.75/λ (5.1.1, App. C; λ = (kB/4EcI)^¼); **strip method** if adjacent loads and spans differ ≤ 20 % (5.1.3); otherwise a **plate on compression-only Winkler springs** (5.2.1). ks from IS 2950 App. B. The plate runs in PyNite (`MatFoundation`) first | Contact pressure ≤ SBC; eccentricity 4.5.2; uplift from groundwater 4.4; settlement within IS 1904 Table 1 (sand: 75 mm, 0.0025 L angular; plastic clay: 125 mm, 0.0033 L, 1/300); punching 31.6; flexure (Wood–Armer from Mx, My, Mxy); one-way shear | Two-layer meshes; 360 mm²/m each face when thickness > 1 m (34.5.2) | designed (rigid, strip, plate on springs) / G |
| `fdn.pile.cap` + `pile.*` | Pile type (bored cast-in-situ, driven precast, under-reamed), D, length, cut-off level; soil profile (c, φ, γ, N per layer) or a load-test capacity; pile count and layout (auto: 2–6 piles) | Rigid cap: Pi = P/n ± M·y/Σy²; or piles as axial and lateral springs in the frame | **Pile:** static capacity (IS 2911-1-2 6.3.1.1, Annex B: B-1 granular, B-2 cohesive, B-4 SPT, B-7/B-8 rock); FoS ≥ 2.5 on the static formula 6.8.2; uplift 6.3.2; negative skin friction 6.4; structural capacity 6.5.1; lateral load by the Annex C equivalent cantilever 6.5.2; group 6.7. **Cap:** flexure at the column face; one-way shear (34.2.4.1(a), pile reactions interpolated across ±Dp/2 34.2.4.2); punching at the column and corner piles; 45° dispersion to cap mid-depth (IS 2911 6.12.1). IS 456 has no strut-and-tie method: deep caps follow a documented ACI/EC2 strut-and-tie check, labelled as such | **Pile:** ≥ 0.4 % steel over the full length 6.11.1; cover ≥ 50 mm, links ≥ 8 mm, ≥ 6 bars ≥ 12 mm 6.11.4; spacing 2.5 D end-bearing, 2 D on rock, 3 D friction 6.6.1–6.6.2; ≥ M25 7.3.3. **Cap:** overhang ≥ 150 mm 6.12.5; cover 60 mm 6.12.6; pile embedment 75 mm 6.12.7; ≥ 300 mm of cap above pile tops (34.1.2) | designed / G |

**Plinth tie beams.** In seismic zones III to V, footings are tied with plinth beams (IS 1893 cl 7.12.1 (u)). The scheme already places plinth beams; the footing check confirms each footing is tied.

### 6.2 Columns (`col.*`)

**Three independent picks:** material/system, shape and base. Slenderness and loading are classified.

| Type or shape | User sets | Model | Checks (clauses) | Detailing | Status / phase |
|---|---|---|---|---|---|
| `col.rc.tied` + `rect` (today) | b, d (auto/fixed), angle 0/90, k-factors (auto) | Frame element, rectangle | Biaxial interaction 39.6 (Puz = 0.45 fck Ac + 0.75 fy Asc; αn 1.0–2.0 for Pu/Puz 0.2–0.8); minimum eccentricity 25.4; slenderness 25.1.2, additional moments 39.7.1 with k reduction 39.7.1.1; strong column–weak beam (IS 13920 7.2.1, ΣMc ≥ 1.4 ΣMb) | Longitudinal steel 0.8–4 % 26.5.3.1; ties 26.5.3.2; IS 13920 confinement: lo = max(D, clear span/6, 450 mm) 7.6.1(a); spacing ≤ min(least dimension/4, 6 φ, 100 mm) 7.6.1(b) | designed (exists) |
| `col.rc.tied` + `circle` | D, number of bars (≥ 6), hoops | Frame element, circular section (A, I = πD⁴/64) | Strain compatibility on the circle with the **polygon section kernel** (6.5). Biaxial is the resultant √(Mx² + My²), since a circle has no weak axis. Pure axial 0.4 fck Ac + 0.67 fy Asc only when emin ≤ 0.05 D (39.3); minimum eccentricity 25.4 | ≥ 6 bars 26.5.3.1(c); circular hoops; IS 13920 hoops as above | designed / E |
| `col.rc.helical` (`circle` only) | + helix bar and pitch (auto) | As circle | Capacity × 1.05 (39.4) **only if** Vhelix/Vcore ≥ 0.36 (Ag/Ak − 1) fck/fy, with fy ≤ 415 for the helix (39.4.1) | Pitch ≤ 75 mm and ≤ Dcore/6; ≥ 25 mm and ≥ 3 φhelix; 1.5 extra turns for anchorage (26.5.3.2(d)); IS 13920 spiral Ash ≥ 0.09 s Dk (fck/fy)(Ag/Ak − 1) (7.6.1(c), coefficient (u)) | designed / E |
| `col.rc.tied` + `L` / `T` | Leg lengths and thicknesses, orientation (0/90/180/270), bar layout (auto: a bar at every corner including re-entrant ones) | Frame element on **principal axes** (`roll` angle); J from `sectionproperties`; centroid offset from the grid node by rigid end offsets (5.4) | **Direct N–Mx–My surface** from the polygon kernel. Do not use the 39.6 αn formula, which is calibrated on rectangles. Minimum eccentricity about each axis 25.4 | Bars at all corners; cross-ties so alternate bars are restrained (26.5.3.2 (u) sub-item); IS 13920 per-leg minimum dimension 7.1.1 (≥ 300 mm or 20 db; per-leg reading (u)) | designed / E |
| Slenderness (all RC) | Braced or sway per storey and direction (auto: stability index Q ≤ 0.04 means no-sway, Annex E); k override | Annex E effective length (Fig 26 braced, Fig 27 sway), or P-Δ in the Rust solver (later) | Slender if lex/D or ley/b ≥ 12 (25.1.2); unsupported length ≤ 60 b (25.3.1); cantilever columns 25.3.2; Ma = Pu·D/2000·(lex/D)² (39.7.1), reduced by k = (Puz − Pu)/(Puz − Pb) ≤ 1 (39.7.1.1); braced initial moment 0.4 M1 + 0.6 M2 ≥ 0.4 M2 (u) | — | classified (exists); Annex E automation / E |
| Loading class | — | — | Each storey reports *axial*, *uniaxial* or *biaxial* from the governing combination: e/D under 0.05 both ways is axial; one axis significant is uniaxial; otherwise biaxial | — | classified / E |
| `col.steel` | IS 808 section (from a section table), grade, bracing points, base pinned or fixed | Frame element with steel E and G; releases at pinned connections | IS 800 Table 2 classification; 7.1.2–7.1.2.2 compression and buckling class; 7.2.2 effective length; 3.8 slenderness; combined forces 9.3.1/9.3.2 (u); base plate with concrete bearing 7.4.1 | Base plate and anchor bolts (later: connections) | checked / I |
| `col.composite` (encased or concrete-filled tube) | Steel section plus concrete and bars | Transformed section | IS 11384:2022 plastic N–M with buckling reduction (u) | — | planned / I |
| `col.precast` | As RC, plus connection type | Pinned ends by default | RC design plus demoulding, handling and erection cases; integrity ties (IS 15916 (u)) | Corbels and connections (flagged) | flagged / I |
| `col.prestressed` | — | — | IS 1343 (u). Rare in buildings | — | flagged |
| `col.masonry` | Unit, mortar, size | Pin-ended, gravity only | IS 1905 slenderness limits; basic stress × reduction, area and shape factors (u) | — | planned / I |
| `col.timber` | Species and grade, size | Pinned | IS 883: short, intermediate or long by Le/d against K8 = 0.702 √(E/fc) (u) | — | planned / I |

**Design and resize.**
- A circle grows its diameter in 25 mm steps; L and T legs grow by 25 mm in the governing leg.
- Fixed parameters are only checked, never grown.
- `MAX_COL` becomes a per-shape registry limit.

### 6.3 Beams (`beam.*`)

**Four independent picks:** material, section, ends and role. Continuity, cantilever and overhang are classified from geometry and releases.

| Aspect | User sets | Model | Checks (clauses) | Detailing | Status / phase |
|---|---|---|---|---|---|
| `beam.rc` + `rect` (today) | b, D (auto/fixed) | Rigid frame | Flexure (singly or doubly reinforced), shear (cl 40), torsion (cl 41), span/d 23.2.1, capacity-design shear across continuous lines | IS 13920 seismic beams: b/D 6.1.3; minimum steel 6.2.1(b) and maximum 2.5 % 6.2.2; hinge shear 1.4 Mu/L 6.3.3; stirrups within 2d of the support ≤ d/4, 6 φ, 100 mm 6.3.5, and d/2 at mid-span 6.3.5.2 | designed (exists) |
| Ends: **simply supported** | `ends: pinned, pinned` | Rust `Releases` (My, Mz at both ends; torsion released at one end to avoid a mechanism) | Sagging flexure and shear; span/d basic 20 (23.2.1) | Bottom bars into the supports; nominal top steel at the ends | designed / F |
| Ends: **fixed** | `ends: auto` (default) | Rigid | As rect | — | designed (exists) |
| Ends: **cantilever** | One end `free` (no support) | Free node | Hogging flexure; span/d basic 7 (23.2.1); top bars anchored into the back-span; IS 1893 vertical acceleration on projections 7.12.2 (u) | Back-span anchorage ≥ Ld | designed / F |
| **Overhanging** | Geometry (the beam runs past its last support) | Classified | Pattern live load on the overhang and back-span; uplift at the far support | — | designed / F |
| **Continuous** | Geometry (beam lines exist today, `Beam.line`) | Classified. **Pattern loading** (22.4.1(a)): dead load on all spans plus live load on adjacent pairs, and on alternate spans. All spans loaded if live load ≤ 0.75 × dead load (22.4.1(b)). Table 12/13 coefficients allowed with ≥ 3 spans within 15 % and uniform load (22.5.1); redistribution ≤ 30 % (37.1.1) | Envelope of patterns; span/d basic 26 (23.2.1) | — | designed / F |
| Section **T / L flanged** | `flange: auto` (T inside, L at the edge, where a monolithic slab exists), or `none` | Section from polygon with effective flange; stiffness reported both with and without the flange; the cracked-section factor stays | Effective flange (23.1.2): T bf = l0/6 + bw + 6 Df; L bf = l0/12 + bw + 3 Df; isolated forms l0/(l0/b + 4); capped by half the clear distance to adjacent beams. Flanged in sagging, rectangular in hogging (Annex G). Span/d web-to-flange factor (Fig 6) (u) | Transverse slab steel over the beam ≥ 60 % of the slab's main steel (23.1.1(b)) | designed / F |
| Role **plinth / ground** | `role: plinth` | Plinth level today | Wall loads, with or without soil support; exposure class sets the cover; footing ties (IS 1893 7.12.1 (u)) | — | designed (exists); role presets / F |
| Role **lintel** | Opening, bearing length, sunshade (chajja) projection | **Not a frame member**: simply supported over the opening; load is the 60° masonry triangle (SP 20 practice (u)) plus slab load if within the triangle | Flexure, shear; torsion when a chajja is attached (cl 41) | IS 4326 lintel band in seismic zones (u) | designed / F |
| Role **ring / tie** | Level, band size | Ties masonry; intermediate ties shorten the column effective length (Annex E) | Nominal; IS 4326:2013 seismic bands (u) | — | checked / F |
| Role **spandrel** | `role: spandrel` (auto on the perimeter) | L-section; cracked GJ in the frame (practice) | Torsion: Ve = Vu + 1.6 Tu/b (41.3.1); Me = Mu + Tu(1 + D/b)/1.7 (41.4.2) | Closed stirrups (26.5.1.7) | designed / F |
| `beam.steel` (I/H, channel, box) | IS 808 section, grade, restraint points | Steel E and G, releases at simple connections | IS 800: 8.2.1.2 restrained bending; 8.2.2 lateral-torsional buckling (effective lengths 8.3.1, 8.3.3); 8.4 shear incl. 8.4.2 web buckling; 9.2.2 high shear; deflection Table 6 (u) | Connections (later) | checked / I |
| `beam.psc` (post-tensioned) | Tendon profile, force, stage | Equivalent loads from the profile; transfer and service stages; secondary moments | IS 1343:2012 stress limits (classes 1–3), losses, ultimate flexure, shear Vco/Vcr, end-block bursting, camber (u) | — | planned / I |
| `beam.composite` | Steel section plus slab, studs | Construction then composite stage; long-term modular ratio | IS 11384:2022 (u): shear connectors, partial connection | — | planned / I |
| `beam.timber` | Species and grade, size | Pinned | IS 883 (u) | — | planned / I |
| RC box or channel beam | — | — | Bridge-type, niche | — | flagged |

**Beam–column joints.** IS 13920 joint shear (9.1.1: 1.5 √fck Aej for an interior joint, confined by beams on four faces) is listed in today's limitations as not checked. It is added in phase F, because flanged beams and pattern loading change the joint demand.

### 6.4 Slabs (`slab.*`)

| Type | User sets | Model | Checks (clauses) | Detailing | Status / phase |
|---|---|---|---|---|---|
| `slab.auto` (today) | t (auto/fixed) | Panel loads to beams (24.5) | ly/lx > 2: one-way (D-1.11); otherwise two-way Annex D Table 26 (nine restrained-edge cases, middle strip ¾ and edge strips ⅛ each, D-1.2), Table 27 for simply supported; unequal adjacent panels 24.4.1 | Corner torsion steel: ¾ of span steel in four layers over lx/5 at corners with two discontinuous edges, half that with one, none with none (D-1.8 to D-1.10). Minimum steel 26.5.2.1 | designed (exists) |
| `slab.one_way` | Force one-way (e.g. a corridor), support edges | 1 m strip; continuous slabs as continuous beams (24.2), with pattern loading as for beams | Shear by Table 19 with the slab k factor (40.2.1.1); span/d 23.2.1 | Main and distribution steel 0.12 % (Fe 415/500); spacing ≤ 3d / 300 mm main and 5d / 450 mm distribution 26.3.3 (u) | designed (exists); continuity / F |
| `slab.two_way` | Force two-way, override the edge conditions | Annex D | As auto | As auto | designed (exists) |
| `slab.cantilever` (today) | Projection, parapet | Back-span balance | Span/d 7; back-span anchorage and overturning (u); IS 1893 7.12.2 (u) | — | designed (exists) |
| `slab.sunken` (modifier) | Sunk depth, fill density 18–20 kN/m³ | Stepped level; step continuity | Fill dead load (today); crack width 35.3.2 (u); IS 3370 if water-retaining (u) | Step bars | designed / F (geometry) |
| `slab.flat_plate` / `slab.flat_slab` (drops, column heads) | Drop size and depth; column-head diameter; edge beams yes/no; openings | **Direct design** if 31.4.1 holds: ≥ 3 continuous spans each way; long/short ≤ 2; column offset ≤ 10 %; successive spans within ⅓; live load ≤ 3 × dead load. Otherwise the **equivalent frame** (31.5, with pattern loading 31.5.2). A PyNite plate model (DKMQ) as a later cross-check | Mo = W ln/8 with ln ≥ 0.65 l1 (31.4.2.2); interior 0.65 negative / 0.35 positive (31.4.3.2); end spans 31.4.3.3; column and middle strips 31.4.4/31.5.5; moment transfer to columns 31.3.3. **Punching** 31.6: perimeter at d/2 (31.6.1, free edges and openings); unbalanced moment 31.6.2.2; τv ≤ ks 0.25 √fck, ks = 0.5 + βc ≤ 1 (31.6.3.1); shear reinforcement up to 1.5 τc with concrete taking 0.5 τc (31.6.3.2). Thickness ≥ 125 mm (31.2.1); span/d × 0.9 without drops | Drop ≥ ⅓ of the panel length each way (31.2.2); column head inside the 90° cone (31.2.3); bar spacing ≤ 2t (31.7.1); effective drop thickness for steel 31.7.2; minimum bar lengths (31.7.3, Fig 16) | designed / G |
| Flat slab, **seismic** | — | IS 1893: a flat slab is not part of the lateral system without walls. The building needs shear walls taking all lateral load (R = 3) and the slab is checked for deformation compatibility. Amendment 2 adds punching-avoidance and drift requirements (u) | — | — | flagged until shear walls exist (outside this plan) |
| `slab.ribbed` (one-way joist) | Rib width, spacing, depth, topping, blocks | T-rib strip (30.2) | Shear on the rib, which may include block walls (30.3); deflection (30.4) | Rib ≥ 65 mm wide, ≤ 1.5 m centres, depth ≤ 4 × width (30.5); ≥ 50 % of bottom bars continuous (30.7(a)); blocks ≥ 14 N/mm² (30.6); topping ≥ 50 mm or 1/10 of the clear rib spacing (BS 8110 practice (u)) | designed / G5 |
| `slab.waffle` | Rib grid both ways, solid heads | Grillage of T-ribs on the frame, or an orthotropic plate in PyNite | As ribbed, plus punching at the solid heads 31.6 | As ribbed, both ways | designed / G5 (waffle on beams; on columns as `slab.waffle_flat`) |
| `slab.voided` (bubble deck) | Void former, vendor data | Reduced self-weight and stiffness | 30.1 voided slabs; vendor shear reduction (u) | — | checked / I |
| `slab.hollow_core` / `slab.precast` | Unit from a vendor table | Simply supported units; topping as diaphragm | Vendor capacity tables; bearing length; IS 15916 stage design (u) | — | checked / I |
| `slab.composite_deck` | Deck profile, topping | Construction then composite stage | IS 11384:2022: m–k or partial connection (u) | — | planned / I |
| `slab.pt` | Tendons | Load balancing | IS 1343: stress limits, losses, punching with precompression (u) | — | planned / I |

### 6.5 The polygon section kernel (the one big engine piece)

Circular, L and T columns, flanged beams and, later, composite sections all need IS 456 strain compatibility on **any polygon with bars**. Today's Rust `interaction_curve` is a rectangular strip method.

**Method.**
- **Marin closed-form integration** of the parabola–rectangle stress block over a polygon, at any neutral-axis angle.
- The **six-field pivot strain** definition. Field 6 is exactly IS 456 cl 39.1(b): εcu = 0.0035 − 0.75 εmin, pivoting at 3D/7.
- Steel by the IS 456 Fig 23A multilinear curve.

`fib-international/structuralcodes` (Apache-2.0) implements both, and is the model to port.

**Why not concreteproperties.** It is MIT and good, but it always fixes εcu at the extreme fibre, so it overestimates capacity near pure compression. It also runs in pure Python with a fresh mesh per section, which is too slow for whole-building loops. It serves as a **test oracle** only.

**Rust API** (`p2s-codes::section`):

```rust
pub struct Polygon { pub outer: Vec<[f64; 2]>, pub holes: Vec<Vec<[f64; 2]>> }
pub struct Bar { pub x: f64, pub y: f64, pub area: f64 }
pub struct RcSection { pub concrete: Polygon, pub bars: Vec<Bar>, pub fck: f64, pub fy: f64 }
impl RcSection {
    pub fn capacity(&self, n: f64, angle: f64) -> (f64, f64);            // (Mx, My) at axial n, NA angle
    pub fn surface(&self, n_steps: usize, a_steps: usize) -> Surface;    // N–Mx–My mesh
    pub fn utilisation(&self, pu: f64, mux: f64, muy: f64) -> f64;       // radial distance on the load contour
    pub fn puz(&self) -> f64;                                            // 39.6 / 39.3 cap
}
```

**Validation:** against `structuralcodes`, `concreteproperties` (with the cap) and SP 16 chart points for rectangles and circles. Today's rectangular results must be reproduced within 0.5 %. **Effort:** 2–3 weeks, the first job in phase E.

**Section properties for analysis** (A, I, J, principal angle and shear centre) come from `sectionproperties` (MIT), called from Python as a cached pre-processor. It does not need porting.

---

## 7. The plan editor: what to build on

### 7.1 What the survey found

Checked with `gh api`, the npm registry and source reads on 10 Dec 2026.

| Repo | Licence | ★ | Last code | Stack | What it is | Verdict |
|---|---|---|---|---|---|---|
| **pascalorg/editor** (Pascal Editor; npm `@pascal-app/core`, `viewer`, `editor` 1.1.6) | MIT | 26,125 | 10 Dec 2026 (created Oct 2025) | React 19; **three ^0.187**; R3F 9, drei 10; zustand 5 + zundo; zod 4; polygon-clipping; WebGPU renderer; editor package needs Next ≥15, Radix and Tailwind | Full web architecture editor with sites, buildings, levels, walls with mitred and T joins, doors, windows, zones (rooms re-derived in the same commit as the wall edit), slabs, roofs, **structural grids, columns and beams**, CSG openings and about 1,670 test files. Strongly residential and finishes-oriented (skirting and crown profiles, downspouts, roofs). Walls do not share nodes; a junction kernel joins coincident ends | **Best ideas, best licence, matching versions.** Too heavy to embed whole. Spike its core kernel (7.3) |
| laurent512/**opencalque** | MIT | 178 | Dec 2026 (created Oct 2026) | React 19, three 0.187, Vite 7; dependency-free core | 2D-first plan editor. JSON node schema: `wall{a, b, justify, bulge, ends: miter/butt/through/free, material}`. Rooms stored as a **seed point** and re-derived. Gridlines with bubbles, DXF import, JSON-op edits, 139 tests. No storey model found. Not on npm | Ideas: seed rooms, end conditions, op-based edits |
| laanlabs/openPlan3D | MIT | 388 | Dec 2026 | SvelteKit, Svelte 5, three 0.182 | `Floor{level, elevation, slabThickness, walls, rooms, doors, windows, columns, stairs}`; 437 tests | Ideas only (Svelte) |
| cvdlab/react-planner (the brief's `chrvadala/react-planner` is a dead 2017 fork) | MIT | 1,492 | **Nov 2019** (v2.0.6) | React 16, Redux, Immutable 3, three **0.94**, no tests | True shared-vertex graph: `Vertex{x, y, lines[], areas[]}`, `Line{vertices[2], holes[]}`, `Hole{line, offset 0..1}`. Areas from `graph-inner-cycles`. Undo by Immutable diffs. ThreeBSP CSG; no mitred corners. The most active fork, archef2000 (TS, React 18, three 0.179), has 1★ | Reference only: needs a rewrite for React 19 / three 0.187. Its room detection idea is useful |
| furnishup/blueprint3d | MIT | 2,011 | **Jul 2016** | Old namespace TS, jQuery, three 0.69 | `Corner`, `Wall{start, end, thickness, height}`, half-edge faces, `findRooms`. Single level, no undo. Forks: blueprint-js (pixi + three 0.148, curved walls) and blueprint3d-modern (three 0.181) | Reference only (half-edge wall faces) |
| archilogic-com/floor-plan-engine | — | — | — | — | **Not public** (404). `@archilogic/floor-plan-sdk` is proprietary. The archived `3dio-js` is MIT. The *Space Graph* docs describe walls as graph edges and spaces as faces | Concept only |
| Sweet Home 3D / SweetHome3DJS | **GPL-2.0+** | — | 7.5.2, Aug 2024 | Java; JS made by JSweet; own WebGL | Richest feature set. `Home.xml` has `level`, `wall{wallAtStart, wallAtEnd, …}` (linked neighbours, not a graph), `room` polygons drawn separately, and `doorOrWindow` as furniture that cuts walls | **Do not embed** (GPL). Maybe write our own `.sh3d` importer later from the published format |
| irongollem/wallgraph | **AGPL-3.0** + CLA | 4 | 2026 | TS, zero dependencies | Clean integer-mm graph: `PlanNode`, `Wall{a, b, thickness, openings[{t mm from a, width}], loadBearing}` | Ideas only; **AGPL, do not embed** |
| egmalt/house-planner, mehanix/arcada, ekymo/homeRoughEditor, truedraft-cad | MIT, Apache, MIT, **AGPL** | 397–443 | various | various | Small, demo-grade or AGPL | No |

**The brief's two suggestions are both stale.** react-planner's last release was in 2019 on React 16 and three 0.94; blueprint3d's last commit was in 2016. Neither can run beside React 19 and three 0.187 without a rewrite. "open-planner" is not a floor planner: the nearest name is an LGPL construction-scheduling tool.

### 7.2 Decision: our own editor, inside the CAD shell we already have

We build the editor as the **Draft** mode of the viewer, on our own `PlanGraph` (section 4.1). We do not embed a third-party editor.

**Why:**
1. **We already have most of it.** The viewer's model space has pan and zoom, crosshair, object snap, grid, UCS, command line, ribbon, properties palette, undo-friendly React state and a three.js 3D view. A third-party editor would bring a second shell.
2. **Different priorities.** Pascal and the others are interior and residential tools (finishes, furniture, roofs). We need load-bearing flags, occupancies tied to IS 875 loads, levels tied to sheets, structural zones, and an exact hand-off to the engine's `Plan`.
3. **Stack mismatch.** Pascal's viewer is R3F with WebGPU and global zustand stores (one scene per page), and its editor needs Next, Radix and Tailwind. Our viewer is plain three with WebGL and no UI library.
4. **The hard part is small and well understood:** the wall-graph kernel (splitting, joining, mitres, faces), about 1,500–2,500 lines of TypeScript with tests. Several MIT projects show how to do it.

**What we borrow (ideas and formats, not code, unless the library is MIT and used as a dependency):**

| Idea | From |
|---|---|
| Walls as edges between shared nodes; rooms as faces; inner-cycle detection | react-planner (`graph-inner-cycles`), Archilogic Space Graph, blueprint3d `findRooms` |
| Rooms keep identity through a **seed point**, re-derived every commit | OpenCalque; Pascal (`seed`, `autoFromWalls`) |
| Derived data (room polygons, joins, faces) recomputed **in the same commit** as the edit | Pascal `space-detection` and `wall-frame` docs |
| Wall `justify` (centre/left/right) and end conditions (mitre, butt, through, free) | OpenCalque, Pascal |
| Opening position as **absolute distance from node a**, not a 0–1 fraction, so lengthening a wall does not move doors | wallgraph (idea only) |
| Height `null` means it follows the storey | Pascal |
| Flat id-keyed maps, a schema version, migrations, JSON-patch style edit operations | Pascal (zod + migrations), OpenCalque (ops) |
| Level `{elevation, height, slab thickness}` | Sweet Home 3D, openPlan3D, Pascal |

### 7.3 Spike first: reuse Pascal's geometry kernel? (3 days, time-boxed)

`@pascal-app/core` is MIT and peer-compatible with React 19 and three 0.187. It contains exactly the kernel we would otherwise write: wall joins, opening placement and space detection, all tested.

**Spike question:** can its pure geometry functions be called **headless**, without its zustand store, R3F or its asset CDN, on our `PlanGraph` data?

- **If yes:** depend on `@pascal-app/core` (pinned) for wall-join and space-detection geometry only. Wrap it behind our own `plan-kernel.ts` interface, so a later version bump or a swap-out touches one file.
- **If no** (it is coupled to the store or R3F): write our own kernel. Allow 2 weeks with tests, using the ideas in 7.2.

Either way, write a **Pascal scene importer** later: walls, doors, windows, levels and zones into `PlanGraph`. People who sketched in Pascal Editor's free web app can then bring the plan across.

**Spike result (10 Dec 2026): write our own kernel.** `@pascal-app/core` 1.1.6 was unpacked and its geometry run headless in Node on our `PlanGraph` data (the three sample sheets, a real DXF and generated grids):

| | Wall joins (`./wall`: `calculateLevelMiters`, `getWallPlanFootprint`) | Room detection (`lib/room-graph`: `detectRoomFaces`) |
|---|---|---|
| Headless | Yes: 8 modules, needs only `polygon-clipping` | Yes: 5 modules, needs only `polygon-clipping` |
| Reachable from the package | Yes, the `./wall` export | **No**: not in the package's `exports`. Only the root entry reaches it, and that loads 266 modules including the zustand scene store |
| Speed (Node, M-series) | 5 ms for 480 walls, 8 ms for 1,012 | **76 ms for 480 walls** (budget: 10 ms for 500), 255 ms for 1,012 |
| Correct on our sheets | No bad footprints | Every room name on the typical and terrace sheets lands in a face |

The package is 16 MB unpacked and declares `@react-three/fiber` and `@react-three/drei` as peers, which npm installs and the viewer does not use. Taking 16 MB and two unused peers for the wall-join code alone is not worth it, and room detection misses the budget by about 8×. So the kernel is our own (`viewer/src/draft/kernel/`); Pascal's outputs on the same fixtures served as a cross-check while it was written.

### 7.4 Editor architecture (viewer side)

```
viewer/src/draft/
  model.ts          PlanGraph types (generated from the JSON Schema) and helpers
  kernel/           pure functions, no React; unit tested with Vitest
    graph.ts        add/move/delete node, split wall at point, merge collinear walls
    joins.ts        wall outline polygons with mitre, T and X joins (half-edge faces)
    faces.ts        planar face detection, so rooms are found from walls
    openings.ts     place, clamp, collision and nearest-jamb distance
    snap.ts         endpoint, midpoint, intersection, perpendicular, nearest, face; ortho and polar
    validate.ts     open ends, overlaps, short walls, skew, unnamed rooms, …
    toEngine.ts     PlanGraph to the engine's Plan JSON (walls, openings, labels, zones)
  store.ts          document plus an undo/redo stack of patches (immer, MIT, about 5 kB), selection, active tool
  tools/            one file per tool: WallTool, DoorTool, RoomTool, ZoneTool, MoveTool, TrimTool, …
                    shared interface {onPointerDown, onPointerMove, onKey, onCommandArg, preview()}
  render2d/         SVG layers: wall fills (from joins), hatches, door swings, window marks, rooms, dims, previews
  render3d/         wall extrusion with opening pieces, slabs from faces, through the existing three scene
```

**Supporting libraries:** only small permissive ones, each optional.
- `immer` (MIT), for patches that give undo and redo.
- `polygon-clipping` (MIT, which Pascal also uses), for wall-outline unions if mitred joins are not enough.
- three's built-in earcut (`ShapeUtils`), for triangulating slabs.
- `three-mesh-bvh` (MIT) is **not needed** at our scale: hundreds to low thousands of meshes, picked in screen space today.

**Tool and command parity.** Every ribbon button runs a command (`WALL`, `DOOR`, …). Every command can be typed and every tool accepts typed coordinates. This is the pattern the command line (`cad/commands.ts`) already uses.

**Reusing today's PlanView.** Its pan, zoom, grid, crosshair and snap overlay become a shared `ModelSpace` component. The Results plan, the Frame plan and the Draft plan are three layer stacks on the same viewport, so zoom and snap behave identically in all three.

---

## 8. User interface

The viewer keeps its CAD shell (title bar, ribbon, levels and layers palette, properties palette, model space, command line and status bar). It gains **three workspace modes**, chosen by a segmented control in the title bar and by the `MODE`-style commands `DRAFT`, `FRAME` and `RESULTS`.

| Mode | What you edit | Ribbon tabs | Model space shows |
|---|---|---|---|
| **Draft** | Architecture: walls, openings, rooms, zones, levels, grids, dimensions, underlays | Draw · Modify · Levels · Underlay · View | Plan graph with wall fills, door swings, window marks, room names and areas; 3D tab shows walls with openings cut |
| **Frame** | Structure: columns, beams, slabs, footings, piles, types and parameters | Structure · Types · Check · View | Structural plan (today's plan view) with true shapes and type symbols; 3D from `geometry3d` |
| **Results** | Nothing (read-only) | Home · View · Analyse · Design (today's tabs) | Today's viewer |

A project opened from a finished job starts in Results. **Edit** switches to Frame or Draft and makes a new revision.

### 8.1 Picking member types

**Where the user picks.** There are four routes:
1. **Properties palette, one member.**
   - The palette gets a *Type* field, a grouped dropdown built from `/api/catalog`.
   - Each entry shows a status badge: *Designed*, *Checked only*, *Flagged* or *Planned*. A disabled option shows its reason on hover, e.g. "Helical ties need a circular column".
   - A *Parameters* form follows. Each parameter has an **Auto** toggle, a value with its unit, its limits and a clause tooltip.
2. **Properties palette, many members.**
   - Window or crossing selection, or a filtered selection, e.g. `SELECT columns edge`, `SELECT footings level Foundation` or `SELECT beams role plinth`.
   - Fields where the members differ show *varies*. Setting a field sets it for all selected members.
3. **Project defaults.** Types tab → **Defaults** opens one dialog with the default type and parameters per family. Examples: footing `auto`, column `col.rc.tied`, beam flange `auto`, minimum footing depth, sloped-footing edge depth.
4. **Command line.**
   - `TYPE C4 col.rc.helical`
   - `TYPE footings auto`
   - `SET F4 Bx 2.4`
   - `SET F4 Bx auto`
   - `SHAPE C7 circle 0.45`
   - `ENDS B12 pinned free`

   Tab completion uses the same catalog.

**What the user sees change.**
- **Plan symbols per type:**
  - pad: square;
  - sloped: lines from the corners to the pedestal;
  - stepped: nested rectangles;
  - combined: one outline around several columns;
  - strap: hatched strap beam between pads;
  - strip: band along the wall;
  - raft: outline with thickness, plus beams if any;
  - pile cap: cap outline with pile circles.
- **Columns** are drawn true to shape: circle, L, T, steel I.
- **Beams** are styled by role: plinth dashed, lintel thin, spandrel heavy. A pinned end gets a small circle and a cantilever free end gets a tick.
- **Slabs** are patterned by type: flat slab with drop panels and column heads, ribbed with rib lines, waffle with a grid.
- **3D** is drawn from `geometry3d`, so a sloped footing is a frustum, piles are cylinders, and so on.
- **Colour by type** joins the existing *by utilisation* and *by status* colour modes in the plan and 3D views.
- **Schedules** are grouped by type: footing schedule sections for pads, combined, raft and piles.

**Before running.** **Check model** runs the compatibility rules (5.3) and geometry checks without designing. Problems go to the Notes view and the status-bar chips, which already exist for failures. `NEXT` walks through them.

### 8.2 Drafting a plan from scratch

**Start.** The choices are:
- **Blank:** set the plot size and the levels first.
- **Template:** 1BHK, 2BHK or 3BHK flat, a G+4 block (today's sample) or a commercial bay grid.
- **Import DXF:** read it as walls (today's reader), as an underlay to trace over, or both.
- **Image or PDF underlay:** calibrate the scale by clicking two points and typing the true distance.

**Draw tools** (Draw tab, with command aliases):

| Tool | Command | Behaviour |
|---|---|---|
| Wall | `WALL` / `W` | Click to chain segments. Type a length (*direct distance entry*) or `@4.2<90`. Thickness presets 115, 150, 230 and 300 mm (`T` cycles); justification centre, left or right (`J` cycles). Ends auto-join: T, L, X and mitred corners. |
| Rectangle room | `ROOMRECT` | Two corners give four walls and a named room |
| Door / window / opening | `DOOR`, `WINDOW`, `OPEN` | Hover a wall to preview with the distance to the nearest jamb or corner; click to place. `Tab` flips the hinge and swing; type an offset. Width, sill and head come from the style (D1 0.9×2.1, W1 1.2×1.2 at sill 0.9, …). |
| Room | `ROOM` | Click inside a closed area to name it and pick its occupancy (this sets the imposed load); the area shows live |
| Zone | `ZONE balcony` | Polygon or rectangle for balcony, stair, lift, parking, shaft, void, sunken, plot or tank |
| Grid | `GRID` | Structural grid lines with bubbles; optional, since the engine makes grids from columns |
| Dimension | `DIM` | Aligned dimensions that update with the walls |
| Level | `LEVEL+` | New level with height; link it to a sheet, or copy a sheet (e.g. stilt made from typical, then delete walls) |

**Modify tools:** Move, Copy, Rotate, Mirror, Offset, Trim, Extend, Split, Join, Delete, Stretch (drag a node: connected walls follow) and Match properties. Selection works as in CAD: left-to-right window, right-to-left crossing, and Shift to add or remove.

**Drafting aids:**
- Ortho (F8) and polar tracking.
- Object snaps: endpoint, midpoint, intersection, perpendicular, nearest, wall face and wall centre-line.
- Grid snap (F7 and F3 already exist).
- Live dimensions while drawing.
- Unlimited undo and redo (Ctrl+Z / Ctrl+Y, `UNDO`, `REDO`).

**Live checks** are shown as badges on the drawing:
- open wall ends;
- overlapping or duplicate walls;
- walls under 0.3 m;
- skewed walls (non-structural);
- unnamed rooms;
- openings wider than their wall piece;
- a level with no sheet.

The title bar shows **Ready to frame** when the structure sheet has no blocking issue.

**Live 3D.** The 3D tab extrudes walls to the storey height with openings cut. No CSG is needed: each wall is split into solid pieces between openings, plus sill and head pieces. Slabs follow room and zone outlines, and a sunken zone drops its slab by `sunk`.

### 8.3 From draft to design

1. **Frame** (`AUTOFRAME`) runs `scheme.generate()` on the structure sheet and returns columns, beams, slabs and footings as a `StructureDoc` (with `source: auto`) in about a second, with no design.
2. The user moves, adds or deletes members and sets types. Each edited member gets `locked: true`.
3. **Design** (`DESIGN`) posts the project revision. The job runs as today, and the viewer switches to Results when it finishes.
4. When the architecture changes after framing, the Frame tab shows **Architecture changed since framing: Regenerate (keeps locked members) / Keep**.

---

## 9. Import, export and interoperability

Checked on 10 Dec 2026 against the GitHub API, npm, PyPI and source.

### 9.1 DXF in

**Engine.** Keep **ezdxf** (MIT, 1.4.5, already a dependency).
- Switch `ezdxf.readfile` to `ezdxf.recover.readfile` and run the auditor: architects' files are often damaged, and today they fail outright.
- **Do not** install `ezdxf[draw]`. It pulls in PyMuPDF (**AGPL-3.0**) and PySide6 (LGPL). Use plain `ezdxf`, plus matplotlib where needed (already a dev dependency).

**Browser underlay (tracing).** Parse on the server once with ezdxf's drawing frontend and `CustomJSONBackend` (verified present in 1.4.5). It emits path geometry tagged with `layer` and `color`, with blocks, MTEXT, dimensions and hatches already flattened. The viewer draws it as a locked SVG layer that can be toggled per layer.
- **Why:** one parser and one units pipeline, shared with the wall reader, all MIT, and no new browser dependency.
- **Optional instant preview** before upload: npm `dxf` (MIT, 5.3.1) `toPolylines()`.

**Avoid in the bundle:**
- `three-dxf` (MIT itself, but it depends on `@dxfom/mtext`, **GPL-3.0**, verified);
- `dxf-json` / `@dxfom/*` (GPL-3.0);
- `libredwg-web` (GPL-3.0);
- `@mlightcad/*` viewers, whose peer dependency is three ^0.186 and does not accept our 0.187.

### 9.2 DWG in

There is no free, permissive in-browser DWG reader. Convert DWG to DXF **on the server**, then use the DXF path above.

| Option | Licence | Notes |
|---|---|---|
| **ACadSharp** (.NET, DWG R14–2018 read and write) | MIT | First choice. Run it as a small sidecar service or CLI |
| LibreDWG `dwg2dxf` / LibreCAD CLI | GPL-3.0 / GPL-2.0 | Acceptable only as a separate process in pure SaaS. **Not** for an on-premises or desktop build we distribute |
| ODA File Converter (via `ezdxf.addons.odafc`) | Proprietary freeware | Whether its EULA allows SaaS use is unverified: check before use |
| mlightcad proprietary parser | Commercial: $3,000 perpetual plus $1,500/yr | The only realistic in-browser DWG route for closed source |

**Desktop note.** The requirements doc plans a Windows desktop build. That build *distributes* binaries, so only the ACadSharp route works there.

### 9.3 DXF out

- **Structural drawings: stay in Python with ezdxf**, as today (`outputs/drawings.py` writes R2010 with S-* layers, hatches and dimensions). Add:
  - per-type symbols and sections (footing plans and sections, circular and L/T column sections, flat-slab drop panels);
  - DIMSTYLE;
  - bar-mark blocks;
  - paper-space layouts with title blocks.
- **Architecture export** (`plan.dxf`) from a `PlanGraph`, also with ezdxf on the server. Walls as two face polylines with hatch; doors and windows as blocks on `A-DOOR`/`A-GLAZ`; room names on `A-ANNO-ROOM`. These are the layers our reader expects, so the round trip DXF → edit → DXF → engine works.
- In the browser, use `@tarikjabiri/dxf` (MIT, 2.10.1, verified) only if an offline "export current sketch" is needed.

### 9.4 IFC out (and in, later)

**Export with IfcOpenShell in Python** (LGPL-3.0-or-later, 0.9.0). Running it server-side, or as a dynamically imported Python package, puts no obligation on our code. Do not bundle it as WASM in the browser.
- Its `ifcopenshell.api` covers the spatial tree, types, profile and layer materials, psets, grids and the **structural analysis domain**.
- `ifcopenshell.validate` and `ifctester` (IDS) check the file in CI.
- The alternative, web-ifc's write API, means building every STEP entity by hand.

**Schema.** IFC4 ADD2 TC1 by default (widest import support), with IFC4X3_ADD2 as an option. Note that the `*StandardCase` classes are gone in 4.3, so use the plain classes.

**Mapping** (enum values from IfcOpenShell's generated schema headers):

| Our member | IFC |
|---|---|
| Storeys | `IfcProject → IfcSite → IfcBuilding → IfcBuildingStorey` (foundation storey at negative elevation) |
| Grids | `IfcGrid` with `IfcGridAxis` (AxisTag = 1, 2…, A, B…) |
| Column: RC rect, circle, L or T | `IfcColumn` COLUMN; `IfcColumnType` with `IfcMaterialProfileSet` (rectangle, circle or arbitrary closed profile); SweptSolid body plus Axis |
| Beam / lintel / spandrel | `IfcBeam` BEAM / LINTEL / SPANDREL; T and L beams as `T_BEAM` or with the flange in the profile |
| Plinth or tie beam | `IfcBeam` USERDEFINED, ObjectType `PLINTH_BEAM`. A grade beam between pile caps is `IfcFooting` FOOTING_BEAM |
| Slab (floor / roof / landing) | `IfcSlab` FLOOR / ROOF / LANDING with a material layer set; shafts as `IfcOpeningElement` |
| Hollow-core plank | `IfcBeam` HOLLOWCORE, or `IfcSlab` USERDEFINED |
| Isolated pad, sloped or stepped | `IfcFooting` PAD_FOOTING, with the shape in geometry and ObjectType `SLOPED`/`STEPPED` |
| Combined footing | `IfcFooting` PAD_FOOTING for 2 columns, STRIP_FOOTING for 3 or more in a line |
| Strip / wall footing | `IfcFooting` STRIP_FOOTING |
| Strap footing | 2 × PAD_FOOTING, plus the strap as `IfcFooting` FOOTING_BEAM |
| Raft | `IfcSlab` BASESLAB (the spec's mat foundation) |
| Pile cap | `IfcFooting` PILE_CAP |
| Pile | `IfcPile` BORED or DRIVEN; IFC4 ConstructionType CAST_IN_PLACE or PRECAST_CONCRETE (deprecated in 4.3). Under-reamed: BORED with ObjectType `UNDER_REAMED` |
| Rebar | `IfcReinforcingBar` MAIN or LIGATURE; `IfcReinforcingBarType` with NominalDiameter, BarSurface TEXTURED and BendingShapeCode (IS 2502 code); `IfcSweptDiskSolid` geometry |
| Grades and covers | `Pset_ConcreteElementGeneral`: StrengthClass `M25`, ReinforcementStrengthClass `Fe500`, ConcreteCover… |
| Analysis model | `IfcStructuralAnalysisModel` LOADING_3D; `IfcStructuralCurveMember` RIGID_JOINED_MEMBER (or PIN_JOINED_MEMBER where released); `IfcStructuralSurfaceMember` SHELL for slabs; supports as `IfcStructuralPointConnection` with `IfcBoundaryNodeCondition`; load groups DL/LL/EQ/WL; linked to physical members by `structural.assign_product` |

**IFC in (later).** Reading an architect's IFC (walls, openings, spaces, storeys) into `PlanGraph` is the IFC counterpart of the DXF reader, and also uses IfcOpenShell on the server. Viewing an IFC in the browser would use ThatOpen `@thatopen/components` (MIT) with `web-ifc` (MPL-2.0). Their peer `three >=0.182` accepts 0.187. That is a later, optional add-on.

### 9.5 Other formats

| Format | Route | When |
|---|---|---|
| PDF drawings | ezdxf drawing add-on with the **matplotlib** backend (not PyMuPDF) | Phase H |
| Pascal Editor scene JSON | Our importer, mapping walls, doors, windows, levels and zones to `PlanGraph` | After the editor MVP |
| Sweet Home 3D `.sh3d` | Our own importer from the published `Home.xml` format; no GPL code used | Optional, on demand |
| ETABS / STAAD text model | Writer for engineers who want to re-check in their own tool | Later; outside this plan |

---

## 10. API and storage

Today the server has jobs only: `jobs/{id}/input` and `jobs/{id}/out`. Editing needs **projects** with revisions. Jobs become design runs of one revision.

| Method and path | Purpose |
|---|---|
| `GET  /api/catalog` | Member types, parameters, rules and occupancies (section 5) |
| `POST /api/projects` | Create from blank, template or `project@2` JSON → `{id, revision}` |
| `GET  /api/projects/{id}` | Latest revision (`?rev=` for an older one) |
| `PUT  /api/projects/{id}` | Save. The body has `base_revision`; a stale base returns 409 with the current revision, so two tabs cannot overwrite each other |
| `GET  /api/projects/{id}/revisions` | Revision list: number, time, message, and whether it was designed |
| `POST /api/projects/{id}/import/dxf` | Upload DXF. Returns a `PlanGraph` from the existing reader (walls, openings, rooms, zones and warnings) **and** underlay geometry: the DXF's lines, arcs and text on chosen layers, simplified to JSON for tracing |
| `POST /api/projects/{id}/frame` | Run `scheme.generate()` only and return a `StructureDoc`. Keeps locked members |
| `POST /api/projects/{id}/check` | Compatibility and geometry checks, without design |
| `POST /api/projects/{id}/design` | Start a design job for a revision. Returns a `job` id; poll `GET /api/jobs/{id}` as today |
| `GET  /api/projects/{id}/export/{fmt}` | `fmt` is `project.json`, `plan.dxf` (architecture), `structure.dxf` (today's sheets), `ifc`, `results.json` or `report.html` |

**Storage.** Projects are stored as files, as now: `projects/{id}/rev-0012.json`, plus `head` and a `jobs/` link per designed revision. This is enough for the local app and the single-user desktop build. It moves to SQLite or Postgres only with multi-user hosting. Revisions are full snapshots; a typical project is under 200 kB. Undo inside a session is client-side and does not create revisions.

**Back-compatibility.**
- `POST /api/run` (DXF plus `project.json` v1) stays. Internally it builds a `project@2` with a `PlanGraph` per sheet from `read_plan()`, so both paths run the same engine code from that point on.
- `load_project()` accepts v1 folders and v2 JSON.
- `plan_from_graph(PlanGraph) -> Plan` is the only new reader the MVP needs (section 4.1).

**Validation.** `project@2` has a JSON Schema in `engine/p2s/schema/project-2.json`. The engine validates with it; a Python dataclass mirror is generated or hand-kept. The viewer uses TypeScript types generated from the same schema, so the editor and engine cannot drift apart.

---

## 11. Verification

Correctness is the product, so every type ships with its own evidence.

**Regression guard.**
- The registry refactor (phase A) must leave every `results@1` field of the sample job unchanged.
- The existing 99 Python and 33 Rust tests stay green.
- A new golden test compares the full `results.json` of `samples/g4-residential` field by field, with tolerance only on floats that the Rust path already rounds.

**Per type, before its status moves from *planned* to *designed*:**
1. **Hand-calculation cases.** Two to four of our own worked examples per type: a simple case, a governing-edge case and a failing case. Each is computed independently in a spreadsheet kept in `engine/tests/benchmarks/<type>/` (inputs, expected outputs, clause by clause). Published textbook examples may be used to *check* our numbers; they are cited by book and example number and not copied into the repo. `structural_engineering_lib` (MIT, IS 456/13920, one author, about a year old) is a useful second opinion on test vectors.
2. **Independent oracle** where one exists. The cross-checks in the right-hand column use only permissive libraries (licences in appendix A):

   | Type | Cross-check |
   |---|---|
   | Circular, L and T RC columns | Interaction surface against `structuralcodes` (Apache-2.0) and `concreteproperties` (MIT, capped at Puz) at 5 axial levels and 8 neutral-axis angles; SP 16 chart points for rectangles and circles |
   | Steel sections | Section properties against `sectionproperties`; capacities against IS 800 hand calculations |
   | Releases and springs | Frame results against PyNite (already the solver oracle in `test_frame3d.py`) |
   | Pattern loading | Continuous-beam envelopes against PyNite and hand calculations. `pycba` would fit, but it is **AGPL-3.0**, so it is not used even in tests |
   | Raft, rigid method | Statics: Σ soil reaction = Σ column loads, and the resultant matches within 1e-6 |
   | Raft and flat slab, plate FE (later) | PyNite patch tests; Navier plate solution; mesh convergence; IS 2950 rigid-method results for stiff rafts |

3. **Invariants**, run as property-based tests with hypothesis:
   - interaction curves are convex and symmetric for symmetric shapes;
   - the utilisation of a fixed section falls as capacity rises;
   - a combined footing with its resultant at the centroid gives uniform pressure;
   - footing size never decreases between iterations.

**Editor.**
- Unit tests (Vitest, dev dependency only) for wall-graph operations: split, join, trim, extend, mitre, and room-face detection on 30 fixture plans.
- Round trip: `PlanGraph → Plan` for each template, and `DXF → PlanGraph → Plan` must equal `DXF → Plan` for every sample and test fixture.
- Interaction tests (Playwright, dev dependency only): draw a 2BHK by keyboard, place doors, name rooms, frame, design, and assert the job completes.

**Performance budgets** (M2, Chrome):
- the editor stays at 60 fps panning a 2,000-wall plan;
- room detection takes under 10 ms for 500 walls;
- `frame` takes under 1 s;
- the G+4 design on the Rust path takes under 2 s.

---

## 12. Phases, effort and acceptance

Effort is in engineer-weeks for one developer who knows this codebase, including tests and benchmark cases. There are two tracks that can run in parallel after phase A: the **viewer track** (B, C) and the **engine track** (D, E, F, then G). The engine track starts with **footings**: you asked for them first, and the tier-1 footing types need no new section kernel, while columns and beams wait 2–3 weeks for it.

| Track | Phase | Weeks (two developers) |
|---|---|---|
| shared | A: foundations | 0–3 |
| viewer | B: editor MVP | 3–11 |
| viewer | C: frame mode and type UI | 11–15 |
| engine | D: footings, tier 1 | 3–7½ |
| engine | E: section kernel and columns | 7½–13½ |
| engine | F: beams and slab continuity | 13½–17 |
| engine | G: raft, piles, flat slab, ribbed | 17–30 |
| viewer (after C) | H: interoperability | 15–19 |
| either | I: other materials | on demand |

With two developers, tier 1 (A–F) is done in about **17 weeks (4 months)** and G by about **30 weeks (7 months)**. With one developer, A–F take about 29 weeks (7 months).

### Phase A: Foundations (3 wk, shared)

| Work | Files |
|---|---|
| `project@2` JSON Schema; Python dataclasses; generated TS types | `engine/p2s/schema/project-2.json`, `engine/p2s/project2.py`, `viewer/src/draft/model.ts` |
| `plan_from_graph()` and `graph_from_plan()` (so DXF input becomes an editable graph) | `engine/p2s/ingest/plan_graph.py` |
| `load_project()` accepts a v1 folder or v2 JSON | `engine/p2s/project.py` |
| Type registry; wrap the 4 existing designers unchanged; `/api/catalog` | `engine/p2s/types/`, `engine/p2s/design/*` |
| Additive `results@2` fields (type, type_source, type_reason, shape, params, classification, geometry3d); the viewer reads both versions | `outputs/results_json.py`, `viewer/src/types.ts` |
| `ezdxf.recover.readfile` plus the auditor | `ingest/dxf_plan.py` |
| Rust becomes the default solver; the Python frame stays as a test oracle | `analysis/frame3d.py` |

**Done when:**
- the sample's `results@1` fields are unchanged (golden test);
- a v1 folder and its v2 JSON give identical results;
- `/api/catalog` lists the four existing types with status *designed*.

### Phase B: Editor MVP (8 wk, viewer track)

| Work | Effort |
|---|---|
| Spike: can `@pascal-app/core`'s wall-join and space-detection run headless on our graph? (section 7.3) | 3 d |
| Kernel: graph, joins, faces, openings, snap, validate, toEngine; Vitest suite on 30 fixture plans | 2–3 wk (less if the spike succeeds) |
| `ModelSpace` refactor out of PlanView; Draft mode; Draw and Modify tools; command aliases; properties palette for walls, openings and rooms | 2½ wk |
| Levels and sheets; templates; live 3D extrusion with openings | 1 wk |
| Projects API and storage with revisions; save and open; 409 on a stale save | 1 wk |
| DXF underlay through ezdxf `CustomJSONBackend`; calibrate scale; image underlay | 1 wk |

**Done when:**
- a user draws the sample G+4 (stilt, typical and terrace sheets) from blank, by mouse and keyboard, in under 20 minutes;
- the design run gives the same scheme as the sample DXF within placement tolerance;
- every template designs without a blocking note;
- the round-trip tests pass;
- the performance budgets in section 11 are met.

### Phase C: Frame mode and type UI (4 wk, viewer track)

- `/frame`, `/check` and `/design` per revision.
- Structure editing: add, move and delete columns, beams and slabs; rotate columns; lock; Regenerate keeps locked members.
- Type picker and parameter forms built from the catalog, with auto/fixed per parameter, multi-select *varies*, defaults dialog, and the `TYPE`, `SET`, `SHAPE` and `ENDS` commands.
- Compatibility checks (5.3).
- Plan symbols and colour-by-type.

**Done when:**
- every type in the catalog can be picked and is drawn, including *planned* ones with the right badge;
- fixed parameters survive a design run untouched;
- a locked column survives Regenerate.

**Result (10 Dec 2026), branch `phase-c-frame-mode`.** Engine: `p2s/frame.py` (`frame`, `scheme_from_structure`, `check`) and `POST /api/frame`, `/api/check`, `/api/projects/{id}/frame|check|design?revision=`; a design with check errors is refused with the list. Viewer: the Frame workspace (`viewer/src/frame/`), with the same checks run in the browser from the catalogue so they work without a server. All three acceptance points are tested (`engine/tests/test_frame.py`, `viewer/src/frame/structure.test.ts`) and were run through in the browser. Choices made on the way:

- The family sizes (column `b`, `d`; beam `b`, `D`; slab `t`; footing `Bx`, `By`, `D`) can be fixed on a member of any type; their limits come from the family's designed type.
- A member whose type is not designed comes back with status `flagged`, which counts as failing in the summary.
- Moving a column drags the ends of its beams. A beam that is no longer along X or Y is reported (only X and Y beams are analysed until phase E).
- Regenerate drops regenerated members that clash with locked ones, reconnects regenerated beams to a locked column that replaced one of theirs, and so gives back the same frame when the plan has not changed. Members the user erased without locking anything come back, because the document keeps no record of erasures.

### Phase D: Footings, tier 1 (4–5 wk, engine track)

- Sloped, stepped, combined (rectangular and trapezoidal), strap and wall strip footings.
- The auto-selection rules (6.1), each with its reason.
- Foundation plan symbols, sections and BBS for each type.
- `MAX_PAD` stops being a dead end: it triggers combined or raft selection.

**Done when:**
- the sample's flagged footings, if any, are designed;
- a plot-line test case picks *strap* with the right R1;
- an overlap case picks *combined* with uniform pressure under service load.

**Result (engine half, 14 Dec 2026), branch `phase-d-footings`.** `fdn.combined.rect`, `fdn.combined.trapezoidal` and `fdn.strap` are designed (`engine/p2s/design/combined.py`, arranged by `design/footings.py`); the auto-selection rules of 6.1 run, each decision with a reason in `type_reason` and an `FDN-AUTO` note. Sloped, stepped and wall-strip footings, and the `fdn.strip.column` rule 5, are deferred to a second pass ("D2"): the model has no load-bearing masonry wall yet, and a continuous footing on springs belongs with phase G. Tests: `engine/tests/test_footings_combined.py` (33), with the sample unchanged. Choices made on the way:

- A footing record keeps today's keys and adds `type`, `columns`, `outlines` (closed plan polygons: one for a pad, a combined or a trapezoidal footing, two for a strap footing), `strap` (`{x1, y1, x2, y2, b, D}` or null), `pressure` (`{q_max, q_min, uniform, combo}` under DL+LL), `reactions` (strap: `R1`, `R2`, `e`, `l`, `P1`, `P2`; combined: each column's service load and the resultant), the structured `bars` detail, `quantities` (non-pads) and a `geometry3d` box with `parts` for the second pad and the strap beam. `x`, `y` is the centroid of the soil-bearing shape and `Bx`, `By` its bounding box. `results.json` stays `plan2struct/results@2`.
- A group the user makes takes the spec mark as its id; a group the engine makes takes the lowest mark among the footings it joins. Planned multi-column types keep one flagged pad per column (`F1-C1`, ...), as before, and so does a user group the engine cannot design (columns not in a line).
- The rules run only for footings whose type is "default" while the project footing default is `auto`; an explicit type, or a project default of the isolated pad, is respected. A family default cannot be a type that needs two or more columns (`check_defaults`).
- Rule 1 (masonry strip) is skipped; piles are never chosen, and a note says to consider them when the SBC is under 100 kN/m². Rule 5 is met by one combined footing over the run (with a note that a strip on springs would be lighter) until phase G. Non-collinear overlap clusters stay flagged *raft needed*; a combined footing longer than six times its width is refused as a strip in disguise.
- Method: combined footings are rigid beams on a linear soil pressure, with the footing centred on the DL+LL resultant (rectangle) or its centroid solved onto it (trapezoid). The earthquake force comes as magnitudes, so the soil check enumerates the sign of E at each column (every pattern up to 8 columns, then those with at most one sign change along the footing) and takes column moments in the adverse sense. The strap beam is designed for the hogging moment P1·e + M1 and the shear R1 − P1 between the pads.
- The sample's golden fixture changed in text only: the stale `type_reason` of the footings, the footings line of the limitations, and the geometry3d convention. No number moved on either solver.
- Viewer half: Results draws each footing from its `outlines` (a trapezoid as a prism in 3D, a strap beam between its pads), lists every column of a group, and the inspector shows the strap size, R1 and R2, e and l, and the soil pressure. The Frame workspace's parameter forms now follow the engine's rule that a designed type takes only the parameters it declares. Checked in the app on the sample at SBC 150 (four strap footings, F2 hand-checked: R1 646.6 kN, R2 842.4 kN, e 0.10 m) and SBC 120 (one four-column combined footing with uniform pressure; three overlapping straps stay failing and ask for a raft).
- The strap beam's concrete is counted once (clear length between the pads at full depth, plus what hangs below the pad inside them), and the excavation goes to the deeper of pad and strap.
- Not done yet (the writers run and do not mislead, but are first cuts): section drawings and symbols on S-102, curtailment, lap and anchorage detailing in the bar schedule for combined and strap footings, no PCC under the strap, and a combined footing on springs. The seismic sign-pattern results, the strap beam design and the strap-pad punching are not independently hand-checked; `KS_PER_SBC` and `RIGID_LAMBDA` are marked VERIFY.

### Phase E: Section kernel and columns (5–6 wk, engine track)

1. Rust polygon section kernel (6.5): 2–3 wk.
2. `Section::from_polygon`, `roll` angle and rigid end offsets in the frame model (5.4).
3. Circular tied and helical columns; L and T columns; Annex E braced/sway and effective-length automation; loading classification.
4. Drawings, BBS shapes and 3D for circle, L and T.

**Done when:**
- rectangles reproduce today's utilisations within 0.5 %;
- circle, L and T surfaces match `structuralcodes` within 2 % at all test points;
- each new type has its benchmark set (section 11).

**Result (E1, 14 Dec 2026), branch `phase-e-columns`.** The first pass is the kernel and the circular columns; the Rust port of the kernel ("E1b") and L and T columns with Annex E automation ("E2") are not in it.

- **Kernel.** `engine/p2s/codes/section.py` is an IS 456 strain-compatibility kernel for any polygon with holes and point bars, in numpy, written so a Rust port is mechanical (the loop is written out in the module docstring). The concrete block is integrated in closed form by a Green's-theorem sum over the edges (Gauss, exact for the degree involved), so concave outlines and holes need no special case. The six strain fields are one parameter (`tau`); field 6 is cl 39.1(b), pivot at 3D/7. Steel is Fig 23A; compression bars subtract the concrete they displace, as `is456.interaction_curve` does. API: `RcSection(concrete, bars, fck, fy)` with `capacity(n, angle)`, `contour`, `surface`, `tabulate`, `utilisation`, `puz` (cl 39.6 and 39.3), and `polygon_properties`; helpers for rectangles, circles (an n-gon), rings of bars, L and T shapes.
- **Benchmarks** (`engine/tests/test_section.py`, 52 tests; fixture `engine/tests/fixtures/section/benchmarks.json` made by `engine/tests/make_section_benchmarks.py` in a scratch environment with `structuralcodes` 0.7.3, which is an oracle only and is not installed in the project environment):
  - nine rectangles against today's `is456.interaction_curve`: at most **0.398 %** apart (500 x 500 with intermediate bars, at 0.9 Puz), the rest 0.32 % or less. The difference is the reference's: it interpolates between 70 planes (a chord under a concave curve) and integrates 60 strips. On the reference's own planes the kernel agrees with a 6000-strip integral to 1e-6, so `is456.py` was left alone;
  - three circles, two L, two T and two rotated rectangles against `structuralcodes`: 1004 points, at most 4.3e-5 relative in moment (limit 2 %). The oracle was first shown to reproduce `is456.interaction_curve` on rectangles. It is given the same laws and the same strain-plane family, so this validates the integration, geometry, bar placement and signs, not the pivot (the `is456` comparison covers that). Its own `calculate_bending_strength` was not used: it is 31 % off IS 456 at N = 2700 kN on a 300 x 500 section;
  - closed-form integrals against a fine quadrature on 48 random convex, concave and holed polygons: 1.3e-13; axial equilibrium residual 1.7e-9; symmetry and rotation covariance hold;
  - I added an independent check on a true circle by 3000 strips (not an n-gon, shares no code): the kernel is within 0.01 % to 0.23 % over tension to the squash load, including the pivoted fields (tests in `test_columns_circular.py`).
- **Speed** (180-gon, 12 bars): `capacity` 0.42 ms, a full 72-direction table 0.44 s. The design does not use that table: see below.
- **Circular columns.** `col.rc.tied` now takes circles, and `col.rc.helical` is designed (`engine/p2s/design/circular.py`, called from `design/columns.py`; all the storey and load-point work is shared with rectangles, including slenderness, minimum eccentricity, strong column / weak beam, shear and the "steel never reduces downwards" rule):
  - bar layouts: at least 6 bars, 0.8 to 4 % of the gross circle, clear spacing, at most 300 mm round the ring; layouts sorted by steel area like the rectangle's;
  - strength: the load's resultant moment against the **smallest** moment the ring can resist at that axial load (the inscribed circle of the capacity contour). A ring repeats every 2 pi / n, so the smallest value is found in the sector 0 to pi / n with seven sweeps. It is never above the exact smallest radius (measured at most 0.99999 of it over seven sections) and at most 1.3 % below. The first version used the kernel's 72-direction table per candidate layout and took 36 s for two columns; this takes 3.6 s for the whole run (rectangles alone: 0.7 s);
  - minimum eccentricity about one axis at a time (as for rectangles); a load within 0.05 D of the axis in both directions is also held to cl 39.3, 0.4 fck Ac + 0.67 fy Asc; the load is rejected above cl 39.6 Puz;
  - hoops to IS 13920 cl 7.6.1: `Ash = 0.09 s Dk (fck/fy)(Ag/Ak - 1)` (VERIFY the 0.09 against the BIS copy), spacing under D/4, 6 x the smallest bar and 100 mm over `lo`, never closer than 65 mm; shear on a solid circle uses a shear area of D x 0.8 D (VERIFY: IS 456 gives no rule for circles);
  - helix: one pitch over the height, at most 75 mm and Dcore/6, at least 25 mm and 3 phi; the 1.05 factor of cl 39.4 is taken only when the volume ratio `0.36 (Ag/Ak - 1) fck/fy` (helix fy at most 415) is met, and the pitch is then cut to meet it; a check row says whether the factor was taken. Checked by hand for D = 475 mm: pitch limit 65.9 mm, the design gives 65 mm;
  - a circle grows in 25 mm steps up to 0.90 m (a rectangle stays at 0.75 m); a fixed diameter is never grown. A column's inertia in the effective-length factor is now pi D^4 / 64 for a circle;
  - `loading` per storey in results (`axial`, `uniaxial`, `biaxial`, `tension`) from the governing load: eccentricity above 0.05 of the size in each direction, never below the cl 25.4 minimum. Rectangles report it too.
- **Outputs.** The column schedule says "D 475", S-101 draws a circle, the report says "Ø475", the bar schedule has circular hoops (ring + two 135 degree hooks) and one spiral per storey (turns = height / pitch + 3, anchorage 1.5 turns each end). Viewer: circles in plan and 3D, the inspector shows the helix or hoop detail and the loading class, the Frame workspace no longer calls circles "designed from phase E".
- **Not done in E1:** Rust port of the kernel (the circular design is numpy-only and identical on both frame solvers); L and T columns; Annex E effective-length automation; drawings of circular column sections (S-101 has the plan symbol and schedule only); the pure-tension edge of the capacity table (loads outside it are reported 9.99, i.e. fail).
- **Choices to revisit:** the design check uses the inscribed radius (up to 1.3 % conservative, more at 6 bars) rather than the exact contour in the load's direction; for `fy` 500 a load between the kernel's uniform-0.002 strength and cl 39.6 Puz reads as no capacity (the rectangular check does the same).

### Phase F: Beams and slab continuity (3–4 wk, engine track)

- End releases end-to-end: simply supported, cantilever, overhang.
- Pattern loading with envelopes.
- T and L flanges (23.1.2).
- Spandrel torsion.
- Lintel (outside the frame), plinth and tie presets.
- IS 13920 joint shear (removing that limitation).
- One-way continuous slabs with patterns; sunken-slab geometry.

**Done when:**
- the pattern-loading envelope matches hand calculations for a 3-span and a 4-span beam;
- the flanged-beam steel at mid-span is no more than the rectangular result;
- the sample job still converges.

**Result (F1, 14 Dec 2026), branch `phase-f-beams`.** F1 is end releases, pattern loading and T/L flanges. F2 is not in it: IS 13920 joint shear, spandrel torsion, lintel / tie / spandrel roles, one-way continuous slabs with patterns, sunken slabs.

- **End releases, both solvers.** The Python frame solver had none; it now condenses released end DOFs exactly as the Rust core does (`Releases`, `Frame.member`, equivalent loads condensed, end forces from the condensed stiffness), and `frame@1` JSON carries `releases {start, end}` so the two solvers read the same file. Python and Rust agree to 1e-10 on a two-storey frame with pinned beams, static and cracked-lateral cases and modal frequencies (`tests/test_releases.py`). Closed-form checks: propped cantilever (M = wL²/8 at the fixed end, 5wL/8 and 3wL/8 reactions), simply supported (wL²/8), cantilever (wL²/2, nothing at the detached end), torsion kept through a pin, both ends free is a mechanism on both solvers.
  - Document: beam params `end_a` and `end_b` (`auto | pinned | free`) are designed. Pinned frees the two bending rotations (torsion stays); free on a node others share detaches the end; a free end on nothing is the cantilever tip and needs no release (its stations run to the tip). Checks `ENDS-PIN` (pin on nothing), `ENDS-ROT` (a joint where every member is pinned or free), `ENDS-MECH` (free with free or pinned); a declared free end silences `GEO-FREE`.
  - Design: a pinned or free end has no moment capacity, so it adds nothing to the IS 13920 sway shear; span/d takes 20 (any pinned end) or 7 (cantilever) from IS 456 cl 23.2.1 instead of 26; the results say `simply supported` or `cantilever`, with the ends and the checks that say how each was treated.
  - Through the whole run (`tests/test_beam_ends.py`): a pinned beam of the sample has no support hogging and its midspan moment equals statics done in the test on the loads the model applied (relative 2e-3); a cantilever off a corner column hogs wLc²/2 to 1e-6 and sags nowhere; both solvers give identical beam designs. Finding worth knowing: pinning one beam takes out the seismic moment that governed near its supports, so its own sagging steel falls and its rigid neighbours' hogging rises.
- **Pattern loading** (`design/patterns.py` pure functions, `analysis/patterns.py` for the model, `design/common.combos(vec, patterns)`). A line is the beams of one gridline at one level, a span the stretch between two columns. A span's imposed load over 0.75 of its dead load (cl 22.4.1(b), from the loads the model applied to that beam, its own weight and walls included) puts its line on patterns: each adjacent pair **and every second span beyond it**, the two alternate sets, and for an overhang the overhang alone and everything but the overhang; at most spans + 2 cases. Beyond the code's wording on purpose: against a brute-force search over all 2^n arrangements, two adjacent spans alone fall short of the largest support moment by 1.75 % on four spans, 2.3 % on five and 4.3 % on six; with the added spans the support hogging and every span's sagging equal the brute-force worst for 3, 4 and 5 spans (`tests/test_beam_patterns.py`, three-moment equations written in the test). The patterns of all lines share load cases LLP1..; each combination that carries LL is repeated per pattern with LL swapped, for beams only. Columns, footings and slabs keep the full LL.
  - Hand checks, five-metre equal spans, dead 10 and live 8 kN/m, unfactored: three spans: sagging 40.11 / 21.25 / 40.11 kNm, hogging 48.33 kNm at both supports (textbook 0.100 wd + 0.117 wl at B, 0.080 + 0.101 in the end span, 0.025 + 0.075 in the middle span: within 0.5 %); four spans: sagging 39.05 / 25.17 / 25.17 / 39.05, hogging 50.89 / 39.29 / 50.89 (textbook 0.107 + 0.121 at B, 0.071 + 0.107 at C). IS 456 Table 12 gives 47.2 at the first interior support and 32.3 in an interior span for these loads (coefficients from memory, VERIFY): not an envelope, and the pattern result is lower in the interior span.
  - The sample: the busiest line carries imposed 0.44 x dead (beam weight and walls count), so no line runs patterns and the note says so; a heavy-load variant (imposed x 4) does, and its beam moments rise (`test_heavy_live_load_runs_patterns...`). The old panel-level warning "pattern loading is not run in Phase 0" (the terrace panel at 0.87) is gone, because the member that matters is the beam.
- **T and L flanges** (`codes/flange.py`, `design/beams.py`). The slab panels either side of the beam at its midpoint decide: both sides T, one side L, none (stair and lift wells, plinth beams, cantilevers) a rectangle; `flange: none | L` can only reduce it. `bf = l0/6 + bw + 6 Df` (T) or `l0/12 + bw + 3 Df` (L), capped at the web plus half the clear distance to the neighbouring beams; `l0` is 0.7 of the effective span between rigid ends, 1.0 with both ends pinned, 0.75 with one (VERIFY: the code's note is for continuous beams within its load and span conditions). Sagging between the supports uses the flange (Annex G-2.2: the neutral axis in the flange is a rectangle bf wide; below it the web carries 0.36 fck bw xu and the outstand 0.45 fck (bf - bw) yf, yf = Df or 0.15 xu + 0.65 Df beyond Df/d = 0.2); the support faces and all hogging stay the web rectangle. Where the flange would ask for more tension steel than the web rectangle (just above the rectangle's limit, up to ~3 %) the rectangle's result is kept, so flanged steel is never more.
  - Checks (`tests/test_flange.py`, 29 tests; `tests/test_beam_flanges.py`, 10): Annex G steel against a fine numerical integral of the cl 38.1 block over the T polygon within 0.34 %; capacity of the designed steel against the polygon strain-compatibility kernel within 0.56 % over 1392 designs (largest at fck 20, fy 415, bf 1200 / bw 250 / Df 130 / d 500, at the limit); effective width against the clause arithmetic for every flanged beam of the sample; the designed midspan steel put into the T polygon carries the sagging moment (97 % or more, 20+ beams).
  - The two Annex G formulas do not meet at xu = Df when Df/d <= 0.2: the outstand jumps from the 0.36 average block to the full 0.45 fck plateau, a 16 to 18 % step in the moment. The module interpolates the lever arm across the step so design and capacity are continuous and agree; Annex G is used otherwise as printed.
  - The sample: 80 T, 110 L and 51 rectangular beam rows (41 plinth rows and 10 floor rows beside wells); midspan tension steel 1 to 13 % less than the web rectangle, 5 % on average; 8 required-steel figures and two bar choices change (B37 and B38 at the terrace go from 2-16 to 3-12), their sway shear and two columns' design shear fall slightly, and the job converges in 4 iterations with every member passing. **The golden fixture was regenerated deliberately** (`--update`) for these and for the pattern note; no other number moved.
  - Stiffness: the gross inertia with the flange is 1.5 to 2.1 times the web's and is reported with the flange row; the frame is still analysed with the web section (cracked 0.35 Ig), so the flange does not attract more moment than a rectangle would. Span/depth takes the Fig 6 factor (0.8 for bw/bf <= 0.3, linear to 1.0), with pt on the web (VERIFY both).
- **Viewer and guide.** `ENDS` now analyses; the Frame workspace no longer says "from phase F"; the beam inspector shows the ends, the flange (size, steel with and without, stiffness ratio) and the live-load pattern row; user guide: *Beam ends, patterns and flanges*, the catalogue row, section 16.
- **Not done / choices to revisit:** flange stiffness in the analysis (an option, and it changes every frame number); patterns for columns and for the lateral combinations beyond swapping LL; patterns across a pinned support still run (the extra arrangements are admissible, only conservative); a cantilever's bottom steel still follows the IS 13920 half-of-top rule at its root; beam-on-beam secondary beams are not auto-pinned (use `ENDS`); the 0.45 fck outstand and yf rule (Annex G-2.2), Fig 6, Table 12 and the simply supported anchorage clause are from memory and marked VERIFY.

**Result (F2, 14 Dec 2026), branch `phase-f2-joints`.** F2 is IS 13920 joint shear, beam roles, torsion labelling and lintels. Not in it, and still open: one-way continuous slabs with patterns and sunken slabs (F2 slabs), the Rust section kernel (E1b), L and T columns (E2), sloped, stepped and wall footings (D2), flange stiffness in the analysis.

- **Joint shear** (`codes/is13920.py`, `design/joints.py`, the joint block of `design/columns.py`). For each joint and each axis of beams framing in: `T` is the larger of top bars of one beam plus bottom bars of the other (both sway directions) at 1.25 fy, `Vcol = 1.4 sum Mcap / h` with `h` the mean of the storeys above and below (the storey below at the roof), `Vj = T - Vcol`, and `Vc = k sqrt(fck) bj wj` with `bj = min(bc, bb + wj)` and `wj` the column depth along the beams. `k` is 1.5 on four confined faces, 1.2 on three or on two opposite faces, 1.0 otherwise; a beam confines a face when it is at least 0.75 of the column face wide. A pinned beam confines and pulls nothing; a free end detaches the beam. **VERIFY, all of it:** only the amendment fragments of cl 9 were at hand, so the coefficients, the 0.75 rule, 1.25 fy, the 1.4 factor and the two-opposite-faces reading (taken from ACI 352) need checking against the licensed 2016 text.
  - **Growth.** Columns only grow and joint steel is inflated while beams still fail, so a joint grows its column only when none of the beams framing into it need a resize (`stable`). `grow_for_joint` finds the smallest section that passes (smaller side first, 50 mm steps, 750 mm limit, fixed sides kept, faces re-evaluated at each size because a bigger column can lose a confined face) and the pipeline takes the largest hint over a column's storeys. A fixed column fails with the joint named and is not grown.
  - **The sample.** With the check on, 20 of 24 columns grow and the column area per level goes from 4.12 to 6.35 m2 (+54 %): 288 joint rows, none failing, highest ratio 0.97, median 0.25, 280 with no confined face (230 to 330 mm beams against 400 to 550 mm columns) and 8 with one. The run takes 7 iterations (F1: 4); 8 beam sizes and 130 bar marks change as the columns stiffen the frame; T1 falls from 1.34 to 1.23 s and VB rises from 563 to 593 kN. The heavier columns raise the footing loads by up to 14 %: two pads (C3 and C4) would now cross the plot line and become strap footings with C9 and C10 (24 footings become 22). This is large, and it follows from the code as read: with Fe 500 beams and 230 mm webs the joint is the governing check. `joint_shear = false` in the design basis (note `JOINT-OFF`) leaves joints unchecked.
  - **Switch-off proof.** With `joint_shear = false` the sample reproduces the F1 golden exactly in sizes, steel, footings and iterations (4); the only differences are 12 beam role labels and 28 added check lines (the torsion label). So every numeric change in F2 comes from joint shear.
- **Roles** (`design/roles.py`). `beam.rc` parameter `role`: `auto | floor | plinth | tie | spandrel`. Auto: plinth group is plinth; a hung balcony torque, or a cantilever panel supported by the beam, is a spandrel ("carries a balcony slab"); a panel of any kind on exactly one side at the midpoint is a spandrel ("edges the floor plate"); otherwise floor. A tie gets no flange. `ROLE-GROUP` (error): plinth on a floor beam, spandrel on a plinth beam. Sample: 60 spandrel, 41 plinth, 140 floor rows. `lintel` is not a role: lintels come from wall openings.
- **Torsion.** The cl 41 design (Ve = Vu + 1.6 Tu/b, Me = Mu + Tu(1 + D/b)/1.7, closed stirrups) already existed. F2 labels it: **equilibrium** where the analysis hung a cantilever slab's moment on the beam with no back-span (`Model.eq_torque`, `mt = w l^2/2 + parapet l`, recorded from the dead case in `build._cantilever`), otherwise **compatibility** (stiffness at 0.10 GJ, cl 41.1). The sample's balconies have back-spans, so its 20 torsion rows are all compatibility; a built scenario with a balcony and no back-span gives equilibrium torque equal to w l^2/2 + parapet l, role spandrel, converges with no failures.
- **Lintels** (`design/lintels.py`, outside the frame). Simply supported RC beam as wide as the wall (115 mm minimum); dead load only, factor 1.5; load is its own weight plus the masonry in a 60 degree triangle over the opening, clipped at the underside of the beam or slab above. Depths 150 to 600 mm, bearings 200 to 450 mm each side, masonry bearing 1.0 N/mm2 (VERIFY, IS 1905); singly reinforced flexure with `mu_lim`, minimum steel 0.85 b d / fy, 2 to 4 bars, 2L-6 or 8 stirrups at 75 mm or more, span/d 20. An opening that reaches the beam above (under 150 mm of wall) has no lintel; a span over 3 m is flagged. Records are grouped by plan, wall, opening, thickness and wall height above and list their levels. Sample: 30 records over 114 openings, all 150 deep with 2-8 bars, highest steel ratio 0.42, longest span 1.8 m. Not in the quantities, bar schedule, drawings or report yet; a sunshade (chajja) torsion case is not designed.
- **Tests.** `tests/test_joint_shear.py` (15: coefficients, effective width, hand checks for an interior joint, an exterior joint and a pinned beam, column-shear effect, `grow_for_joint` minimality and lost confined faces, the whole run recomputed from the beam designs, a fixed 300 mm column that fails and is not grown, the switch), `tests/test_beam_roles.py` (12), `tests/test_lintels.py` (17: clipped triangle against its closed form, midspan moment against the closed form, first-moment identity, design recomputed from its own numbers, every opening counted). The footing tests run with the joint check off (they are written around F1's pad sizes), `test_setup` compares iterations with the sample run instead of a literal, and the golden fixture was regenerated deliberately.
- **Viewer.** Lintels schedule (`SCHEDULE LINTELS`, a ribbon button), the joint at the top of each storey in the column inspector, a joint line on the Analysis tab, the role and why in the beam inspector, `joint_shear` in the basis type.
- **Not done / choices to revisit:** whether the joint check should grow columns by default or only report (the sample's +54 % column area is the cost); hoops in the joint (taken from the column); lintels in the quantities and drawings; chajja torsion; the lintel's wall load beyond the triangle; roles for slab-carrying ties; the confinement reading for beams that are wide but eccentric to the column (all beams are taken as centred).

**Result (F2 slabs, 14 Dec 2026), branch `phase-f2-slabs` (off `phase-f2-joints`).** One-way continuous slabs with live-load patterns, the forced one-way type, and sunken slabs. This closes phase F's engine list. Still open: the Rust section kernel (E1b), L and T columns (E2), sloped, stepped and wall footings (D2), flange stiffness in the analysis, forced two-way slabs.

- **Continuous strips** (`design/continuous.py`, chains found in `design/slabs.py`). One-way panels edge to edge across their supports (same span direction, same extent, same level, each at least 0.5 m wide) are one strip: a 1 m continuous beam on rigid supports, simple at both ends, solved by the three-moment equation, so unequal spans and loads need no table. Loads are the panels' own dead and live (the fill, partitions and tank load are already in them), factored 1.5. The live-load arrangements are those of the beams (`patterns.live_patterns(extended=True)`: each adjacent pair with every second span beyond it, the two alternate sets), run only when the live load exceeds 3/4 of the dead on some span (cl 22.4.1(b)); the envelope gives each span's sagging, each support's hogging and each end's shear, and the record names the case that governed. Sagging steel is the span's, top steel the larger of its two supports', shear the larger end shear. A lone one-way panel keeps the single-span coefficient path, labelled `Table 12 coefficients`.
  - **Checks** (`tests/test_slab_continuity.py`, 31 tests): two equal spans, wL^2/8 hogging and 9wL^2/128 at 3L/8; three equal spans dead only, 0.08 / 0.025 / 0.10 wL^2 and the 0.4 / 0.6 / 0.5 wL shears; the unequal two-span case by hand (16.25 kNm); **the pattern envelope equals a brute-force search over all 2^n live-load arrangements for 3, 4 and 5 equal spans and for four unequal spans with unequal loads**; the 3- and 4-span figures equal those of the beam patterns of F1 (40.11 / 21.25 / 40.11 with 48.33 hogging; 50.89 / 39.29 at four spans); through a design run, the exported moments equal the three-moment solution of the panel loads recomputed in the test, the steel carries them, and a heavy-live-load variant runs the patterns and raises the support moment.
  - **A finding from the demo drawing** (`tests/test_demo_drawing.py`): its generated panels include slivers 12 to 16 mm wide in rows. As spans in a strip they gave shears of ΔH / 0.012 m and a run that never converged (the slab thickness grew without end), so a panel narrower than 0.5 m (`MIN_STRIP_SPAN`) ends a strip and is designed alone as before.
- **Forced one-way** (`slab.one_way`, now designed). A panel of that type, or on a project whose slab default is that type, spans across its short side whatever the ratio: `Panel.spanning`, set in the pipeline from the resolved type, makes the analysis load only the beams on the long sides (`mode oneway`) and the design use distribution steel and no corner mesh. `slab.two_way` stays planned.
- **Sunken slabs** (`Panel.sunk`, the slab parameter `sunk`, mm, 0 to 600). `auto` leaves a toilet with the old flat `sunk_fill` load and no geometry; a set depth replaces it by `sunk_density` (new basis field, 19 kN/m3, to be confirmed) x depth, and 0 means flush (no fill at all). A set depth is a level: an edge where it meets a slab at another level is a step, **discontinuous** for continuity (Table 26 case, top steel at half the mid-span steel, strips do not run across it), and both panels' check lines name the step. A beam beside it must reach below the slab soffit: `sunk + slab t + 50 mm` (`design/beams.py`, `SUNK_CLEARANCE`), raised in 50 mm steps up to 750 by the same resize loop; a fixed shallower beam fails and says what it needs. A sunk slab is not a flange (it is below the compression zone): the beam is an L or a rectangle. On the sample with S2 (a toilet) dropped 300 mm: its dead load becomes 12.4 kN/m2, five beams deepen to 525 to 600 mm, S1 changes to a case with three discontinuous edges, the run converges with every member passing.
- **The sample.** All 65 of its slab panels are two-way, so none forms a strip and **the golden fixture did not change**. Strips appear when you force panels (the rows S1+S2 and S4+S5, split by the lift S3, are the test case) or draw narrow bays.
- **Not done / choices to revisit:** the slab does not stiffen the frame and the beams still take half-span tributary loads (the continuity reaction shift of 1.1 wL/2 at an interior support is not applied); a strip's end is a simple support whatever the edge beam's torsion (top steel at the end is the usual half of mid-span steel); strips on columns without beams, one-way against two-way neighbours, and Table 12 as a cross-check on strips (cl 22.5.1) are not done; torsion in a beam from a slab that frames in below its top; crack width and waterproofing of wet slabs (IS 3370); the drop in the 3D view. VERIFY: the 19 kN/m3 fill, the 50 mm clearance, the 0.5 m strip minimum (an engine choice, not a code value), cl 26.2 and D-1.9 for the step detailing.

### Phase G: Raft, piles, flat slab, ribbed (12–14 wk, engine track)

| Work | Effort |
|---|---|
| Springs in Rust; two-pass foundation loop (5.4) | 1 wk |
| Raft, rigid and strip methods (IS 2950), settlement (IS 1904) | 1–2 wk |
| Raft on a PyNite Winkler plate; Wood–Armer; contour output in the viewer | 2–3 wk |
| Piles (IS 2911-1-2 Annex B, groups, lateral Annex C) and caps for 2–6 piles | 3–4 wk |
| Continuous strip footing under a column line (beam on springs) | 1 wk |
| Flat slab: direct design, punching, drops and heads; then the equivalent frame | 4–5 wk |
| Ribbed and waffle slabs | 2 wk |

**Done when:**
- every type has its benchmark set;
- raft statics close to 1e-6;
- piles match hand-worked Annex B examples;
- the flat-slab direct design matches hand calculations;
- punching is flagged correctly at edge and corner columns.

**Result (G1, 14 Dec 2026), branch `phase-g1-raft` (off `phase-f2-slabs`).** G1 is springs in both solvers, the two-pass foundation loop, and the flat raft by the rigid method with settlement. Not in it: the raft on a Winkler plate (flexible method, Wood–Armer, contours), piles and caps, the strip footing under a column line on springs, flat and ribbed slabs. Those stay open as G2 onwards.

- **Springs (Rust and Python).** `Model.springs` and `Frame.springs`: a stiffness per DOF at a node (kN/m, kN·m/rad), force = -k u; `Frame.restraints` holds only some of a node's DOFs. A held DOF overrides a spring. A node with any support is a reaction node (`reacting_mask`), so reactions at sprung nodes are read the same way as at fixed ones. Checks (`core/crates/p2s-verify`, **V23 to V25**; `engine/tests/test_springs.py`, 14 tests, passing on both solvers): a column on a vertical spring gives u = P/k; a cantilever on a rotational spring drifts h l^3/(3 E I) + theta l; a free beam on uniform springs moves rigidly (no bending); a very stiff spring is a fixed base; Python equals Rust on a building with diaphragms, springs, restraints and modal. A bug the tests found: the constraint cache of the Python `Frame` was keyed on the fixed set only, so it was not rebuilt when the supports changed (it now keys on restraints too).
- **Soil data** (`design/soil.py`; basis fields `ks`, `soil_kind`, `soil_springs`). `ks` is the plate-load modulus of a 300 mm plate (kN/m3); when 0 the engine uses 120 x SBC and every result built on it says "assumed soil data". It is scaled to the width of the foundation by IS 2950 Appendix B (sand: ks1 ((B + 0.3) / 2B)^2; clay: ks1 0.3 / B). Settlement is the Winkler q / ks, compared with IS 1904 Table 1 as transcribed here: sand and hard clay 75 mm and 1 in 400 (0.0025) differential, plastic clay 125 mm and 0.0033.
- **Raft, rigid method** (`design/raft.py`, type `fdn.raft.flat`, parameters `D` mm and `proj` m). Outline = the rectangle round the columns plus a projection (0.3 m, grown in 0.1 m steps to 2 m until the soil bears, clamped to the plot), **centred on the DL+LL load resultant** so the lighter side is extended (IS 2950 cl 4.5.2). Linear soil pressure from P, Mx, My; service cases DL+LL and DL(+LL)+-E with the seismic overturning couple, no tension under gravity, Meyerhof effective area and +25 % for seismic. The raft is cut into strips between the mid-lines of the column lines; each strip is a free beam under the soil pressure and its columns, both scaled to their average and a zero-net-force linear load removing the residual moment (ACI 336.2R). The factored cases are 1.5 (D+L) and 1.2 (D+L) +- E, 1.5 D +- E in four directions. Checks: bearing; eccentricity (warn only); settlement and tilt; rigid-or-flexible (column spacing against 1.75 / lambda, IS 2950 App. C; warn only); bending per metre on both faces and both directions; one-way shear at d from the column face; punching with EC2 6.4.3 moment factors (1.15 interior, 1.40 edge, 1.50 corner); minimum steel 0.12 %, and 360 mm2/m per face when D is over 1000. D grows from 400 mm in 50 mm steps to 1500; a fixed D that is short fails and says what it needs.
  - **Checks** (`tests/test_raft.py`, 23 tests): the soil pressure carries the factored column load and its resultant exactly; **every strip closes in force and moment to 1e-9**; a symmetric 3 x 3 raft strip equals the closed form (edge cantilever, hogging between the columns); the raft is centred on a lopsided resultant; the projection grows until the soil bears and a fixed short one fails; a thin fixed raft fails punching and a free one grows to pass; settlement is q / ks with the IS 2950 width scaling; the bar schedule has the four meshes; the whole sample on one raft converges with every member passing (D 750, 42 % of SBC 200, 13 mm settlement).
- **Auto-selection.** Overlapping footings **not in a line** (previously "flagged, a raft is needed") now become one raft under them, with the reason in `type_reason` and an `FDN-AUTO` note; a raft that grows over a strap footing the engine made takes its columns in. Where no raft fits the plot (SBC 70 on the sample) the cluster stays flagged and says so.
- **Two-pass loop** (`pipeline.run`, basis `soil_springs`, default **off**). Pass 1 converges on fixed bases and sizes the footings. Pass 2 analyses the building again with the springs those footings give (`soil.base_springs`: every outline cut into cells, each cell to the nearest column of its footing; kz = ks A, rotations k sum(dA r^2); sliding and twist held) and iterates the beams and columns; the footings are designed again and the loop stops when every vertical spring agrees within 5 % (at most 4 passes, else a warning). `history` carries the pass. On the sample the period goes from 1.23 s to 1.55 s, the columns pass much less base moment to the footings, and it converges in 3 passes. `tests/test_foundation_loop.py` (11), including both solvers giving the same footings and passes.
- **The sample and the golden.** With the default settings the designs are unchanged; the golden fixture was regenerated deliberately and differs only in the new fields (`panels[].sunk/spanning`, `basis.ks/soil_kind/soil_springs/sunk_density`) and in two `limitations` sentences.
- **Not done / VERIFY:** ks = 120 x SBC (a rule of thumb, replace with the plate-load test), the IS 1904 limits, the EC2 beta factors, the 0.3 m projection and 2 % eccentricity, the 360 mm2/m surface steel; column base moments are in the soil pressure but **not in the strip moments**; no groundwater uplift (IS 2950 cl 4.4), no openings (lift pit), no non-rectangular raft; the strips are free beams, so the raft is not a plate on springs; springs of a raft are independent patches (no coupling between columns, no coupling of kz with the rotations); the horizontal soil stiffness is infinite (sliding is held); the viewer shows the raft as a plan polygon with its checks and detail rows but not the strip moment diagram or settlement contours; the inspector was typechecked, not looked at in the browser.

**Result (G2, 14 Dec 2026), branch `phase-g2-flexible` (off `phase-g1-raft`).** G2 is the strip footing under a column line as a beam on springs and the flexible raft as a plate on springs with Wood-Armer moments. Not in it: piles and caps, the wall strip, beam-and-slab and zoned rafts, contours and the moment diagram in the viewer, flat and ribbed slabs. Those stay open as G3 onwards.

- **Plate on Winkler springs** (`design/plate.py`, written for this project; PyNiteFEA stays a dev-only cross-check, not a runtime dependency, so nothing new ships). A Reissner-Mindlin plate of 4-node MITC4 elements (Bathe-Dvorkin shear tying, kappa 5/6) on a uniform rectangular mesh, three DOFs per node, lumped springs ks x tributary area, no tension (springs that settle upward are dropped and the case solved again, one LU per set of dropped springs). Column loads are patches over the column footprint (force exact, base moments as a linear pressure); smoothed nodal moments and shears; `wood_armer(mx, my, mxy)` gives the bottom and top design moments in both directions (Wood 1968, Armer 1968). Checked in `tests/test_plate.py` (16): a simply supported square plate against Navier (w within 2 %, converging 8 to 64 elements; mx 0.0479 q a2), Hetenyi's infinite beam from a strip of plate with a line load (w 1.5 %, M away from the load 3 %), a uniform load settling the plate uniformly with no moment, patch loads exact in force and in moment, the soil carrying exactly the column loads with and without lift-off, a corner load lifting the far side, symmetry, and the Wood-Armer unit cases ((-8, 4, 3) gives (0, 5.125, 10.25, 0)).
- **Beam on springs** (`design/bef.py`). Euler-Bernoulli elements with a consistent foundation matrix, tension-only. The shear is recovered from equilibrium, not from the element stiffness, which steps across a node (a first version gave -494 for a -500 kN column; the closure is now exact). Checked against Hetenyi (w 1e-3, M 1e-5), the shear jump equal to the column load, a couple giving a moment jump, the stiff-beam limit being the linear pressure, and the reaction equal to the load with lift-off.
- **Strip footing** (`fdn.strip.column`, parameters `B`, `D`, `proj`; `design_combined(kind="strip")`). The rectangle, centred on the DL+LL resultant, is analysed with `Envelope(..., soil_beam={"EI", "ks"})`: the same factored cases and both signs of the column couples as the combined footing, with the soil pressure from the beam on springs. Because the forces depend on the strip's stiffness the depth loop takes an envelope factory and re-solves at each depth; the width grows (0.1 m) until the peak spring pressure of every service case is within the SBC (+25 % seismic). Checks: the combined footing's, plus peak pressure, settlement and differential settlement of adjacent columns (IS 1904), assumed soil data, and the relative stiffness. **Auto-selection rule 5**: three or more overlapping pads in a line become a strip footing (the combined rectangle is the fallback when it fails). The old rigid check of a combined footing now takes ks from `design/soil.py` (before: 40 x SBC) and points at the strip type. `tests/test_strip.py` (15): a stiff strip gives back the rigid diagrams to 3 %, a flexible one has less hogging and more pressure under the columns, shear and moment close at both ends, the design checks, a fixed B, D and proj, bearing growth, the plot line flag, a lopsided resultant.
- **Flexible raft** (`design/raft.py`, `method` param: `auto`, `rigid`, `flexible`). The rigid method runs first (its depth is kept as `plate.rigid_D`). Auto takes the plate when the largest spacing is over 1.75/lambda. The plate mesh is about 0.4 m (coarsened over 4000 nodes). Factored cases are those of the rigid method with the columns' own base moments (in the sense of the case's couple); service cases are DL+LL and DL(+LL) +- E in four directions with the raft and backfill weight (1.10). Design moments: Wood-Armer averaged across the **column strip**, half of the band between mid-lines (ACI 318 8.4.1.5), maximum along the strip, over every case; one mesh per face and direction from the governing strip. One-way shear: the plate's shear across the whole band at d from each column face. Punching: the mean soil pressure of the plate over the critical rectangle, with the rigid method's moment-transfer factors. Bearing: the plate's peak pressure against the SBC (the projection grows until it bears, at the depth found); settlement and the differential between adjacent columns from w. Depth search in 100 mm steps from 400, then 50 mm back. `tests/test_raft.py` gained 8 tests (auto takes the plate on a 12 m grid and the strips on a 5 m one, the method can be forced, the plate shows the column moments the rigid method misses (bottom Mx 447 kN.m/m against 2), the soil carries every case exactly, symmetry, a thin fixed raft fails and a free one grows, the projection grows until the plate bears).
- **The sample on one raft.** Rigid: D 750, bottom/top steel 16@125/12@125 along X. Flexible: D 700, 12@125 both faces along X; the pass loop converges either way; 1.3 s and 2.7 s end to end. On a 12 m grid of 12 columns the rigid method found D 850 and almost no sagging steel under the columns, the plate D 600 with 447 kN.m/m under them: the rigid method is **unsafe** there, which is what the rigidity warning said.
- **Viewer.** Inspector rows for the method and plate model of a flexible raft and for the soil data of a strip footing (ks, settlement range, stiffness); types for both. The plan editor draws a strip as its bounding rectangle (as the other group types). `catalog.json` regenerated.
- **Golden fixture unchanged** (the sample has no group footing). Both solvers give the same designs.
- **Not done / VERIFY:** the column-strip fraction of 0.5, the 0.4 m element and the 100 mm depth step are practice values; independent Winkler springs (no shear in the soil, ks the same under the whole raft); one mesh over the raft from the governing strip (no zoning of column and middle strips); no contours or moment diagram in the viewer; no groundwater uplift; no openings; a strip of constant width and depth; the strip's transverse design is the combined footing's band check. The Wood-Armer moments are not yet verified against a second program (the plan said PyNite `MatFoundation` first: PyNite stayed a dev oracle and the closed forms above are the checks).

**Result (G3, 15 Dec 2026), branch `phase-g3-piles` (off `phase-g2-flexible`).** G3 is bored cast-in-situ piles and the cap of two to six piles under one column, from the soil profile of the design basis. Not in it: driven precast and under-reamed piles, piles in rock (B-7, B-8), a cap under several columns, a piled raft, pile-head springs in the frame, pile and group settlement, negative skin friction, flat and ribbed slabs. Those stay open (the slabs as G4).

- **Pile data is in the design basis**, like `ks` and `soil_kind` (the viewer shows the basis, users edit the project JSON): `pile_layers` (a list, top down from the cap's underside: `t`, `kind` granular|cohesive, `c`, `phi`, `gamma`, optional `N`, `nh`, `k1`, `K`, `silt`, `dry`) and `pile_capacity` (the safe load of a load-tested pile, kN; 0 = static formula). The type rule `pile_data` now looks at the basis (`frame._rule` gets it through `check`), so a pile cap with neither field is a `TYPE-RULE` error naming both.
- **Capacity** (`design/pile.py`, written from the standard itself, IS 2911 (Part 1/Sec 2):2010, whose scanned PDF I rendered and read: the clause and annex numbers in the code are the ones in that edition). B-1 (granular: Nq from Fig. 1 for bored piles, N-gamma by Vesic as IS 6403, K = 1 and delta = phi, the overburden capped at the critical depth 15 D to 20 D, B-1 note 6's 2 D into the sand under clay), B-2 (cohesive: Nc = 9, alpha from Fig. 2), B-4 (SPT: 13 N (L/B) Ap + N-bar As / 0.50, the end bearing at most 130 N Ap, silt 10 N and 0.60); FoS 2.5; uplift = friction + the buoyant pile weight over 3.0, ignoring the tip (6.3.2). The skin friction is summed in slices of 0.5 m. Checked in `tests/test_pile.py` (29): B-2 and B-1 by hand (the granular one to 1 % against a fine integral of the stress with the cap), uplift, the tip-below-clay rule, B-4, the lateral closed forms (T = (EI/nh)^(1/5), R = (EI/KB)^(1/4), y = H (e + zf)^3 / (12 EI) fixed head and /3 free, M = H zf / 2 and H zf), the figures at the points they were read at, the layouts and the shaft design. **The test caught one bug**: the Table 4 cut-off (a clay with qu under 25 kPa gives no lateral resistance) was in the message but not in the code.
- **Lateral** (Annex C, 6.5.2): the equivalent cantilever with the depth of fixity from Fig. 4 read at 7 points of e/T; short (L at most 2T), intermediate and long (4T or more) piles; the pile is fixed-headed under a rigid cap of three or more piles and free-headed as a pair (6.5.2.1); allowable head deflection 5 mm (a practice value); the moment reduction m of Fig. 5 taken as 1; the top layer governs.
- **Cap and group** (`design/pilecap.py`, `fdn.pile.cap`, parameters `pile` bored, `Dp`, `L`, `n`, `D`). Layouts for 2 to 6 piles at 3 D (6.6.2) with the long side along the larger moment; pile loads R = P/n +- Mx y / sum y2 +- My x / sum x2 over every service case (DL+LL and DL(+LL) +- E, the seismic ones at the basis's SBC increase) and both signs of the moments, with 10 % for cap and fill; compression and pull-out against the safe loads, the shaft's working stress (7.3.5), lateral shear against the 5 mm load, block failure for friction piles in clay throughout (6.7.3), and the shaft steel (lightest layout of 6+ even bars, 0.4 to 4 %, on the ring interaction table, links 8 at 150). The cap: bottom steel each way as the larger of bending at the column face and the truss-model tie T = sum R (x - b/4) / (0.9 d) (IS 456 has no strut-and-tie clause: the check says the tie is ACI 318 / EC2), 0.12 % minimum, one-way shear at d from the face with the pile reactions counting across +-Dp/2 (cl 34.2.4.2), punching at the column (the piles inside taken off) and at the worst pile (the cap edge cutting the perimeter), bearing 34.4, 300 mm above the pile tops, 75 mm embedment, 150 mm overhang, 60 mm cover; the bottom anchorage is an advisory. Selection searches the diameter, length and count (cheapest by pile volume first, fully designing up to 25 candidates until one passes); fixed parameters are kept and a failing fixed value is reported failing. `tests/test_pilecap.py` (41): the layouts and reactions close to the load, a pair worked by hand (the moment at the face, the tie, the shear from the pile's share across the section), the clauses on the chosen group, **no smaller group passes** (an exhaustive search over the candidates checks the engine's choice is the cheapest), fixed values kept, the failure paths (no data, bad data, driven piles, no length with a load test, a load nothing carries, and the flagged footing the pipeline writes for each), tension in a pile against the pull-out, the whole sample with four pile caps through the pipeline and every output (schedule, bars, BOQ, report, drawing, 3D parts), the type rule and the parameter ranges.
  - **A bug found while testing**: the block-failure check applied to any profile with a clay layer and counted only the clay's cohesion, so a pair in a 3 m clay crust over sand failed at 216 kN against 1320 kN. It now applies when every layer the pile passes through is cohesive.
- **In the engine**: the pipeline designs a pile cap for each column whose footing type is `fdn.pile.cap` (before the groups), flags a failed one like a planned type with its pad for reference (`FDN-PILE` note), flags a cap that crosses the plot line; `soil.base_springs` skips pile caps (the base stays fixed); the limitation sentences say what is designed. Outputs: results (shape `pilecap`, `detail.piles`, `detail.cap`, `reactions.piles`, `quantities.pile_*`, one 3D part per pile with role `pile`), bar schedule (cap mats, top mesh, pile cages: bars, circular links, 16 mm stiffener rings at 1.5 m), BOQ (RCC M25 in piles, boring by diameter in metres, reinforcement in piles), schedule, report, drawing (pile circles).
- **Viewer.** Types (`PileLayer`, `PileDetail`, `PileCapDetail`, basis fields), inspector rows (piles, safe load, worst load, lateral, shaft, cap steel and shear, concrete), the plan view draws the piles as dashed circles and the 3D view draws them below the cap, the basis table shows the pile data; `catalog.json` and the project schema regenerated; `structure.test.ts` expects the type designed with its five parameters.
- **The sample and the golden.** The sample has no pile cap, so no design number moved; the golden fixture was regenerated for three text fields only (the footing conventions and two limitation sentences, one of which had been stale since G2).
- **Not done / VERIFY:** Fig. 1 (Nq), Fig. 2 (alpha) and Fig. 4 (depth of fixity) were read from the printed curves (about 5 %, 3 % and 0.1); K = 1 for bored piles (the standard gives 1 to 1.5 for driven); the lower ends of the nh and k1 tables, with submerged nh the default; N from phi as 4 (phi - 28) when no N is given; the pile weight of 15 kN/m3 (buoyant); the 5 mm head deflection; the lever arm 0.9 d of the tie; 10 % for cap and fill; the 0.25 SBC seismic increase reused as the pile's 25 % for wind and earthquake; the top layer governing the lateral stiffness; the soil above the cap ignored; block failure only for piles in clay throughout; no settlement, no negative skin friction, no scour, no group effect on the lateral stiffness; a pair's moment about its own line is left to tie beams; pile-head springs are not in the frame (fixed base); a cap at the plot edge usually crosses the plot line and is flagged; the inspector and the plan and 3D drawing were typechecked, and the browser view is checked separately (below).

**Result (G4, 15 Dec 2026), branch `phase-g4-flat-slab` (off `phase-g3-piles`).** G4 is the flat plate and flat slab (drops and column heads) by the direct design method and punching shear with moment transfer, to IS 456 cl 31. Not in it: the equivalent frame method (cl 31.5, so a layout outside cl 31.4.1 is flagged, not designed), openings near columns, the marginal-beam reduction (cl 31.3.2), shear heads and studs, ribbed and waffle slabs (G5). The standard itself was read for this (the 2000 text from law.resource.org, extracted with PDFKit, the equation and Fig 16 pages rendered and read).

- **Design** (`design/flatslab.py`, `design/punching.py`). Strips of half a panel each side of each column line; clear span, M0 = Wu l2 ln²/8, the interior and end-span shares of cl 31.4.3 with αc from the columns above and below, the larger negative moment at a shared support, Table 17 and the cl 31.4.6 factor for pattern loading; column strip 75/100/60 % and middle strip the rest (cl 31.5.5); bars per metre with the 0.12 % minimum and the spacing limits, the negative section at the drop's thickness; span/depth on the longer span, x 0.9 without drops; the layout limits of cl 31.4.1 as flags with the reason. Punching: critical sections of four, three and two sides, J and the centroid from the geometry (checked against the closed forms of ACI 318 for interior and edge columns), α of cl 31.3.3, eccentricity of shear about the centroid, ks τc, shear links between ks τc and 1.5 τc on perimeters d/2 apart, the second check at the edge of a drop. The thickness (25 mm steps to 450) and the drop (0 to 200 mm, level-wide, flat slab with Auto only) are searched by least concrete; the drop is carried between pipeline passes like the thickness.
- **Frame.** An edge with no beam gives its load to its two end columns; slab strips (half the frame width, cracked to 0.25) are frame elements for lateral stiffness only and carry no gravity load, so the direct design stays authoritative; a column line with a beam gets no strip, and the beam takes its stiffness share of the lateral joint moment (`slab_share`). Drop weight is in the dead load, the columns are designed for the slab's gravity moments (cl 31.4.5, new `gd`/`gl` factors on the combinations), the two solvers give the same design.
- **Types and checks.** `slab.flat_plate` (`t`) and `slab.flat_slab` (`t`, `drop`, `head`) are designed and are never a project default; a flat panel's corners must be columns (`GEO-FLAT-CORNER`) and the edge-beam check no longer asks for beams under its edges.
- **Outputs and viewer.** Results carry `flat` on each slab and a `punching` list; schedules (slabs by strip, `schedule-punching.csv`), the bar schedule (strip bars with the lengths of Fig 16, punching links), quantities (drop panels), the framing plan text and the HTML report; the Inspector shows the strips, the bars and the punching table, a Punching schedule tab, and drop panels in the 3D view; `catalog.json` regenerated. The sample has no flat panel, so no design number moved and the golden fixture is unchanged.
- **Tests.** `test_punching.py` (15) and `test_flatslab.py` (31): the clause formulas and tables, a nine-panel plate worked by hand (M0 388.08 kN.m, the neighbouring end span's 0.699 at the shared support, strip shares), the cl 31.4.1 flags, a synthetic 3 x 3 plate and a 7.5 m flat slab through the pipeline (positions, thickness growth, a fixed thin plate failing at corner and edge columns, fixed drop and head, outputs), and both solvers. The engine suite is 669 passed on the Rust solver; the golden, pipeline and flat slab tests also pass on the Python solver; the viewer has 91 tests and `tsc` is clean.
- **Not done / VERIFY:** the strip width (0.5) and cracking (0.25), the 1.15 continuity factor, the 14 mm to the mean of the two layers for punching, the practice drop sizes; "1.5 τc" read as 1.5 x 0.25 √fck without ks; Fig 16 lengths as read from the scan, with the bottom bars simply run into the support; an edge beam's share of the punching shear is not taken off, and the exterior moment goes wholly to the column (conservative); the drop panel is level-wide and a sixth of the span each way; the plan editor does not hatch flat panels; no equivalent frame.

**Result (G5, 16 Dec 2026), branch `phase-g5-ribbed` (off `phase-g4-flat-slab`).** G5 is the ribbed (one-way joist) slab and the waffle slab on beams, and the waffle flat slab with solid heads on columns, to IS 456 cl 30 and 31. The standard was read for this (cl 30.1 to 30.7 and 31.1 from the 2000 text, extracted with PDFKit). Not in it: cross ribs (bridging), openings, block walls counted in the rib width for shear (cl 30.3), voided slabs, ribs along the long span or a choice of direction, a balcony on a long edge of a ribbed panel, vibration.

- **Design** (`design/ribs.py`, called from `design/slabs.py` and `design/flatslab.py`). The solid slab the ribs replace is analysed by the existing machinery (cl 30.2), with the ribbed self-weight (void fraction (s - bw)/s one way, squared for a waffle, plus permanent blocks, plus the solid heads of a waffle on columns); each rib takes the moment and shear per metre times its spacing. Sagging as a T rib (effective flange of cl 23.1.2, capped at the spacing, Annex G), hogging on the rib alone, with a **solid band** where the rib cannot carry it (length from M(x) = Msup - V x + w x²/2 = the rib's capacity), shear on bw d with links, deflection with the flanged-beam factor, minimum steel, the topping mesh; the cl 30.5 rules reported (never silently changed). Waffle on columns: DDM strips, bottom steel per rib, top steel through the solid head, the hogging check for the ribs at the head's edge and punching at the head's edge with eta = bw/s; (t, drop, head) searched by least concrete.
- **Frame and loads.** Self-weight in the dead load (`analysis/build.py`), the head carried between pipeline passes like the drop, strip stiffness of a waffle as the equal-inertia solid thickness; both solvers give the same design.
- **Types and checks.** `slab.ribbed` (`t`, `bw`, `s`, `Df`, `block`) and `slab.waffle` (`t`, `bw`, `s`, `Df`) are designed and may be project defaults; the new `slab.waffle_flat` (adds `head`) is column-supported and never a default (corner columns, no interior beams).
- **Outputs and viewer.** Results carry `rib` on each slab and `geometry3d.rib`; the bar schedule (rib bars counted per rib, solid bands, links, topping mesh), quantities (equivalent depth, solid extras, rib-side formwork, permanent blocks), slab schedule, report paragraph, drawing text; the Inspector shows the rib, weight against solid, ribs table and topping; the 3D view draws topping, ribs and heads; `catalog.json` regenerated.
- **Tests.** `test_ribs.py` (48): the closed-form weights, the cl 30.5 rules, the T section against the rectangular-block formula, the shear spacing against Vus, the solid band against its own moment equation, deflection factor, topping, the head-edge check, registry rules, ribbed and waffle buildings and a 7.5 m waffle flat slab through the pipeline (convergence, loads, fixed sizes, a fixed head), both solvers, the bar schedule and quantities. The engine suite is 717 passed on the Rust solver; the ribs, flat slab, golden and pipeline tests also pass on the Python solver; the viewer has 91 tests and `tsc` is clean. The sample has no ribbed panel, so no design number moved and the golden fixture is unchanged. The 3D view and the Inspector were checked in the browser on a 7.5 m waffle flat slab.
- **Not done / VERIFY:** the rib shear without the depth factor k of cl 40.2.1.1 and with half the bottom steel; the topping minimum (50 mm or a tenth of the clear spacing, BS 8110 practice); 0.85 bw d / fy as the minimum rib steel; the quarter-span fall of the hogging moment from the head and eta = bw/s with ks tau_c unchanged at the head's edge; the 0.9 span/depth factor for a waffle without a drop; the default head of a third of the shorter span; the topping mesh spacing (cl 26.3.3 with a slab's cover leaves d near 32 mm and gives 6 mm at 75 mm, heavier than usual practice); one depth per level; the spacing limit digit in cl 30.5 (garbled in the scan, 1.5 m used).

### Phase H: Interoperability (3–4 wk)

- IFC4 export with IfcOpenShell (mapping in 9.4), validated with `ifcopenshell.validate` and an IDS file in CI. **Done (H1, and the IDS in H4).**
- IFC in: an architect's IFC (walls, openings, spaces, storeys) read into the plan editor (9.4, "IFC in"). **Done (H4).**
- `plan.dxf` architecture export (round trip). **Done (H2).**
- DWG input through an ACadSharp sidecar. **Not started.**
- PDF sheets through the matplotlib backend. **Done (H3).**
- Pascal Editor scene importer. **Not started.**

**Result (H, 16 Dec 2026), branch `phase-h-interop` (off `phase-g5-ribbed`).** H is the output half of 9: the design as an IFC4 model, the drawn plan as an architectural DXF that the engine reads back, and the drawings as a PDF. Not in H1 to H3: DWG input (needs an ACadSharp .NET sidecar), the Pascal Editor importer, and IFC in with the IDS file, which are H4 below.

- **IFC** (`outputs/ifc.py`). Built from a `results@2` document, so a saved design exports without being run again. IFC4, or IFC4X3 (file schema `IFC4X3_ADD2`) with the same classes. `IfcProject` > `IfcSite` > `IfcBuilding` > `IfcBuildingStorey` (the foundation level at its negative elevation), an `IfcGrid`, one `IfcColumn` per column per storey, `IfcBeam` (BEAM, SPANDREL, and USERDEFINED PLINTH_BEAM with the ElementType on the type: ifcopenshell nulls an occurrence's PredefinedType when a type is assigned), `IfcSlab` FLOOR or ROOF (ribs, quarter solid heads and drop panels as extra extruded solids; BASESLAB for a raft), `IfcFooting` PAD, STRIP, FOOTING_BEAM (a strap), PILE_CAP, and `IfcPile` BORED (CAST_IN_PLACE in IFC4). Swept solids from `geometry3d`, metres, with `IfcColumnType` / `IfcBeamType` carrying a material profile set and usages. GlobalIds are `uuid5` of the member mark, so an unchanged member keeps its id between exports. Property sets: `Pset_ConcreteElementGeneral`, the `Pset_*Common` of each class, a `Stambh3D_Design` set (status, utilisation, bars, case, failing checks) and `Stambh3D_DesignBasis` on the project. Validated with `ifcopenshell.validate.json_logger` **with `express_rules=True`** (without the WHERE rules it finds nothing). Written by `write_all` as `model.ifc` when ifcopenshell is installed, with `manifest["ifc"]`; `p2s ifc <results.json|out folder> [--out F] [--schema IFC4|IFC4X3] [--check]`; an **IFC** button in the Results ribbon, shown when the server's job has a `model.ifc`.
- **Plan DXF** (`outputs/plan_dxf.py`). A sheet of the project (`PlanGraph` > `Plan`) in the layers the reader already uses: A-WALL (two face lines per wall piece, broken at openings), A-WALL-PATT (a solid hatch the reader ignores), A-DOOR (leaf and 90 degree arc), A-GLAZ (three lines), A-ANNO-ROOM (text at the seed), and the zone layers (closed polylines); `$INSUNITS` 6. Round trip DXF > `read_plan` > DXF > `read_plan` gives the same walls (centreline, thickness) and openings (kind, width), room names and zones on all three sheets of the G+4 sample, with no warnings. `POST /api/plan-dxf?sheet=` (stateless: the project@2 body in, a DXF download out), `p2s plan-dxf <project.json> [--out DIR] [--sheet NAME]`, and in the viewer `EXPORT DXF [sheet]` and a **DXF** button on the Draw ribbon.
- **PDF** (`outputs/pdf.py`). The structural DXFs through ezdxf's drawing add-on and matplotlib's `PdfPages`: A3 landscape, black on white, a page per sheet. **Not PyMuPDF (AGPL)**, so no `ezdxf[draw]`. Slow (about 2 s a sheet) and large (about 1.2 MB a sheet, text as outlines), so only on request: `p2s run --pdf`, `p2s pdf <folder>`, `write_all(..., pdf=True)`; matplotlib is an optional dependency (`pdf` extra).
- **Tests.** `test_ifc.py` (32): validity of both schemas and detection of a deliberately broken file, element counts, the spatial tree and elevations, units, grid tags, stable unique GlobalIds, the bounding box of a column, X and Y beams, a slab and a footing against `geometry3d`, predefined types, types and profile sets, psets, and hand-made raft, combined, strip, strap, circular, size-changing, piled, ribbed and waffle-flat cases; `test_interop.py` (15): the round trip, both wall directions with openings near either end, the 2 m rule, layers and symbols, the door swing, the fill, the API route, the CLI, PDF pages and the folder command. The bounding-box tests found a G5 bug, fixed in both the IFC and the 3D view: the edge ribs of a ribbed panel stuck out by half a rib width.
- **Not done / VERIFY (H1 to H3):** IFC has no reinforcement bars, structural analysis model (`IfcStructuralAnalysisModel`), lintels, walls or openings, and no quantity sets (Qto); the slab's rib and drop geometry is modelled as extra solids, not a profile with a void (a viewer such as Solibri may count the solids as separate volumes); IFC4X3 is written and validated but not opened in a second program; no real BIM tool (Revit, ArchiCAD, BlenderBIM) was available here to open `model.ifc`, so only the schema, the WHERE rules and the geometry bounding boxes were checked; the plan DXF loses sill and head heights (the reader derives them), the door swing side, and a plain opening wider than 2 m reads back as a break in the wall; only orthogonal walls are written (others are left out with a note); the PDF is a rendering of the DXF model space, not a layout with viewports and plot scales; ifcopenshell (LGPL) is an optional server-side dependency, about 164 MB installed.

**Result (H4, 16 Dec 2026), same branch `phase-h-interop`.** H4 is IFC in and the IDS: the half of 9.4 marked "later", and the IDS file the plan asked for in CI. Not in it: DWG input, the Pascal importer, IFC as a viewer format (ThatOpen), reading columns, beams, slabs or footings from an IFC.

- **IFC reader** (`ingest/ifc_plan.py`). The IFC counterpart of the DXF reader: `read(path)` gives a `Plan` per building storey (and the shapes and texts for tracing), `read_plan(path, name, storey)` mirrors the DXF call. The geometry is IfcOpenShell's own tessellation in world coordinates (metres whatever the file's unit, checked with a millimetre file), not each wall's axis or profile: a wall's footprint is the projection of its mesh, its centre line and thickness are the long axis and short side of the smallest rectangle round it (shapely's `minimum_rotated_rectangle`). Walls are put on the X and Y axes: the whole model is turned by the dominant wall direction (circular mean of 4x the angle, weighted by length, when 60 % of the wall length is within 3 degrees of it), moved to the origin if it is over 500 m away, and a wall still more than 3 degrees off is left out. Left out with a count: under 0.5 m high, thicker than 1 m, shorter than 0.2 m, thinner than 40 mm. Walls lying on another (within 20 mm, 90 % inside it) are merged and take its openings. Openings come from `IfcRelVoidsElement` and `IfcRelFillsElement` (the filler's solid, else the opening's), measured along the wall as it ends up after the DXF reader's own end-snapping (`_snap_ends`), with sill and head from the model; doors and windows that fill no opening go to the wall they stand in, by distance. Rooms are `IfcSpace` (long name first, a point inside the room by `representative_point`); zones are stairs, `IfcTransportElement` ELEVATOR and spaces named balcony, veranda, parking, garage, driveway, stair or lift (not lobbies, foyers, machine rooms), with no room name for an open zone. Storeys are taken from containment or aggregation; a file without storeys is one "Level 0".
- **Where it plugs in.** `underlay.ifc_underlay` gives the same response as `dxf_underlay` plus `storey`, `storeys` (name, elevation, wall, opening and room counts), `rotation` and `ignored`, so the viewer's UNDERLAY and IMPORT work unchanged for an `.ifc`; `POST /api/underlay/ifc?storey=` (100 MB limit, run in a thread pool, 501 if ifcopenshell is missing); `p2s ifc-plan model.ifc [--out DIR] [--storey NAME]` writes one `plan-<storey>.dxf` each; in the viewer `UNDERLAY` takes `.ifc` and `UNDERLAY STOREY name` re-reads another storey of the same file (the file is kept in memory with the underlay). Checked in the browser on a two-storey model turned 30 degrees and 4 million metres from the origin: the underlay, IMPORT, the storey switch and the wrong-name error all behave.
- **IDS** (`outputs/ids.py`, `outputs/stambh3d.ids`). Ten specifications in IDS 1.0 for IFC4 and IFC4X3: concrete and steel grade (patterns `M25`, `Fe500`) on every column, beam, slab, footing and pile; the design record (mark, status); a name and a material; containment in a storey; the common property sets; beam span; slab kind; utilisation of columns and beams; storey elevation; the design basis on the project. The XML is checked in and a test keeps it equal to what `build()` writes; `check`/`summary` run it with `ifctester` (any other IDS file can be given); `p2s ifc --check` prints it and fails on it; `write_all` puts `ifc.ids` in the manifest. The first run found a real gap in the export: the strap, the second pad of a strap footing and the piles had no concrete property set. Fixed in `ifc.py`.
- **Tests.** `test_ifc_in.py` (29): the room read in metres and millimetres, turned, far away, in IFC2X3, with no storey; openings (reversed walls, plain, loose doors, overlaps); what is left out and counted; duplicate walls and the cases that are not duplicates; zones and room names; storeys and their elevations; the underlay response, the plan graph, the DXF round trip, the API route and the command line. `test_ids.py` (17): the file equals the code, the sample passes both schemas, and each omission (grade missing, wrong grade form, status, concrete pset of a footing part, no storey, no material, slab kind, design basis, storey elevation) fails by name, many failures are summarised, another IDS can be used, the command line. The fixtures are built with IfcOpenShell's API (`tests/ifc_build.py`).
- **Not done / VERIFY:** no real architect's IFC (Revit, ArchiCAD) was available, only files written by IfcOpenShell's API, so odd exports (mapped items with shear, curved walls, walls modelled as meshes, multi-storey walls contained in the lowest storey, units in feet) are covered by the approach but not by a test; curved and sloping walls are not read, a wall spanning two storeys is in the storey that contains it; the zone words are English only; the IDS says what Stambh3D needs of its own export, not what any code requires; ifctester pulls in Flask, requests and odfpy (it is meant for a BIM coordinator's workstation, not for the server's hot path), so it is an optional extra.

### Phase I: Other materials (tier 3, on demand)

| Type | Effort | Note |
|---|---|---|
| IS 800 steel columns and beams | 4–6 wk | Osdag as clause reference (LGPL: re-implement, do not copy); IS 808 section table |
| Masonry columns (IS 1905) | about 2 wk | |
| Timber (IS 883) | about 2 wk | |
| Precast and hollow-core (IS 15916) | 4–6 wk | Plus vendor tables |
| Composite (IS 11384:2022) | 6–8 wk | |
| Post-tensioned and prestressed (IS 1343) | 8–12 wk | Staged analysis |
| Bubble deck | — | Needs vendor data |

Until then these types are selectable, drawn, carried in the analysis, and reported as *not designed*.

### New dependencies, by phase

| Phase | Engine (Python) | Viewer (npm) | Licence |
|---|---|---|---|
| A | — | — | — |
| B | — | `immer`; dev: `vitest`, `@playwright/test`; maybe `@pascal-app/core` (pinned, after the spike) | MIT |
| E | test: `structuralcodes`, `concreteproperties`; runtime: `sectionproperties` | — | Apache-2.0, MIT, MIT |
| G | `PyNiteFEA` moves from dev to runtime (3.2.2 and numpy 2.5.5 already installed) | — | MIT |
| H | `ifcopenshell` and `ifctester` (server only) | 0.9.0.post1 and 0.9.0 installed, optional (`ifc` extra); the reader also uses shapely, which ifcopenshell already requires | LGPL-3.0+ (fine server-side, not bundled) |
| H | ACadSharp sidecar (.NET) | — | MIT |

---

## 13. Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Scope.** About 45 type variants across 4 families, each needing engineering verification | One unverified type in a signed drawing is a liability | Status levels (designed, checked, flagged, planned) in the registry. A type ships as *designed* only with its benchmark set (section 11). The UI shows the status on every pick |
| **Code tables** | New types bring new tables: IS 2911 pile capacity factors, IS 800 buckling curves, IS 1343 losses, IS 11384 composite rules | Transcribe into `engine/p2s/codes/` marked `VERIFY` as today. A licensed BIS copy is needed before a type moves to *designed* |
| **Editor scope creep** | A floor-plan editor can grow into a whole CAD product | Draw only what the structure needs: walls, openings, rooms, zones, levels, grids and dimensions. No furniture, textures, roofs beyond flat, or rendering |
| **Licences** | GPL/AGPL/LGPL code cannot be bundled into a closed web app without consequences (appendix A) | Use only MIT, BSD, Apache or ISC code in the shipped product. GPL projects (desktop CAD and BIM suites) are reference only; we read ideas, never copy code |
| **Skewed and curved walls** | The engine frames orthogonal plans only, and users will draw angled walls | Phase B allows drawing them but marks them non-structural. Skew framing is its own later work item |
| **Plate FE correctness** | Raft and flat-slab plate models are easy to get subtly wrong | Ship the code methods first (IS 2950 rigid raft; IS 456 cl 31 direct design and equivalent frame). FE is an optional cross-check, gated by patch and convergence tests |
| **Soil data** | Raft springs and pile capacity need soil parameters most users lack | Ask for the geotechnical report's values with clear defaults. Results are flagged *assumed soil data* until values are entered |
| **Results schema change** | Old `results.json` files and the viewer must keep working | `results@2` only adds fields. The viewer reads both; a test opens a stored `results@1` |
| **Browser performance** | Big plans in SVG may slow down | Budgets in section 11. If SVG fails the 2,000-wall budget, move the model space to a canvas or WebGL layer behind the same tool API |

---

## 14. Decisions needed from you

| # | Decision | Recommendation | What changes if you choose otherwise |
|---|---|---|---|
| 1 | **Licence model.** Will Stambh3D stay closed-source (SaaS and/or desktop)? | Assume closed-source. Ship only MIT, BSD, Apache or ISC code; MPL and LGPL only server-side or unmodified. | If it goes open source under GPL, Sweet Home 3D and LibreCAD code become usable, but the plan does not depend on them |
| 2 | **Editor base** | Our own editor in the existing CAD shell, after a 3-day spike on Pascal Editor's MIT core (section 7) | Forking Pascal Editor saves kernel time but brings R3F, WebGPU, zustand singletons and a Next-based editor shell next to ours |
| 3 | **Engine order** | Footings tier 1 first (D), then the section kernel with columns (E), then beams (F), then raft, piles and flat slab (G) | Columns or beams first would put the 2–3 week kernel at the front |
| 4 | **Raft and pile soil data** | Ask for the geotechnical report's values (ks, c, φ, N per layer), with clear defaults and an *assumed soil data* flag | Without soil data the raft is designed by the rigid method only, and piles from a user-entered capacity only |
| 5 | **Other materials** (steel, composite, precast, PT, masonry, timber) | Selectable and drawn but *not designed* in year 1; steel (IS 800) first when demand appears | Bringing steel forward adds 4–6 weeks before G |
| 6 | **Flat slabs in seismic zones** | Flagged until shear walls exist; walls are outside this plan | Supporting flat slabs fully needs a shear-wall module (separate plan) |
| 7 | **DWG input** | ACadSharp sidecar (MIT) in phase H; DXF only until then | The paid in-browser parser ($3k + $1.5k/yr) avoids a server step |
| 8 | **Desktop build** | Keep the requirements doc's Windows desktop plan. It rules out GPL command-line tools, even as separate processes | Pure SaaS would allow GPL CLIs server-side |

---

## Appendix A: Repositories and libraries surveyed

All checked on 10 Dec 2026. ★ = GitHub stars.

| Project | Licence | ★ | Latest | Use in Stambh3D |
|---|---|---|---|---|
| **Floor-plan editors** | | | | |
| pascalorg/editor (`@pascal-app/core`, `viewer` 1.1.6) | MIT | 26,125 | Dec 2026 | Ideas; 3-day spike on headless core; scene importer (H) |
| laurent512/opencalque | MIT | 178 | Dec 2026 | Ideas (seed rooms, wall ends, op edits) |
| laanlabs/openPlan3D | MIT | 388 | Dec 2026 | Ideas (floor model) |
| cvdlab/react-planner (archef2000 TS fork) | MIT | 1,492 | 2019 (fork 2026) | Ideas (vertex graph, inner-cycle rooms) |
| furnishup/blueprint3d (blueprint-js, blueprint3d-modern) | MIT | 2,011 | 2016 | Ideas (half-edge wall faces) |
| archilogic-com/floor-plan-engine | not public; SDK proprietary | — | — | Concept only (Space Graph) |
| Sweet Home 3D / SweetHome3DJS | GPL-2.0+ | — | 7.5.2 (2024) | Format reference only |
| irongollem/wallgraph, truedraft-cad | AGPL-3.0 | 4–7 | 2026 | Do not use |
| **CAD, BIM, DXF, IFC** | | | | |
| mozman/ezdxf | MIT | 1,573 | 1.4.5 | Keep: DXF read/write, JSON underlay backend. Avoid the `[draw]` extra (AGPL PyMuPDF) |
| IfcOpenShell | LGPL-3.0+ | 3,039 | 0.9.0 | IFC export, server-side (H) |
| ThatOpen engine_components / fragments | MIT | 776 / 236 | 3.6.2 | Optional IFC viewing later |
| ThatOpen engine_web-ifc | MPL-2.0 | 1,117 | 0.0.81 | With the above, if used |
| gkjohnson/three-mesh-bvh | MIT | 3,613 | 0.10.1 | Not needed at our scale |
| microsoft/maker.js | Apache-2.0 | 2,053 | npm 0.19.2 | Not needed (ezdxf covers DXF) |
| `@tarikjabiri/dxf` (dxfjs/writer) | MIT | 127 | 2.10.1 | Optional browser DXF export |
| `dxf` (skymakerolof) | MIT | 404 | 5.3.1 | Optional instant DXF preview |
| gdsestimating/dxf-parser | MIT | 564 | 1.1.2 (2021) | Not needed |
| gdsestimating/three-dxf | MIT, but depends on GPL-3.0 `@dxfom/mtext` | 646 | 1.3.1 | Avoid |
| vagran/dxf-viewer | MPL-2.0 | 597 | 1.0.51 | Not needed (pins its own three 0.186) |
| mlightcad | MIT core; DWG parser GPL or paid | 1,339 | 1.8.4 | Paid DWG option only |
| DomCR/ACadSharp | MIT | 956 | 3.8.67 | DWG reader sidecar (H) |
| LibreDWG, LibreCAD / libdxfrw | GPL-3.0, GPL-2.0 | 1,713 / 6,689 | 2026 | Avoid (desktop build distributes) |
| FreeCAD BIM, FreeCAD-Reinforcement | LGPL-2.1+ | 36.4k / 72 | 26.3 / v0.6 | Reference: type/occurrence split, BBS layout |
| **Structural design and analysis** | | | | |
| fib-international/structuralcodes | Apache-2.0 | 314 | 0.7.3 | Model for the Rust section kernel; test oracle |
| robbievanleeuwen/concrete-properties | MIT | 257 | 0.8.0 | Test oracle (capped at Puz) |
| robbievanleeuwen/section-properties | MIT | 578 | 3.10.2 | Runtime: J, principal axes, steel sections |
| JWock82/Pynite (PyNiteFEA) | MIT | 803 | 3.2.2 | Today's test oracle; runtime plate models (G) |
| ccaprani/pycba | AGPL-3.0 | 131 | 1.0.2 | Do not use |
| anaStruct | GPL-3.0 / LGPL-3.0 (conflicting) | 479 | 1.7.1 | Do not use |
| OpenSees / OpenSeesPy | UC custom, non-commercial | 868 / 298 | 3.8.0 | Internal validation only |
| osdag-admin/Osdag | LGPL-3.0 text (GitHub: none) | 45 | 2025 master | IS 800 clause reference and IS 808 section data; re-implement |
| Pravin-surawase/structural_engineering_lib | MIT | 11 | 0.32.1 | Second opinion on test vectors |
| satish-annigeri/rcdesign | MIT | 10 | 0.4.18 | Reference |

---

## Appendix B: Clause index

Checked against the code text unless marked (u). Every clause below is cited in section 6.

| Standard | Clauses | Used for |
|---|---|---|
| IS 456:2000 | 22.4.1, 22.5.1, 22.7, 37.1.1 | Pattern loading, coefficients, redistribution |
| | 23.1.1(b), 23.1.2, Annex G | T and L beams |
| | 23.2.1 (7 / 20 / 26) | Span/depth |
| | 24.2, 24.4.1, 24.5, Annex D (D-1.2, D-1.8 to D-1.11, Tables 26, 27) | Slabs |
| | 25.1.2, 25.3.1, 25.3.2, 25.4, Annex E | Columns: slenderness and eccentricity |
| | 26.3.3 (u), 26.5.1.7, 26.5.2.1, 26.5.3.1, 26.5.3.2 (sub-items (u)) | Detailing |
| | 30.1–30.7 | Ribbed, hollow-block, voided slabs |
| | 31.2.1–31.2.3, 31.3.3, 31.4.1, 31.4.2.2, 31.4.3.2, 31.4.3.3, 31.4.4, 31.5, 31.5.2, 31.5.5, 31.6.1, 31.6.2.2, 31.6.3.1, 31.6.3.2, 31.7.1–31.7.3 | Flat slabs and punching |
| | 34.1.1, 34.1.2, 34.2.3.1, 34.2.3.2, 34.2.4.1(a), 34.2.4.2, 34.4, 34.5.2 | Footings |
| | 39.1(b), 39.3, 39.4, 39.4.1, 39.5, 39.6, 39.7.1, 39.7.1.1 | Column strength |
| | 40, 40.2.1, 41.3.1, 41.4.2 | Shear and torsion |
| IS 13920:2016 | 6.1.3, 6.2.1(b), 6.2.2, 6.3.3, 6.3.5, 6.3.5.2; 7.1.1, 7.2.1, 7.6.1(a)(b), 7.6.1(c) coefficient (u); 9.1.1 | Ductile detailing, strong column–weak beam, joints |
| IS 2911 (Part 1/Sec 2):2010 | 6.3.1.1 and Annex B (B-1, B-2, B-4, B-7, B-8), 6.3.2, 6.4, 6.5.1, 6.5.2 and Annex C, 6.6.1–6.6.2, 6.7, 6.8.2, 6.11.1, 6.11.4, 6.12.1, 6.12.5–6.12.7, 7.3.3 | Bored piles and caps |
| IS 2950 (Part 1):1981 | 4.4, 4.5.2, 5.1.1, 5.1.3, 5.2.1, 5.2.1.1, Appendix B (ks), Appendix C (λ, K) | Rafts |
| IS 1904:1986 | 7.2, Table 1 | Strip footing depth; settlement limits |
| IS 1893:2016 | 7.10 (in use today), 7.12.1 (u), 7.12.2 (u), Table 9 note on flat slabs (u) | Open storey, footing ties, projections, flat-slab systems |
| IS 800:2007 | Table 2, 3.8, 7.1.2–7.1.2.2, 7.2.2, 7.4.1, 8.2.1.2, 8.2.2, 8.3.1, 8.3.3, 8.4, 8.4.2, 9.2.2 (checked through Osdag); 9.3.1, 9.3.2, Table 6 (u) | Steel |
| IS 1343:2012, IS 15916:2010, IS 11384:2022, IS 1905, IS 883, IS 4326:2013, IS 3370, SP 20 | all (u) | Phase I types and practice rules |

---

## Appendix C: Catalogue keys

```
fdn.isolated.pad   fdn.isolated.sloped   fdn.isolated.stepped
fdn.combined.rect  fdn.combined.trapezoidal  fdn.strap
fdn.strip.wall     fdn.strip.column
fdn.raft.flat      fdn.raft.beam_slab
fdn.pile.cap       pile.bored  pile.driven_precast  pile.under_reamed

col.rc.tied   col.rc.helical   col.steel   col.composite   col.precast
col.prestressed   col.masonry   col.timber
  shapes: rect · circle · L · T · steel(IS 808 designation) · polygon
  base:   fixed · pinned

beam.rc   beam.steel   beam.psc   beam.composite   beam.timber
  section: rect · T · L (flange auto) · I/H · channel · box
  ends:    auto · pinned · free      (simply supported, cantilever and overhang follow)
  role:    floor · plinth · lintel · tie · spandrel

slab.auto   slab.one_way   slab.two_way   slab.cantilever
slab.flat_plate   slab.flat_slab   slab.ribbed   slab.waffle
slab.voided   slab.hollow_core   slab.precast   slab.composite_deck   slab.pt
  modifier: sunken (depth, fill)
```
