# Stambh3D user guide

How to go from an architect's plan to a checked structural design, and how to do each thing along the way.

Stambh3D turns a floor plan into a framed structure (columns, beams, slabs, footings), analyses it in 3D, and designs every member to the Indian Standards (IS 456, IS 13920, IS 1893, IS 875). **Every output is a draft.** A registered structural engineer must review it and sign it.

## Contents

1. [The workflow in one page](#1-the-workflow-in-one-page)
2. [Install and start](#2-install-and-start)
3. [Find your way around the screen](#3-find-your-way-around-the-screen)
4. [The command line](#4-the-command-line)
5. [Start a project](#5-start-a-project)
6. [Draw the plan](#6-draw-the-plan)
7. [Trace a DXF or an image](#7-trace-a-dxf-or-an-image)
8. [Save, open and export](#8-save-open-and-export)
9. [Frame the structure](#9-frame-the-structure)
10. [Choose member types and set sizes](#10-choose-member-types-and-set-sizes)
11. [Design and read the results](#11-design-and-read-the-results)
12. [Use it without the viewer](#12-use-it-without-the-viewer)
13. [Command reference](#13-command-reference)
14. [Mouse and keyboard](#14-mouse-and-keyboard)
15. [When something goes wrong](#15-when-something-goes-wrong)
16. [What it does not do yet](#16-what-it-does-not-do-yet)

---

## 1. The workflow in one page

The viewer has three **workspaces**. You switch between them with the **Draw | Frame | Results** buttons in the title bar, or by typing `DRAW`, `FRAME` or `RESULTS`.

| Step | Workspace | What you do | Needs the server? |
|---|---|---|---|
| 1 | Draw | Start from a template or a blank sheet. Draw walls, doors, windows, rooms and zones, or trace a DXF. Set the levels. | No |
| 2 | Frame | Press **Frame plan**. The engine places columns, beams, slab panels and footings. Edit them and pick their types. | Framing: yes. Editing: no |
| 3 | Frame | Press **Design**. The project is saved, designed on the server, and the results open. | Yes |
| 4 | Results | Check every member: utilisation, 3D, analysis, schedules, notes. Go back to Frame to change something, and design again. | No (once the results are loaded) |

Your drawing and your structure live in one **project document** (`project.json`). Undo (`Ctrl+Z`) covers both the plan and the structure.

## 2. Install and start

You need Python 3.11 or newer, and Node.js to build the viewer.

```bash
cd plan2struct
uv venv .venv && uv pip install --python .venv/bin/python -e "engine[dev]"
cd viewer && npm install && npm run build && cd ..
```

Start the app:

```bash
.venv/bin/python -m p2s serve
```

Open **http://127.0.0.1:8765/viewer/** in your browser. Use `--port 9000` if 8765 is taken.

**What needs the server.** Drawing, editing the structure, checking, and reading results all work in the browser alone. These need the server: `SAVE`, `PROJECTS`, DXF underlays, `AUTOFRAME` and `REGEN`, and `DESIGN`. If a command needs it and there is none, the command line says so and tells you what to do instead (for example, `EXPORT` downloads the project instead of `SAVE`).

**Updating.** The server runs the code it started with. After you update Stambh3D, stop `p2s serve` and start it again, or the new features will not be there.

## 3. Find your way around the screen

```
┌ title bar:  app menu · quick access · [Draw | Frame | Results] · project name · DRAFT notice ┐
├ ribbon:     tabs, each with groups of buttons                                                ┤
├──────────────┬───────────────────────────────────────────────┬──────────────────────────────┤
│ left palette │              drawing area                     │ Properties                   │
│ (levels or   │                                               │ (what you selected)          │
│  layers)     │                                               │                              │
├──────────────┴───────────────────────────────────────────────┴──────────────────────────────┤
│ view tabs:  Draw plan · Draw 3D · Frame plan · Plan · 3D · Analysis · Schedules · Notes      │
├ command line ─────────────────────────────────────────────────────────────────────────────────┤
└ status bar: cursor X,Y · GRID · SNAP · XHAIR · scale · problems ... palettes · theme ─────────┘
```

- **Title bar.** The three workspace buttons are in the middle. The small icons at the left open a file, undo, redo and show the command list.
- **Ribbon.** Tabs across the top, groups of buttons under them. Hover any button for what it does and the command it runs. Double-click a tab to hide or show the ribbon.
- **Drawing area.** The plan or 3D model. The coordinate-system icon in the corner shows X (red) and Y (green).
- **Properties** (right). Shows whatever is selected, and lets you change it. Toggle it with the **Properties** button in the status bar.
- **View tabs** (bottom of the drawing area). **Draw plan** and **Draw 3D** belong to Draw; **Frame plan** is the Frame workspace; **Plan, 3D, Analysis, Schedules, Notes** belong to Results.
- **Command line.** Type commands here. Every button also runs a command, so you can learn the typed form from the button's tooltip. The log above the input records what happened.
- **Status bar.** Toggles for the drawing aids (`GRID`, `SNAP`, `XHAIR`, and in Draw `ORTHO`, `POLAR`), the problem counts, and the palette and theme buttons.
- **Theme.** `THEME LIGHT`, `DARK` or `SYSTEM` for the interface. `BACKGROUND LIGHT` or `DARK` for the drawing area.

## 4. The command line

You do not have to use it, but it is the fastest way to do exact things.

- **Start typing anywhere** on the drawing and the letters go to the command line.
- **Commands have short aliases.** `WALL` is `W`, `COLUMN` is `CN`, `AUTOFRAME` is `AF`. `HELP` lists everything with its aliases. Suggestions appear as you type; `Tab` completes the first one.
- **Enter** runs the line. On an empty line, **Enter** ends the running tool, or repeats the last command if none is running. **Esc** cancels the running tool, then clears the selection.
- **Up and down arrows** step through your earlier commands.

### Typing points and lengths

While a drawing tool waits for a point you can click, or type:

| You type | It means |
|---|---|
| `4.2,3.6` | The point x = 4.2 m, y = 3.6 m |
| `@3,0` | 3 m right and 0 m up from the last point |
| `@4<90` | 4 m long at 90° (up). Angles go anticlockwise from the +X direction |
| `5.4` | 5.4 m from the last point, in the direction the cursor is pointing |
| `4.2x3.6` | In `ROOMRECT`: the room's width and depth |

All lengths are in metres, except wall thickness (`T 230`, in mm) and parameters whose unit is mm.

## 5. Start a project

### From a template

Type `NEW`, or press **New** on the Draw ribbon. Pick one:

| Template | What you get |
|---|---|
| Blank | One empty sheet, with a plinth, a first floor and a roof |
| 1BHK house | 7.8 × 7.2 m: living, bedroom, kitchen, toilet, utility |
| 2BHK house | 10.8 × 8.4 m: two bedrooms and a balcony |
| 3BHK house | 12.0 × 10.2 m: three bedrooms |
| Row of shops | 18 × 12 m, three 6 m shops, four storeys |
| G+4 apartments (sample) | The bundled sample: a stilt parking floor and four floors of two 2BHK flats |

`NEW` replaces what you have open, but `UNDO` brings the old project back.

### Levels and sheets

Open the **Levels & sheets** palette from the Draw ribbon. It holds the project's name, levels and sheets.

- **Levels** are the plinth, the floors and the roof, from the bottom up. Each has a height `z` (m), a kind (`plinth`, `floor` or `roof`), and **Walls from**: the sheet whose walls stand on that level.
- **Add storey** (`STOREY`) adds a 3 m floor under the roof.
- **Sheets** are the different floor plans. A building where every floor is the same needs one sheet. A building with parking on the ground floor and flats above needs two. Make a new sheet with **Blank** or **Copy** (which starts from the sheet you are drawing). Switch the sheet you are drawing with the sheet list on the ribbon, or `SHEET name`.
- **Structure sheet.** One sheet's walls are used to place the columns. Pick it with the radio button next to the sheet. It should be the sheet that shows the full set of structural walls, usually the typical floor.

## 6. Draw the plan

Switch to **Draw** (`DRAW`). Each tool below stays active until you press **Enter** or **Esc**.

### Walls

`WALL` (`W`). Click the first point, then each next point. Walls are drawn on their **centre-lines**.

- Type `T 230` to set the thickness to 230 mm, or `T` alone to step through the presets (115, 150, 230, 300 mm). The ribbon also has a thickness list.
- Type `C` to close the outline back to the first point. Type `U` to undo the last point.
- **Which walls are structural?** Walls 200 mm or thicker place the columns where they meet. Thinner walls are partitions: the engine carries them on the slab as an equivalent load and notes each one, but they place no columns. Use 230 mm for the outer and main internal walls and 115 mm for partitions.

### Rooms

- `ROOMRECT` (`RR`): click a corner, then the opposite corner (or type `4.2x3.6`), then type the room's name. It draws the four walls and the name.
- `ROOM` (`RM`): click inside a closed outline of walls, then type its name.

**Room names matter.** The engine reads the name to choose the imposed load on the slab (IS 875 Part 2). It looks for these words anywhere in the name, case ignored:

| Word in the name | Treated as | Load (kN/m²) |
|---|---|---|
| balcony, sit out | balcony | 3.0 |
| toilet, bath, wc | toilet | 2.0 |
| kitchen | kitchen | 2.0 |
| lobby, passage, corridor | lobby | 3.0 |
| stair | stair | 3.0 |
| lift machine, machine room | lift machine room | 5.0 |
| lift | lift | 0.0 |
| shop | shop | 4.0 |
| office | office | 2.5 |
| terrace | roof | 1.5 |
| parking, stilt | parking | 2.5 |
| anything else (bedroom, living, dining…) | general room | 2.0 |

A slab panel that holds several names takes the largest load. **A name the engine does not recognise is quietly treated as a general room, with no warning**, so check that a shop or office is called one.

### Doors, windows and openings

`DOOR` (`DR`), `WINDOW` (`WN`) and `OPENING` (`OP`). Click a wall to place one. Type a style before you click (`D1`, `D2`, `MD` for doors; `W1`, `W2`, `V1` for windows) or type a width in metres. The engine takes each opening out of the wall's weight.

### Zones

`ZONE` (`ZN`), followed by a kind: `BALCONY`, `STAIR`, `LIFT`, `PARKING`, `DRIVE` or `PLOT`. Click two corners, or type `P` to click the corners of a polygon and press Enter. Zones tell the engine about balconies (which become cantilever slabs), stair and lift wells, parking, and the plot boundary.

### Edit what you drew

Click something to select it; drag a box to select several. A box dragged **left to right** selects what is fully inside; a box dragged **right to left** selects whatever it touches. Hold **Shift** to add to the selection. The Properties palette shows what you selected and lets you change its numbers, names and kinds.

| Command | What it does |
|---|---|
| `MOVE` (`M`), `COPY` (`CO`) | Pick a base point, then a second point, a length or `@dx,dy` |
| `ROTATE` (`RO`) | Pick a base point, then an angle in degrees |
| `MIRROR` (`MI`) | Pick two points for the mirror line |
| `OFFSET` (`OF`) | Type a distance, pick a wall, pick the side |
| `TRIM` (`TR`), `EXTEND` (`EX`) | Cut a wall back to another, or extend it |
| `SPLIT` (`BR`), `JOIN` (`J`) | Split a wall at a point, or join two walls in line |
| `ERASE` (`E`) | Erase the selection, or click things to erase. The `Delete` key does the same |
| `UNDO` (`U`), `REDO` | `Ctrl+Z`, `Ctrl+Y` |

### Aids

| Aid | Key | What it does |
|---|---|---|
| `SNAP` | F3 | Snaps to endpoints, midpoints, intersections, perpendiculars, wall faces and the nearest point |
| `GRID` | F7 | Shows a grid; points snap to it when nothing else is close |
| `ORTHO` | F8 | Keeps new walls on the X and Y axes. Keep it on: the engine frames orthogonal plans only |
| `POLAR` | F10 | Tracks angles in steps of 15, 30, 45 or 90 degrees |

### See it in 3D

**3D view** on the Draw ribbon (or `3D`) shows the walls and slabs you drew, live. `PLAN` goes back.

### Check the plan

`CHECK` lists what is wrong with the drawing. **Blocking** problems (overlapping walls, a wall with no length, an opening that runs past the end of its wall, a level that names a sheet that does not exist, no walls on the structure sheet) must be fixed before framing. The status bar shows **✓ ready to frame** when there are none; **NEXT** jumps to each problem.

## 7. Trace a DXF or an image

If you have the architect's plan, you do not need to redraw it.

1. In Draw, press **Underlay** (`UNDERLAY`) and choose a `.dxf`, `.ifc`, `.png`, `.jpg` or `.webp` file. DXF and IFC need the server (and IFC needs `ifcopenshell` installed on it).
2. **Scale it.** `CALIBRATE`: click two points a known distance apart on the underlay, then type that distance in metres. A DXF arrives in its own units (the command line shows them), so it is usually right already; calibrate it if the size looks wrong. An image is placed 20 m wide as a guess, so it always needs this.
3. **Position it.** `ALIGN`: click a point on the underlay, then where that point should be. `UNDERLAY ROTATE 90` turns it. `UNDERLAY RESET` puts it back as it arrived.
4. **Either trace it** with the wall tools, **or import it**. If the DXF has walls on the usual layers (or the IFC has walls), the command line says how many walls, openings and room names it found. `IMPORT` puts them on the sheet for you to edit. `IMPORT !` replaces walls already there; `UNDO` brings them back.
5. `UNDERLAY FADE 0.3` makes it fainter, `UNDERLAY OFF` hides it, `UNDERLAY REMOVE` takes it away. Underlays are kept in memory, not in `project.json`, so you attach them again after reopening a project.

### An architect's IFC

An IFC underlay shows **one storey at a time**: the one with the most walls, unless you name another. The command line lists the storeys with their wall counts; `UNDERLAY STOREY First floor` shows another one (the name is not case sensitive), and `IMPORT` then puts that storey's walls on the sheet. For a building with several different floors, make one sheet per floor and import each.

What it reads, per storey:

| In the IFC | On the sheet |
|---|---|
| `IfcWall` (and the standard case) | A wall on its centre-line, the thickness of the footprint |
| `IfcDoor`, `IfcWindow` in an opening, or an opening with nothing in it | A door, window or plain opening, with its sill and head heights from the model |
| A door or window that fills no opening | The same, put in the wall it stands in; left out, with a note, if it stands in none |
| `IfcSpace` | A room name (the long name if there is one), placed inside the room |
| A space named balcony, veranda, parking, garage or driveway | A zone of that kind (no room name for these: they have no walls round them) |
| An `IfcStair`, a lift (`IfcTransportElement` ELEVATOR) or a space named stair or lift | A stair or lift zone. A name with lobby, foyer or machine in it is a room, not the shaft |

The geometry is read from the model's solids, so it does not matter how the architect drew a wall. Walls that lie on other walls are merged into them (with their openings). Three things are changed to fit the engine, and the command line says so each time: a building drawn at an angle is **turned to put its walls on the X and Y axes**; a model far from the origin (georeferenced) is **moved to it**; and a wall that is still more than 3 degrees off an axis, under 0.5 m high (parapets, kerbs), thicker than 1 m or shorter than 0.2 m is **left out**, with a count. Columns, beams, slabs and footings in the IFC are not read: the engine designs its own, and the line tells you how many there were. IFC2X3, IFC4 and IFC4X3 files are read; a file bigger than 100 MB is refused.

From a terminal, `p2s ifc-plan building.ifc --out plans` writes one architectural DXF per storey (`plan-<storey>.dxf`, with `--storey name` for one), which `p2s run` and the DXF importer read like any other.

**DXF layers the importer reads:** walls on `A-WALL` (or `WALL`, `WALLS`) as pairs of parallel face lines, 90 to 400 mm apart; doors on `A-DOOR`; windows on `A-GLAZ`, `A-WIND` or `WINDOW`; room names as text on `A-ANNO-ROOM` (or `ROOM`, `ROOM-NAME`, `A-AREA-IDEN`); zones as closed rectangles on `A-BALC`, `A-STAIR`, `A-LIFT`, `A-PARK` or `A-PLOT`.

## 8. Save, open and export

| Command | What it does |
|---|---|
| `SAVE` (`Ctrl+S`) | Saves a **new revision** of the project on the server. The first save makes the project and gives it an id |
| `SAVE NEW` (`Ctrl+Shift+S`) | Saves it as a new project, leaving the old one alone |
| `PROJECTS` | Lists the projects saved on the server |
| `PROJECTS id` or `PROJECTS id 2` | Opens a project (the latest revision, or revision 2). Add `!` to drop unsaved changes |
| `EXPORT` | Downloads `project.json`. It works without a server, and holds the plan and the structure |
| `EXPORT DXF [sheet]` (the **DXF** button) | Downloads a sheet as an architectural DXF (the sheet on screen, or the one you name). Needs the server (section 11, "Architecture DXF") |
| `OPEN` | Opens a `project.json` or a `results.json`. Dropping a file on the window does the same |

- **Revisions.** Each `SAVE` keeps the older ones. A design run always belongs to one revision, so a result can be traced back to exactly what was designed.
- **If two people save the same project,** the second `SAVE` is refused (a 409 message) rather than overwriting the first. Open the latest revision with `PROJECTS id`, redo your change, and save again.
- The title bar shows a `●` after the file name when you have unsaved changes. The browser also keeps your draft between visits, but `SAVE` or `EXPORT` is the real backup.

## 9. Frame the structure

Switch to **Frame** (`FRAME`). The canvas shows the structural plan: the walls faintly underneath, and on top the grid bubbles (1, 2, 3 along X; A, B, C along Y), the columns, beams, slab panels and the footings.

### Let the engine frame it

Press **Frame plan** (`AUTOFRAME`, `AF`). The engine reads the structure sheet and places:

- columns at the junctions of the structural walls, merged where two are closer than 0.6 m;
- beams between the columns along X and Y, with plinth beams at the plinth level;
- slab panels, with balconies as cantilever panels and stair and lift wells marked;
- one footing under every column.

Each member gets a mark: `C1…` (columns), `B1…` (floor beams), `PB1…` (plinth beams), `S1…` (slabs), `CS1…` (cantilever slabs), `F1…` (footings). The command line reports the counts and any notes.

### What you see

| Drawn as | Means |
|---|---|
| Filled rectangle or circle | A column, at its true size and shape |
| Band between columns | A beam, as wide as it is. A dashed outline is a plinth beam |
| Tinted rectangle with a pattern | A slab panel. A hatched balcony is a cantilever; a cross is a stair or lift well |
| Dashed outline around a column | Its footing. The symbol follows the footing type |
| A **PLANNED** badge (and, on a column, a cross through it) | The type is planned: drawn and loaded, but not designed yet |
| Padlock | A locked member |
| Red ✗ or orange ! marker | A problem the check found, at that place |

The legend at the top right shows the **colour by type** key. `COLOR PLAIN` turns it off; `COLOR TYPE` turns it back on.

### Select

Click a member, or drag a box (left to right: inside; right to left: touching). **Shift** adds. By command:

- `SELECT ALL`, or `Ctrl+A`;
- `SELECT C4`, `SELECT B12 B13`: members by mark;
- `SELECT COLUMNS`, `SELECT BEAMS`, `SELECT SLABS`, `SELECT FOOTINGS`: a whole family;
- a filter after the family: `SELECT COLUMNS EDGE` (on the building edge), `INSIDE`, `LOCKED`, `AUTO`, `TYPE col.rc.tied`, and for beams `PLINTH` or `FLOOR`.

### Add, move and delete

| Command | How it works |
|---|---|
| `COLUMN` (`CN`) | Click where each column stands, or type `x,y`. It gets a footing and splits any beam it stands on. Closer than 0.6 m to another column is refused |
| `BEAM` (`BM`) | Click the start, then each next point. Beams go along X **or** Y only. Type `P` to switch to plinth beams (or start with `BEAM PLINTH`). It splits where it meets columns and other beams |
| `SLAB` (`SB`) | Click two opposite corners. Put them on column centres or beam ends |
| `MOVE` | Select, then pick a base point and a target, or type `@dx,dy`. **Beam ends and slab corners on the moved columns follow.** |
| `ROTATE` | Turns the selected columns a quarter turn (their `b` and `d` swap) |
| `ERASE` or `Delete` | Erases the selection. Erasing a column removes its footing, and a combined footing keeps its remaining columns |

Snaps work here too: column centres, beam ends, slab corners, wall junctions and grid crossings.

### Lock what you want to keep

Anything you add or change is **locked** automatically (a padlock appears). `LOCK` and `UNLOCK` change it by hand.

**Regenerate** (`REGEN`) frames the plan again from the walls, and **keeps every locked member exactly as it is**. The engine places new members around them, drops any that would clash with a locked one (it tells you which), and gives new members marks that do not collide with yours. Use it after you change the walls.

When the plan changes after framing, a yellow banner appears: *The plan changed since it was framed.* **Regenerate** frames again; **Keep** accepts the structure as it is.

Two things to know: Regenerate brings back framed members you erased without locking anything (the document keeps no record of deletions), and moving a column off its grid line leaves its beams slanted (see [section 15](#15-when-something-goes-wrong)).

### Footings under several columns

Select two or more columns and press **One footing** (`FOOTING COMBINE`) to put one footing under them. This is what combined, strap and raft types need. `FOOTING SPLIT` gives each column its own again. The combined (rectangular and trapezoidal) and strap types are designed (see section 10); give the footing one of them, with its columns in a line. A footing with two or more columns and the type left on *Project default* is an error.

### The check model

The check runs all the time, in the browser, and the status bar and the **Frame plan** tab show the count. `CHECK` lists every problem; `NEXT` and `PREVIOUS` go to each one.

- **Errors (✗)** stop a design run: a type that does not exist, a value out of range, a footing that breaks its type's rule, a beam that is not along X or Y, a beam that ends on the middle of another instead of joining it, a slab edge with no beam along it, two columns too close together.
- **Warnings (!)** do not stop it: a planned type, a column that no beam frames.

## 10. Choose member types and set sizes

Select one or more members of **one family** and the **Properties** palette shows their type and parameters. (If you select across families, it asks you to keep one.)

### Type

The **Type** list is grouped (Isolated, Combined, Strip, Raft, Deep for footings, and so on). Each entry has a badge:

- **Designed**: the engine sizes it and checks it to the code.
- **Planned · phase X**: you can pick it, it is drawn, its load is carried through the analysis, and it is reported as not designed. The design counts it as a failing member, so it never slips through as a pass.

An entry that the selected members cannot take is greyed out with the reason, for example "needs a circular column: set Shape to circle first".

- **Project default** takes the type chosen in `DEFAULTS` (columns RC tied, beams RC, footings and slabs *auto*, which means the engine chooses and says why).
- By command: `TYPE C4 col.rc.helical`, `TYPE footings default`, `TYPE B7 B8 beam.rc`. A unique start of the key works (`TYPE C4 col.rc.h`).

### Parameters: Auto or fixed

Every parameter is either **Auto** (the engine sizes it) or **fixed** (you set it; the engine only checks it and **never changes it**). Switch **Auto** off in Properties, type a value, and it is fixed. Where several members differ, the field shows **varies**; setting it sets all of them.

By command:

```
SET F4 Bx 2.4        fix footing F4's width along X at 2.4 m
SET F4 D 500         fix its depth at 500 mm
SET C7 b auto        hand the width of column C7 back to the engine
SET columns b 0.3    every column 300 mm wide
```

Sizes in metres; a number above 20 for a metre parameter is read as millimetres.

**Sizes any member can fix, whatever its type** (limits are those of the family's designed type):

| Family | Parameter | Unit | Range |
|---|---|---|---|
| Column | `b` size along X, `d` size along Y | m | 0.23 to 0.75 |
| Beam | `b` width, `D` depth | m | 0.20 to 0.40, 0.30 to 0.75 |
| Slab | `t` thickness (one per floor level; a flat slab or plate 125 to 450) | mm | 100 to 300 |
| Slab | `sunk` depth the slab is dropped below the floor (RC slab types, not a cantilever) | mm | 0 to 600 |
| Flat slab | `drop` projection of the drop panels below the soffit; `head` column head size at the soffit | mm | 0 to 300, 0 to 2500 |
| Ribbed or waffle slab | `t` overall depth (150 to 600); `bw` rib width, `s` rib spacing centre to centre, `Df` topping thickness | mm | 65 to 400, 300 to 1500, 50 to 150 |
| Ribbed slab | `block` unit weight of permanent filler blocks (0 = removable forms) | kN/m³ | 0 to 25 |
| Waffle flat slab | `head` side of the square solid head round each column (Auto = the engine's search) | mm | 0 to 4000 |
| Footing | `Bx`, `By` plan size | m | 0.6 to 3.0 |
| Footing | `D` depth | mm | at least 300 |

**Parameters of a designed footing type.** A footing of a combined or strap type takes the parameters that type declares, and no others (the pad's `Bx` and `By` do not apply to a trapezoidal or strap footing):

| Type | Parameter | Unit | Range |
|---|---|---|---|
| Combined, rectangular | `Bx` length along X, `By` width along Y | m | 0.6 to 15.0, 0.6 to 4.0 |
| Combined, rectangular; trapezoidal; strap | `D` depth (of the pads, for a strap) | mm | at least 300 |
| Strap | `strap_b` strap width | m | 0.3 to 1.5 |
| Strap | `strap_D` strap depth | mm | 300 to 2000 (auto: about span / 10, at least the pad depth) |

A column or beam's `b`, `d` or `D` is also what the engine starts from when the parameter is Auto, and it grows them as the design needs.

**If a fixed size fails,** the design reports the member as failing with the reason (for example a footing that is too shallow for bending). It does not quietly resize it. Set the parameter back to Auto, or fix a bigger size.

### Shape, ends and defaults

- **Column shape.** `SHAPE C7 circle 0.45` makes C7 a circular column of 450 mm; `SHAPE C7 rect 0.3 0.45` makes it rectangular. A circular column is analysed as a circle and designed as one: with the **RC, tied** type it gets circular hoops, with the **RC, helical** type (which needs a circular column) one helix. Its only size is the diameter. L and T shapes are not available yet.
- **Beam ends.** `ENDS B12 pinned` pins the start; `ENDS B12 pinned free` pins the start and makes the far end a free cantilever tip; `ENDS B12 auto` is rigid. They are analysed: a pinned end passes no moment into its support (the beam is simply supported there), a free end is a cantilever tip. See *Beam ends, patterns and flanges* below.
- **Defaults.** `DEFAULTS` opens the dialog with a list per family. `DEFAULTS footing auto` hands footings back to the engine. A default can only be a type the engine designs.

### Beam ends, patterns and flanges

**Pinned and cantilever ends.** A beam's start and far end are each *auto* (a rigid joint, as before), *pinned* or *free*:

- **Pinned** (`ENDS B12 pinned`): the beam is simply supported on that column or beam. It carries no moment into the support, so the support moment goes to zero, the midspan sagging moment rises, and the lateral load that this beam used to resist goes to the beams that stay rigid. A pin needs something to rest on and something to hold the joint against rotation (a column, or a rigid beam); the check says when it does not (`ENDS-PIN`, `ENDS-ROT`).
- **Free** (`ENDS B12 auto free`): a cantilever tip. A beam that simply stops where nothing else touches it is a cantilever too; saying *free* silences the "ends on no column or beam" warning. One free end needs the other end rigid (a free end with a pinned one, or two free ends, is a mechanism: `ENDS-MECH`). A free end on a column or beam the beam crosses detaches it from that joint.
- **Design.** A simply supported or cantilever beam is checked against span/depth 20 or 7 (IS 456 cl 23.2.1) instead of 26, the sway shear of IS 13920 takes no capacity from a pinned or free end, and a cantilever is designed to its tip. The inspector says *Continuity: simply supported* or *cantilever*, and the checks say how the end was treated.

**Live-load patterns** (IS 456 cl 22.4.1). On a continuous beam line the live load is not worst on every span at once. When the imposed load is more than three quarters of the dead load on any span of a line, the engine adds load cases with the live load on adjacent spans and on alternate spans and designs the beams for the envelope. Lines under that ratio keep the full live load on every span (cl 22.4.1(b)). The note *LD-PATTERN* says how many lines needed patterns; a beam on such a line shows a *Live-load patterns* row with the sagging and hogging moments with and without them. Columns, footings and slabs keep the full live load.

The patterns the engine runs for a line are each pair of adjacent spans together with every second span beyond the pair (the worst case for the support moment, which the code's two adjacent spans alone can fall up to a few per cent short of on five or six spans), the two alternate sets, and, where a line has an overhang, the overhang alone and everything but the overhang. At most the number of spans plus two cases.

**T and L beams** (IS 456 cl 23.1.2). A floor beam with slab panels on both sides acts as a **T** in sagging, on one side as an **L**, and with no slab beside it (a stair or lift well, a plinth beam) as a rectangle. The effective flange is `l0/6 + bw + 6 Df` for a T and `l0/12 + bw + 3 Df` for an L, never more than the web plus half the clear distance to the neighbouring beams, with `l0` the distance between the points of zero moment (0.7 of the span between rigid ends, the span itself when both ends are pinned) and `Df` the slab thickness. The flange is used for the sagging steel between the supports; the support faces and all hogging are designed as the web rectangle, because the flange is in tension there. The span/depth limit takes the flange modification factor of Fig 6.

Set the beam's **Flange action** parameter to *none* to design it as a rectangle, or to *L* where you want the smaller flange. A *T* asked of a beam with slab on one side is an L: the slab decides. The inspector shows the flange, the midspan steel with and without it, and the gross stiffness ratio. **The frame is still analysed with the web section**: the flange's extra stiffness (1.5 to 2 times the web's inertia on the sample) is reported, not applied.

### Beam roles, joint shear, torsion and lintels

**Roles.** Every beam has a *Role* parameter: *auto* (the default), *floor*, *plinth*, *tie* or *spandrel*. Auto reads the plan:

- a beam in the plinth group is a **plinth** beam;
- a beam that carries a balcony or cantilever slab, or has a slab panel on one side only (the edge of the floor plate), is a **spandrel**;
- a beam with slab or nothing on both sides, inside the floor plate, is a **floor** beam.

Set it by hand where the plan does not say it (a **tie** between footings or columns that carries no slab, say). A tie gets no flange. The inspector shows the role and the reason in words ("edges the floor plate", "carries a balcony slab"). A plinth role on a floor beam, or a spandrel role on a plinth beam, is an error (`ROLE-GROUP`) that stops the design, because the beam would be designed for the wrong job.

**Torsion.** The beam's torsion check always ran (IS 456 cl 41: equivalent shear and moment, closed stirrups). F2 says where the torque comes from. **Equilibrium torsion**: a cantilever slab with no back-span hangs its moment on the beam, and that moment is needed to hold the slab up; the beam is designed for it in full. **Compatibility torsion**: the frame's own twist, taken with the torsional stiffness cracked to a tenth (cl 41.1); the check line says which one it is.

**Beam-column joint shear** (IS 13920 cl 9). Every joint is checked in each direction in which beams frame in. The beams' steel pulls on the joint at 1.25 fy, and the column shear is taken off: `Vj = T - Vcol`, with `T` the top bars of one beam plus the bottom bars of the other (both sway directions tried, the larger taken) and `Vcol = 1.4 sum Mcap / h`. The joint's concrete carries `Vc = k sqrt(fck) bj wj`, with `k` 1.5 for a joint confined on four faces, 1.2 on three faces or two opposite faces, 1.0 otherwise. A beam confines a face when it is at least three quarters as wide as the column face. On the sample nearly every joint has `k = 1.0`: the beams (230 to 330 mm) are narrower than three quarters of the columns.

When a joint fails, **the engine grows the column**, the smaller side first in 50 mm steps, once the beams framing into it have settled; a fixed column is never grown and fails with the joint named. Expect this to be the check that decides column sizes in a high zone with Fe 500 steel: on the sample the columns grew (about 54 % more column area per level, 20 of 24 columns) and the run takes seven passes instead of four. Each column's storey checks list the joint at its top, the Analysis view counts them, and the inspector shows the numbers. Switch the check off with the design basis field `joint_shear` set to `false` (the note *JOINT-OFF* then says so on the Notes tab); you should only do that where you treat the joints by another method.

**Lintels.** Each wall opening with masonry above it gets a lintel: a simply supported RC beam, as wide as the wall, built into the wall. Its load is its own weight and the masonry in a 60 degree triangle over the opening, cut off at the underside of the floor beam or slab above (dead load only, factored by 1.5). The depth steps from 150 to 600 mm and the bearing from 200 to 450 mm each side, until flexure (singly reinforced), the minimum steel, shear with 2L stirrups, bearing on the masonry (1.0 N/mm2) and span/depth all pass. Lintels are *outside the frame*: they do not enter the analysis and are not columns or beams of the model. They list in the **Lintels** schedule (`SCHEDULE LINTELS`), one row per opening shape and wall with the levels it repeats on. An opening that reaches the beam above has no lintel (the beam is the lintel), and a span over 3 m is flagged as long for a lintel. A sunshade (chajja) is not designed.

### One-way slabs, continuity and sunken slabs

**One-way slabs.** A panel spans one way when its long side is more than twice its short side, or when you give it the type *RC, one-way (forced)* (a corridor, a slab on two beams). It then spans across its short side, loads only the two beams on its long sides, and has distribution steel in the other direction instead of corner mesh. A project default of *one-way (forced)* makes every slab panel one-way.

**Continuous strips.** One-way panels that sit side by side across their supports (same span direction, same width, edge to edge, same level) are designed as one **continuous strip** of a 1 m width: a continuous beam on the beams under it, simply supported at the two ends. The engine solves it with the three-moment equation, so unequal spans and unequal loads need no table. The strip gets the **live-load patterns** of IS 456 cl 22.4.1: dead load on every span and live load on adjacent spans (with every second span beyond), on alternate spans and on all spans, taking the worst moment at each support and in each span. When the design live load is at most three quarters of the dead load on every span the code allows all spans loaded and no patterns are run (cl 22.4.1(b)); the check line says which it was. Sagging steel comes from the span's own moment, top steel from the larger of the two support moments, shear from the larger support shear. A lift or stair well, a cantilever, or a panel of another width ends the strip, and a panel left alone keeps the single-span coefficients. The beams still take the half-span tributary load from each side, as before: the reaction shift of a continuous slab (the 1.1 wL/2 at an interior support) is not applied to them.

**Sunken slabs.** Give a slab panel the parameter `sunk` (mm) to drop it below the floor, as for a toilet or a shower tray. What follows from it:

- **Fill load.** The drop is filled back up to floor level, so the slab carries `sunk x` the basis's fill density (19 kN/m3, `sunk_density`, to be confirmed). Left on *auto*, a toilet keeps the flat `sunk_fill` load of before and no geometry; `sunk = 0` says the slab is flush and takes neither.
- **Steps.** An edge where a dropped slab meets a slab at another level is a step. The bars do not run across it: the edge is discontinuous for moments in both panels (Annex D case, top steel at half the mid-span steel) and the check line names the neighbour and the step.
- **Beams.** A beam beside a dropped slab must reach below the slab's soffit: `sunk + slab thickness + 50 mm`. Auto beams are deepened to that (in 50 mm steps, 750 mm at most); a fixed beam that is too shallow fails and says what it needs.
- **No flange.** The slab on the dropped side is below the beam's compression zone, so it is not a flange: the beam is an L, or a rectangle, where it would have been a T.
- **Not done:** the torsion of the beam from a slab that frames in below its top, the waterproofing detail, the crack width of a wet slab (IS 3370), and drawing the drop in the 3D view.

### The type catalogue

| Family | Designed today | Planned (pickable, drawn, not designed yet) |
|---|---|---|
| **Footing** | Isolated pad; combined rectangular; combined trapezoidal; strap (cantilever); strip under a column line (G2); flat raft, rigid or flexible (G1, G2); bored piles and pile cap, 2 to 6 piles under one column (G3) | Sloped and stepped (D2); strip under a wall (D2); beam-and-slab raft (G) |
| **Column** | RC, tied (rectangular or circular); RC, helical (circular) | L and T shapes (E2); steel, composite, precast, masonry, timber (I); prestressed |
| **Beam** | RC (rectangular web, T or L in sagging; pinned, rigid or cantilever ends) | Steel, post-tensioned, composite, timber (I) |
| **Slab** | RC one- or two-way (chosen from the panel shape); RC one-way (forced); RC cantilever; flat plate, flat slab with drops and column heads (G4); ribbed, waffle on beams, waffle flat slab with solid heads (G5) | Two-way forced (F); voided, hollow-core, precast, composite deck, post-tensioned (I) |

The letter is the build phase in the project plan (`docs/plan-member-types-and-plan-editor.md`, section 12). The list in the app is always current.

**Rules between types.** Some types need a certain arrangement of columns. The type list greys them out with the reason, and the check reports them if you set them anyway:

- an isolated footing stands under one column (use `FOOTING SPLIT`);
- a combined or strip footing needs two or more columns, and for the designed combined types they must stand in a line along X or Y (otherwise the footing is reported as not designed and each column shows its pad for reference: use a raft);
- a strap footing joins exactly two columns in a line, the exterior one within 1.5 m of the plot line;
- a project default cannot be a type that needs several columns: leave the footing default on *auto* or the isolated pad, and give those columns the type one footing at a time;
- a raft takes every column of the building when you set it yourself (the engine makes smaller rafts of its own where footings overlap, see below);
- piles need site pile data in the design basis (`pile_layers` or `pile_capacity`) and stand under one column;
- a flat plate or flat slab has no beams on its edges inside the building.

Footing types that join columns need `FOOTING COMBINE` first.

### Circular columns

Give a column the **Circle** shape (Properties, or `SHAPE`), then pick **RC, tied** (hoops) or **RC, helical** (a helix). Leave the diameter on Auto and the design starts at the size you gave and grows it in 25 mm steps, up to 0.90 m. Fix it and the design only checks it.

What the design does for a circle:

- **Bars.** At least 6, 0.8 % to 4 % of the circle, spaced at most 300 mm round the ring, steel never reducing from an upper storey to the one below.
- **Strength.** The column's resultant moment is checked against the smallest moment the ring of bars can resist at that axial load, so it does not depend on which way the moment acts. The result says so ("resultant moment against the strain-compatibility surface of the circle"). Slenderness, minimum eccentricity, strong column / weak beam and shear are checked as for a rectangle.
- **Hoops** (tied): the IS 13920 confining hoops over the end length and wider spacing in the middle. The bar schedule counts each hoop as a ring with two 135° hooks.
- **Helix** (helical): one helix of constant pitch, at most 75 mm and a sixth of the core diameter. When its volume is large enough (IS 456 cl 39.4) the column takes 1.05 times the strength of a tied one and the pitch is cut to earn it; the inspector says whether it did.
- **Loading class.** Every storey of every column (rectangular too) shows *axial*, *uniaxial* or *biaxial*: whether the governing load is more than 0.05 of the size away from the axis in none, one or both directions.

### Footings the engine chooses for you

With the footing default on *auto* and a footing's own type left on *Project default*, every column first gets an isolated pad. The engine then changes that where the pads cannot stand alone, and writes the reason, with its numbers, in the member's **Type reason** (and as a `FDN-AUTO` note):

1. A pad that would **cross the plot line** (so it cannot be centred on its column) and has an interior column on the same line within 6 m becomes a **strap footing** with that column. With no such column it is combined with the nearest column on a line within 8 m: **rectangular**, or **trapezoidal** when a rectangle would cross the plot line.
2. Two pads that **overlap, or stand less than 0.3 m apart**, become one **combined rectangular** footing (trapezoidal if the plot line is in the way). Three or more pads in a line become one continuous **strip footing** under the run, analysed as a beam on springs (below); if that fails the engine tries a combined rectangle. Pads whose columns are not in a line become one **raft** under them (rigid method, below). Where no raft fits the plot at the bearing capacity given, they stay flagged.
3. A pad that **cannot be sized within 3.0 m**, or is lifted by a seismic combination, is combined with the nearest column on a line. Without one it stays flagged and says why.
4. If the footings cover more than half the footprint a *raft recommended* note appears. When the SBC is under 100 kN/m² a second note says shallow footings are doubtful and piles should be considered. **Piles are never chosen automatically**: give the footing the type *Piles and pile cap* yourself (below).

The footing then takes the mark of the lowest-numbered footing it replaced; a note says which marks merged. These choices are made when you press **Design** and show up in the Results (plan, 3D, schedules and drawings); the Frame workspace keeps showing one pad per column. To decide a group yourself, select its columns in Frame, press **One footing** (`FOOTING COMBINE`) and give the footing a type: your choice is kept. A type you choose is always kept: an explicit **isolated pad** stays one and is flagged when it overlaps or crosses the plot line, exactly as before; a combined or strap type is designed for the columns you gave it. Setting the project default to the isolated pad turns the automatic choices off. A load-bearing masonry wall (strip footing, rule 1 of the plan) is not chosen: the model has no such wall yet.

What each designed type does:

- **Combined rectangular and trapezoidal.** The footing is sized so the **centroid sits on the resultant of the dead and live loads**: the soil pressure is uniform, and the trapezoid's two widths are solved to bring its centroid there. Bearing is checked in every combination (seismic ones on the effective area), then the footing is analysed as a rigid beam on the soil pressure: longitudinal sagging and hogging steel, shear at *d* from each column face, punching at every column, and transverse bands under each column. The depth is the smallest that passes. Long footings are checked against the rigid-footing limit of IS 2950 Annex C and warned when they are not rigid.
- **Strap.** The exterior pad stands flush with the plot line, the interior pad is a pad under the reaction R2, and the strap beam carries the eccentricity: R1 = P1·l/(l − e), R2 = P1 + P2 − R1. The strap is designed as a beam in hogging and shear. IS 456 has no strap clause; the report says so. Keep compressible fill under the strap so it does not bear on the soil.

### Rafts, strips and soil on springs (phases G1, G2)

**Soil data.** The design basis takes two soil inputs besides the safe bearing capacity: `ks`, the **subgrade modulus of a 300 mm plate-load test** (kN/m³), and `soil_kind`, *granular* (sand, hard clay) or *cohesive* (plastic clay). With `ks` left at 0 the engine uses 120 × SBC and every footing designed on it carries the warning "assumed soil data": **get the plate-load value from the geotechnical report and enter it**. The engine scales it to the width of the foundation (IS 2950 Annex B) and takes settlement as pressure / ks, checked against IS 1904 (75 mm and 1 in 400 for granular soil, 125 mm and 1 in 300 for cohesive).

**The strip footing type** (`fdn.strip.column`, *Strip under a column line*). Give it to two or more columns in a line along X or Y (select them, `FOOTING COMBINE`, then the type), or let the engine make one where three or more pads in a line overlap. It is a rectangle under the whole run, centred on the load resultant, analysed as an **Euler-Bernoulli beam on compression-only Winkler springs** (ks from the design basis, scaled to the strip's width by IS 2950 App. B): the soil pressure **peaks under the columns** instead of being uniform, the soil takes no tension (a column that tips the strip lifts that part off the ground), and the column base moments enter as couples. The forces depend on the strip's own stiffness, so the depth loop recomputes them at every depth. Parameters: **B** (width, m; Auto widens in 0.1 m steps until the peak pressure of every service case, seismic ones +25 %, is within the SBC), **D** (depth, mm; Auto grows in 50 mm steps) and **proj** (length beyond the outer column faces, m; Auto 0.3). The checks are the combined footing's (longitudinal flexure, one-way shear with stirrups, punching at each column, transverse bands under the columns, column bearing) on the spring forces, plus peak soil pressure, **settlement** and **differential settlement between neighbouring columns** against IS 1904, and the relative stiffness (a short stiff strip agrees with the rigid statics; a flexible one does not). The inspector shows the soil data, the settlement range and the stiffness.

**The raft type** (`fdn.raft.flat`, the *Flat raft* in the type list). Give it to *all* columns of the building (select them, `FOOTING COMBINE`, then the type), or let the engine make one where footings overlap and are not in a line. Parameters: **D** (thickness, mm; Auto grows it from 400 mm in 50 mm steps), **method** (`auto`, `rigid` or `flexible`) and **proj** (how far the edge stands out beyond the outer columns, m; Auto starts at 0.3 and grows to 2 m until the soil bears, within the plot line). The raft is centred on the load resultant, so the lighter side is extended.

What the design does (the *rigid* or *conventional* method of IS 2950): the soil pressure is a straight line from the resultant of the loads (gravity with no tension; seismic cases on the effective area with the +25 % allowed). Each strip between the lines midway between the column rows is taken as a free beam under the soil pressure and its columns, with the small out-of-balance removed as in ACI 336.2R. Both directions are designed for sagging under the columns and hogging between them, bottom and top, with one-way shear at d from the column face and punching at every column (edge and corner columns carry the larger moment-transfer factors). The inspector lists the steel per direction, the settlement and tilt, and whether the raft is rigid enough for the method.

**The flexible raft** (IS 2950 cl 5.2). With `method` on *auto* the engine runs the rigid method first and, when the largest column spacing is over 1.75/λ, designs the raft again as a **plate on compression-only Winkler springs** (a Reissner-Mindlin plate, MITC4 elements of about 0.4 m, written for this project). The columns load it as their axial force and their base moments spread over the column footprint; the soil lifts where it must. The design moments are **Wood-Armer moments** (bottom and top, along X and along Y, taking the twisting moment into account) averaged over the **column strip** (half the band between the mid-lines of the column rows, as ACI 318 8.4); one mesh per face and direction comes from the governing strip. One-way shear is the plate's shear across the band at d from each column face; punching takes the soil pressure of the plate under the column; the bearing check is the plate's peak pressure, and the projection grows until it bears; settlement and the differential between adjacent columns come from the plate. Depth is searched in 100 mm steps and then 50 mm back. Set `method` to *rigid* to force the strips (the check then warns when the raft is flexible) or *flexible* to use the plate even on a stiff raft, to compare. The inspector shows which method ran, the mesh and the depth the rigid method found.

**Building on springs.** Set `soil_springs` in the design basis and the design runs more than once: the first pass uses fixed bases and sizes the footings; the next passes put each column on a spring from its footing (vertical k·A and the two rocking stiffnesses; a raft is shared among its columns by patch of soil), analyse the building again, and re-design the footings, until the springs agree within 5 % (up to four passes). The period gets longer and the columns pass less moment to the footings. The result history shows the pass of each iteration and a `SOIL-SPRING` note says whether it agreed.

### Piles and pile caps (phase G3)

**What it designs.** One pile cap under one column, on **two to six bored cast-in-situ piles** (IS 2911 Part 1 / Sec 2:2010). The engine never chooses piles: set a footing's type to *Piles and pile cap* (`fdn.pile.cap`) yourself, for the columns that need it. Driven precast and under-reamed piles, piles in rock, a cap under several columns, a piled raft and pile settlement are not designed.

**Give it the soil.** Piles cannot be designed from the safe bearing capacity. Put the pile data in the design basis (the `basis` object of the project JSON, as `ks` and `soil_kind` are):

- `pile_layers`: the soil from the **pile cut-off level (the underside of the cap) down**, one object per layer: `t` thickness in m, `kind` (`granular` or `cohesive`), `c` the undrained shear strength in kPa (cohesive), `phi` the friction angle in degrees (granular) or `N` the SPT value, `gamma` the effective unit weight in kN/m³ (the buoyant value below the water table). Optional: `nh`, `k1` or `K` to replace the lateral soil moduli of IS 2911 Annex C, `silt` (very fine sand or silt, for the SPT method) and `dry` (above the water table). The last layer runs on.
- `pile_capacity`: the **safe load of a pile from an initial load test** (IS 2911 Part 4), in kN. With it the engine uses that value in place of the static formula, and you must give the pile length `L` on the footing (and the diameter, or it takes 450 mm).

Example, a clay crust over sand: `"pile_layers": [{"t": 3, "kind": "cohesive", "c": 40, "gamma": 8}, {"t": 6, "kind": "granular", "phi": 30, "gamma": 10}, {"t": 30, "kind": "granular", "phi": 35, "gamma": 11}]`. Without either field a pile cap is an error in the check (`TYPE-RULE`) that names the two fields.

**Parameters.** **Dp** (pile diameter, mm; Auto tries 400 to 1200), **L** (length below the cap, m; Auto 6 to 40 m in 0.5 m steps), **n** (number of piles, 2 to 6; Auto tries them all) and **D** (cap depth, mm; Auto from 400 mm in 50 mm steps). Auto takes the **cheapest group by pile volume** that passes every check; a value you fix is kept, and a fixed value that fails is reported failing, not changed. If no group passes, the footing is flagged with the best attempt's reason and the pad for reference, like a planned type.

**What the design does.**

- **Capacity** (Annex B, ultimate over a factor of 2.5; 3.0 for pull-out without a test). Granular layers: Qu = Ap (½ D γ Nγ + PD Nq) + Σ K PD tan δ As, with Nq from the curve for bored piles, the overburden held at the critical depth (15 D at 30° rising to 20 D at 40°) and δ = φ. Cohesive layers: Qu = Ap Nc cu + Σ α cu As with Nc = 9 and α from the adhesion curve. A layer given by SPT `N` uses the B-4 formulas. A tip in sand under clay must go 2 D into the sand. Pull-out is the skin friction and the pile's weight, with the tip ignored. Wind and seismic combinations may load a pile 25 % above its safe load, as the footings' bearing check does.
- **Group.** Spacing 3 D (6.6.2); piles laid out for 2 to 6 about the column on the **side that carries the larger moment**; pile loads from the rigid cap, **R = P/n ± M·y/Σy² ± M·x/Σx²** in every combination and both signs of the moments, with the cap and fill adding 10 %; tension in a pile is checked against the pull-out; for friction piles in clay throughout, **block failure** of the group (6.7.3).
- **Lateral load** (Annex C). The top layer governs. In sand T = (EI/nh)^(1/5) with nh from the SPT value (or from φ); in clay R = (EI/KB)^(1/4) with K from the unconfined strength (a clay weaker than 25 kPa gives no lateral resistance). The pile's depth of fixity gives the deflection at the head and the **load that moves it 5 mm** (a practice limit; this edition of the standard asks for a load test); the shear per pile is checked against it. Three or more piles under a rigid cap are **fixed-headed**; a pair is free-headed unless tie beams cross it, which the check says. A short pile (L ≤ 2T) or an intermediate one is warned: confirm by a lateral load test.
- **Pile shaft.** Even bar counts from 6, at least 0.4 % and at most 4 % (6.11.1), the lightest layout that carries the factored pile load with its moment on the ring interaction table; 8 mm circular links at 150 mm, 50 mm cover, M25 at least (7.3.3, 7.3.5: the working stress stays within 0.25 fck).
- **Cap** (IS 456 cl 34). The bottom mat in both directions from **bending at the column face** and from a **truss-model tie** T = Σ R (x − b/4) / (0.9 d), the larger, with 0.12 % minimum steel. IS 456 has no strut-and-tie clause: the report says the tie follows ACI 318 and Eurocode 2. One-way shear at d from the column face, the piles' reactions counting in full beyond the section and linearly across ±Dp/2 (cl 34.2.4.2); punching at the column with the piles inside taken off, and round the worst pile; bearing under the column (34.4); the cap stands at least 300 mm above the pile tops with 75 mm of pile in it and 150 mm of cap beyond the outer pile (34.1.2, 6.12). The depth is the smallest that passes. The anchorage of the bottom bars beyond the outer piles is an **advisory**: where a 90° bend does not give the development length, the check says the bars need 180° hooks or a deeper overhang.
- **Outputs.** The inspector lists the piles, their safe and worst loads, the lateral check, the shaft and the cap's steel and shear; the plan view draws the piles as dashed circles and the 3D view draws them below the cap; the bar schedule has the cap's bars, the pile cages (bars, links, 16 mm stiffener rings at 1.5 m); the bill of quantities has the pile concrete (RCC M25 in piles) and the boring by diameter (in metres); the foundation drawing shows the pile circles.

**What the frame does with it.** A column on a pile cap keeps a **fixed base** even with `soil_springs` set: the pile-head stiffness is not in the frame model. The seismic base moments therefore go into the piles as the frame gives them.

Section 16 lists what is still approximate.

### Flat slabs and flat plates (phase G4)

**What it designs.** Panels that rest directly on columns, with no beams inside the floor: a **flat plate** (type `slab.flat_plate`, parameter `t`) or a **flat slab** (`slab.flat_slab`, parameters `t`, `drop` and `head`), to IS 456 clause 31. Give the type to the slab panels in the structure editor (not as a project default: a flat slab needs a structure with no interior beams, and every panel of a project cannot be one). **A panel's corners must all be columns** (`GEO-FLAT-CORNER`), and a beam on an interior edge of the panel is a type-rule error; beams round the outside of the floor are allowed, and an edge with no beam hands its load to the columns at its two ends.

**Direct design method** (cl 31.4). For each panel and direction the engine takes the strip along each of the two column lines (half the panel on each side), the clear span between column faces `ln` (not less than 0.65 of the span; a round column counts as the square of the same area, and a column head replaces the column where it is larger) and the static moment M0 = Wu l2 ln² / 8. It splits M0 as the standard does: **interior span** 0.65 negative and 0.35 positive; **end span** 0.75 − 0.10/(1 + 1/αc) at the interior support, 0.63 − 0.28/(1 + 1/αc) positive and 0.65/(1 + 1/αc) at the exterior support, with αc the stiffness of the columns above and below over that of the slab. A support takes the larger of the two spans' negative moments. When the imposed load is over half the dead load and αc is under the minimum of Table 17, the positive moments are multiplied by the factor of cl 31.4.6. The **column strip** (a quarter of the panel each side of the column line, at most a quarter of the span) takes 75 % of an interior negative moment, 100 % of an exterior one and 60 % of the positive; the **middle strip** takes the rest (cl 31.5.5). Each strip gets its own bars (minimum 0.12 %, spacing at most three times the effective depth, 300 mm and twice the thickness), the top bars over a drop panel at its thickness. Span/depth is checked against cl 23.2.1 on the longer span, times 0.9 for a slab with no drops (cl 31.2.1).

**Limits of the method** (cl 31.4.1): three continuous spans each way, panels not over 2 : 1, successive spans within a third of the longer, columns within 10 % of the grid, and imposed load at most three times the dead load. A panel outside them is **flagged** with the reason and the direct design figures are given for reference only: the **equivalent frame method (cl 31.5) is not built**.

**Punching shear** (cl 31.6) is checked at every column under a flat slab, at d/2 from the column or head and, with drops, at d/2 from the edge of the drop. The critical section has four sides at an interior column, three at an edge and two at a corner. The shear is the slab's **whole tributary reaction** at the column (a beam round the edge is not allowed to take any of it off; the first interior column over a discontinuous edge carries 1.15 times as much, a practice value). The moment that goes into the column is the gravity moment of the direct design method (the full exterior negative moment at an edge or corner, the formula of cl 31.4.5.2 inside) plus the lateral moment from the frame, at the worst load combination; the part 1 − α = 1 − 1/(1 + (2/3)√(a1/a2)) of it goes by eccentricity of shear about the centroid of the section. The stress is compared with ks τc, where ks = 0.5 + the short to long side of the column (at most 1) and τc = 0.25 √fck. Between that and 1.5 τc the engine **designs shear reinforcement** (the concrete takes 0.5 τc; vertical links on perimeters d/2 apart out to where the stress is within 0.5 τc, listed in the bar schedule); above 1.5 τc the slab is too thin and it is **thickened**.

**Parameters.** `t` Auto starts near span/28 and grows in 25 mm steps up to 450 mm until every check passes; a value you fix is kept, and a fixed value that fails is reported failing. `drop` Auto (flat slab only) tries none and 50 to 200 mm projections, the same on the whole floor, and takes the **least concrete** that passes; the drop panel is a sixth of the span each way from each column's centre-line (a third of the panel) and only out to the column face towards a free edge (cl 31.2.2). `head` (default none) is the size of a square column head at the soffit, which then replaces the column for the clear span and the punching section. A flat plate has neither.

**What the frame does with it.** The slab does not load the frame as beams do: an edge with no beam goes as point loads on its two columns. For lateral load the frame gets **slab strips** on the column lines (half the frame width, cracked to a quarter) so the floor still ties the columns together; they carry no gravity load, so the slab's own moments are the direct design ones. A column line that has a beam gets no strip, and the beam takes its share of the lateral moment at the joint, so a corner column held by two edge beams transfers almost none of it through the slab. The columns are designed for the slab's gravity moments (cl 31.4.5) as well as the frame's.

**Outputs.** The inspector gives each panel's strips, the column strip and middle strip bars and the punching table of its columns; a **Punching** schedule lists every column (`schedule-punching.csv`); the bar schedule has the bottom bars and top bars with the lengths of IS 456 Fig 16 and the punching links; the drop panels are in the quantities and drawn in the 3D view.

Section 16 lists what is still approximate.

### Ribbed and waffle slabs (phase G5)

**What it designs.** Three types, to IS 456 clause 30 (ribbed and hollow-block floors) and, for the last, clause 31.1:

- **Ribbed slab** (`slab.ribbed`): a one-way joist floor. Ribs of width `bw` at centres `s` run in the short-span direction under a topping of thickness `Df`; the panel sits on beams or walls. Cast with removable forms (`block` 0) or between permanent filler blocks (`block` = their unit weight).
- **Waffle slab** (`slab.waffle`): ribs both ways under the topping, on beams.
- **Waffle flat slab** (`slab.waffle_flat`): a waffle that rests on columns with **solid heads** round them, the flat-slab arrangement of cl 31.1 and 31.6. Like the flat slab it needs a structure with no interior beams, and it is never a project default.

Give the type to the panels in the structure editor (the first two may also be the project default).

**How it is designed.** The engine analyses the **solid slab the ribs replace** (the same one-way, continuous-strip and Annex D or Table 12 two-way machinery as other slabs, cl 30.2, or the direct design method for the waffle on columns) with the self-weight of the ribbed section, then gives each rib its share, the moment and shear per metre times its spacing.

- **Sagging** is a T section: the flange is the topping over the effective width of cl 23.1.2 (but not more than the spacing), solved by Annex G with compression steel only if the section needs it (it says so otherwise). **Hogging** at a support is a rectangle, the rib alone (the compression is at the soffit). Where the rib alone cannot carry it, the slab is made **solid for a band** next to the support; the band is as long as it takes for the hogging moment to fall to what the rib can carry (rounded up to 50 mm), its steel is designed per metre, and the ribs stop there.
- **Shear** (cl 30.3, 40) is τv = V / (bw d) against τc for half the bottom bars (the larger bar steel is not counted) and the maximum stress; links are 6 mm (8 mm when 6 mm would be closer than 75 mm) over the length where the shear is more than the concrete takes. **Deflection** is the span to depth of a flanged beam (cl 30.4, 23.2) with the web-width factor from bw/bf.
- **Geometry** (cl 30.5): rib at least 65 mm wide, centres at most 1.5 m, depth below the topping at most 4 × the width, topping at least 50 mm and a tenth of the clear spacing (BS 8110 practice, marked VERIFY), ribs along each edge parallel to the span as wide as the bearing. A rib that breaks a rule is **reported failing and not changed**: you set the rib, the engine finds the depth `t` (Auto, from span/20 for ribs, span/22 for waffles; a fixed value is kept) until every check passes or the depth rule stops it.
- **Steel**: bottom bars 12 to 25 mm in one layer, at least two per rib, at least 0.85 bw d / fy; top bars 10 to 20 mm; where the continuous slab is designed as simply supported the top steel over the support is at least a quarter of the span's (cl 30.7(b)); the **topping mesh** (6 or 8 mm both ways) holds 0.12 % and the spacing of cl 26.3.3 for the moment between the ribs, w·(clear spacing)²/12.
- **Waffle flat slab.** The strips, column and middle strip shares and the punching shear at the columns are the flat slab's (section above). The bottom steel of a strip is given per rib (a T section; "n-dia per rib"); the top steel is one mat designed through the solid head. Two extra checks: the ribs **at the edge of the solid head** must carry the hogging moment that is left there (it falls to zero over a quarter of the clear span from the support face, and the rib alone carries it), and **punching** is checked again at the head's edge with the stress divided by bw/s (only the ribs across the perimeter carry it). The head is searched in steps (default a third of the shorter span, then larger) together with `t`, by least concrete, and a head you fix is kept.

**Loads and the frame.** The self-weight is the topping plus the ribs (plus the filler blocks, when permanent), so a ribbed slab is lighter than the solid slab of the same depth, and the beams and columns are designed for that. For the waffle on columns the slab strips that stiffen the frame use the **equal-inertia solid thickness** of the T section.

**Outputs.** Each panel's record gives the rib, the bars per rib in each direction, the solid band, the links, the topping and the weight against a solid slab; the slab schedule, the **bar schedule** (rib bars counted per rib, band bars, links, topping mesh), the **quantities** (concrete as the equivalent depth plus solid bands and heads, **rib side formwork**, filler blocks when permanent), the drawings (text on the framing plan) and the report carry it. The 3D view draws the topping and the ribs (and the quarter heads at the corners of a waffle on columns); the Inspector lists the rib, its weight, the ribs table and the topping mesh.

## 11. Design and read the results

### Run the design

Press **Design** (`DESIGN`, `DS`), on the Structure or Check tab. It will refuse if the check has errors, and list them. Otherwise it:

1. saves a new revision of the project (so the design is tied to it);
2. designs it on the server: loads, 3D analysis, then every member, and repeats until the sizes settle (the sample G+4 takes seven passes and a few seconds; eight passes is the limit unless you raise it, see [section 12](#12-use-it-without-the-viewer));
3. opens the **Results** workspace with the answer.

Designing a plan that was never framed also works: the engine frames it as it designs. You then get its own frame and cannot see it first, so framing in the Frame workspace is better.

### Results workspace

| View | What it shows |
|---|---|
| **Plan** | A level at a time (choose it in the ribbon, or `LEVEL First`, `LEVEL UP`, `LEVEL DOWN`). Members are coloured by **utilisation** (green fine, orange high) or **status** (`COLOR UTIL`, `COLOR STATUS`). Failing members show a red ✗; advisory checks an orange ! |
| **3D** | The framed building. `VIEW ISO`, `TOP`, `FRONT`, `SIDE`. **Show levels up to** hides the upper floors. `MODE 1` animates the first vibration mode shape; `MODE OFF` stops it |
| **Analysis** | Modal periods, seismic base shear, storey drifts, wind and loads, against the code limits |
| **Schedules** | `SCHEDULE COLUMNS`, `BEAMS`, `SLABS`, `FOOTINGS`, `LINTELS` or `QUANTITIES`: every member with its size, steel and status |
| **Notes** | What the engine assumed, warnings and known limitations. Read it |

Click a member and the **Properties** palette shows its checks, its type, **why** it has that type, and each parameter marked **auto** or **fixed**. `FIND C6` selects a member by mark; `NEXT` and `PREVIOUS` go through every failing or advisory member. The status bar shows the totals.

### Change something and run again

Go back to **Frame** (the **Frame plan** tab, or `FRAME`). Fix the failing member (a larger size, another type, a moved column), press **Design**, and compare.

### The other outputs

A design run also writes a full-document report, schedules, a bar bending schedule, quantities and DXF drawings. They are in the server's `jobs/<id>/out/` folder, and also downloadable at `http://127.0.0.1:8765/api/jobs/<id>/files/<name>`. The `<id>` is in the line the command line prints after a design (`Loaded /api/jobs/<id>/files/results.json`).

| File | Content |
|---|---|
| `report.html` | Design basis, loads, seismic and wind, member design tables, quantities, notes, sign-off block |
| `results.json` | Everything as data, read by the viewer |
| `project.p2s.json` | The project that was designed |
| `schedule-*.csv`, `bbs.csv`, `boq.csv` | Schedules, bar bending schedule, bill of quantities |
| `drawings/*.dxf` | S-101 column layout, S-102 foundation plan, S-103 plinth beams, S-104 onward framing plans |
| `model.ifc` | The structure as an IFC4 model, for Revit, ArchiCAD, Solibri and the like (see below). The **IFC** button in the Results ribbon downloads it |
| `drawings/drawings.pdf` | The drawings as one PDF, A3 landscape, a page per sheet. Made only on request: `p2s run --pdf` or `p2s pdf <folder>` |

### IFC model (phase H1)

Every design run also writes `model.ifc` (IFC4, or IFC4X3 with `p2s ifc --schema IFC4X3`), if IfcOpenShell is installed (`pip install ifcopenshell`; the engine works without it and leaves the file out). It is built from `results.json`, so a finished design can be exported again without running it.

| In the building | IFC |
|---|---|
| Levels | `IfcProject` > `IfcSite` > `IfcBuilding` > `IfcBuildingStorey`, the foundation level at its negative elevation |
| Grid | `IfcGrid` with the axis tags (1, 2, … and A, B, …) |
| Columns | `IfcColumn`, one per column per storey, rectangle or circle profile; an `IfcColumnType` for each size, with its material profile set |
| Beams | `IfcBeam`: `BEAM`, `SPANDREL`, or `USERDEFINED` with `PLINTH_BEAM` for plinth beams |
| Slabs | `IfcSlab`, `FLOOR` or `ROOF`; ribs, solid heads and drop panels are part of the body, and the topping and ribs are separate solids; a raft is `BASESLAB` |
| Footings | `IfcFooting`: `PAD_FOOTING`, `STRIP_FOOTING`, `PILE_CAP`, a strap as two pads and a `FOOTING_BEAM`; piles as `IfcPile` `BORED` |

Geometry is in metres as swept solids, placed relative to the storey. Each element carries the concrete grade (`Pset_ConcreteElementGeneral`: strength class `M25`, reinforcement `Fe500`, cover), the usual common property set (`Pset_ColumnCommon` …) and a `Stambh3D_Design` set with its status, utilisation, reinforcement text and failing checks; the project carries the design basis. GlobalIds are made from the member marks, so exporting the same design twice gives the same ids and an edited design updates the elements it had. The file is checked against the schema, including its WHERE rules, by `p2s ifc results.json --check`.

That command also runs the **IDS** (Information Delivery Specification) of the export, `engine/p2s/outputs/stambh3d.ids`, if `ifctester` is installed (`pip install ifctester`). Valid IFC says nothing about what a receiver gets; the IDS says it: every column, beam, slab, footing and pile has its concrete and steel grade (`M25`, `Fe500`), its design record (mark, status), a name, a material and a storey; beams have a span; columns and beams a utilisation; slabs say floor, roof or base slab; storeys have an elevation; the project has its design basis. It is plain IDS 1.0 XML, so a BIM coordinator can run it in Solibri, BIMcollab or Bonsai without Stambh3D, and `p2s run` records the result in `manifest.json` (`ifc.ids`). Run another party's IDS on our export with `ids.check(file, "theirs.ids")` in Python.

**Not in the IFC yet:** reinforcement bars (the bar schedule is a table, not bar geometry), the structural analysis model, lintels, walls and openings.

### Architecture DXF (phase H2)

`EXPORT DXF` writes a sheet of the project (walls, openings, room names, zones) as a DXF the engine's own reader takes back: the round trip DXF → project → DXF → project gives the same walls, openings, rooms and zones. Layers are `A-WALL` (two face lines per wall piece, broken at openings), `A-WALL-PATT` (the fill), `A-DOOR` (leaf and swing), `A-GLAZ` (three lines), `A-ANNO-ROOM` (room names) and the zone layers `A-BALC`, `A-STAIR`, `A-LIFT`, `A-PARK`, `A-DRIVE`, `A-PLOT`; units are metres. A DXF cannot carry everything: sill and head heights are worked out again by the reader, a plain opening wider than 2 m reads back as a break in the wall, and doors always swing the same way. Walls off the X and Y axes are left out, with a note. From a terminal: `p2s plan-dxf project.json --out folder [--sheet name]`; the API route is `POST /api/plan-dxf?sheet=name` with the project as the body.

### PDF sheets (phase H3)

`p2s run … --pdf`, or `p2s pdf <out folder>` afterwards, draws the structural DXFs through ezdxf's drawing add-on and matplotlib (not PyMuPDF, which is AGPL) into `drawings/drawings.pdf`: A3 landscape, black on white, a page per sheet. It is slow (about two seconds a sheet) and large (about a megabyte a sheet, because text is drawn as outlines), which is why it is off by default. It needs matplotlib (`pip install matplotlib`).

## 12. Use it without the viewer

### From a project document

```bash
.venv/bin/python -m p2s run out/project.p2s.json --out out
```

Any `project.json` you exported from the viewer works. `--no-drawings` skips the DXF drawings. `--max-iter 12` allows more resizing passes. The exit code is 0 when every member passes and 2 when something fails.

### From the architect's DXF

Make a folder with `project.json` and one DXF per distinct floor plan, as in `samples/g4-residential/`:

```bash
.venv/bin/python -m p2s run samples/g4-residential --out out
```

`project.json` names the levels and which sheet stands on each, the structure sheet, the parapet and tank, and optionally a `basis` (seismic zone, soil type, safe bearing capacity, concrete grade, covers…). See the README for the units, layers and wall rules.

### Other commands

```bash
.venv/bin/python -m p2s ifc-plan building.ifc --out plans    # an architect's IFC: one architectural DXF per storey
.venv/bin/python -m p2s serve --port 8765     # the web app and API
.venv/bin/python -m p2s schema --check        # are the generated schema and types current?
.venv/bin/python -m p2s ifc out/results.json --check          # the IFC model of a finished design, validated
.venv/bin/python -m p2s plan-dxf project.json --out plans     # every sheet as an architectural DXF
.venv/bin/python -m p2s pdf out                               # the drawings of a run as one PDF
```

## 13. Command reference

Type `HELP` for this list in the app. Aliases are in brackets.

**Navigation and view**

| Command | |
|---|---|
| `DRAW` (`DF`), `FRAME` (`FR`), `RESULTS` (`RES`) | Switch workspace |
| `PLAN` (`PL`), `3D`, `VIEW ISO\|TOP\|FRONT\|SIDE` | Switch view; set the 3D camera |
| `ZOOM E\|IN\|OUT\|factor` (`Z`) | Zoom; `E` fits everything |
| `LEVEL [name\|UP\|DOWN]` (`LV`) | Set the plan level, or list levels |
| `LAYER name ON\|OFF`, `COLOR UTIL\|STATUS\|TYPE\|PLAIN`, `MODE n\|OFF` | Results display |
| `THEME LIGHT\|DARK\|SYSTEM`, `BACKGROUND DARK\|LIGHT` | Appearance |
| `FIND id` (`F`), `NEXT` (`N`), `PREVIOUS`, `CLEAR` | Locate and step through members and problems |
| `ANALYSIS`, `SCHEDULE …`, `NOTES` | Results reports |
| `HELP` (`?`) | List commands |

**Project and files**

| Command | |
|---|---|
| `NEW [BLANK\|1BHK\|2BHK\|3BHK\|SHOPS\|G4]` | New project from a template |
| `OPEN`, `EXPORT [DXF [sheet]]`, `SAVE [NEW]`, `PROJECTS [id [rev]] [!]` | Open, download (the project, or a sheet as DXF), save, list |
| `UNDO` (`U`), `REDO` | Undo and redo (plan and structure) |
| `STOREY`, `SHEET [name]` | Add a floor; switch the sheet |

**Draw**

| Command | |
|---|---|
| `WALL [t]` (`W`), `ROOMRECT` (`RR`), `ROOM` (`RM`), `ZONE [kind]` (`ZN`) | Draw |
| `DOOR`, `WINDOW`, `OPENING` (`DR`, `WN`, `OP`) | Place openings |
| `MOVE`, `COPY`, `ROTATE`, `MIRROR`, `OFFSET`, `TRIM`, `EXTEND`, `SPLIT`, `JOIN`, `ERASE` | Modify |
| `UNDERLAY [STOREY name]`, `CALIBRATE`, `ALIGN`, `IMPORT [!]` | Trace a DXF, an IFC (one storey at a time) or an image |
| `ORTHO`, `POLAR [deg\|OFF]`, `GRID`, `SNAP`, `CHECK` | Aids and checks |

**Frame**

| Command | |
|---|---|
| `AUTOFRAME` (`AF`), `REGEN` (`RG`) | Frame the plan; frame again keeping locked members |
| `COLUMN` (`CN`), `BEAM [PLINTH]` (`BM`), `SLAB` (`SB`) | Draw members |
| `MOVE`, `ROTATE`, `ERASE` | Modify the structure |
| `SELECT [ALL\|marks\|FAMILY [filter]]` | Select |
| `TYPE [members] type\|DEFAULT` (`TY`) | Give members a type |
| `SET [members] param value\|AUTO` | Fix a parameter or hand it back |
| `SHAPE [columns] CIRCLE [D]\|RECT [b [d]]`, `ENDS [beams] start [far]` | Column shape; beam ends |
| `LOCK`, `UNLOCK` (`LK`, `ULK`), `FOOTING COMBINE\|SPLIT` (`FT`) | Locks and shared footings |
| `DEFAULTS [family type\|AUTO]` (`DEF`), `CHECK`, `COLOR TYPE\|PLAIN` | Defaults, check, colours |
| `DESIGN` (`DS`) | Save and design |

## 14. Mouse and keyboard

| Action | How |
|---|---|
| Pan | Hold the middle mouse button, or hold `Space` and drag |
| Zoom | Mouse wheel, about the cursor. `ZOOM E` fits everything |
| Select | Click. Box left to right = inside; right to left = touching. `Shift` adds |
| End a tool | `Enter` or right-click |
| Cancel a tool, then clear selection | `Esc` |
| Erase | `Delete` or `Backspace` |
| Undo, redo | `Ctrl+Z`, `Ctrl+Y` (`Cmd` on a Mac) |
| Select all | `Ctrl+A` |
| Save | `Ctrl+S`; `Ctrl+Shift+S` for a new project |
| Snap, grid, ortho, polar | `F3`, `F7`, `F8`, `F10` |
| Hide or show the ribbon | Double-click a ribbon tab |

## 15. When something goes wrong

| You see | Why, and what to do |
|---|---|
| *"…need a server: SAVE, PROJECTS, DXF underlays, AUTOFRAME and DESIGN"* | You opened the viewer without `p2s serve`. Start it and use its address (`/viewer/`), or use `EXPORT` to keep your work |
| `AUTOFRAME` says *"only N walls were read"* or *"no columns could be placed"* | The structure sheet has too little wall. Check that its walls are at least 200 mm thick, that the right sheet is the structure sheet, and (for a DXF) that the drawing units are right |
| *"Not designed: N problems to fix first"* | The check found errors. `CHECK` lists them; `NEXT` goes to each |
| **A beam is "not along X or Y"** | You moved a column off its grid line, so its beams are slanted. Only X and Y beams are analysed. Move the column back, or `ERASE` the beam and draw new ones along X or Y |
| **"…ends on the middle of B4: split B4 there"** | A beam ends on another beam, but they do not join. Draw a beam to meet it, or move the end onto a column |
| **"its east edge has no beam along its whole length"** | A slab panel needs a beam on every edge to carry its load. Draw the beam, or delete the slab |
| **"…is planned"** warnings | You picked a type the engine does not design yet. It is drawn and its load is carried, but the member is reported as not designed. Pick a designed type to get a design |
| A member **fails** with a fixed size | A fixed size is only checked. Raise it, or set the parameter to Auto so the engine resizes it |
| **Save refused (409)** | The project has a newer revision. `PROJECTS id` to open the latest, repeat your change, `SAVE` again |
| **A beam or slab came back after Regenerate** | It was erased but not locked. Lock what you want kept before regenerating |
| New buttons or commands are missing | You are running an old build: `npm run build` in `viewer/`, and restart `p2s serve` |
| Result numbers look odd | Check **Notes**, which lists the engine's assumptions and limits. Then check your room names against the table in section 6: an unrecognised name is a general room at 2 kN/m² |

## 16. What it does not do yet

Know these before relying on a result.

- **Draft only.** Code tables are transcribed for this prototype and marked `VERIFY` in `engine/p2s/codes/`. Check them against licensed BIS copies. Nothing here replaces an engineer's review and signature.
- **Orthogonal plans.** Walls and beams must run along X or Y. Angled walls can be drawn but are not framed, and a beam not along X or Y stops a design run.
- **Planned types are not designed.** Sloped, stepped and wall strip footings, columns other than tied RC and helical RC (L and T shapes, steel, composite and the rest), beams other than RC, and slabs other than the standard RC, cantilever, flat plate, flat slab, ribbed and waffle are pickable and drawn, but carried as not designed. Each shows its phase in the badge.
- **Circular columns are designed, with limits.** The strength table is computed in Python (the Rust port comes later), so a building with many circular columns takes a few seconds longer. The shear area of a circle (D × 0.8 D) and the IS 13920 hoop formula for circles are marked VERIFY. Drawings show a circular column as a circle in plan and in the schedule; there is no section drawing of its bars yet.
- **Combined and strap footings are first-generation designs.** They are rigid-footing designs: the soil pressure is taken as a straight line from the resultant, with no springs, so a long footing (a run of four columns, say) is reported with a rigid-footing warning when its columns are far apart, and is better as a strip footing on springs (`fdn.strip.column`, phase G2; the engine picks it for three or more overlapping pads in a line). Combined footings are only made for columns in a line along X or Y. The seismic soil check enumerates the sign of the earthquake force at each column (the analysis gives magnitudes) and takes the column moments in the worst direction. Strap footings are not checked for punching under the exterior column (the strap carries it). Plan quantities, bars and the drawing of these footings are first cut: the bar schedule treats links as closed rectangles, curtailment is not detailed, and the foundation plan shows plan shapes but no sections.
- **The engine will not combine columns more than 8 m apart on a line,** and does not make a two-column combined footing longer than six times its width: such a group stays flagged, and you can give it a strip footing or a raft yourself.
- **Beams (phases F1 and F2).** Pinned and free ends, live-load patterns, T/L flanges, roles, torsion labelling and IS 13920 joint shear are designed, and lintels are designed over wall openings. The flange does not stiffen the frame model (the ratio is reported), and a flange is only claimed between the supports. Patterns apply to beams only. The 0.45 fck outstand stress of Annex G-2.2, the flange factor of Fig 6, and the clause behind the simply supported anchorage text are marked VERIFY.
- **Joint shear and lintels (phase F2).** The joint check takes the confinement coefficients (1.5, 1.2, 1.0), the 1.25 fy stress, the 1.4 column-shear factor and the effective joint width as this prototype reads IS 13920:2016 cl 9 (the amendments were not at hand): all marked VERIFY. The joint's confining hoops are taken through from the column, not designed again. Lintels carry dead load only; a lintel under a sunshade, a lintel whose wall carries a floor load or a point load, and the 1.0 N/mm2 masonry bearing limit are marked VERIFY or not designed. Lintels are not in the quantities, the bar schedule, the drawings or the report yet.
- **Slabs (phase F2).** One-way continuity and sunken slabs are designed as described in section 10. Continuity is only found between one-way panels of the same width edge to edge; a one-way panel against a two-way panel, or a strip whose supports are columns (no beam), is not continuous in the design. The slab does not feed the frame: its stiffness and the reaction shift of continuity are not applied to the beams, and a one-way strip's ends are taken as simple supports. Table 12 coefficients are used only for a lone one-way panel (cl 22.5.1 is not used for strips). The 19 kN/m3 fill density and the 50 mm clearance under a sunken slab are marked VERIFY.
- **Rafts and strips (phases G1, G2).** The flexible raft is a plate on **independent Winkler springs** (no shear transfer in the soil, no coupling between columns' settlements other than through the plate), with the design moments averaged over column strips and one steel mesh per face and direction (zoning column and middle strips is left to the detailer). The rigid raft takes the column base moments in the soil pressure only. There is no groundwater uplift (IS 2950 cl 4.4), no openings (a lift pit), no thickness zones, and the outline is a rectangle. A strip footing is a beam on springs of constant width and depth under columns in one line. `ks` defaults to 120 × SBC; the IS 1904 limits, the EC2 punching factors, the 0.4 m element size and the column-strip fraction are marked VERIFY or are practice values. With `soil_springs` each column sits on its own patch of soil, so a raft or a strip footing has no stiffness between its columns in that analysis. Piles are described in the next bullet.
- **Piles and pile caps (phase G3).** Bored cast-in-situ piles only, two to six under one column, never chosen by the engine. The capacity comes from the soil profile in the design basis by the **static formula**, which the standard wants confirmed by an initial load test: Nq, the adhesion factor and the depth-of-fixity curve were **read off the printed figures** and are marked VERIFY, as are K = 1 for bored piles, the lower ends of the nh and k1 tables, the pile weight (15 kN/m³), the 5 mm lateral limit, the 0.9 lever arm of the cap's tie and the 10 % for cap and fill. Settlement of a pile and of the group is **not** checked, nor is negative skin friction, downdrag or scour. Block failure is checked only for piles in clay throughout. The lateral check takes the top layer's modulus for the whole length and the moment reduction of Annex C Fig. 5 as 1 (conservative); the group's effect on lateral stiffness is not applied. The frame is analysed on a fixed base at the pile cap; pile-head springs are not in the model. The soil above the cap is ignored. A column at the plot edge usually gets a cap that crosses the plot line and is flagged: use a strap, a smaller group or a tie to a neighbour.
- **Flat slabs (phase G4).** The direct design method only: a layout outside cl 31.4.1 is flagged, and the equivalent frame method, openings near columns, the marginal-beam reduction (cl 31.3.2) and shear heads or studs are not designed. The slab strips give the frame its lateral stiffness at half the frame width and a quarter of the gross inertia, a practice value; the strips carry no gravity load. Punching takes the whole tributary reaction (an edge beam's share is not taken off) with a 1.15 continuity factor at the first interior column, also a practice value; "1.5 τc" is read as 1.5 × 0.25 √fck without ks. The bar lengths follow Fig 16 as best read from the scan; the engine treats a column head as the support only where it is wider than the column.
- **Ribbed and waffle slabs (phase G5).** The rib dimensions (`bw`, `s`, `Df`) are your inputs; only the depth is searched, and one depth serves a whole floor level unless you fix a panel's `t`. Ribs run along the short span only (no choice of direction), a balcony on a long edge of a ribbed panel is not designed (it says so on the panel), and cross ribs (bridging), openings, the contribution of block walls to the rib width in shear (cl 30.3) and floor vibration are not designed. A waffle's strip stiffness for the frame is the equal-inertia solid slab. These are marked **VERIFY**: the shear of a rib is taken without the depth factor k of cl 40.2.1.1 and with half of the bottom steel; the topping minimum of 50 mm or a tenth of the clear spacing; 0.85 bw d / fy as the minimum rib steel; the quarter-span fall of the hogging moment from a solid head and the ribs-only share bw/s at the head's edge, with ks τc unchanged; 0.9 for the waffle's span to depth without a drop; the solid heads' default size (a third of the span); and the 150 to 300 mm spacing the topping mesh gets from cl 26.3.3 with the cover of a slab, which makes the mesh heavier (6 mm at 75 mm) than builders usually put in a thin topping.
- **Interoperability (phase H).** The IFC export has no reinforcement bars, analysis model, lintels, walls or openings, and uses arbitrary or standard profiles (no `IfcRelVoidsElement`). IFC4X3 is written with the same classes and checked, but few tools read it. The plan DXF is orthogonal walls only and loses what a DXF cannot hold (sill and head heights, door swing side, a plain opening wider than 2 m). DWG input (an ACadSharp sidecar) and the Pascal scene importer are not built. Reading an IFC takes walls, openings, rooms and zones only (no curved or sloping walls, no columns or slabs), and a storey is read at a time. The PDF is a rendering of the DXF sheets, not a plotted layout with viewports and scales.
- **Fixed sizes are not grown.** The engine never enlarges a fixed size, so a fixed member can fail where an Auto one would have been enlarged. That is intended: fixed means "check this".
- **Undo is per session.** `UNDO` works until you reload the page. Revisions on the server are your longer history.
- The details of what each type will do, and when, are in `docs/plan-member-types-and-plan-editor.md`.
