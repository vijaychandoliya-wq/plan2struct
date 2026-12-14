import { useEffect } from 'react';
import { useTheme } from '../theme/ThemeContext';
import type { ThemePreference } from '../theme/palette';
import { Icon, type IconName } from './icons';
import type { DesignSummary } from './summary';
import type { Aids, LayerKey, Layers, StatusOut, Tab } from './types';

interface Props {
  view: Tab;
  out: StatusOut;
  aids: Aids;
  setAid: (a: keyof Aids, on: boolean | 'toggle') => void;
  layers: Layers;
  setLayers: (keys: LayerKey[], on: boolean | 'toggle') => void;
  summary: DesignSummary | null;
  driftOk: boolean | null;
  nextIssue: (step: 1 | -1) => void;
  palettes: { layers: boolean; props: boolean; cmd: boolean };
  togglePalette: (p: 'layers' | 'props' | 'cmd') => void;
  /** Draft workspace: ortho and polar toggles and the plan's check, in place of the design status */
  draft?: {
    ortho: boolean;
    polar: number;
    toggleOrtho: () => void;
    togglePolar: () => void;
    blocks: number;
    warns: number;
    next: () => void;
  };
  /** Frame workspace: the check model's counts, in place of the design status */
  frame?: { errors: number; warnings: number; framed: boolean; next: () => void };
}

const NEXT_THEME: Record<ThemePreference, ThemePreference> = { light: 'dark', dark: 'system', system: 'light' };
const THEME_ICON: Record<ThemePreference, IconName> = { light: 'sun', dark: 'moon', system: 'system' };

function Toggle({ label, icon, on, onClick, title }: { label: string; icon: IconName; on: boolean; onClick: () => void; title: string }) {
  return (
    <button type="button" className={`sb-toggle ${on ? 'on' : ''}`} aria-pressed={on} onClick={onClick} title={title}>
      <Icon name={icon} size={14} />
      <span>{label}</span>
    </button>
  );
}

/** Bottom bar: cursor coordinates, drafting aids, scale, design status, palettes and theme. */
export function StatusBar({ view, out, aids, setAid, layers, setLayers, summary, driftOk, nextIssue, palettes, togglePalette, draft, frame }: Props) {
  const { preference, setPreference } = useTheme();
  const canvas = view === 'plan' || view === '3d';

  // Away from the plan there is no cursor position or plot scale to show.
  useEffect(() => {
    if (view === 'plan') return;
    if (out.coords.current) out.coords.current.textContent = view === '3d' ? '3D model · orbit to view' : '—';
    if (out.scale.current) out.scale.current.textContent = '';
  }, [view, out]);

  return (
    <footer className="statusbar" aria-label="Status bar">
      <span className="sb-space" title={canvas ? 'Model space' : 'Report sheet'}>{canvas ? 'MODEL' : 'SHEET'}</span>
      <span className="sb-coords" ref={out.coords} title="Cursor position X, Y, Z in metres" />
      <span className="sb-sep" aria-hidden="true" />
      <Toggle label="GRID" icon="grid" on={aids.grid} onClick={() => setAid('grid', 'toggle')} title="Drawing grid (F7)" />
      <Toggle label="SNAP" icon="snap" on={aids.snap} onClick={() => setAid('snap', 'toggle')} title="Object snap: grid intersections, column centres, beam ends (F3)" />
      <Toggle label="XHAIR" icon="crosshair" on={aids.crosshair} onClick={() => setAid('crosshair', 'toggle')} title="Crosshair cursor" />
      {draft ? (
        <>
          <Toggle label="ORTHO" icon="ortho" on={draft.ortho} onClick={draft.toggleOrtho} title="Keep walls on the X and Y axes (F8)" />
          <Toggle label={draft.polar ? `POLAR ${draft.polar}°` : 'POLAR'} icon="polar" on={draft.polar > 0} onClick={draft.togglePolar} title="Polar tracking (F10)" />
        </>
      ) : frame ? null : (
        <Toggle label="LABELS" icon="labels" on={layers.labels} onClick={() => setLayers(['labels'], 'toggle')} title="Annotation layer S-ANNO" />
      )}
      <span className="sb-sep" aria-hidden="true" />
      <span className="sb-scale" ref={out.scale} title="Approximate plot scale on screen (96 px per inch)" />
      <span className="sb-units" title="Drawing units">Metres</span>

      <span className="sb-fill" />

      {draft && (
        <>
          {draft.blocks > 0 ? (
            <button type="button" className="sb-status sb-fail" onClick={draft.next} title="Go to the next problem (NEXT)">✗ {draft.blocks} blocking</button>
          ) : (
            <span className="sb-status sb-ok" title="Nothing stops the plan from being framed">✓ ready to frame</span>
          )}
          {draft.warns > 0 && (
            <button type="button" className="sb-status sb-warn" onClick={draft.next} title="Go to the next warning (NEXT)">! {draft.warns} warnings</button>
          )}
          <span className="sb-sep" aria-hidden="true" />
        </>
      )}
      {frame && (
        <>
          {!frame.framed ? (
            <span className="sb-status" title="AUTOFRAME frames the plan">no structure yet</span>
          ) : frame.errors > 0 ? (
            <button type="button" className="sb-status sb-fail" onClick={frame.next} title="Go to the next problem (NEXT)">✗ {frame.errors} to fix</button>
          ) : (
            <span className="sb-status sb-ok" title="Nothing stops a design run">✓ ready to design</span>
          )}
          {frame.warnings > 0 && (
            <button type="button" className="sb-status sb-warn" onClick={frame.next} title="Go to the next warning (NEXT)">! {frame.warnings} warnings</button>
          )}
          <span className="sb-sep" aria-hidden="true" />
        </>
      )}
      {!draft && !frame && summary && (
        <>
          {summary.fail > 0 ? (
            <button type="button" className="sb-status sb-fail" onClick={() => nextIssue(1)} title="Go to the next failing member (NEXT)">
              ✗ {summary.fail} failing
            </button>
          ) : (
            <span className="sb-status sb-ok">✓ all designs pass</span>
          )}
          {summary.warn > 0 && (
            <button type="button" className="sb-status sb-warn" onClick={() => nextIssue(1)} title="Members that pass with advisory checks (NEXT)">
              ! {summary.warn} advisories
            </button>
          )}
          {driftOk !== null && (
            <span className={`sb-status ${driftOk ? 'sb-ok' : 'sb-fail'}`} title="Maximum storey drift against the IS 1893 limit of 0.004">
              drift {driftOk ? '✓' : '✗'}
            </span>
          )}
          <span className="sb-sep" aria-hidden="true" />
        </>
      )}

      <button type="button" className={`sb-icon ${palettes.layers ? 'on' : ''}`} aria-pressed={palettes.layers} onClick={() => togglePalette('layers')} title="Levels & layers palette" aria-label="Levels and layers palette">
        <Icon name="layers" size={15} />
      </button>
      <button type="button" className={`sb-icon ${palettes.props ? 'on' : ''}`} aria-pressed={palettes.props} onClick={() => togglePalette('props')} title="Properties palette" aria-label="Properties palette">
        <Icon name="properties" size={15} />
      </button>
      <button type="button" className={`sb-icon ${palettes.cmd ? 'on' : ''}`} aria-pressed={palettes.cmd} onClick={() => togglePalette('cmd')} title="Command line" aria-label="Command line">
        <Icon name="command" size={15} />
      </button>
      <button
        type="button"
        className="sb-icon"
        onClick={() => setPreference(NEXT_THEME[preference])}
        title={`Interface theme: ${preference}. Click for ${NEXT_THEME[preference]}.`}
        aria-label={`Interface theme ${preference}; switch to ${NEXT_THEME[preference]}`}
      >
        <Icon name={THEME_ICON[preference]} size={15} />
      </button>
    </footer>
  );
}
