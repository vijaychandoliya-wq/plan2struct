import { useCallback, useEffect, useMemo, useState } from 'react';
import { SCHEMA_ID, type Results, type Selection } from './types';
import { buildIndex, defaultLevelFor, selectionPoint, type ColorMode } from './lib';
import { OpenFileButton, TopBar } from './components/TopBar';
import { ThemeSwitch } from './components/ThemeSwitch';
import { Inspector } from './components/Inspector';
import { PlanView } from './views/PlanView';
import { View3D } from './views/View3D';
import { AnalysisView } from './views/AnalysisView';
import { SchedulesView, type SchedKind } from './views/SchedulesView';
import { NotesView } from './views/NotesView';

type Tab = 'plan' | '3d' | 'analysis' | 'schedules' | 'notes';

const TABS: { id: Tab; label: string }[] = [
  { id: 'plan', label: 'Plan' },
  { id: '3d', label: '3D' },
  { id: 'analysis', label: 'Analysis' },
  { id: 'schedules', label: 'Schedules' },
  { id: 'notes', label: 'Notes' },
];

const DEFAULT_RESULTS = './sample/results.json';

/** Parse and lightly normalise a results document; throws with a readable message. */
function parseResults(text: string): { data: Results; warning: string | null } {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch (e) {
    throw new Error(`Not valid JSON: ${(e as Error).message}`);
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new Error('Expected a JSON object at the top level.');
  const r = raw as Partial<Results> & Record<string, unknown>;
  if (!r.project || !Array.isArray(r.project.levels)) throw new Error('Missing project.levels: this does not look like a plan2struct results file.');
  const warning =
    r.schema !== SCHEMA_ID ? `Schema is "${String(r.schema)}", this viewer was written for "${SCHEMA_ID}". Some panels may be incomplete.` : null;
  const data: Results = {
    ...(r as Results), // keep optional / newer keys (schedules, quantities, bbs_summary, panel_loads, …)
    schema: String(r.schema ?? ''),
    engine_version: String(r.engine_version ?? ''),
    generated: String(r.generated ?? ''),
    status: String(r.status ?? ''),
    project: { ...r.project, tank: r.project.tank ?? null, plot: r.project.plot ?? null, slab_thickness: r.project.slab_thickness ?? {} },
    drawings: r.drawings ?? {},
    grids: r.grids ?? { x: [], y: [] },
    panels: r.panels ?? [],
    columns: r.columns ?? [],
    beams: r.beams ?? [],
    slabs: r.slabs ?? [],
    footings: r.footings ?? [],
    scwb: r.scwb ?? [],
    analysis: r.analysis ?? ({ gravity_check: {}, modal: [], drift: [], wind: null, open_storey: null } as unknown as Results['analysis']),
    model3d: r.model3d ?? { nodes: [], elements: [], modes: [] },
    summary: r.summary as Results['summary'],
    history: r.history ?? [],
    notes: r.notes ?? [],
    limitations: r.limitations ?? [],
  };
  return { data, warning };
}

export function App() {
  const [data, setData] = useState<Results | null>(null);
  const [version, setVersion] = useState(0);
  const [source, setSource] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<Tab>('plan');
  const [visited, setVisited] = useState<Set<Tab>>(() => new Set<Tab>(['plan']));
  const [selection, setSelection] = useState<Selection | null>(null);
  const [colorMode, setColorMode] = useState<ColorMode>('util');
  const [planLevel, setPlanLevel] = useState('');
  const [focus, setFocus] = useState<{ x: number; y: number; n: number } | null>(null);
  const [schedKind, setSchedKind] = useState<SchedKind>('columns');
  // On narrow screens the inspector is a drawer over the content: start closed there.
  const [inspectorOpen, setInspectorOpen] = useState(() => window.matchMedia('(min-width: 1181px)').matches);
  const [dragOver, setDragOver] = useState(false);

  const idx = useMemo(() => (data ? buildIndex(data) : null), [data]);

  const load = useCallback((text: string, src: string) => {
    try {
      const { data: d, warning: w } = parseResults(text);
      setData(d);
      setVersion((v) => v + 1);
      setSource(src);
      setWarning(w);
      setError(null);
      setSelection(null);
      const lv = d.project.levels.find((l) => l.kind === 'floor') ?? d.project.levels[0];
      setPlanLevel(lv?.name ?? '');
    } catch (e) {
      setError(`${src}: ${(e as Error).message}`);
    }
  }, []);

  // initial load from ?results=<url>
  useEffect(() => {
    const url = new URLSearchParams(window.location.search).get('results') || DEFAULT_RESULTS;
    const ac = new AbortController();
    setLoading(true);
    fetch(url, { signal: ac.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status} ${r.statusText}`.trim());
        // SPA servers answer unknown paths with index.html; report that as "not found".
        if ((r.headers.get('content-type') ?? '').includes('text/html')) {
          throw new Error('the server returned an HTML page instead of JSON (wrong path?)');
        }
        return r.text();
      })
      .then((t) => load(t, url))
      .catch((e: Error) => {
        if (e.name !== 'AbortError') {
          setSource(url);
          setError(`Could not load ${url}: ${e.message}. Open or drop a results.json instead.`);
        }
      })
      .finally(() => { if (!ac.signal.aborted) setLoading(false); });
    return () => ac.abort();
  }, [load]);

  const openFile = useCallback(
    (f: File) => {
      setLoading(true);
      f.text()
        .then((t) => load(t, f.name))
        .catch((e: Error) => setError(`${f.name}: ${e.message}`))
        .finally(() => setLoading(false));
    },
    [load],
  );

  // drag & drop anywhere
  useEffect(() => {
    const hasFiles = (e: DragEvent) => !!e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files');
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      setDragOver(true);
    };
    const leave = (e: DragEvent) => {
      if (e.relatedTarget === null) setDragOver(false);
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setDragOver(false);
      const f = e.dataTransfer?.files?.[0];
      if (f) openFile(f);
    };
    window.addEventListener('dragover', over);
    window.addEventListener('dragenter', over);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('dragenter', over);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', drop);
    };
  }, [openFile]);

  // Esc clears the selection
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !(e.target instanceof HTMLInputElement)) setSelection(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const goTab = (t: Tab) => {
    setTab(t);
    setVisited((v) => (v.has(t) ? v : new Set(v).add(t)));
  };

  const onSelect = useCallback((s: Selection | null) => {
    setSelection(s);
    if (s) setInspectorOpen(true);
  }, []);

  const onLocate = useCallback(
    (s: Selection) => {
      if (!data || !idx) return;
      const lvl = defaultLevelFor(data, idx, s);
      if (lvl && idx.levelByName.has(lvl)) setPlanLevel(lvl);
      const p = selectionPoint(data, idx, s);
      if (p) setFocus((f) => ({ x: p[0], y: p[1], n: (f?.n ?? 0) + 1 }));
      goTab('plan');
    },
    [data, idx],
  );

  return (
    <div className={`app ${inspectorOpen ? 'inspector-open' : ''}`}>
      <TopBar data={data} source={source} />

      <nav className="tabs" role="tablist" aria-label="Views">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className={`tab ${tab === t.id ? 'on' : ''}`}
            onClick={() => goTab(t.id)}
          >
            {t.label}
            {t.id === 'notes' && data && data.notes.some((n) => n.severity === 'error' || n.severity === 'warning') && (
              <span className="tab-badge" title="warnings or errors">{data.notes.filter((n) => n.severity === 'error' || n.severity === 'warning').length}</span>
            )}
          </button>
        ))}
        <div className="tabs-right">
          <ThemeSwitch />
          <OpenFileButton onOpenFile={openFile} />
          <button type="button" className="btn btn-small" onClick={() => setInspectorOpen((o) => !o)} aria-pressed={inspectorOpen}>
            {inspectorOpen ? 'Hide inspector' : 'Show inspector'}
          </button>
        </div>
      </nav>

      {error && (
        <div className="error-bar" role="alert">
          <span>✗ {error}</span>
          <button type="button" className="btn btn-small" onClick={() => setError(null)}>Dismiss</button>
        </div>
      )}
      {warning && <div className="warn-bar" role="status">! {warning}</div>}

      <main className="main">
        <section className="content">
          {!data || !idx ? (
            <div className="placeholder">
              {loading ? <p>Loading results…</p> : (
                <>
                  <p><b>No results loaded.</b></p>
                  <p className="muted">Use <b>Open results.json</b>, drop a file anywhere, or pass <code>?results=&lt;url&gt;</code>.</p>
                </>
              )}
            </div>
          ) : (
            <div className="panes" key={version}>
              {visited.has('plan') && (
                <div className="pane pane-fill" hidden={tab !== 'plan'}>
                  <PlanView
                    data={data}
                    idx={idx}
                    level={planLevel}
                    setLevel={setPlanLevel}
                    selection={selection}
                    onSelect={onSelect}
                    colorMode={colorMode}
                    setColorMode={setColorMode}
                    focus={focus}
                  />
                </div>
              )}
              {visited.has('3d') && (
                <div className="pane pane-fill" hidden={tab !== '3d'}>
                  <View3D
                    data={data}
                    idx={idx}
                    selection={selection}
                    onSelect={onSelect}
                    colorMode={colorMode}
                    setColorMode={setColorMode}
                  />
                </div>
              )}
              {tab === 'analysis' && (
                <div className="pane pane-scroll">
                  <AnalysisView data={data} />
                </div>
              )}
              {tab === 'schedules' && (
                <div className="pane pane-fill">
                  <SchedulesView data={data} selection={selection} onSelect={onSelect} kind={schedKind} setKind={setSchedKind} />
                </div>
              )}
              {tab === 'notes' && (
                <div className="pane pane-scroll">
                  <NotesView data={data} idx={idx} onSelect={onSelect} />
                </div>
              )}
            </div>
          )}
        </section>

        {inspectorOpen && data && idx && (
          <Inspector
            data={data}
            idx={idx}
            selection={selection}
            onSelect={onSelect}
            onLocate={onLocate}
            onClose={() => setInspectorOpen(false)}
          />
        )}
      </main>

      {dragOver && (
        <div className="drop-overlay" onDragLeave={() => setDragOver(false)}>
          <div className="drop-box">Drop <code>results.json</code> to load it</div>
        </div>
      )}
    </div>
  );
}
