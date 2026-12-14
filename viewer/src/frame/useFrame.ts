/**
 * The Frame workspace: edit the structural scheme (columns, beams, slab panels, footings), give
 * members their types and parameters, check the model, and send it to be designed.
 *
 * The structure lives in the same project document as the plan (`doc.structure`), in the draft
 * store, so UNDO, SAVE and EXPORT cover both. Framing and designing need the engine; everything else
 * works in the browser alone.
 */
import { useCallback, useMemo, useRef, useState, type RefObject } from 'react';
import type { CommandResult, FrameCommands } from '../cad/commands';
import { ApiError, apiJson } from '../draft/api';
import type { StructureDoc } from '../draft/model';
import type { DraftStore } from '../draft/store';
import { CATALOG, findType, paramFor, paramsFor, parseParam, typeInfo, type Family } from './catalog';
import { checkStructure, sortIssues, type FrameIssue } from './check';
import {
  FAMILY_KEY, KEY_FAMILY, MAP_KEYS, addBeam, addColumn, addSlab, archKey, combineFootings, emptyStructure, eraseMembers,
  memberType, moveMembers, parts, pruneSel, rotateColumns, selCount, setLocked, setParam, setShape, setType, splitFooting,
  type FrameSel, type Vec,
} from './structure';

export type FrameToolId = 'column' | 'beam' | 'slab' | 'move';
export type ColorBy = 'type' | 'plain';

export interface FrameTool {
  id: FrameToolId;
  pts: Vec[];
  group: 'floor' | 'plinth';
}

export interface FrameHandle {
  zoom(k: number): void;
  fit(): void;
  cursor(): Vec | null;
  show(p: Vec): void;
}

const COLOR_KEY = 'plan2struct-frame-color';
const PROMPT: Record<FrameToolId, (t: FrameTool) => string> = {
  column: () => 'COLUMN: pick where it stands, or type x,y. Enter ends.',
  beam: (t) => (t.pts.length ? `BEAM (${t.group}): next point along X or Y, a length, or @dx,dy. Enter ends.` : `BEAM (${t.group}): pick the start, or type x,y.`),
  slab: (t) => (t.pts.length ? 'SLAB: the opposite corner, or @dx,dy.' : 'SLAB: pick a corner (on a column or beam end), or type x,y.'),
  move: (t) => (t.pts.length ? 'MOVE: where the base point goes, a length, or @dx,dy.' : 'MOVE: pick a base point, or type @dx,dy to move by.'),
};

interface Options {
  store: DraftStore;
  print: (lines: string[], kind: 'out' | 'err') => void;
  view: RefObject<FrameHandle | null>;
  saveNow: (asNew: boolean) => Promise<{ id: string; revision: number }>;
  /** load a results.json from this URL into the Results workspace */
  openResults: (url: string, label: string) => void;
}

interface FrameNote { severity: string; code: string; message: string; where?: string }

function familyWord(w: string): Family | null {
  const k = w.toLowerCase().replace(/s$/, '');
  return (['column', 'beam', 'slab', 'footing'] as Family[]).find((f) => f === k) ?? null;
}

export function useFrame({ store, print, view, saveNow, openResults }: Options) {
  const doc = store.doc;
  const st = doc.structure ?? null;
  const [selRaw, setSelRaw] = useState<FrameSel>({});
  const selRef = useRef(selRaw);
  const sel = useMemo(() => pruneSel(selRaw, st), [selRaw, st]);
  selRef.current = sel;
  const setSel = useCallback((s: FrameSel) => { selRef.current = s; setSelRaw(s); }, []);
  const [tool, setToolRaw] = useState<FrameTool | null>(null);
  const toolRef = useRef(tool);
  const setTool = useCallback((t: FrameTool | null) => { toolRef.current = t; setToolRaw(t); }, []);
  const [colorBy, setColorByRaw] = useState<ColorBy>(() => (window.localStorage.getItem(COLOR_KEY) === 'plain' ? 'plain' : 'type'));
  const [defaultsOpen, setDefaultsOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [fits, setFits] = useState(0);
  const issuePos = useRef(-1);

  const issues = useMemo(() => sortIssues(checkStructure(doc)), [doc]);
  const errors = issues.filter((i) => i.severity === 'error').length;
  const warnings = issues.length - errors;
  const arch = useMemo(() => archKey(doc), [doc]);
  const archChanged = !!st?.arch && st.arch !== arch;

  const setColorBy = useCallback((c: ColorBy) => {
    setColorByRaw(c);
    try { window.localStorage.setItem(COLOR_KEY, c); } catch { /* storage blocked */ }
  }, []);

  /** One undoable edit of the structure (made if there is none yet). */
  const editSt = useCallback((label: string, fn: (s: StructureDoc) => StructureDoc, select?: FrameSel): boolean => {
    const ok = store.editDoc(label, (d) => {
      const before = d.structure ?? emptyStructure();
      const after = fn(before);
      return after === before && d.structure ? d : { ...d, structure: after };
    });
    if (ok && select) setSel(select);
    return ok;
  }, [store, setSel]);

  /* ---------------- tools ---------------- */

  const say = (ok: boolean, ...out: string[]): CommandResult => ({ ok, out });

  const startTool = useCallback((id: FrameToolId, args: string[] = []): string[] => {
    if (id === 'move' && !selCount(selRef.current)) return ['MOVE: select what to move first (click, or drag a window).'];
    const group = args.some((a) => /^p(linth)?$/i.test(a)) ? 'plinth' : 'floor';
    const t: FrameTool = { id, pts: [], group };
    setTool(t);
    return [PROMPT[id](t)];
  }, [setTool]);

  /** A point for the running tool, from a click or typed text. */
  const point = useCallback((p: Vec): CommandResult => {
    const t = toolRef.current;
    if (!t) return say(false, 'No tool is running.');
    try {
      switch (t.id) {
        case 'column': {
          let id = '';
          editSt('Add column', (s) => { const r = addColumn(s, p); id = r.id; return r.st; });
          return id ? say(true, `${id} at ${p[0].toFixed(3)}, ${p[1].toFixed(3)}`) : say(false, 'No column added');
        }
        case 'beam': {
          if (!t.pts.length) { setTool({ ...t, pts: [p] }); return say(true, PROMPT.beam({ ...t, pts: [p] })); }
          const a = t.pts[t.pts.length - 1];
          // beams run along X or Y: keep the longer component
          const q: Vec = Math.abs(p[0] - a[0]) >= Math.abs(p[1] - a[1]) ? [p[0], a[1]] : [a[0], p[1]];
          let ids: string[] = [];
          const ok = editSt(t.group === 'plinth' ? 'Add plinth beam' : 'Add beam', (s) => { const r = addBeam(s, a, q, t.group); ids = r.ids; return r.st; });
          if (!ok) return say(false, 'No beam added');
          setTool({ ...t, pts: [q] });
          return say(true, `${ids.join(', ')} added`, PROMPT.beam({ ...t, pts: [q] }));
        }
        case 'slab': {
          if (!t.pts.length) { setTool({ ...t, pts: [p] }); return say(true, PROMPT.slab({ ...t, pts: [p] })); }
          let id = '';
          const ok = editSt('Add slab', (s) => { const r = addSlab(s, t.pts[0], p); id = r.id; return r.st; });
          setTool({ ...t, pts: [] });
          return ok ? say(true, `${id} added`, PROMPT.slab({ ...t, pts: [] })) : say(false, 'No slab added');
        }
        case 'move': {
          if (!t.pts.length) { setTool({ ...t, pts: [p] }); return say(true, PROMPT.move({ ...t, pts: [p] })); }
          const d: Vec = [p[0] - t.pts[0][0], p[1] - t.pts[0][1]];
          const s0 = selRef.current;
          editSt('Move', (s) => moveMembers(s, s0, d));
          setTool(null);
          return say(true, `Moved ${selCount(s0)} by ${d[0].toFixed(3)}, ${d[1].toFixed(3)}`);
        }
      }
    } catch (e) {
      return say(false, (e as Error).message);
    }
  }, [editSt, setTool]);

  const input = useCallback((line: string): CommandResult | null => {
    const t = toolRef.current;
    if (!t) return null;
    const text = line.trim();
    if (/^p(linth)?$/i.test(text) && t.id === 'beam') {
      const g = t.group === 'plinth' ? 'floor' : 'plinth';
      setTool({ ...t, group: g });
      return say(true, `New beams: ${g} beams`);
    }
    const last = t.pts[t.pts.length - 1];
    let m = /^(@)?\s*(-?[\d.]+)\s*[, ]\s*(-?[\d.]+)$/.exec(text);
    if (m) {
      const x = Number(m[2]), y = Number(m[3]);
      if (m[1]) {
        if (t.id === 'move' && !last) {
          const s0 = selRef.current;
          editSt('Move', (s) => moveMembers(s, s0, [x, y]));
          setTool(null);
          return say(true, `Moved ${selCount(s0)} by ${x}, ${y}`);
        }
        if (!last) return say(false, 'Pick or type a first point before @dx,dy');
        return point([last[0] + x, last[1] + y]);
      }
      return point([x, y]);
    }
    m = /^(-?[\d.]+)$/.exec(text);
    if (m && last) {
      // a length along the cursor's direction (snapped to X or Y)
      const c = view.current?.cursor();
      if (!c) return say(false, 'Move the cursor over the drawing to show the direction, then type the length');
      const L = Number(m[1]);
      const dx = c[0] - last[0], dy = c[1] - last[1];
      return point(Math.abs(dx) >= Math.abs(dy) ? [last[0] + Math.sign(dx || 1) * L, last[1]] : [last[0], last[1] + Math.sign(dy || 1) * L]);
    }
    return null;
  }, [point, editSt, setTool, view]);

  const cancel = useCallback((): boolean => {
    if (!toolRef.current) return false;
    setTool(null);
    return true;
  }, [setTool]);

  /* ---------------- targets for typed commands ---------------- */

  /** Members named on the command line: ids, a family (all of it), or nothing (the selection). */
  const targets = useCallback((words: string[]): { sel: FrameSel } | { error: string } => {
    const p = parts(store.doc.structure);
    if (!words.length || (words.length === 1 && /^(sel|selected|selection)$/i.test(words[0]))) {
      return selCount(selRef.current) ? { sel: selRef.current } : { error: 'Select members first, or name them (C4, B12 …) or a family (COLUMNS …)' };
    }
    const out: FrameSel = {};
    for (const raw of words.flatMap((w) => w.split(','))) {
      if (!raw) continue;
      const fam = familyWord(raw);
      if (fam) { out[FAMILY_KEY[fam]] = Object.keys(p[FAMILY_KEY[fam]]); continue; }
      const id = raw.toUpperCase();
      const k = MAP_KEYS.find((key) => id in p[key]);
      if (!k) return { error: `No member ${id}` };
      out[k] = [...(out[k] ?? []), id];
    }
    return { sel: out };
  }, [store]);

  /** The single family of a selection, for type and parameter edits. */
  const onlyFamily = (s: FrameSel): Family | null => {
    const ks = MAP_KEYS.filter((k) => s[k]?.length);
    return ks.length === 1 ? KEY_FAMILY[ks[0]] : null;
  };

  /* ---------------- server: frame and design ---------------- */

  const autoframe = useCallback((): string => {
    const sent = store.doc;
    const keep = Object.values(parts(sent.structure)).reduce((n, m) => n + Object.values(m as Record<string, { locked?: boolean }>).filter((x) => x.locked).length, 0);
    setBusy('Framing…');
    const t0 = performance.now();
    apiJson<{ structure: StructureDoc; notes: FrameNote[] }>('/api/frame', 'POST', sent)
      .then((r) => {
        const s = { ...r.structure, arch: archKey(sent) };
        if (!store.editDoc(sent.structure ? 'Regenerate structure' : 'Frame', (d) => ({ ...d, structure: s }))) return;
        setSel({});
        setFits((n) => n + 1);
        const p = parts(s);
        const lines = [
          `${sent.structure ? 'Regenerated' : 'Framed'} in ${((performance.now() - t0) / 1000).toFixed(1)} s: ${Object.keys(p.columns).length} columns, `
          + `${Object.keys(p.beams).length} beams, ${Object.keys(p.slabs).length} slab panels, ${Object.keys(p.footings).length} footings`
          + (keep ? `; your ${keep} locked member${keep === 1 ? '' : 's'} kept` : '') + '.',
          ...r.notes.filter((n) => n.severity !== 'info' || /^FRM-DROP|^SCH-USER/.test(n.code)).slice(0, 12)
            .map((n) => `  ${n.severity === 'error' ? '✗' : n.severity === 'warning' ? '!' : '·'} ${n.message}${n.where ? ` (${n.where})` : ''}`),
        ];
        print(lines, 'out');
      })
      .catch((e: ApiError) => print([`Not framed: ${e.message}`], 'err'))
      .finally(() => setBusy(null));
    return sent.structure ? 'Regenerating: locked members are kept…' : 'Framing the plan…';
  }, [store, print, setSel]);

  const design = useCallback((): string => {
    const framed = !!store.doc.structure;
    const errs = issues.filter((i) => i.severity === 'error');
    if (errs.length) {
      print([`Not designed: ${errs.length} problem${errs.length === 1 ? '' : 's'} to fix first (NEXT goes to each):`,
        ...errs.slice(0, 8).map((i) => `  ✗ ${i.message}`)], 'err');
      return 'CHECK lists them all.';
    }
    setBusy('Designing…');
    const name = store.doc.name;
    saveNow(false)
      .then(({ id, revision }) => {
        print([`Designing revision ${revision}…`], 'out');
        return apiJson<{ results: string }>(`/api/projects/${id}/design?revision=${revision}`, 'POST')
          .then((r) => openResults(r.results, `${name}, revision ${revision}`))
          .catch((e: ApiError) => print([`Not designed: ${e.message}`], 'err'));
      })
      .catch(() => undefined)            // saveNow has said why it did not save
      .finally(() => setBusy(null));
    return framed ? 'Saving, then designing…' : 'Saving, then designing: with no structure yet, the engine frames the plan as it designs.';
  }, [store, issues, print, saveNow, openResults]);

  /* ---------------- issues ---------------- */

  const showIssue = useCallback((i: FrameIssue) => {
    setSel(i.sel);
    if (i.at) view.current?.show(i.at);
  }, [setSel, view]);

  const nextIssue = useCallback((step: 1 | -1 = 1): string => {
    if (!issues.length) return store.doc.structure ? '✓ No problems: the structure is ready to design.' : 'No structure yet: AUTOFRAME frames the plan.';
    issuePos.current = issuePos.current < 0 ? (step > 0 ? 0 : issues.length - 1) : (issuePos.current + step + issues.length) % issues.length;
    const it = issues[issuePos.current];
    showIssue(it);
    return `${issuePos.current + 1} of ${issues.length}: ${it.severity === 'error' ? '✗' : '!'} ${it.message}`;
  }, [issues, showIssue, store]);

  /* ---------------- command-line verbs ---------------- */

  const need = (): string | null => (store.doc.structure ? null : 'No structure yet: AUTOFRAME frames the plan, or COLUMN, BEAM and SLAB draw one.');

  const commands: FrameCommands = {
    running: !!tool,
    prompt: tool ? PROMPT[tool.id](tool) : '',
    start: startTool,
    input,
    enter: () => {
      const t = toolRef.current;
      if (!t) return null;
      setTool(null);
      return say(true, `${t.id.toUpperCase()} ended`);
    },
    cancel,
    autoframe,
    design,
    erase: () => {
      const s0 = selRef.current;
      if (!selCount(s0)) return 'ERASE: select what to erase first.';
      editSt('Erase', (s) => eraseMembers(s, s0), {});
      return `Erased ${selCount(s0)}`;
    },
    rotate: () => {
      const ids = selRef.current.columns ?? [];
      if (!ids.length) return 'ROTATE turns the selected columns a quarter turn: select columns first.';
      editSt('Rotate columns', (s) => rotateColumns(s, ids));
      return `Turned ${ids.join(', ')} a quarter turn`;
    },
    lock: (args, on) => {
      const t = targets(args);
      if ('error' in t) return t.error;
      editSt(on ? 'Lock' : 'Unlock', (s) => setLocked(s, t.sel, on));
      return `${on ? 'Locked' : 'Unlocked'} ${selCount(t.sel)}: ${on ? 'Regenerate keeps them' : 'Regenerate may replace them'}`;
    },
    type: (args) => {
      if (need()) return need()!;
      if (!args.length) return 'Usage: TYPE [members] <type|DEFAULT>, e.g. TYPE C4 col.rc.helical, TYPE footings default';
      const word = args[args.length - 1];
      const t = targets(args.slice(0, -1));
      if ('error' in t) return t.error;
      const fam = onlyFamily(t.sel);
      if (!fam) return 'TYPE works on one family at a time (columns, beams, slabs or footings)';
      const ids = t.sel[FAMILY_KEY[fam]]!;
      const deflt = /^(default|auto)$/i.test(word);
      const info = deflt ? null : findType(word, fam);
      if (!deflt && !info) return `No ${fam} type "${word}". ${fam[0].toUpperCase() + fam.slice(1)} types: ${CATALOG.types.filter((x) => x.family === fam).map((x) => x.key).join(', ')}`;
      editSt('Set type', (s) => setType(s, fam, ids, deflt ? 'default' : info!.key, info));
      const label = deflt ? `the project default (${memberType(store.doc, fam, {} as never).info.label})` : `${info!.label}${info!.status !== 'designed' ? ` (${info!.status}${info!.phase ? `, phase ${info!.phase}` : ''}: drawn and carried, not designed)` : ''}`;
      return `${ids.length === 1 ? ids[0] : `${ids.length} ${fam}s`}: ${label}`;
    },
    set: (args) => {
      if (need()) return need()!;
      if (args.length < 2) return 'Usage: SET [members] <parameter> <value|AUTO>, e.g. SET F4 Bx 2.4, SET C7 b auto';
      const [name, value] = args.slice(-2);
      const t = targets(args.slice(0, -2));
      if ('error' in t) return t.error;
      const fam = onlyFamily(t.sel);
      if (!fam) return 'SET works on one family at a time';
      const ids = t.sel[FAMILY_KEY[fam]]!;
      const m = parts(store.doc.structure)[FAMILY_KEY[fam]][ids[0]];
      const info = memberType(store.doc, fam, m as never).info;
      const pi = paramFor(fam, info, name);
      if (!pi) return `${info.label} has no parameter "${name}". It has: ${paramsFor(fam, info).map((x) => x.name).join(', ') || 'none'}`;
      const v = parseParam(pi, value);
      if ('error' in v) return v.error;
      editSt(`Set ${pi.name}`, (s) => setParam(s, fam, ids, pi.name, v.value));
      return `${ids.length === 1 ? ids[0] : `${ids.length} ${fam}s`}: ${pi.label} ${v.value === 'auto' ? 'auto (sized by the engine)' : `${v.value}${pi.unit !== '-' ? ` ${pi.unit}` : ''} (fixed)`}`
        + (pi.status !== 'designed' ? ` — this parameter is used from phase ${pi.phase}` : '');
    },
    shape: (args) => {
      if (need()) return need()!;
      const i = args.findIndex((a) => /^(circle|round|rect|rectangle)$/i.test(a));
      if (i < 0) return 'Usage: SHAPE [columns] CIRCLE [D] | RECT [b [d]], e.g. SHAPE C7 circle 0.45';
      const t = targets(args.slice(0, i));
      if ('error' in t) return t.error;
      const ids = t.sel.columns ?? [];
      if (!ids.length) return 'SHAPE works on columns';
      const nums = args.slice(i + 1).map(Number).map((v) => (v > 20 ? v / 1000 : v));
      if (nums.some((v) => !(v >= 0.2 && v <= 2))) return 'Sizes are 0.2 to 2 m';
      const circle = /^(circle|round)$/i.test(args[i]);
      editSt('Column shape', (s) => setShape(s, ids, circle ? 'circle' : 'rect', nums.length ? [nums[0], nums[1]] : undefined));
      return `${ids.join(', ')}: ${circle ? 'circular' : 'rectangular'}${circle ? ' (analysed as a circle; circular columns are designed from phase E)' : ''}`;
    },
    ends: (args) => {
      if (need()) return need()!;
      const vals = args.filter((a) => /^(auto|pinned|pin|free|fixed|rigid)$/i.test(a)).map((a) => {
        const w = a.toLowerCase();
        return w === 'pin' ? 'pinned' : w === 'fixed' || w === 'rigid' ? 'auto' : w;
      });
      if (!vals.length) return 'Usage: ENDS [beams] <start> [far], each AUTO (rigid), PINNED or FREE; e.g. ENDS B12 pinned free';
      const t = targets(args.filter((a) => !/^(auto|pinned|pin|free|fixed|rigid)$/i.test(a)));
      if ('error' in t) return t.error;
      const ids = t.sel.beams ?? [];
      if (!ids.length) return 'ENDS works on beams';
      const [a, b] = [vals[0], vals[1] ?? vals[0]];
      editSt('Beam ends', (s) => setParam(setParam(s, 'beam', ids, 'end_a', a), 'beam', ids, 'end_b', b));
      return `${ids.length === 1 ? ids[0] : `${ids.length} beams`}: start ${a}, far end ${b} (end releases are analysed from phase F; until then beams stay rigid)`;
    },
    defaults: (args) => {
      if (!args.length) { setDefaultsOpen(true); return 'Project defaults…'; }
      const fam = familyWord(args[0]);
      if (!fam || args.length < 2) return 'Usage: DEFAULTS [family type|AUTO], e.g. DEFAULTS footing auto';
      const key = /^auto$/i.test(args[1]) ? 'auto' : findType(args[1], fam)?.key;
      if (!key) return `No ${fam} type "${args[1]}"`;
      if (key !== 'auto' && typeInfo(key)!.status !== 'designed') return `${typeInfo(key)!.label} is not designed yet: project defaults take designed types only`;
      store.editDoc('Project defaults', (d) => ({ ...d, defaults: { ...(d.defaults ?? CATALOG.defaults), [fam]: key } }));
      return `Default ${fam}: ${key === 'auto' ? 'auto (the engine chooses, with a reason)' : typeInfo(key)!.label}`;
    },
    select: (args) => {
      if (need()) return need()!;
      const p = parts(store.doc.structure);
      if (!args.length) { cancel(); return 'Select'; }
      if (/^all$/i.test(args[0])) {
        const all: FrameSel = {};
        for (const k of MAP_KEYS) all[k] = Object.keys(p[k]);
        setSel(all);
        return `Selected ${selCount(all)}`;
      }
      const fam = familyWord(args[0]);
      if (fam) {
        const k = FAMILY_KEY[fam];
        let ids = Object.keys(p[k]);
        const filt = (args[1] ?? '').toLowerCase();
        const b = (() => {
          const cs = Object.values(p.columns);
          return cs.length ? { x0: Math.min(...cs.map((c) => c.x)), x1: Math.max(...cs.map((c) => c.x)), y0: Math.min(...cs.map((c) => c.y)), y1: Math.max(...cs.map((c) => c.y)) } : null;
        })();
        const onEdge = (x: number, y: number) => !!b && (Math.abs(x - b.x0) < 0.01 || Math.abs(x - b.x1) < 0.01 || Math.abs(y - b.y0) < 0.01 || Math.abs(y - b.y1) < 0.01);
        if (filt === 'edge' || filt === 'inside') {
          const want = filt === 'edge';
          ids = ids.filter((id) => {
            if (fam === 'column') { const c = p.columns[id]; return onEdge(c.x, c.y) === want; }
            if (fam === 'beam') { const x = p.beams[id]; return (onEdge(x.x1, x.y1) && onEdge(x.x2, x.y2)) === want; }
            if (fam === 'footing') { const c = p.columns[p.footings[id].columns[0]]; return !!c && onEdge(c.x, c.y) === want; }
            const s = p.slabs[id]; return (onEdge(s.x0, s.y0) || onEdge(s.x1, s.y1)) === want;
          });
        } else if (filt === 'plinth' || filt === 'floor') {
          ids = ids.filter((id) => fam === 'beam' && (p.beams[id].group ?? 'floor') === filt);
        } else if (filt === 'locked' || filt === 'auto') {
          ids = ids.filter((id) => !!(p[k][id] as { locked?: boolean }).locked === (filt === 'locked'));
        } else if (filt === 'type' && args[2]) {
          const ti = findType(args[2], fam);
          if (!ti) return `No ${fam} type "${args[2]}"`;
          ids = ids.filter((id) => memberType(store.doc, fam, p[k][id] as never).key === ti.key);
        } else if (filt) return `SELECT ${fam.toUpperCase()}S [EDGE | INSIDE | LOCKED | AUTO | TYPE key${fam === 'beam' ? ' | PLINTH | FLOOR' : ''}]`;
        setSel({ [k]: ids } as FrameSel);
        return `Selected ${ids.length} ${fam}${ids.length === 1 ? '' : 's'}`;
      }
      const t = targets(args);
      if ('error' in t) return t.error;
      setSel(t.sel);
      const at = (() => {
        const c = t.sel.columns?.[0] && p.columns[t.sel.columns[0]];
        if (c) return [c.x, c.y] as Vec;
        const b = t.sel.beams?.[0] && p.beams[t.sel.beams[0]];
        if (b) return [(b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2] as Vec;
        const s = t.sel.slabs?.[0] && p.slabs[t.sel.slabs[0]];
        if (s) return [(s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2] as Vec;
        return null;
      })();
      if (at) view.current?.show(at);
      return `Selected ${selCount(t.sel)}`;
    },
    footing: (args) => {
      if (need()) return need()!;
      const w = (args[0] ?? '').toUpperCase();
      if (w === 'COMBINE' || w === 'ONE') {
        const cols = selRef.current.columns ?? [];
        try {
          let id = '';
          editSt('Combine footings', (s) => { const r = combineFootings(s, cols); id = r.id; return r.st; });
          if (id) setSel({ footings: [id] });
          return id ? `${id} now carries ${cols.join(', ')}: give it a combined, strap or raft type (TYPE ${id} fdn.combined.rect)` : 'Not combined';
        } catch (e) { return (e as Error).message; }
      }
      if (w === 'SPLIT') {
        const fids = selRef.current.footings ?? [];
        if (!fids.length) return 'FOOTING SPLIT: select a shared footing first';
        editSt('Split footing', (s) => fids.reduce((acc, f) => splitFooting(acc, f), s), {});
        return `Each column of ${fids.join(', ')} is back on its own footing`;
      }
      return 'FOOTING COMBINE (one footing under the selected columns) | FOOTING SPLIT';
    },
    check: () => {
      if (!store.doc.structure) return ['No structure yet: AUTOFRAME frames the plan.'];
      if (!issues.length) return ['✓ Check model: no problems. DESIGN sends it to the engine.'];
      return [
        errors ? `✗ ${errors} problem${errors === 1 ? '' : 's'} to fix before DESIGN, ${warnings} warning${warnings === 1 ? '' : 's'}:` : `✓ Ready to design, with ${warnings} warning${warnings === 1 ? '' : 's'}:`,
        ...issues.slice(0, 40).map((i) => `  ${i.severity === 'error' ? '✗' : '!'} ${i.message}`),
        ...(issues.length > 40 ? [`  … and ${issues.length - 40} more`] : []),
        'NEXT goes to each in turn.',
      ];
    },
    colorBy: (mode) => { setColorBy(mode); return mode === 'type' ? 'Colour by member type' : 'Plain colours'; },
    nextIssue,
    selectAll: () => {
      const p = parts(store.doc.structure);
      const all: FrameSel = {};
      for (const k of MAP_KEYS) all[k] = Object.keys(p[k]);
      setSel(all);
      return `Selected ${selCount(all)}`;
    },
  };

  return {
    st, sel, setSel, tool, point, colorBy, setColorBy, issues, errors, warnings, archChanged, busy,
    defaultsOpen, setDefaultsOpen, commands, showIssue, nextIssue, editSt,
    /** changes when the view should fit again */
    fitKey: `${fits}`,
  };
}

export type FrameWorkspace = ReturnType<typeof useFrame>;

