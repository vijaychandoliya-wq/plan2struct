import { fmt, type Index } from '../lib';
import type { Palette } from '../theme/palette';
import { Icon } from './icons';
import type { LevelStat } from './levelStats';
import { LAYERS, type LayerKey, type Layers, type Tab } from './types';

interface Props {
  idx: Index;
  stats: Map<string, LevelStat>;
  level: string;
  setLevel: (l: string) => void;
  view: Tab;
  goTab: (t: Tab) => void;
  layers: Layers;
  setLayers: (keys: LayerKey[], on: boolean | 'toggle') => void;
  gridLines: number;
  /** palette of the model space, for the layer colour swatches */
  canvas: Palette;
  onClose: () => void;
}

function swatch(p: Palette, k: LayerKey): string {
  switch (k) {
    case 'walls': return p.planWallEdge;
    case 'grids': return p.planGrid;
    case 'slabs': return p.utilNone;
    case 'beams': return p.utilMid;
    case 'columns': return p.utilHigh;
    case 'footings': return p.footing;
    case 'labels': return p.text;
  }
}

/** Left palette: the levels of the building and the drawing layers, like a layer manager. */
export function LayerPalette({ idx, stats, level, setLevel, view, goTab, layers, setLayers, gridLines, canvas, onClose }: Props) {
  const st = stats.get(level);
  const lv = idx.levelByName.get(level);
  const in3d = view === '3d';
  const count = (k: LayerKey): string => {
    if (!st) return '';
    switch (k) {
      case 'walls': return String(st.walls);
      case 'grids': return String(gridLines);
      case 'slabs': return String(st.slabs);
      case 'beams': return String(st.beams);
      case 'columns': return String(st.columns);
      case 'footings': return String(st.footings);
      case 'labels': return '';
    }
  };
  const allOn = LAYERS.every((l) => layers[l.key]);

  return (
    <aside className="palette palette-left" aria-label="Levels and layers">
      <header className="palette-head">
        <span className="palette-title">Levels &amp; layers</span>
        <button type="button" className="palette-x" onClick={onClose} aria-label="Close the levels and layers palette" title="Close">
          <Icon name="close" size={12} />
        </button>
      </header>
      <div className="palette-body">
        <details className="pal-sec" open>
          <summary>Levels <span className="pal-count">{idx.levels.length}</span></summary>
          <ul className="lv-list">
            {[...idx.levels].reverse().map((l) => {
              const s = stats.get(l.name);
              const on = l.name === level;
              return (
                <li key={l.name}>
                  <button
                    type="button"
                    className={`lv-row ${on ? 'on' : ''}`}
                    aria-current={on ? 'true' : undefined}
                    onClick={() => { setLevel(l.name); if (view !== 'plan') goTab('plan'); }}
                    title={`${l.name}: ${l.kind}, z = ${fmt(l.z, 3)} m. Show this level's plan.`}
                  >
                    <span className="lv-mark" aria-hidden="true">{on ? '▸' : ''}</span>
                    <span className="lv-name">{l.name}</span>
                    <span className="lv-z">{l.z >= 0 ? '+' : ''}{fmt(l.z, 3)}</span>
                    <span className="lv-state">
                      {s && s.fail > 0 ? <span className="txt-fail" title={`${s.fail} failing`}>✗ {s.fail}</span>
                        : s && s.warn > 0 ? <span className="txt-warn" title={`${s.warn} with advisories`}>! {s.warn}</span>
                          : <span className="txt-ok" title="no failures">✓</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </details>

        <details className="pal-sec" open>
          <summary>Layers <span className="pal-count">{LAYERS.length}</span></summary>
          <table className="layer-table">
            <thead>
              <tr>
                <th scope="col">
                  <button
                    type="button"
                    className="layer-bulb all"
                    aria-pressed={allOn}
                    onClick={() => setLayers(LAYERS.map((l) => l.key), !allOn)}
                    aria-label={allOn ? 'Turn every layer off' : 'Turn every layer on'}
                    title={allOn ? 'All off' : 'All on'}
                  >
                    <Icon name="bulb" size={14} />
                  </button>
                </th>
                <th scope="col" aria-label="Colour" />
                <th scope="col">Name</th>
                <th scope="col" className="num">On level</th>
              </tr>
            </thead>
            <tbody>
              {LAYERS.map((L) => {
                const on = layers[L.key];
                const planOnly = in3d && !L.in3d;
                return (
                  <tr key={L.key} className={`${on ? '' : 'off'} ${planOnly ? 'plan-only' : ''}`} title={planOnly ? `${L.label}: shown on the plan only` : undefined}>
                    <td>
                      <button
                        type="button"
                        className="layer-bulb"
                        aria-pressed={on}
                        onClick={() => setLayers([L.key], 'toggle')}
                        aria-label={`${on ? 'Hide' : 'Show'} layer ${L.code} (${L.label})`}
                      >
                        <Icon name="bulb" size={14} />
                      </button>
                    </td>
                    <td><span className="layer-swatch" style={{ background: swatch(canvas, L.key) }} /></td>
                    <td>
                      <span className="layer-code">{L.code}</span> <span className="layer-label">{L.label}</span>
                    </td>
                    <td className="num">{count(L.key)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </details>

        {lv && st && (
          <details className="pal-sec" open>
            <summary>Current level</summary>
            <dl className="prop-grid">
              <dt>Name</dt><dd>{lv.name}</dd>
              <dt>Kind</dt><dd>{lv.kind}</dd>
              <dt>Elevation</dt><dd>{fmt(lv.z, 3)} m</dd>
              {lv.storey_height > 0 && <><dt>Storey height</dt><dd>{fmt(lv.storey_height, 3)} m</dd></>}
              <dt>Sheet</dt><dd>{lv.sheet ?? '—'}</dd>
              <dt>Columns</dt><dd>{st.columnStorey}</dd>
              <dt>Members</dt>
              <dd>{st.beams} beams · {st.slabs} slabs{st.footings ? ` · ${st.footings} footings` : ''}</dd>
              <dt>Design</dt>
              <dd>
                {st.fail ? <span className="txt-fail">✗ {st.fail} failing</span> : <span className="txt-ok">✓ no failures</span>}
                {st.warn > 0 && <span className="txt-warn"> · ! {st.warn}</span>}
              </dd>
            </dl>
          </details>
        )}
      </div>
    </aside>
  );
}
