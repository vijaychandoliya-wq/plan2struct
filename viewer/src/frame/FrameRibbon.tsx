/** The ribbon in the Frame workspace: Structure, Types, Check and View tabs. Every button runs its
 *  command through the command line, so it is echoed there and can be typed next time. */
import { Big, Group, Small, Stack } from '../cad/Ribbon';
import { Icon } from '../cad/icons';
import type { Aids } from '../cad/types';
import type { ThemeMode } from '../theme/palette';
import type { ColorBy, FrameToolId } from './useFrame';

export type FrameTab = 'structure' | 'types' | 'check' | 'view';

const TABS: { id: FrameTab; label: string }[] = [
  { id: 'structure', label: 'Structure' },
  { id: 'types', label: 'Types' },
  { id: 'check', label: 'Check' },
  { id: 'view', label: 'View' },
];

export interface FrameRibbonProps {
  tab: FrameTab;
  setTab: (t: FrameTab) => void;
  minimized: boolean;
  setMinimized: (v: boolean) => void;
  tool: FrameToolId | null;
  run: (line: string) => void;
  framed: boolean;
  hasSel: boolean;
  colsSel: number;
  colorBy: ColorBy;
  errors: number;
  warnings: number;
  busy: boolean;
  aids: Aids;
  setAid: (a: keyof Aids, on: boolean | 'toggle') => void;
  canvasMode: ThemeMode;
  setCanvasMode: (m: ThemeMode) => void;
  propsOpen: boolean;
  toggleProps: () => void;
}

export function FrameRibbon(p: FrameRibbonProps) {
  const on = (id: FrameToolId) => p.tool === id;
  let panel;
  switch (p.tab) {
    case 'structure':
      panel = (
        <>
          <Group label="Project">
            <Big icon="save" label="Save" onClick={() => p.run('SAVE')} title="Save a new revision on the Stambh3D server (SAVE, Ctrl+S)" />
            <Stack>
              <Small icon="open" label="Open" onClick={() => p.run('OPEN')} title="Open a project.json or results.json (OPEN)" />
              <Small icon="download" label="Export" onClick={() => p.run('EXPORT')} title="Download the project, structure included (EXPORT)" />
            </Stack>
          </Group>
          <Group label="Frame">
            <Big icon="autoframe" label={p.framed ? 'Regenerate' : 'Frame plan'} disabled={p.busy} onClick={() => p.run(p.framed ? 'REGEN' : 'AUTOFRAME')} title={p.framed ? 'Frame the plan again; locked members are kept (REGEN)' : 'Place columns, beams, slabs and footings from the walls (AUTOFRAME, needs the server)'} />
          </Group>
          <Group label="Members">
            <Big icon="column" label="Column" pressed={on('column')} onClick={() => p.run('COLUMN')} title="Place columns (COLUMN, CN)" />
            <Big icon="beam" label="Beam" pressed={on('beam')} onClick={() => p.run('BEAM')} title="Draw beams along X or Y; type P to switch to plinth beams (BEAM, BM)" />
            <Big icon="slab" label="Slab" pressed={on('slab')} onClick={() => p.run('SLAB')} title="Draw a slab panel from two corners (SLAB, SB)" />
          </Group>
          <Group label="Modify">
            <Stack>
              <Small icon="move" label="Move" pressed={on('move')} disabled={!p.hasSel} onClick={() => p.run('MOVE')} title="Move the selection; beams on moved columns follow (MOVE)" />
              <Small icon="rotate" label="Rotate 90°" disabled={!p.colsSel} onClick={() => p.run('ROTATE')} title="Turn the selected columns a quarter turn (ROTATE)" />
              <Small icon="erase" label="Erase" disabled={!p.hasSel} onClick={() => p.run('ERASE')} title="Erase the selection (ERASE, Delete)" />
            </Stack>
            <Stack>
              <Small icon="lock" label="Lock" disabled={!p.hasSel} onClick={() => p.run('LOCK')} title="Keep the selection when regenerating (LOCK)" />
              <Small icon="unlock" label="Unlock" disabled={!p.hasSel} onClick={() => p.run('UNLOCK')} title="Let Regenerate replace the selection (UNLOCK)" />
              <Small icon="footing" label="One footing" disabled={p.colsSel < 2} onClick={() => p.run('FOOTING COMBINE')} title="One footing under the selected columns, for combined, strap or raft types (FOOTING COMBINE)" />
            </Stack>
          </Group>
          <Group label="Design">
            <Big icon="design" label="Design" disabled={p.busy || p.errors > 0} onClick={() => p.run('DESIGN')} title={p.errors ? `Fix ${p.errors} problem${p.errors === 1 ? '' : 's'} first (CHECK lists them)` : 'Save, then design this revision and show the results (DESIGN)'} />
          </Group>
        </>
      );
      break;
    case 'types':
      panel = (
        <>
          <Group label="Types">
            <Big icon="properties" label="Defaults" onClick={() => p.run('DEFAULTS')} title="The project's default type per member family (DEFAULTS)" />
            <Big icon="typeTag" label="Pick type" pressed={p.propsOpen} onClick={p.toggleProps} title="Type and parameters of the selection are in the Properties palette (TYPE, SET)" />
          </Group>
          <Group label="Select">
            <Stack>
              <Small icon="column" label="Columns" onClick={() => p.run('SELECT COLUMNS')} title="SELECT COLUMNS [EDGE|INSIDE|LOCKED|TYPE key]" />
              <Small icon="beam" label="Beams" onClick={() => p.run('SELECT BEAMS')} title="SELECT BEAMS [PLINTH|FLOOR|EDGE|…]" />
            </Stack>
            <Stack>
              <Small icon="slab" label="Slabs" onClick={() => p.run('SELECT SLABS')} title="SELECT SLABS" />
              <Small icon="footing" label="Footings" onClick={() => p.run('SELECT FOOTINGS')} title="SELECT FOOTINGS" />
            </Stack>
            <Stack>
              <Small icon="column" label="Edge columns" onClick={() => p.run('SELECT COLUMNS EDGE')} title="Columns on the building edge (SELECT COLUMNS EDGE)" />
              <Small icon="beam" label="Plinth beams" onClick={() => p.run('SELECT BEAMS PLINTH')} title="SELECT BEAMS PLINTH" />
            </Stack>
          </Group>
          <Group label="Colour">
            <Stack>
              <Small icon="legend" label="By type" pressed={p.colorBy === 'type'} onClick={() => p.run('COLOR TYPE')} title="Colour members by type, with a legend (COLOR TYPE)" />
              <Small icon="structure" label="Plain" pressed={p.colorBy === 'plain'} onClick={() => p.run('COLOR PLAIN')} title="COLOR PLAIN" />
            </Stack>
          </Group>
        </>
      );
      break;
    case 'check':
      panel = (
        <>
          <Group label="Check model">
            <Big icon="check" label="Check" onClick={() => p.run('CHECK')} title="Type rules and frame geometry, without designing (CHECK)" />
            <div className="rb-check" role="status">
              <span className="rb-tally" style={{ color: p.errors ? 'var(--c-error-text)' : 'var(--c-valid-text)' }}>{p.errors ? `✗ ${p.errors} to fix` : '✓ ready'}</span>
              <span className="rb-tally">! {p.warnings} warning{p.warnings === 1 ? '' : 's'}</span>
            </div>
            <Stack>
              <Small icon="issue" label="Next" onClick={() => p.run('NEXT')} title="Go to the next problem (NEXT)" />
              <Small icon="issue" label="Previous" onClick={() => p.run('PREVIOUS')} title="PREVIOUS" />
            </Stack>
          </Group>
          <Group label="Design">
            <Big icon="design" label="Design" disabled={p.busy || p.errors > 0} onClick={() => p.run('DESIGN')} title="Save, then design this revision and show the results (DESIGN)" />
          </Group>
        </>
      );
      break;
    case 'view':
      panel = (
        <>
          <Group label="Navigate">
            <Big icon="fit" label="Fit" onClick={() => p.run('ZOOM E')} title="Fit the structure in the view (ZOOM E)" />
            <Stack>
              <Small icon="zoomIn" label="Zoom in" onClick={() => p.run('ZOOM IN')} />
              <Small icon="zoomOut" label="Zoom out" onClick={() => p.run('ZOOM OUT')} />
            </Stack>
          </Group>
          <Group label="Aids">
            <Stack>
              <Small icon="grid" label="Grid" pressed={p.aids.grid} onClick={() => p.setAid('grid', 'toggle')} title="Drawing grid (F7)" />
              <Small icon="snap" label="Snap" pressed={p.aids.snap} onClick={() => p.setAid('snap', 'toggle')} title="Snap to columns, beam ends, grids and wall junctions (F3)" />
              <Small icon="crosshair" label="Crosshair" pressed={p.aids.crosshair} onClick={() => p.setAid('crosshair', 'toggle')} />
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
