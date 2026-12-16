import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { SCHEMA_ID, SCHEMA_IDS, type Results, type Selection } from './types';
import { buildIndex, defaultLevelFor, DRIFT_LIMIT, fmt, reviewState, selectionPoint, type ColorMode, type ReviewState } from './lib';
import { Inspector } from './components/Inspector';
import { PlanView } from './views/PlanView';
import { View3D } from './views/View3D';
import { AnalysisView } from './views/AnalysisView';
import { SchedulesView, type SchedKind } from './views/SchedulesView';
import { NotesView } from './views/NotesView';
import { PaletteScope, useTheme } from './theme/ThemeContext';
import { palettes, type ThemeMode } from './theme/palette';
import { TitleBar } from './cad/TitleBar';
import { Ribbon, type RibbonTab } from './cad/Ribbon';
import { LayerPalette } from './cad/LayerPalette';
import { CommandLine, type CommandLineHandle, type LogLine } from './cad/CommandLine';
import { StatusBar } from './cad/StatusBar';
import { Icon, type IconName } from './cad/icons';
import { levelStats } from './cad/levelStats';
import { designSummary } from './cad/summary';
import { execute, type CommandContext, type Workspace } from './cad/commands';
import { DraftView, type DraftHandle } from './draft/DraftView';
import { DraftRibbon, type DraftTab } from './draft/DraftRibbon';
import { DraftProps } from './draft/DraftProps';
import { asProjectDoc, useDraftWorkspace } from './draft/workspace';
import { DraftLevels } from './draft/DraftLevels';
import { DraftView3D } from './draft/DraftView3D';
import { TemplatePicker } from './draft/TemplatePicker';
import { FrameView } from './frame/FrameView';
import { FrameRibbon, type FrameTab } from './frame/FrameRibbon';
import { FrameProps } from './frame/FrameProps';
import { DefaultsDialog } from './frame/DefaultsDialog';
import { useFrame, type FrameHandle } from './frame/useFrame';
import {
  ALL_LAYERS_ON, LAYERS, TABS,
  type Aids, type CanvasHandle, type LayerKey, type Layers, type StatusOut, type Tab, type View3DHandle, type ViewPreset,
} from './cad/types';

const DEFAULT_RESULTS = './sample/results.json';

const TAB_ICON: Record<Tab, IconName> = { plan: 'plan', '3d': 'cube', analysis: 'chart', schedules: 'table', notes: 'notes' };

/* ---------------- persisted workspace settings ---------------- */

const AIDS_KEY = 'plan2struct-aids';
const CANVAS_KEY = 'plan2struct-canvas';
const RIBBON_KEY = 'plan2struct-ribbon';
const DRAFT_RIBBON_KEY = 'plan2struct-draft-ribbon';
const FRAME_RIBBON_KEY = 'plan2struct-frame-ribbon';
const WORKSPACE_KEY = 'plan2struct-workspace';

function readJSON<T extends object>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    const v: unknown = raw ? JSON.parse(raw) : null;
    return v && typeof v === 'object' ? { ...fallback, ...(v as Partial<T>) } : fallback;
  } catch {
    return fallback;
  }
}

function writeJSON(key: string, v: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(v));
  } catch {
    /* storage blocked: the setting lasts for this page only */
  }
}

/* ---------------- loading ---------------- */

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
  if (!r.project || !Array.isArray(r.project.levels)) throw new Error('Missing project.levels: this does not look like a Stambh3D results file.');
  const warning =
    !SCHEMA_IDS.includes(String(r.schema)) ? `Schema is "${String(r.schema)}", this viewer was written for "${SCHEMA_ID}". Some panels may be incomplete.` : null;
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

/** A member that fails or passes with advisories, for NEXT / PREVIOUS. */
interface Issue { sel: Selection; state: ReviewState; label: string }

function findIssues(data: Results): Issue[] {
  const fail: Issue[] = [];
  const warn: Issue[] = [];
  const add = (i: Issue) => {
    if (i.state === 'fail') fail.push(i);
    else if (i.state === 'warn') warn.push(i);
  };
  for (const c of data.columns) {
    for (const st of c.storeys) add({ sel: { kind: 'column', id: c.id, level: st.level }, state: reviewState(st.status, st.checks), label: `column ${c.id} · ${st.storey}` });
  }
  for (const b of data.beams) {
    for (const bl of b.levels) add({ sel: { kind: 'beam', id: b.id, level: bl.level }, state: reviewState(bl.status, bl.checks), label: `beam ${b.id} @ ${bl.level}` });
  }
  for (const sl of data.slabs) add({ sel: { kind: 'slab', id: sl.id, level: sl.level }, state: reviewState(sl.status, sl.checks), label: `slab ${sl.id} @ ${sl.level}` });
  for (const f of data.footings) add({ sel: { kind: 'footing', id: f.id }, state: reviewState(f.status, f.checks), label: `footing ${f.id}` });
  return [...fail, ...warn];
}

export function App() {
  const { setPreference } = useTheme();
  const [data, setData] = useState<Results | null>(null);
  const [version, setVersion] = useState(0);
  const [source, setSource] = useState('');
  // a design run on the server may have written an IFC model beside its results: offer it
  const [ifcUrl, setIfcUrl] = useState<string | null>(null);
  useEffect(() => {
    setIfcUrl(null);
    const m = /^(.*\/api\/jobs\/[^/]+)\/files\/results\.json$/.exec(source);
    if (!m) return undefined;
    const ac = new AbortController();
    fetch(m[1], { signal: ac.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((j: { files?: string[] } | null) => { if (j?.files?.includes('model.ifc')) setIfcUrl(`${m[1]}/files/model.ifc`); })
      .catch(() => undefined);
    return () => ac.abort();
  }, [source]);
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
  const [dragOver, setDragOver] = useState(false);

  // workspace
  const [ribbon, setRibbon] = useState(() => readJSON(RIBBON_KEY, { tab: 'home' as RibbonTab, minimized: false }));
  const [dribbon, setDribbon] = useState(() => readJSON(DRAFT_RIBBON_KEY, { tab: 'draw' as DraftTab, minimized: false }));
  const [fribbon, setFribbon] = useState(() => readJSON(FRAME_RIBBON_KEY, { tab: 'structure' as FrameTab, minimized: false }));
  const [workspace, setWorkspaceState] = useState<Workspace>(() => {
    try {
      const w = window.localStorage.getItem(WORKSPACE_KEY);
      return w === 'draft' || w === 'frame' ? w : 'results';
    } catch { return 'results'; }
  });
  const draft = workspace === 'draft';
  const frame = workspace === 'frame';
  const results = workspace === 'results';
  const [draftView, setDraftView] = useState<'plan' | '3d'>('plan');
  const [draft3dSeen, setDraft3dSeen] = useState(false);
  useEffect(() => { if (draft && draftView === '3d') setDraft3dSeen(true); }, [draft, draftView]);
  const [layers, setLayers] = useState<Layers>(ALL_LAYERS_ON);
  const [aids, setAids] = useState<Aids>(() => readJSON(AIDS_KEY, { grid: true, snap: true, crosshair: true }));
  const [canvasMode, setCanvasMode] = useState<ThemeMode>(() => {
    try {
      return window.localStorage.getItem(CANVAS_KEY) === 'light' ? 'light' : 'dark';
    } catch {
      return 'dark';
    }
  });
  const [legendOpen, setLegendOpen] = useState(() => window.matchMedia('(min-width: 900px)').matches);
  // On narrow screens the palettes are drawers over the drawing: start closed there.
  const [inspectorOpen, setInspectorOpen] = useState(() => window.matchMedia('(min-width: 1181px)').matches);
  const [showLayers, setShowLayers] = useState(() => window.matchMedia('(min-width: 1000px)').matches);
  const [showCmd, setShowCmd] = useState(true);
  const [cmdLog, setCmdLog] = useState<LogLine[]>([]);

  // 3D
  const [upTo, setUpTo] = useState(0);
  const [modeOn, setModeOn] = useState(false);
  const [modeIdx, setModeIdx] = useState(0);
  const [amp, setAmp] = useState(1.0);

  const planRef = useRef<CanvasHandle>(null);
  const draftRef = useRef<DraftHandle>(null);
  const frameRef = useRef<FrameHandle>(null);
  const draft3dRef = useRef<CanvasHandle>(null);
  const view3dRef = useRef<View3DHandle>(null);
  const cmdRef = useRef<CommandLineHandle>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const coordsRef = useRef<HTMLSpanElement>(null);
  const scaleRef = useRef<HTMLSpanElement>(null);
  const out = useMemo<StatusOut>(() => ({ coords: coordsRef, scale: scaleRef }), []);
  const logId = useRef(0);
  const issuePos = useRef(-1);

  useEffect(() => writeJSON(AIDS_KEY, aids), [aids]);
  useEffect(() => writeJSON(RIBBON_KEY, ribbon), [ribbon]);
  useEffect(() => writeJSON(DRAFT_RIBBON_KEY, dribbon), [dribbon]);
  useEffect(() => writeJSON(FRAME_RIBBON_KEY, fribbon), [fribbon]);
  useEffect(() => {
    try { window.localStorage.setItem(WORKSPACE_KEY, workspace); } catch { /* storage blocked */ }
  }, [workspace]);
  useEffect(() => {
    try { window.localStorage.setItem(CANVAS_KEY, canvasMode); } catch { /* storage blocked */ }
  }, [canvasMode]);

  const idx = useMemo(() => (data ? buildIndex(data) : null), [data]);
  const stats = useMemo(() => (data && idx ? levelStats(data, idx) : null), [data, idx]);
  const summary = useMemo(() => (data ? designSummary(data) : null), [data]);
  const issues = useMemo(() => (data ? findIssues(data) : []), [data]);

  const print = useCallback((lines: string[], kind: LogLine['kind']) => {
    setCmdLog((log) => [...log, ...lines.map((text) => ({ id: ++logId.current, text, kind }))].slice(-200));
  }, []);

  const dw = useDraftWorkspace({ print, view: draftRef });
  const { loadDoc: loadDraft, tools: draftTools } = dw;

  // `load` is defined below; results fetched after a design run go through this ref
  const loadRef = useRef<(text: string, src: string) => void>(() => undefined);
  const openResults = useCallback((url: string, label: string) => {
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status} ${r.statusText}`.trim());
        return r.text();
      })
      .then((t) => {
        loadRef.current(t, url);
        setWorkspaceState('results');
        print([`Results of ${label} are open. FRAME goes back to the structure.`], 'out');
      })
      .catch((e: Error) => print([`Designed, but the results could not be opened: ${e.message}`], 'err'));
  }, [print]);
  const fw = useFrame({ store: dw.store, print, view: frameRef, saveNow: dw.saveNow, openResults });
  const frameCancel = fw.commands.cancel;

  const setWorkspace = useCallback((w: Workspace): string => {
    setWorkspaceState(w);
    if (w !== 'draft') draftTools.cancel();
    if (w !== 'frame') frameCancel();
    if (w === 'draft') return 'Draw workspace: walls (W), rooms (RR), doors (DR), windows (WN). HELP lists every command.';
    if (w === 'frame') return 'Frame workspace: AUTOFRAME (AF) frames the plan; COLUMN, BEAM and SLAB draw members; TYPE and SET give them types. DESIGN runs it.';
    return 'Results workspace';
  }, [draftTools, frameCancel]);

  const load = useCallback((text: string, src: string) => {
    try {
      // a project.json opens in the Draft workspace
      let raw: unknown = null;
      try { raw = JSON.parse(text); } catch { /* parseResults reports it */ }
      const doc = asProjectDoc(raw);
      if (doc) {
        loadDraft(doc, `Open ${src}`);
        setWorkspaceState((w) => (w === 'frame' ? 'frame' : 'draft'));
        setError(null);
        print([`Opened ${src}: ${Object.keys(doc.sheets).length} sheets, ${doc.levels.length} levels.`], 'out');
        return;
      }
      const { data: d, warning: w } = parseResults(text);
      setData(d);
      setVersion((v) => v + 1);
      setSource(src);
      setWarning(w);
      setError(null);
      setSelection(null);
      const lv = d.project.levels.find((l) => l.kind === 'floor') ?? d.project.levels[0];
      setPlanLevel(lv?.name ?? '');
      setUpTo(Math.max(0, d.project.levels.length - 1));
      setModeOn(false);
      setModeIdx(0);
      issuePos.current = -1;
      print([`Loaded ${src}: ${d.columns.length} columns, ${d.beams.length} beams, ${d.slabs.length} slabs, ${d.footings.length} footings. Type HELP for commands.`], 'out');
    } catch (e) {
      setError(`${src}: ${(e as Error).message}`);
    }
  }, [print, loadDraft]);

  // initial load from ?results=<url> (once: `load` is read through a ref)
  loadRef.current = load;
  useEffect(() => {
    const load = (t: string, src: string) => loadRef.current(t, src);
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
  }, []);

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
  const openDialog = useCallback(() => fileRef.current?.click(), []);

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

  /* ---------------- actions shared by ribbon, palettes, command line ---------------- */

  const goTab = useCallback((t: Tab) => {
    setWorkspaceState('results');
    setTab(t);
    setVisited((v) => (v.has(t) ? v : new Set(v).add(t)));
  }, []);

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
    [data, idx, goTab],
  );

  /** select a member; on the plan or a sheet, show it on the plan, in 3D stay in 3D */
  const show = useCallback((s: Selection) => {
    setSelection(s);
    setInspectorOpen(true);
    if (tab !== '3d') onLocate(s);
  }, [tab, onLocate]);

  const nextIssue = useCallback((step: 1 | -1): string => {
    const n = issues.length;
    if (!n) return 'No failing or advisory members.';
    issuePos.current = issuePos.current < 0 ? (step > 0 ? 0 : n - 1) : (issuePos.current + step + n) % n;
    const it = issues[issuePos.current];
    show(it.sel);
    return `Issue ${issuePos.current + 1} of ${n}: ${it.state === 'fail' ? '✗ fails' : '! advisory'} · ${it.label}`;
  }, [issues, show]);
  const nextIssueUI = useCallback((step: 1 | -1) => print([nextIssue(step)], 'out'), [nextIssue, print]);

  const find = useCallback((q: string): string => {
    if (!data || !idx) return 'No results loaded.';
    const w = q.trim().toLowerCase();
    const eq = (id: string) => id.toLowerCase() === w;
    let sel: Selection | null = null;
    const col = data.columns.find((c) => eq(c.id));
    const beam = data.beams.find((b) => eq(b.id));
    const ftg = data.footings.find((f) => eq(f.id));
    const slab = data.slabs.find((s) => eq(s.id) && s.level === planLevel) ?? data.slabs.find((s) => eq(s.id));
    if (col) sel = { kind: 'column', id: col.id, level: col.storeys.some((s) => s.level === planLevel) ? planLevel : undefined };
    else if (beam) sel = { kind: 'beam', id: beam.id, level: beam.levels.some((l) => l.level === planLevel) ? planLevel : beam.levels[0]?.level };
    else if (ftg) sel = { kind: 'footing', id: ftg.id };
    else if (slab) sel = { kind: 'slab', id: slab.id, level: slab.level };
    if (!sel) {
      const ids = [...data.columns, ...data.beams, ...data.footings].map((m) => m.id).filter((id) => id.toLowerCase().startsWith(w));
      return ids.length ? `No member "${q}". Did you mean ${ids.slice(0, 6).join(', ')}?` : `No member "${q}".`;
    }
    show(sel);
    return `Selected ${sel.kind} ${sel.id}${sel.level ? ` @ ${sel.level}` : ''}`;
  }, [data, idx, planLevel, show]);

  const setLayerState = useCallback((keys: LayerKey[], on: boolean | 'toggle'): string => {
    const next = on === 'toggle' ? !keys.every((k) => layers[k]) : on;
    setLayers((L) => {
      const n = { ...L };
      for (const k of keys) n[k] = next;
      return n;
    });
    const codes = keys.length === LAYERS.length ? 'all layers' : keys.map((k) => LAYERS.find((l) => l.key === k)?.code ?? k).join(', ');
    return `${codes}: ${next ? 'on' : 'off'}`;
  }, [layers]);

  const setAid = useCallback((a: keyof Aids, on: boolean | 'toggle'): string => {
    const next = on === 'toggle' ? !aids[a] : on;
    setAids((x) => ({ ...x, [a]: next }));
    return `${a === 'snap' ? 'Object snap' : a === 'grid' ? 'Grid' : 'Crosshair'}: ${next ? 'on' : 'off'}`;
  }, [aids]);

  /** run on the 3D view, waiting one tick when the tab is first opened */
  const with3d = useCallback((fn: (v: View3DHandle) => void) => {
    if (view3dRef.current) fn(view3dRef.current);
    else setTimeout(() => { if (view3dRef.current) fn(view3dRef.current); }, 0);
  }, []);

  const zoom = useCallback((k: number) => {
    if (frame) frameRef.current?.zoom(k);
    else if (draft) (draftView === '3d' ? draft3dRef : draftRef).current?.zoom(k);
    else if (tab === '3d') view3dRef.current?.zoom(k);
    else { goTab('plan'); planRef.current?.zoom(k); }
  }, [tab, goTab, draft, frame, draftView]);
  const fit = useCallback(() => {
    if (frame) frameRef.current?.fit();
    else if (draft) (draftView === '3d' ? draft3dRef : draftRef).current?.fit();
    else if (tab === '3d') view3dRef.current?.fit();
    else { goTab('plan'); planRef.current?.fit(); }
  }, [tab, goTab, draft, frame, draftView]);
  const preset = useCallback((p: ViewPreset) => { goTab('3d'); with3d((v) => v.preset(p)); }, [goTab, with3d]);

  const schedule = useCallback((k: SchedKind) => { setSchedKind(k); goTab('schedules'); }, [goTab]);

  const modes = data?.model3d?.modes ?? [];
  const setMode = useCallback((n: number | null): string => {
    if (n === null) { setModeOn(false); return 'Mode shapes off'; }
    setModeIdx(n);
    setModeOn(true);
    goTab('3d');
    const m = modes[n];
    return m ? `Mode ${m.mode}: T = ${fmt(m.T, 3)} s` : 'Mode shapes on';
  }, [modes, goTab]);

  const togglePalette = useCallback((p: 'layers' | 'props' | 'cmd') => {
    if (p === 'layers') setShowLayers((x) => !x);
    else if (p === 'props') setInspectorOpen((x) => !x);
    else setShowCmd((x) => !x);
  }, []);

  const ctx = useMemo<CommandContext>(() => ({
    levels: idx?.levels ?? [],
    level: planLevel,
    setLevel: setPlanLevel,
    // in the Draw workspace PLAN and 3D switch its own views; report tabs go to Results
    goTab: (t: Tab) => (draft && (t === 'plan' || t === '3d') ? setDraftView(t) : goTab(t)),
    zoom,
    fit,
    find,
    setLayers: setLayerState,
    setColorMode,
    setTheme: setPreference,
    setCanvas: setCanvasMode,
    preset: (p: ViewPreset) => (draft ? setDraftView('3d') : preset(p)),
    setAid,
    openFile: openDialog,
    clear: () => (frame ? fw.setSel({}) : draft ? dw.store.setSel({}) : setSelection(null)),
    nextIssue: (step: 1 | -1) => (frame ? fw.nextIssue(step) : draft ? dw.nextIssue(step) : nextIssue(step)),
    schedule,
    modeCount: modes.length,
    setMode,
    workspace,
    setWorkspace,
    draft: dw.commands,
    frame: fw.commands,
  }), [idx, planLevel, goTab, zoom, fit, find, setLayerState, setPreference, preset, setAid, openDialog, nextIssue, schedule, modes.length, setMode, workspace, setWorkspace, draft, frame, dw, fw]);

  const runLine = useCallback((line: string) => {
    setShowCmd(true);
    print([line], 'cmd');
    const r = execute(line, ctx);
    print(r.out, r.ok ? 'out' : 'err');
  }, [ctx, print]);

  // Keys over the drawing: Esc clears the selection, F3 / F7 toggle snap / grid,
  // and typing starts a command in the command line.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const editing = !!t && (t.isContentEditable || t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT');
      if (frame && !editing && !fw.defaultsOpen) {
        const k = e.key.toLowerCase();
        if (e.key === 'Escape') {
          if (fw.commands.cancel()) print(['*Cancel*'], 'out');
          else fw.setSel({});
          return;
        }
        if ((e.ctrlKey || e.metaKey) && !e.altKey) {
          if (k === 'z' && !e.shiftKey) { e.preventDefault(); print([dw.commands.undo()], 'out'); return; }
          if (k === 'y' || (k === 'z' && e.shiftKey)) { e.preventDefault(); print([dw.commands.redo()], 'out'); return; }
          if (k === 'a') { e.preventDefault(); print([fw.commands.selectAll()], 'out'); return; }
          if (k === 's') { e.preventDefault(); print([dw.commands.saveDoc(e.shiftKey)], 'out'); return; }
          return;
        }
        if (e.key === 'Enter' && fw.commands.running) {
          e.preventDefault();
          const r = fw.commands.enter();
          if (r?.out.length) print(r.out, r.ok ? 'out' : 'err');
          return;
        }
        if ((e.key === 'Delete' || e.key === 'Backspace') && !fw.commands.running) {
          e.preventDefault();
          print([fw.commands.erase()], 'out');
          return;
        }
      }
      if (draft && !editing) {
        const k = e.key.toLowerCase();
        if (e.key === 'Escape') {
          if (dw.commands.cancel()) print(['*Cancel*'], 'out');
          else dw.store.setSel({});
          return;
        }
        if ((e.ctrlKey || e.metaKey) && !e.altKey) {
          if (k === 'z' && !e.shiftKey) { e.preventDefault(); print([dw.commands.undo()], 'out'); return; }
          if (k === 'y' || (k === 'z' && e.shiftKey)) { e.preventDefault(); print([dw.commands.redo()], 'out'); return; }
          if (k === 'a') { e.preventDefault(); print([dw.commands.selectAll()], 'out'); return; }
          if (k === 's') { e.preventDefault(); print([dw.commands.saveDoc(e.shiftKey)], 'out'); return; }
          return;
        }
        if (e.key === 'Enter' && dw.commands.running) {
          e.preventDefault();
          const r = dw.commands.enter();
          if (r?.out.length) print(r.out, r.ok ? 'out' : 'err');
          return;
        }
        if ((e.key === 'Delete' || e.key === 'Backspace') && !dw.commands.running) {
          e.preventDefault();
          print(dw.commands.start('erase', []), 'out');
          return;
        }
        if (e.key === 'F8') { e.preventDefault(); print([dw.commands.ortho('toggle')], 'out'); return; }
        if (e.key === 'F10') { e.preventDefault(); print([dw.commands.polar('toggle')], 'out'); return; }
      }
      if (e.key === 'Escape') {
        if (!editing) setSelection(null);
        return;
      }
      if (editing || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'F7') { e.preventDefault(); print([setAid('grid', 'toggle')], 'out'); return; }
      if (e.key === 'F3') { e.preventDefault(); print([setAid('snap', 'toggle')], 'out'); return; }
      if (e.key.length === 1 && e.key !== ' ' && (data || !results)) {
        e.preventDefault();
        const ch = e.key;
        if (showCmd) cmdRef.current?.type(ch);
        else { setShowCmd(true); setTimeout(() => cmdRef.current?.type(ch), 0); }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [setAid, print, showCmd, data, draft, frame, results, dw, fw]);

  const palettesOpen = { layers: showLayers, props: inspectorOpen, cmd: showCmd };
  const driftOk = data?.summary ? data.summary.max_drift_ratio <= DRIFT_LIMIT : null;
  const noteCount = data ? data.notes.filter((n) => n.severity === 'error' || n.severity === 'warning').length : 0;
  const gridLines = data ? (data.grids?.x.length ?? 0) + (data.grids?.y.length ?? 0) : 0;

  return (
    <div className="app cad">
      <input
        ref={fileRef}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) openFile(f);
          e.target.value = '';
        }}
      />
      <TitleBar
        data={data}
        source={source}
        openFile={openDialog}
        runHelp={() => runLine('HELP')}
        workspace={workspace}
        setWorkspace={(w) => print([setWorkspace(w)], 'out')}
        draftName={dw.store.doc.name}
        dirty={dw.store.dirty}
        undo={dw.store.canUndo ? () => runLine('UNDO') : undefined}
        redo={dw.store.canRedo ? () => runLine('REDO') : undefined}
      />

      {draft && (
        <DraftRibbon
          tab={dribbon.tab}
          setTab={(t) => setDribbon((r) => ({ ...r, tab: t }))}
          minimized={dribbon.minimized}
          setMinimized={(m) => setDribbon((r) => ({ ...r, minimized: m }))}
          tool={dw.tools.tool?.id ?? null}
          run={runLine}
          canUndo={dw.store.canUndo}
          canRedo={dw.store.canRedo}
          lastEdit={dw.store.lastEdit}
          thickness={dw.tools.thickness}
          setThickness={dw.tools.setThickness}
          sheets={dw.commands.sheets}
          sheet={dw.store.sheetName}
          setSheet={(n) => runLine(`SHEET ${n}`)}
          hasSel={!!dw.store.sel.walls?.length || !!dw.store.sel.openings?.length || !!dw.store.sel.rooms?.length || !!dw.store.sel.zones?.length}
          aids={aids}
          setAid={(a, on) => print([setAid(a, on)], 'out')}
          daids={dw.daids}
          setDaids={dw.setDaids}
          canvasMode={canvasMode}
          setCanvasMode={setCanvasMode}
          blocks={dw.blocks}
          warns={dw.warns}
          nextIssue={() => print([dw.nextIssue(1)], 'out')}
          view={draftView}
          setView={setDraftView}
          levelsOpen={showLayers}
          toggleLevels={() => setShowLayers((x) => !x)}
        />
      )}

      {frame && (
        <FrameRibbon
          tab={fribbon.tab}
          setTab={(t) => setFribbon((r) => ({ ...r, tab: t }))}
          minimized={fribbon.minimized}
          setMinimized={(m) => setFribbon((r) => ({ ...r, minimized: m }))}
          tool={fw.tool?.id ?? null}
          run={runLine}
          framed={!!fw.st}
          hasSel={Object.values(fw.sel).some((ids) => ids && ids.length > 0)}
          colsSel={fw.sel.columns?.length ?? 0}
          colorBy={fw.colorBy}
          errors={fw.errors}
          warnings={fw.warnings}
          busy={!!fw.busy}
          aids={aids}
          setAid={(a, on) => print([setAid(a, on)], 'out')}
          canvasMode={canvasMode}
          setCanvasMode={setCanvasMode}
          propsOpen={inspectorOpen}
          toggleProps={() => setInspectorOpen((x) => !x)}
        />
      )}

      {results && data && idx && summary && (
        <Ribbon
          ifcUrl={ifcUrl}
          data={data}
          idx={idx}
          summary={summary}
          tab={ribbon.tab}
          setTab={(t) => setRibbon((r) => ({ ...r, tab: t }))}
          minimized={ribbon.minimized}
          setMinimized={(m) => setRibbon((r) => ({ ...r, minimized: m }))}
          view={tab}
          goTab={goTab}
          level={planLevel}
          setLevel={setPlanLevel}
          layers={layers}
          setLayers={setLayerState}
          palettes={palettesOpen}
          togglePalette={togglePalette}
          selection={selection}
          onLocate={onLocate}
          clearSelection={() => setSelection(null)}
          nextIssue={nextIssueUI}
          find={() => { setShowCmd(true); setTimeout(() => cmdRef.current?.focus('FIND '), 0); }}
          colorMode={colorMode}
          setColorMode={setColorMode}
          legendOpen={legendOpen}
          setLegendOpen={setLegendOpen}
          zoom={zoom}
          fit={fit}
          preset={preset}
          aids={aids}
          setAid={setAid}
          canvasMode={canvasMode}
          setCanvasMode={setCanvasMode}
          upTo={upTo}
          setUpTo={setUpTo}
          modeOn={modeOn}
          setModeOn={setModeOn}
          modeIdx={modeIdx}
          setModeIdx={setModeIdx}
          amp={amp}
          setAmp={setAmp}
          schedule={schedule}
          openFile={openDialog}
        />
      )}

      {error && (
        <div className="error-bar" role="alert">
          <span>✗ {error}</span>
          <button type="button" className="btn btn-small" onClick={() => setError(null)}>Dismiss</button>
        </div>
      )}
      {warning && <div className="warn-bar" role="status">! {warning}</div>}

      <main className="workspace">
        {draft && showLayers && (
          <DraftLevels store={dw.store} setSheet={(n) => { runLine(`SHEET ${n}`); setDraftView('plan'); }} onClose={() => setShowLayers(false)} />
        )}
        {results && showLayers && data && idx && stats && (
          <LayerPalette
            idx={idx}
            stats={stats}
            level={planLevel}
            setLevel={setPlanLevel}
            view={tab}
            goTab={goTab}
            layers={layers}
            setLayers={setLayerState}
            gridLines={gridLines}
            canvas={palettes[canvasMode]}
            onClose={() => setShowLayers(false)}
          />
        )}

        <div className="docarea">
          <section className="content">
            {draft && (
              <div className="panes">
                {draft3dSeen && (
                  <div className="pane pane-fill" hidden={draftView !== '3d'}>
                    <PaletteScope mode={canvasMode} className="scope-fill">
                      <DraftView3D ref={draft3dRef} doc={dw.store.doc} active={draftView === '3d'} />
                    </PaletteScope>
                  </div>
                )}
                <div className="pane pane-fill" hidden={draftView !== 'plan'}>
                  <PaletteScope mode={canvasMode} className="scope-fill">
                    <DraftView
                      ref={draftRef}
                      store={dw.store}
                      tools={dw.tools}
                      check={dw.sheetCheck}
                      issues={dw.sheetIssues}
                      aids={aids}
                      daids={dw.daids}
                      underlay={dw.underlay}
                      active={draft && draftView === 'plan'}
                      out={out}
                      fitKey={dw.fitKey}
                      onStart={runLine}
                    />
                  </PaletteScope>
                </div>
              </div>
            )}
            {frame && (
              <div className="panes">
                <div className="pane pane-fill">
                  <PaletteScope mode={canvasMode} className="scope-fill">
                    <FrameView
                      ref={frameRef}
                      doc={dw.store.doc}
                      sel={fw.sel}
                      setSel={fw.setSel}
                      tool={fw.tool}
                      prompt={fw.commands.prompt}
                      onPoint={(p) => { const r = fw.point(p); if (r.out.length) print(r.out, r.ok ? 'out' : 'err'); }}
                      onEnd={() => { const r = fw.commands.enter(); if (r?.out.length) print(r.out, r.ok ? 'out' : 'err'); }}
                      colorBy={fw.colorBy}
                      issues={fw.issues}
                      archChanged={fw.archChanged}
                      onRegen={() => runLine('REGEN')}
                      onKeep={() => fw.editSt('Keep structure', (s) => ({ ...s, arch: '' }))}
                      busy={fw.busy}
                      aids={aids}
                      active={frame}
                      out={out}
                      fitKey={fw.fitKey}
                      onStart={runLine}
                    />
                  </PaletteScope>
                </div>
              </div>
            )}
            {!data || !idx ? (!results ? null : (
              <div className="placeholder">
                {loading ? <p>Loading results…</p> : (
                  <>
                    <p><b>No results loaded.</b></p>
                    <p className="muted">Use <b>Open</b> in the title bar, drop a file anywhere, or pass <code>?results=&lt;url&gt;</code>.</p>
                    <div className="placeholder-btns">
                      <button type="button" className="btn" onClick={openDialog}>Open results.json…</button>
                      <button type="button" className="btn btn-ghost" onClick={() => print([setWorkspace('draft')], 'out')}>Draw a plan</button>
                    </div>
                  </>
                )}
              </div>
            )) : (
              <div className="panes" key={version} hidden={!results}>
                {visited.has('plan') && (
                  <div className="pane pane-fill" hidden={tab !== 'plan'}>
                    <PaletteScope mode={canvasMode} className="scope-fill">
                      <PlanView
                        ref={planRef}
                        data={data}
                        idx={idx}
                        level={planLevel}
                        selection={selection}
                        onSelect={onSelect}
                        colorMode={colorMode}
                        setColorMode={setColorMode}
                        focus={focus}
                        layers={layers}
                        aids={aids}
                        legendOpen={legendOpen}
                        setLegendOpen={setLegendOpen}
                        active={tab === 'plan' && results}
                        out={out}
                      />
                    </PaletteScope>
                  </div>
                )}
                {visited.has('3d') && (
                  <div className="pane pane-fill" hidden={tab !== '3d'}>
                    <PaletteScope mode={canvasMode} className="scope-fill">
                      <View3D
                        ref={view3dRef}
                        data={data}
                        idx={idx}
                        selection={selection}
                        onSelect={onSelect}
                        colorMode={colorMode}
                        setColorMode={setColorMode}
                        layers={layers}
                        upTo={upTo}
                        modeOn={modeOn}
                        modeIdx={modeIdx}
                        amp={amp}
                        legendOpen={legendOpen}
                        setLegendOpen={setLegendOpen}
                      />
                    </PaletteScope>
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

          <nav className="view-tabs" role="tablist" aria-label="Views">
            <button
              type="button"
              role="tab"
              aria-selected={draft && draftView === 'plan'}
              className={`vt vt-model ${draft && draftView === 'plan' ? 'on' : ''}`}
              onClick={() => { print([setWorkspace('draft')], 'out'); setDraftView('plan'); }}
              title="Draw the plan (DRAW)"
            >
              <Icon name="pencil" size={14} />
              Draw plan
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={draft && draftView === '3d'}
              className={`vt vt-model ${draft && draftView === '3d' ? 'on' : ''}`}
              onClick={() => { if (!draft) print([setWorkspace('draft')], 'out'); setDraftView('3d'); }}
              title="Live 3D of the drawing"
            >
              <Icon name="cube" size={14} />
              Draw 3D
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={frame}
              className={`vt vt-model ${frame ? 'on' : ''}`}
              onClick={() => { if (!frame) print([setWorkspace('frame')], 'out'); }}
              title="The structural plan: columns, beams, slabs, footings and their types (FRAME)"
            >
              <Icon name="column" size={14} />
              Frame plan
              {fw.errors > 0 && <span className="tab-badge" title="problems to fix before designing">{fw.errors}</span>}
            </button>
            {TABS.map((t, i) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={results && tab === t.id}
                className={`vt vt-${t.kind} ${results && tab === t.id ? 'on' : ''} ${i === 0 || TABS[i - 1].kind !== t.kind ? 'vt-gap' : ''}`}
                onClick={() => goTab(t.id)}
                title={t.kind === 'model' ? `${t.label} (model space)` : `${t.label} (report sheet)`}
              >
                <Icon name={TAB_ICON[t.id]} size={14} />
                {t.label}
                {t.id === 'notes' && noteCount > 0 && <span className="tab-badge" title="warnings or errors">{noteCount}</span>}
              </button>
            ))}
          </nav>
        </div>

        {inspectorOpen && draft && (
          <DraftProps
            store={dw.store}
            check={dw.sheetCheck}
            issues={dw.check.issues}
            onIssue={dw.showIssue}
            onClose={() => setInspectorOpen(false)}
          />
        )}
        {inspectorOpen && frame && (
          <FrameProps
            doc={dw.store.doc}
            sel={fw.sel}
            setSel={fw.setSel}
            issues={fw.issues}
            onIssue={fw.showIssue}
            edit={fw.editSt}
            run={runLine}
            onClose={() => setInspectorOpen(false)}
          />
        )}
        {inspectorOpen && results && data && idx && (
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

      {showCmd && (data || !results) && <CommandLine ref={cmdRef} ctx={ctx} log={cmdLog} print={print} onClose={() => setShowCmd(false)} />}

      <StatusBar
        view={!results ? 'plan' : tab}
        out={out}
        aids={aids}
        setAid={(a, on) => { setAid(a, on); }}
        layers={layers}
        setLayers={(k, on) => { setLayerState(k, on); }}
        summary={!results ? null : summary}
        driftOk={!results ? null : driftOk}
        draft={draft ? {
          ortho: dw.daids.ortho,
          polar: dw.daids.polar,
          toggleOrtho: () => print([dw.commands.ortho('toggle')], 'out'),
          togglePolar: () => print([dw.commands.polar('toggle')], 'out'),
          blocks: dw.blocks,
          warns: dw.warns,
          next: () => print([dw.nextIssue(1)], 'out'),
        } : undefined}
        frame={frame ? { errors: fw.errors, warnings: fw.warnings, framed: !!fw.st, next: () => print([fw.nextIssue(1)], 'out') } : undefined}
        nextIssue={nextIssueUI}
        palettes={palettesOpen}
        togglePalette={togglePalette}
      />

      {fw.defaultsOpen && <DefaultsDialog doc={dw.store.doc} setDefault={(f, k) => runLine(`DEFAULTS ${f} ${k}`)} onClose={() => fw.setDefaultsOpen(false)} />}
      {dw.picker && <TemplatePicker onPick={dw.loadTemplate} onClose={() => dw.setPicker(false)} />}

      {dragOver && (
        <div className="drop-overlay" onDragLeave={() => setDragOver(false)}>
          <div className="drop-box">Drop a <code>results.json</code> or <code>project.json</code> to open it</div>
        </div>
      )}
    </div>
  );
}
