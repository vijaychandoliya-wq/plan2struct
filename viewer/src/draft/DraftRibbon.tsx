/** The ribbon in Draft mode: Draw, Modify and View tabs. Every button runs its command through the
 *  command line, so what it does is echoed there and can be typed next time. */
import type { ChangeEvent } from 'react';
import { Big, Group, Small, Stack } from '../cad/Ribbon';
import { Icon } from '../cad/icons';
import type { Aids } from '../cad/types';
import type { ThemeMode } from '../theme/palette';
import type { DraftAids } from './DraftView';
import { THICKNESSES, ZONE_KINDS, type ToolId } from './tools';

export type DraftTab = 'draw' | 'modify' | 'view';

const TABS: { id: DraftTab; label: string }[] = [
  { id: 'draw', label: 'Draw' },
  { id: 'modify', label: 'Modify' },
  { id: 'view', label: 'View' },
];

const POLAR_STEPS = [15, 30, 45, 90];

export interface DraftRibbonProps {
  tab: DraftTab;
  setTab: (t: DraftTab) => void;
  minimized: boolean;
  setMinimized: (v: boolean) => void;
  tool: ToolId | null;
  run: (line: string) => void;
  canUndo: boolean;
  canRedo: boolean;
  lastEdit: string;
  thickness: number;
  setThickness: (t: number) => void;
  sheets: string[];
  sheet: string;
  setSheet: (s: string) => void;
  hasSel: boolean;
  aids: Aids;
  setAid: (a: keyof Aids, on: boolean | 'toggle') => void;
  daids: DraftAids;
  setDaids: (d: DraftAids) => void;
  canvasMode: ThemeMode;
  setCanvasMode: (m: ThemeMode) => void;
  blocks: number;
  warns: number;
  nextIssue: () => void;
  view: 'plan' | '3d';
  setView: (v: 'plan' | '3d') => void;
  levelsOpen: boolean;
  toggleLevels: () => void;
}

export function DraftRibbon(p: DraftRibbonProps) {
  const on = (id: ToolId) => p.tool === id;
  const onThick = (e: ChangeEvent<HTMLSelectElement>) => p.setThickness(Number(e.target.value));
  const thickOpts = THICKNESSES.includes(p.thickness) ? THICKNESSES : [...THICKNESSES, p.thickness].sort((a, b) => a - b);

  let panel;
  switch (p.tab) {
    case 'draw':
      panel = (
        <>
          <Group label="Project">
            <Big icon="save" label="Save" onClick={() => p.run('SAVE')} title="Save a new revision on the Stambh3D server (SAVE, Ctrl+S)" />
            <Stack>
              <Small icon="newDoc" label="New" onClick={() => p.run('NEW')} title="Start a new, empty project (NEW)" />
              <Small icon="open" label="Open" onClick={() => p.run('OPEN')} title="Open a project.json or results.json (OPEN)" />
              <Small icon="download" label="Export" onClick={() => p.run('EXPORT')} title="Download the project as project.json (EXPORT)" />
              <Small icon="download" label="DXF" onClick={() => p.run('EXPORT DXF')} title="Download this sheet as an architectural DXF: walls, openings, room names and zones (EXPORT DXF)" />
            </Stack>
            <div className="rb-fields">
              <label className="rb-field">
                <span>Sheet</span>
                <select value={p.sheet} onChange={(e) => p.setSheet(e.target.value)} aria-label="Sheet being drawn">
                  {p.sheets.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            </div>
          </Group>
          <Group label="Levels">
            <Stack>
              <Small icon="levels" label="Levels & sheets" pressed={p.levelsOpen} onClick={p.toggleLevels} title="Show or hide the project palette: levels, heights and sheets" />
              <Small icon="levelUp" label="Add storey" onClick={() => p.run('STOREY')} title="Add a 3 m storey under the roof (STOREY)" />
              <Small icon="cube" label={p.view === '3d' ? 'Back to plan' : '3D view'} pressed={p.view === '3d'} onClick={() => p.setView(p.view === '3d' ? 'plan' : '3d')} title="Live 3D of the walls and slabs (3D / PLAN)" />
            </Stack>
          </Group>
          <Group label="Underlay">
            <Big icon="underlay" label="Underlay" onClick={() => p.run('UNDERLAY')} title="Put a DXF, an architect's IFC or an image under this sheet to trace over (UNDERLAY)" />
            <Stack>
              <Small icon="calibrate" label="Calibrate" onClick={() => p.run('CALIBRATE')} title="Pick two points on the underlay and type their real distance (CALIBRATE)" />
              <Small icon="move" label="Align" onClick={() => p.run('ALIGN')} title="Move the underlay: a point on it, then where it belongs (ALIGN)" />
              <Small icon="download" label="Import walls" onClick={() => p.run('IMPORT')} title="Put a DXF or IFC underlay's walls, openings and room names on this sheet (IMPORT)" />
            </Stack>
          </Group>
          <Group label="Walls">
            <Big icon="wallDraw" label="Wall" pressed={on('wall')} onClick={() => p.run('WALL')} title="Draw walls point by point on their centre-lines (WALL, W)" />
            <Big icon="roomRect" label="Room" pressed={on('roomrect')} onClick={() => p.run('ROOMRECT')} title="Draw a rectangular room from two corners and name it (ROOMRECT, RR)" />
            <div className="rb-fields">
              <label className="rb-field">
                <span>Thickness</span>
                <select value={p.thickness} onChange={onThick} aria-label="Wall thickness for new walls">
                  {thickOpts.map((t) => <option key={t} value={t}>{Math.round(t * 1000)} mm</option>)}
                </select>
              </label>
            </div>
          </Group>
          <Group label="Openings">
            <Big icon="door" label="Door" pressed={on('door')} onClick={() => p.run('DOOR')} title="Place doors on walls (DOOR, DR)" />
            <Big icon="window" label="Window" pressed={on('window')} onClick={() => p.run('WINDOW')} title="Place windows on walls (WINDOW, WN)" />
            <Big icon="opening" label="Opening" pressed={on('opening')} onClick={() => p.run('OPENING')} title="Place plain openings (OPENING, OP)" />
          </Group>
          <Group label="Rooms & zones">
            <Big icon="roomTag" label="Name" pressed={on('room')} onClick={() => p.run('ROOM')} title="Name a closed room: click inside it (ROOM, RM)" />
            <Big icon="zone" label="Zone" pressed={on('zone')} onClick={() => p.run('ZONE')} title="Mark a balcony, stair, lift, parking or plot area (ZONE, ZN)" />
            <Stack>
              {ZONE_KINDS.slice(0, 3).map((k) => (
                <Small key={k} icon="zone" label={k[0].toUpperCase() + k.slice(1)} onClick={() => p.run(`ZONE ${k}`)} title={`ZONE ${k.toUpperCase()}`} />
              ))}
            </Stack>
          </Group>
          <Group label="Edit">
            <Stack>
              <Small icon="undo" label="Undo" disabled={!p.canUndo} onClick={() => p.run('UNDO')} title={p.canUndo ? `Undo ${p.lastEdit} (Ctrl+Z)` : 'Nothing to undo'} />
              <Small icon="redo" label="Redo" disabled={!p.canRedo} onClick={() => p.run('REDO')} title="Redo (Ctrl+Y)" />
              <Small icon="erase" label="Erase" onClick={() => p.run('ERASE')} title="Erase the selection, or pick things to erase (ERASE, E, Delete)" />
            </Stack>
          </Group>
          <Group label="Check">
            <div className="rb-check">
              {p.blocks > 0
                ? <button type="button" className="rb-tally txt-fail" onClick={p.nextIssue} title="Go to the next problem (CHECK)">✗ {p.blocks} blocking</button>
                : <span className="rb-tally txt-ok" title="No blocking problems">✓ Ready to frame</span>}
              {p.warns > 0 && <button type="button" className="rb-tally txt-warn" onClick={p.nextIssue} title="Go to the next warning (CHECK)">! {p.warns} warnings</button>}
            </div>
          </Group>
        </>
      );
      break;
    case 'modify':
      panel = (
        <>
          <Group label="Modify">
            <Big icon="move" label="Move" pressed={on('move')} onClick={() => p.run('MOVE')} title="Move the selection by two points (MOVE, M)" />
            <Big icon="copy" label="Copy" pressed={on('copy')} onClick={() => p.run('COPY')} title="Copy the selection (COPY, CO)" />
            <Big icon="rotate" label="Rotate" pressed={on('rotate')} onClick={() => p.run('ROTATE')} title="Rotate the selection about a point (ROTATE, RO)" />
            <Big icon="mirror" label="Mirror" pressed={on('mirror')} onClick={() => p.run('MIRROR')} title="Mirror the selection about a line (MIRROR, MI)" />
          </Group>
          <Group label="Walls">
            <Stack>
              <Small icon="offset" label="Offset" pressed={on('offset')} onClick={() => p.run('OFFSET')} title="Copy a wall at a distance (OFFSET, OF)" />
              <Small icon="trim" label="Trim" pressed={on('trim')} onClick={() => p.run('TRIM')} title="Cut a wall back to another (TRIM, TR)" />
              <Small icon="extend" label="Extend" pressed={on('extend')} onClick={() => p.run('EXTEND')} title="Extend a wall to another (EXTEND, EX)" />
            </Stack>
            <Stack>
              <Small icon="split" label="Split" pressed={on('split')} onClick={() => p.run('SPLIT')} title="Split a wall at a point (SPLIT, BR)" />
              <Small icon="join" label="Join" pressed={on('join')} onClick={() => p.run('JOIN')} title="Join two walls in line (JOIN, J)" />
              <Small icon="erase" label="Erase" pressed={on('erase')} onClick={() => p.run('ERASE')} title="ERASE, E, Delete" />
            </Stack>
          </Group>
          <Group label="Selection">
            <Stack>
              <Small icon="select" label="Select" pressed={!p.tool} onClick={() => p.run('SELECT')} title="End the running tool (Esc)" />
              <Small icon="clear" label="Clear" disabled={!p.hasSel} onClick={() => p.run('CLEAR')} title="Clear the selection (Esc)" />
            </Stack>
          </Group>
          <Group label="Edit">
            <Stack>
              <Small icon="undo" label="Undo" disabled={!p.canUndo} onClick={() => p.run('UNDO')} title={p.canUndo ? `Undo ${p.lastEdit} (Ctrl+Z)` : 'Nothing to undo'} />
              <Small icon="redo" label="Redo" disabled={!p.canRedo} onClick={() => p.run('REDO')} title="Redo (Ctrl+Y)" />
            </Stack>
          </Group>
        </>
      );
      break;
    case 'view':
      panel = (
        <>
          <Group label="View">
            <Big icon="plan" label="Plan" pressed={p.view === 'plan'} onClick={() => p.setView('plan')} title="Draw on the plan (PLAN)" />
            <Big icon="cube" label="3D" pressed={p.view === '3d'} onClick={() => p.setView('3d')} title="Live 3D of the walls and slabs (3D)" />
          </Group>
          <Group label="Navigate">
            <Big icon="fit" label="Extents" onClick={() => p.run('ZOOM E')} title="Zoom to the whole sheet (ZOOM E)" />
            <Stack>
              <Small icon="zoomIn" label="Zoom in" onClick={() => p.run('ZOOM IN')} />
              <Small icon="zoomOut" label="Zoom out" onClick={() => p.run('ZOOM OUT')} />
            </Stack>
          </Group>
          <Group label="Drafting aids">
            <Stack>
              <Small icon="snap" label="Object snap" pressed={p.aids.snap} onClick={() => p.setAid('snap', 'toggle')} title="Endpoint, midpoint, intersection, perpendicular, wall face, nearest (F3)" />
              <Small icon="grid" label="Grid" pressed={p.aids.grid} onClick={() => p.setAid('grid', 'toggle')} title="Drawing grid; points snap to it when nothing else is near (F7)" />
              <Small icon="crosshair" label="Crosshair" pressed={p.aids.crosshair} onClick={() => p.setAid('crosshair', 'toggle')} />
            </Stack>
            <Stack>
              <Small icon="ortho" label="Ortho" pressed={p.daids.ortho} onClick={() => p.run('ORTHO')} title="Keep walls on the X and Y axes (F8)" />
              <Small icon="polar" label={p.daids.polar ? `Polar ${p.daids.polar}°` : 'Polar'} pressed={p.daids.polar > 0} onClick={() => p.run('POLAR')} title="Track angles in steps (F10)" />
              <label className="rb-inline">
                <span>Step</span>
                <select
                  value={p.daids.polar || 45}
                  onChange={(e) => p.setDaids({ ortho: false, polar: Number(e.target.value) })}
                  aria-label="Polar tracking step"
                >
                  {POLAR_STEPS.map((a) => <option key={a} value={a}>{a}°</option>)}
                </select>
              </label>
            </Stack>
          </Group>
          <Group label="Canvas">
            <Stack>
              <Small icon="moon" label="Dark" pressed={p.canvasMode === 'dark'} onClick={() => p.setCanvasMode('dark')} title="BACKGROUND DARK" />
              <Small icon="sun" label="Light" pressed={p.canvasMode === 'light'} onClick={() => p.setCanvasMode('light')} title="BACKGROUND LIGHT" />
            </Stack>
          </Group>
        </>
      );
      break;
  }

  return (
    <div className={`ribbon ${p.minimized ? 'min' : ''}`}>
      <div className="rb-tabs" role="tablist" aria-label="Ribbon">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`rb-tab-${t.id}`}
            aria-selected={p.tab === t.id}
            aria-controls="rb-panel"
            className={`rb-tab ${p.tab === t.id ? 'on' : ''}`}
            onClick={() => { p.setTab(t.id); if (p.minimized) p.setMinimized(false); }}
            onDoubleClick={() => p.setMinimized(!p.minimized)}
            title="Double-click to minimise or restore the ribbon"
          >
            {t.label}
          </button>
        ))}
        <button
          type="button"
          className="rb-collapse"
          onClick={() => p.setMinimized(!p.minimized)}
          aria-label={p.minimized ? 'Show the ribbon' : 'Minimise the ribbon'}
          aria-expanded={!p.minimized}
          title={p.minimized ? 'Show the ribbon' : 'Minimise the ribbon'}
        >
          <Icon name={p.minimized ? 'chevronDown' : 'chevronUp'} size={14} />
        </button>
      </div>
      {!p.minimized && (
        <div className="rb-panel" id="rb-panel" role="tabpanel" aria-labelledby={`rb-tab-${p.tab}`}>
          {panel}
        </div>
      )}
    </div>
  );
}
