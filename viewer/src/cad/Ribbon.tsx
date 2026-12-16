import type { ChangeEvent, ReactNode } from 'react';
import { DRIFT_LIMIT, fmt, type ColorMode, type Index } from '../lib';
import { useTheme } from '../theme/ThemeContext';
import type { ThemeMode } from '../theme/palette';
import type { Results, Selection } from '../types';
import type { SchedKind } from '../views/SchedulesView';
import { Icon, type IconName } from './icons';
import type { DesignSummary, Tally } from './summary';
import type { Aids, LayerKey, Layers, Tab, ViewPreset } from './types';

export type RibbonTab = 'home' | 'view' | 'analyse' | 'design';

const RIBBON_TABS: { id: RibbonTab; label: string }[] = [
  { id: 'home', label: 'Home' },
  { id: 'view', label: 'View' },
  { id: 'analyse', label: 'Analyse' },
  { id: 'design', label: 'Design' },
];

export interface RibbonProps {
  data: Results;
  idx: Index;
  summary: DesignSummary;
  tab: RibbonTab;
  setTab: (t: RibbonTab) => void;
  minimized: boolean;
  setMinimized: (v: boolean) => void;
  view: Tab;
  goTab: (t: Tab) => void;
  level: string;
  setLevel: (l: string) => void;
  layers: Layers;
  setLayers: (keys: LayerKey[], on: boolean | 'toggle') => void;
  palettes: { layers: boolean; props: boolean; cmd: boolean };
  togglePalette: (p: 'layers' | 'props' | 'cmd') => void;
  selection: Selection | null;
  onLocate: (s: Selection) => void;
  clearSelection: () => void;
  nextIssue: (step: 1 | -1) => void;
  find: () => void;
  colorMode: ColorMode;
  setColorMode: (m: ColorMode) => void;
  legendOpen: boolean;
  setLegendOpen: (v: boolean) => void;
  zoom: (k: number) => void;
  fit: () => void;
  preset: (p: ViewPreset) => void;
  aids: Aids;
  setAid: (a: keyof Aids, on: boolean | 'toggle') => void;
  canvasMode: ThemeMode;
  setCanvasMode: (m: ThemeMode) => void;
  upTo: number;
  setUpTo: (i: number) => void;
  modeOn: boolean;
  setModeOn: (v: boolean) => void;
  modeIdx: number;
  setModeIdx: (i: number) => void;
  amp: number;
  setAmp: (a: number) => void;
  schedule: (k: SchedKind) => void;
  openFile: () => void;
  /** the IFC model of a design run on the server, when it wrote one */
  ifcUrl?: string | null;
}

/* ---------------- building blocks ---------------- */

export function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rb-group" role="group" aria-label={label}>
      <div className="rb-group-body">{children}</div>
      <div className="rb-group-label">{label}</div>
    </div>
  );
}

export interface BtnProps {
  icon: IconName;
  label: string;
  onClick: () => void;
  pressed?: boolean;
  disabled?: boolean;
  title?: string;
  badge?: ReactNode;
}

export function Big({ icon, label, onClick, pressed, disabled, title, badge }: BtnProps) {
  return (
    <button
      type="button"
      className={`rb-big ${pressed ? 'on' : ''}`}
      onClick={onClick}
      aria-pressed={pressed}
      disabled={disabled}
      title={title ?? label}
    >
      <span className="rb-big-icon">
        <Icon name={icon} size={26} />
        {badge !== undefined && <span className="rb-badge">{badge}</span>}
      </span>
      <span className="rb-big-label">{label}</span>
    </button>
  );
}

export function Small({ icon, label, onClick, pressed, disabled, title }: BtnProps) {
  return (
    <button
      type="button"
      className={`rb-small ${pressed ? 'on' : ''}`}
      onClick={onClick}
      aria-pressed={pressed}
      disabled={disabled}
      title={title ?? label}
    >
      <Icon name={icon} size={16} />
      <span>{label}</span>
    </button>
  );
}

export const Stack = ({ children }: { children: ReactNode }) => <div className="rb-stack">{children}</div>;

function TallyRow({ label, t, onClick }: { label: string; t: Tally; onClick: () => void }) {
  return (
    <button type="button" className="rb-tally" onClick={onClick} title={`${t.n} designs · ${t.fail} failing · ${t.warn} with advisory checks. Open the schedule.`}>
      <span className="rb-tally-label">{label}</span>
      <span className="rb-tally-n">{t.n}</span>
      {t.fail ? <span className="txt-fail">✗ {t.fail}</span> : <span className="txt-ok">✓</span>}
      {t.warn > 0 ? <span className="txt-warn">! {t.warn}</span> : <span />}
    </button>
  );
}

function DesignCheck({ s, schedule }: { s: DesignSummary; schedule: (k: SchedKind) => void }) {
  return (
    <div className="rb-tallies">
      <TallyRow label="Columns" t={s.columns} onClick={() => schedule('columns')} />
      <TallyRow label="Beams" t={s.beams} onClick={() => schedule('beams')} />
      <TallyRow label="Slabs" t={s.slabs} onClick={() => schedule('slabs')} />
      <TallyRow label="Footings" t={s.footings} onClick={() => schedule('footings')} />
    </div>
  );
}

/* ---------------- ribbon ---------------- */

export function Ribbon(p: RibbonProps) {
  const { preference, setPreference } = useTheme();
  const levels = p.idx.levels;
  const li = levels.findIndex((l) => l.name === p.level);
  const modes = p.data.model3d?.modes ?? [];
  const s = p.data.summary;
  const driftOk = s ? s.max_drift_ratio <= DRIFT_LIMIT : true;
  const noteCount = p.data.notes.filter((n) => n.severity === 'error' || n.severity === 'warning').length;
  const onLevel = (e: ChangeEvent<HTMLSelectElement>) => { p.setLevel(e.target.value); p.goTab('plan'); };
  const show3d = (preset: ViewPreset) => { p.goTab('3d'); p.preset(preset); };

  let panel: ReactNode = null;
  switch (p.tab) {
    case 'home':
      panel = (
        <>
          <Group label="File">
            <Big icon="open" label="Open" onClick={p.openFile} title="Open a results.json, or drop one anywhere (OPEN)" />
            {p.ifcUrl && (
              <Small
                icon="download"
                label="IFC"
                onClick={() => {
                  const a = document.createElement('a');
                  a.href = p.ifcUrl!;
                  a.download = 'model.ifc';
                  a.click();
                }}
                title="Download this design as an IFC4 model (columns, beams, slabs, footings, grid, with the design as properties)"
              />
            )}
          </Group>
          <Group label="Level">
            <div className="rb-fields">
              <label className="rb-field">
                <span>Plan level</span>
                <select value={p.level} onChange={onLevel} aria-label="Plan level">
                  {levels.map((l) => (
                    <option key={l.name} value={l.name}>{l.name}</option>
                  ))}
                </select>
              </label>
              <div className="rb-row">
                <Small icon="levelDown" label="Down" disabled={li <= 0} onClick={() => { p.setLevel(levels[li - 1].name); p.goTab('plan'); }} title="Level below (LEVEL DOWN)" />
                <Small icon="levelUp" label="Up" disabled={li < 0 || li >= levels.length - 1} onClick={() => { p.setLevel(levels[li + 1].name); p.goTab('plan'); }} title="Level above (LEVEL UP)" />
              </div>
            </div>
          </Group>
          <Group label="Layers">
            <Big icon="layers" label="Layer palette" pressed={p.palettes.layers} onClick={() => p.togglePalette('layers')} />
            <Stack>
              <Small icon="layersOn" label="All layers on" onClick={() => p.setLayers(['walls', 'grids', 'slabs', 'beams', 'columns', 'footings', 'labels'], true)} title="LAYER ALL ON" />
              <Small icon="structure" label="Hide architecture" pressed={!p.layers.walls} onClick={() => p.setLayers(['walls'], 'toggle')} title="Hide or show the architectural walls (LAYER A-WALL)" />
              <Small icon="labels" label="Labels" pressed={p.layers.labels} onClick={() => p.setLayers(['labels'], 'toggle')} title="LAYER S-ANNO" />
            </Stack>
          </Group>
          <Group label="Selection">
            <Big icon="find" label="Find" onClick={p.find} title="Find a member by id (FIND)" />
            <Stack>
              <Small icon="locate" label="Locate on plan" disabled={!p.selection} onClick={() => p.selection && p.onLocate(p.selection)} />
              <Small icon="issue" label="Next issue" disabled={!p.summary.fail && !p.summary.warn} onClick={() => p.nextIssue(1)} title="Next failing or advisory member (NEXT)" />
              <Small icon="clear" label="Clear" disabled={!p.selection} onClick={p.clearSelection} title="Clear the selection (Esc)" />
            </Stack>
          </Group>
          <Group label="Display">
            <Stack>
              <Small icon="util" label="Utilisation" pressed={p.colorMode === 'util'} onClick={() => p.setColorMode('util')} title="Colour members by utilisation (COLOR UTIL)" />
              <Small icon="status" label="Status" pressed={p.colorMode === 'status'} onClick={() => p.setColorMode('status')} title="Colour members by design status (COLOR STATUS)" />
              <Small icon="legend" label="Legend" pressed={p.legendOpen} onClick={() => p.setLegendOpen(!p.legendOpen)} />
            </Stack>
          </Group>
          <Group label="Design check">
            <DesignCheck s={p.summary} schedule={p.schedule} />
          </Group>
        </>
      );
      break;
    case 'view':
      panel = (
        <>
          <Group label="Navigate">
            <Big icon="fit" label="Zoom extents" onClick={p.fit} title="Fit the drawing to the window (ZOOM E)" />
            <Stack>
              <Small icon="zoomIn" label="Zoom in" onClick={() => p.zoom(1.5)} />
              <Small icon="zoomOut" label="Zoom out" onClick={() => p.zoom(1 / 1.5)} />
            </Stack>
          </Group>
          <Group label="Model">
            <Big icon="plan" label="Plan" pressed={p.view === 'plan'} onClick={() => p.goTab('plan')} />
            <Big icon="cube" label="3D" pressed={p.view === '3d'} onClick={() => p.goTab('3d')} />
            <Stack>
              <Small icon="cube" label="Iso" onClick={() => show3d('iso')} title="3D, isometric (VIEW ISO)" />
              <Small icon="top" label="Top" onClick={() => show3d('top')} title="3D, from above (VIEW TOP)" />
            </Stack>
            <Stack>
              <Small icon="front" label="Front" onClick={() => show3d('front')} title="3D, looking along −Y (VIEW FRONT)" />
              <Small icon="side" label="Side" onClick={() => show3d('side')} title="3D, looking along −X (VIEW SIDE)" />
            </Stack>
          </Group>
          <Group label="Drafting aids">
            <Stack>
              <Small icon="grid" label="Grid" pressed={p.aids.grid} onClick={() => p.setAid('grid', 'toggle')} title="Drawing grid (GRID, F7)" />
              <Small icon="snap" label="Object snap" pressed={p.aids.snap} onClick={() => p.setAid('snap', 'toggle')} title="Snap the cursor to grid intersections, column centres and beam ends (SNAP, F3)" />
              <Small icon="crosshair" label="Crosshair" pressed={p.aids.crosshair} onClick={() => p.setAid('crosshair', 'toggle')} title="Crosshair cursor (CROSSHAIR)" />
            </Stack>
          </Group>
          <Group label="Model space">
            <Stack>
              <Small icon="canvas" label="Dark background" pressed={p.canvasMode === 'dark'} onClick={() => p.setCanvasMode('dark')} title="BACKGROUND DARK" />
              <Small icon="top" label="Light background" pressed={p.canvasMode === 'light'} onClick={() => p.setCanvasMode('light')} title="BACKGROUND LIGHT" />
            </Stack>
          </Group>
          <Group label="Palettes">
            <Stack>
              <Small icon="layers" label="Layers" pressed={p.palettes.layers} onClick={() => p.togglePalette('layers')} />
              <Small icon="properties" label="Properties" pressed={p.palettes.props} onClick={() => p.togglePalette('props')} />
              <Small icon="command" label="Command line" pressed={p.palettes.cmd} onClick={() => p.togglePalette('cmd')} />
            </Stack>
          </Group>
          <Group label="Interface">
            <Stack>
              <Small icon="sun" label="Light" pressed={preference === 'light'} onClick={() => setPreference('light')} title="THEME LIGHT" />
              <Small icon="moon" label="Dark" pressed={preference === 'dark'} onClick={() => setPreference('dark')} title="THEME DARK" />
              <Small icon="system" label="System" pressed={preference === 'system'} onClick={() => setPreference('system')} title="Follow the operating system (THEME SYSTEM)" />
            </Stack>
          </Group>
        </>
      );
      break;
    case 'analyse':
      panel = (
        <>
          <Group label="3D model">
            <Big icon="cube" label="3D view" pressed={p.view === '3d'} onClick={() => p.goTab('3d')} />
            <div className="rb-fields">
              <label className="rb-field">
                <span>Show up to</span>
                <select value={p.upTo} onChange={(e) => p.setUpTo(Number(e.target.value))} aria-label="Show levels up to">
                  {levels.map((l, i) => (
                    <option key={l.name} value={i}>{l.name}</option>
                  ))}
                </select>
              </label>
              <div className="rb-row">
                <Small icon="slab" label="Slabs" pressed={p.layers.slabs} onClick={() => p.setLayers(['slabs'], 'toggle')} />
                <Small icon="footing" label="Footings" pressed={p.layers.footings} onClick={() => p.setLayers(['footings'], 'toggle')} />
              </div>
            </div>
          </Group>
          <Group label="Dynamics">
            <Big
              icon="wave"
              label="Mode shapes"
              pressed={p.modeOn}
              disabled={!modes.length}
              onClick={() => { p.setModeOn(!p.modeOn); p.goTab('3d'); }}
              title={modes.length ? 'Animate mode shapes in 3D (MODE)' : 'This results file has no mode shapes'}
            />
            <div className="rb-fields">
              <label className="rb-field">
                <span>Mode</span>
                <select value={p.modeIdx} disabled={!modes.length} onChange={(e) => { p.setModeIdx(Number(e.target.value)); p.setModeOn(true); p.goTab('3d'); }} aria-label="Mode shape">
                  {modes.map((m, i) => (
                    <option key={m.mode} value={i}>Mode {m.mode} · T {fmt(m.T, 3)} s</option>
                  ))}
                </select>
              </label>
              <label className="rb-field">
                <span>Scale {fmt(p.amp, 1)} m</span>
                <input type="range" min={0.2} max={3} step={0.1} value={p.amp} disabled={!p.modeOn} onChange={(e) => p.setAmp(Number(e.target.value))} aria-label="Mode shape scale" />
              </label>
            </div>
          </Group>
          {s && (
            <Group label="Building response">
              <dl className="rb-readouts">
                <dt>T1</dt><dd>{fmt(s.T1, 3)} s</dd>
                <dt>Base shear X / Y</dt><dd>{fmt(s.VB_X, 0)} / {fmt(s.VB_Y, 0)} kN</dd>
                <dt>Max drift</dt>
                <dd>
                  {fmt(s.max_drift_ratio, 4)} <span className="muted">/ {DRIFT_LIMIT}</span>{' '}
                  {driftOk ? <span className="txt-ok">✓</span> : <span className="txt-fail">✗</span>}
                </dd>
                <dt>Iterations</dt>
                <dd>{s.iterations} {s.converged ? <span className="txt-ok">✓ converged</span> : <span className="txt-warn">! not converged</span>}</dd>
              </dl>
              <Big icon="chart" label="Analysis report" pressed={p.view === 'analysis'} onClick={() => p.goTab('analysis')} />
            </Group>
          )}
        </>
      );
      break;
    case 'design':
      panel = (
        <>
          <Group label="Schedules">
            <Big icon="column" label="Columns" onClick={() => p.schedule('columns')} />
            <Big icon="beam" label="Beams" onClick={() => p.schedule('beams')} />
            <Big icon="slab" label="Slabs" onClick={() => p.schedule('slabs')} />
            <Big icon="footing" label="Footings" onClick={() => p.schedule('footings')} />
            {!!p.data.lintels?.length && <Big icon="beam" label="Lintels" onClick={() => p.schedule('lintels')} />}
            {!!p.data.punching?.length && <Big icon="slab" label="Punching" onClick={() => p.schedule('punching')} />}
            {p.data.quantities && <Big icon="quantities" label="Quantities" onClick={() => p.schedule('quantities')} />}
          </Group>
          <Group label="Review">
            <Big icon="notes" label="Notes" pressed={p.view === 'notes'} onClick={() => p.goTab('notes')} badge={noteCount || undefined} title="Engine notes, warnings and limitations" />
            <Stack>
              <Small icon="issue" label="Next issue" disabled={!p.summary.fail && !p.summary.warn} onClick={() => p.nextIssue(1)} title="NEXT" />
              <Small icon="issue" label="Previous issue" disabled={!p.summary.fail && !p.summary.warn} onClick={() => p.nextIssue(-1)} title="PREVIOUS" />
            </Stack>
          </Group>
          <Group label="Design check">
            <DesignCheck s={p.summary} schedule={p.schedule} />
          </Group>
        </>
      );
      break;
  }

  return (
    <div className={`ribbon ${p.minimized ? 'min' : ''}`}>
      <div className="rb-tabs" role="tablist" aria-label="Ribbon">
        {RIBBON_TABS.map((t) => (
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
