/**
 * Everything the Draft workspace needs, in one hook for App: the document store, the tools, the
 * live checks, drafting aids, the command-line verbs and the keyboard shortcuts.
 */
import { useCallback, useMemo, useRef, useState, type RefObject } from 'react';
import type { CommandResult, DraftCommands } from '../cad/commands';
import type { DraftAids, DraftHandle } from './DraftView';
import { checkDoc, toSheet, type Issue } from './kernel';
import { PROJECT_SCHEMA, type ProjectDoc } from './model';
import { loadStored, selCount, useDraftStore } from './store';
import { type ToolId } from './tools';
import { addStorey } from './levels';
import { ApiError, apiBlob, apiJson } from './api';
import { disposeUnderlay, placedGraph, readUnderlay, rotateAbout, underlayBounds, type Underlay, type Xf } from './underlay';
import { TEMPLATES, templateDoc, templateKey, type TemplateKey } from './templates';
import { useDraftTools } from './useTools';

const DAIDS_KEY = 'plan2struct-draft-aids';

/** A new project: one sheet that every storey stands on, plinth to roof. */
export function blankDoc(name = 'Untitled project'): ProjectDoc {
  return {
    schema: PROJECT_SCHEMA,
    id: null,
    name,
    revision: 0,
    units: 'm',
    levels: [
      { name: 'Plinth', z: 0, kind: 'plinth', sheet: 'plan' },
      { name: 'First', z: 3, kind: 'floor', sheet: 'plan' },
      { name: 'Roof', z: 6, kind: 'roof', sheet: null },
    ],
    sheets: { plan: {} },
    structure_sheet: 'plan',
  };
}

/** A project.json read from a file or the network, checked just enough to edit it. */
export function asProjectDoc(raw: unknown): ProjectDoc | null {
  if (!raw || typeof raw !== 'object') return null;
  const d = raw as Partial<ProjectDoc>;
  if (d.schema !== PROJECT_SCHEMA || !Array.isArray(d.levels) || !d.sheets || typeof d.sheets !== 'object') return null;
  return d as ProjectDoc;
}

function readAids(): DraftAids {
  try {
    const v = JSON.parse(window.localStorage.getItem(DAIDS_KEY) ?? 'null') as Partial<DraftAids> | null;
    return { ortho: !!v?.ortho, polar: typeof v?.polar === 'number' ? v.polar : 0 };
  } catch {
    return { ortho: false, polar: 0 };
  }
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadBlob(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Ask for a file. A cancelled dialog never answers, which is harmless here. */
function pickFile(accept: string): Promise<File | null> {
  return new Promise((ok) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = accept;
    input.onchange = () => ok(input.files?.[0] ?? null);
    input.click();
  });
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'project';

interface Options {
  print: (lines: string[], kind: 'out' | 'err') => void;
  view: RefObject<DraftHandle | null>;
}

export function useDraftWorkspace({ print, view }: Options) {
  const onError = useCallback((m: string) => print([m], 'err'), [print]);
  const initial = useMemo(() => loadStored() ?? blankDoc(), []);
  const store = useDraftStore(initial, onError);
  const cursor = useCallback(() => view.current?.cursor() ?? null, [view]);
  // one underlay per sheet, kept in memory (images can be large; they are not part of the project)
  const [underlays, setUnderlaysRaw] = useState<Record<string, Underlay>>({});
  const ulRef = useRef(underlays);
  const setUnderlays = useCallback((next: Record<string, Underlay>) => { ulRef.current = next; setUnderlaysRaw(next); }, []);
  const sheetRef = useRef(store.sheetName);
  sheetRef.current = store.sheetName;
  const moveUnderlay = useCallback((_label: string, fn: (xf: Xf) => Xf): string | null => {
    const name = sheetRef.current;
    const u = ulRef.current[name];
    if (!u) return 'This sheet has no underlay: UNDERLAY puts one under it.';
    let xf: Xf;
    try { xf = fn(u.xf); } catch (e) { return (e as Error).message; }
    setUnderlays({ ...ulRef.current, [name]: { ...u, xf } });
    return null;
  }, [setUnderlays]);
  const tools = useDraftTools(store, print, cursor, moveUnderlay);
  const [daids, setDaidsRaw] = useState<DraftAids>(readAids);
  const [loads, setLoads] = useState(0);
  const [picker, setPicker] = useState(false);
  const issuePos = useRef(-1);
  // the saved project this document belongs to, and the newest revision we know of
  const server = useRef<{ id: string; revision: number } | null>(initial.id ? { id: initial.id, revision: initial.revision ?? 0 } : null);

  const setDaids = useCallback((d: DraftAids) => {
    setDaidsRaw(d);
    try { window.localStorage.setItem(DAIDS_KEY, JSON.stringify(d)); } catch { /* storage blocked */ }
  }, []);

  const check = useMemo(() => checkDoc(store.doc), [store.doc]);
  const sheetCheck = check.bySheet[store.sheetName];
  const sheetIssues = useMemo(
    () => check.issues.filter((i) => !i.sheet || i.sheet === store.sheetName),
    [check, store.sheetName],
  );
  const blocks = check.issues.filter((i) => i.severity === 'block').length;
  const warns = check.issues.length - blocks;

  const { load: storeLoad } = store;
  const { cancel: cancelTool } = tools;
  const loadDoc = useCallback((doc: ProjectDoc, label: string) => {
    cancelTool();
    storeLoad(doc, label);
    server.current = doc.id ? { id: doc.id, revision: doc.revision ?? 0 } : null;
    setLoads((n) => n + 1);
    issuePos.current = -1;
  }, [storeLoad, cancelTool]);

  /** Select an issue's items and bring it into view. */
  const showIssue = useCallback((i: Issue) => {
    if (i.sheet && i.sheet !== store.sheetName) store.setSheet(i.sheet);
    const s = store.peek();
    const pick = (ids: string[], m: Record<string, unknown>) => ids.filter((k) => k in m);
    const sel = { walls: pick(i.ids, s.walls), openings: pick(i.ids, s.openings), rooms: pick(i.ids, s.rooms) };
    store.setSel(sel);
    if (i.at) view.current?.show(i.at);
  }, [store, view]);

  const nextIssue = useCallback((step: 1 | -1 = 1): string => {
    const list = [...check.issues.filter((i) => i.severity === 'block'), ...check.issues.filter((i) => i.severity === 'warn')];
    if (!list.length) return 'No problems: the plan is ready to frame.';
    issuePos.current = issuePos.current < 0 ? (step > 0 ? 0 : list.length - 1) : (issuePos.current + step + list.length) % list.length;
    const it = list[issuePos.current];
    showIssue(it);
    return `${issuePos.current + 1} of ${list.length}: ${it.severity === 'block' ? '✗' : '!'} ${it.message}${it.sheet ? ` (${it.sheet})` : ''}`;
  }, [check, showIssue]);

  const say = (ok: boolean, ...out: string[]): CommandResult => ({ ok, out });

  const { editDoc } = store;
  const loadTemplate = useCallback((key: TemplateKey) => {
    setPicker(false);
    const info = TEMPLATES.find((t) => t.key === key)!;
    templateDoc(key, blankDoc)
      .then((doc) => {
        cancelTool();
        if (editDoc(`New ${info.label}`, () => doc)) {
          setLoads((n) => n + 1);
          print([`New project from ${info.label}. UNDO brings the previous one back.`], 'out');
        }
      })
      .catch((e: Error) => print([e.message], 'err'));
  }, [cancelTool, editDoc, print]);

  /** Save to the server: a new revision of the project, or (asNew, or never saved) a new project.
   *  Resolves with where it went; rejects with a message already printed. */
  const saveNow = useCallback((asNew: boolean): Promise<{ id: string; revision: number }> => {
    const sent = store.doc;
    const known = server.current;
    const target = asNew || !sent.id ? null : known?.id === sent.id ? known : { id: sent.id, revision: sent.revision ?? 0 };
    const body = { ...sent, id: target?.id ?? null, revision: target?.revision ?? 0 };
    return apiJson<{ id: string; revision: number }>(target ? `/api/projects/${target.id}` : '/api/projects', target ? 'PUT' : 'POST', body)
      .then((r) => {
        server.current = { id: r.id, revision: r.revision };
        store.stamp(r.id, r.revision, sent);
        print([`Saved ${sent.name} as revision ${r.revision} (project ${r.id}).`], 'out');
        return r;
      })
      .catch((e: ApiError) => {
        if (e.status === 409 && target) {
          const latest = (e.detail as { latest?: number }).latest;
          print([
            `Not saved: someone saved revision ${latest} after you opened revision ${target.revision}.`,
            `PROJECTS ${target.id} ! opens theirs (dropping your changes); SAVE NEW keeps yours as a new project.`,
          ], 'err');
        } else print([`Not saved: ${e.message}`], 'err');
        throw e;
      });
  }, [store, print]);

  const commands: DraftCommands = {
    running: !!tools.tool,
    prompt: tools.prompt,
    sheets: Object.keys(store.doc.sheets),
    start: (id: ToolId, args: string[]) => {
      if ((id === 'calibrate' || id === 'ualign') && !ulRef.current[store.sheetName]) return ['This sheet has no underlay: UNDERLAY puts one under it.'];
      const r = tools.start(id);
      const out = [...r.out];
      for (const a of args.length ? [args.join(' ')] : []) {
        const x = tools.input(a);
        if (x) out.push(...x.out);
        else out.push(`"${a}" is not an option of ${id.toUpperCase()}`);
      }
      return out;
    },
    input: (line) => {
      const r = tools.input(line);
      return r ? say(r.ok, ...r.out) : null;
    },
    enter: () => {
      const r = tools.enter();
      return r ? say(r.ok, ...r.out) : null;
    },
    cancel: () => tools.cancel(),
    undo: () => {
      const l = store.undo();
      return l ? `Undo: ${l}` : 'Nothing to undo';
    },
    redo: () => {
      const l = store.redo();
      return l ? `Redo: ${l}` : 'Nothing to redo';
    },
    ortho: (on) => {
      const v = on === 'toggle' ? !daids.ortho : on;
      setDaids({ ortho: v, polar: v ? 0 : daids.polar });
      return `Ortho: ${v ? 'on' : 'off'}`;
    },
    polar: (step) => {
      const v = step === 'toggle' ? (daids.polar ? 0 : 45) : step === false ? 0 : step;
      setDaids({ ortho: v ? false : daids.ortho, polar: v });
      return v ? `Polar tracking: every ${v}°` : 'Polar tracking: off';
    },
    templates: TEMPLATES.map((t) => t.key.toUpperCase()),
    newDoc: (arg) => {
      if (!arg) { setPicker(true); return 'Choose a template…'; }
      const key = templateKey(arg);
      if (!key) return `No template "${arg}". Templates: ${TEMPLATES.map((t) => t.key.toUpperCase()).join(', ')}`;
      loadTemplate(key);
      return `Loading ${TEMPLATES.find((t) => t.key === key)!.label}…`;
    },
    addStorey: () => (store.editDoc('Add storey', (d) => addStorey(d)) ? 'Added a storey under the roof' : 'No storey added'),
    exportDoc: () => {
      const doc = { ...store.doc, revision: (store.doc.revision ?? 0) };
      download(`${slug(doc.name)}.project.json`, `${JSON.stringify(doc, null, 2)}\n`);
      store.markSaved();
      return `Saved ${slug(doc.name)}.project.json. Run it with: p2s run ${slug(doc.name)}.project.json`;
    },
    exportDxf: (sheetArg) => {
      const names = Object.keys(store.doc.sheets);
      const name = sheetArg === null ? store.sheetName
        : names.find((n) => n.toLowerCase() === sheetArg.toLowerCase()) ?? names.find((n) => n.toLowerCase().startsWith(sheetArg.toLowerCase()));
      if (!name) return `No sheet "${sheetArg}". Sheets: ${names.join(', ')}`;
      apiBlob(`/api/plan-dxf?sheet=${encodeURIComponent(name)}`, store.doc)
        .then(({ blob, filename }) => {
          downloadBlob(filename, blob);
          print([`Saved ${filename}: sheet ${name} with its walls, openings, room names and zones. Open it in any CAD program, or trace it back with UNDERLAY.`], 'out');
        })
        .catch((e: ApiError) => print([`Not exported: ${e.message}`], 'err'));
      return `Exporting sheet ${name} as a DXF…`;
    },
    saveDoc: (asNew) => {
      const known = server.current;
      const sent = store.doc;
      const target = asNew || !sent.id ? null : known?.id === sent.id ? known : { id: sent.id, revision: sent.revision ?? 0 };
      saveNow(asNew).catch(() => undefined);
      return target ? `Saving revision ${target.revision + 1}…` : 'Saving as a new project…';
    },
    projects: (id, rev, discard) => {
      if (id === null) {
        apiJson<{ projects: { id: string; name: string; revision: number; saved_at: string }[] }>('/api/projects')
          .then(({ projects }) => print(projects.length
            ? ['Saved projects (PROJECTS id opens one):', ...projects.map((p) => `  ${p.id}  rev ${String(p.revision).padStart(3)}  ${p.saved_at.replace('T', ' ').slice(0, 16)}  ${p.name}`)]
            : ['No saved projects yet. SAVE stores this one.'], 'out'))
          .catch((e: ApiError) => print([e.message], 'err'));
        return 'Asking the server…';
      }
      if (store.dirty && !discard) return 'This project has unsaved changes: SAVE or EXPORT first, or add ! to drop them.';
      apiJson<{ projects: { id: string }[] }>('/api/projects')
        .then(({ projects }) => {
          const hits = projects.filter((p) => p.id.startsWith(id.toLowerCase()));
          if (hits.length !== 1) throw new ApiError(hits.length ? `"${id}" matches ${hits.length} projects; type more of the id` : `No saved project ${id}`, 404);
          const pid = hits[0].id;
          return apiJson<unknown>(rev ? `/api/projects/${pid}/revisions/${rev}` : `/api/projects/${pid}`).then((raw) => {
            const doc = asProjectDoc(raw);
            if (!doc) throw new ApiError(`the server sent something that is not a project document`);
            loadDoc(doc, doc.name);
            // an older revision opens as a fresh edit of the newest one, so SAVE stacks on top
            if (rev) apiJson<{ revisions: { revision: number }[] }>(`/api/projects/${pid}/revisions`)
              .then((r) => { server.current = { id: pid, revision: r.revisions.at(-1)?.revision ?? rev }; })
              .catch(() => undefined);
            print([`Opened ${doc.name}, revision ${doc.revision}.`], 'out');
          });
        })
        .catch((e: ApiError) => print([e.message], 'err'));
      return 'Opening…';
    },
    underlay: (args) => {
      const name = store.sheetName;
      /** what an underlay is, in a few lines: its size, its walls, and for an IFC the storeys and what was not read */
      const describe = (nu: Underlay, file: string): string[] => {
        const lines = [`Underlay on ${name}: ${file}`];
        if (nu.dxf) {
          const [[x0, y0], [x1, y1]] = nu.dxf.bounds;
          if (nu.dxf.source === 'ifc') {
            const st = nu.dxf.storey ?? '';
            lines.push(`  Storey ${st}: ${nu.dxf.paths.length} shapes, ${nu.dxf.texts.length} room names, ${(x1 - x0).toFixed(2)} × ${(y1 - y0).toFixed(2)} m`);
            if (nu.dxf.storeys && nu.dxf.storeys.length > 1) {
              lines.push(`  Storeys: ${nu.dxf.storeys.map((s) => `${s.name} (${s.walls} walls)`).join(', ')}. UNDERLAY STOREY <name> shows another.`);
            }
            if (nu.dxf.graph_info) lines.push(`  It has ${nu.dxf.graph_info.walls} walls, ${nu.dxf.graph_info.openings} openings and ${nu.dxf.graph_info.rooms} room names: IMPORT puts them on this sheet to edit.`);
            for (const w of nu.dxf.graph_info?.warnings ?? []) lines.push(`  Note: ${w}`);
          } else {
            lines.push(`  ${nu.dxf.paths.length} lines, ${nu.dxf.texts.length} texts, ${(x1 - x0).toFixed(2)} × ${(y1 - y0).toFixed(2)} m (drawn in ${nu.dxf.units})`);
            if (nu.dxf.graph_info) lines.push(`  It has ${nu.dxf.graph_info.walls} walls, ${nu.dxf.graph_info.openings} openings and ${nu.dxf.graph_info.rooms} room names on plan layers: IMPORT puts them on this sheet to edit.`);
          }
        } else lines.push(`  ${nu.image!.w} × ${nu.image!.h} px, placed 20 m wide as a guess: CALIBRATE sets its real scale, ALIGN moves it.`);
        return lines;
      };
      const u = ulRef.current[name];
      const word = (args[0] ?? '').toUpperCase();
      const set = (patch: Partial<Underlay>) => setUnderlays({ ...ulRef.current, [name]: { ...u!, ...patch } });
      if (!word) {
        pickFile('.dxf,.ifc,.png,.jpg,.jpeg,.webp').then((file) => {
          if (!file) return;
          print([`Reading ${file.name}…`], 'out');
          readUnderlay(file)
            .then((nu) => {
              disposeUnderlay(ulRef.current[name]);
              setUnderlays({ ...ulRef.current, [name]: nu });
              print(describe(nu, file.name), 'out');
            })
            .catch((e: Error) => print([`Underlay not read: ${e.message}`], 'err'));
        });
        return 'Choose a DXF, an IFC or an image to trace over…';
      }
      if (!u) return 'This sheet has no underlay: UNDERLAY (with no word after it) puts one under it.';
      const n = Number(args[1]);
      switch (word) {
        case 'ON': set({ visible: true }); return 'Underlay shown';
        case 'OFF': set({ visible: false }); return 'Underlay hidden';
        case 'FADE': {
          if (!(n >= 0.05 && n <= 1)) return 'UNDERLAY FADE takes 0.05 (faint) to 1 (solid)';
          set({ opacity: n });
          return `Underlay opacity ${n}`;
        }
        case 'RESET': set({ xf: u.xf0 }); return 'Underlay back where it arrived';
        case 'ROTATE': {
          if (!Number.isFinite(n)) return 'UNDERLAY ROTATE takes an angle in degrees, anticlockwise';
          const [[x0, y0], [x1, y1]] = underlayBounds(u);
          set({ xf: rotateAbout(u.xf, [(x0 + x1) / 2, (y0 + y1) / 2], n) });
          return `Underlay rotated ${n}°`;
        }
        case 'STOREY': {
          if (!u.file || !u.dxf?.storeys) return 'UNDERLAY STOREY works on an IFC underlay: UNDERLAY (with no word after it) puts one under this sheet.';
          const want = args.slice(1).join(' ').trim();
          if (!want) return `Storeys: ${u.dxf.storeys.map((s) => `${s.name} (+${s.elevation} m, ${s.walls} walls)`).join(', ')}. Showing ${u.dxf.storey}; UNDERLAY STOREY <name> shows another.`;
          readUnderlay(u.file, want)
            .then((nu) => {
              setUnderlays({ ...ulRef.current, [name]: { ...u, dxf: nu.dxf } });
              print(describe(nu, u.name), 'out');
            })
            .catch((e: Error) => print([`Storey not read: ${e.message}`], 'err'));
          return `Reading storey ${want}…`;
        }
        case 'REMOVE': {
          disposeUnderlay(u);
          const next = { ...ulRef.current };
          delete next[name];
          setUnderlays(next);
          return 'Underlay removed';
        }
        default:
          return 'UNDERLAY [ON | OFF | FADE n | ROTATE deg | RESET | STOREY name | REMOVE]';
      }
    },
    importDxf: (force) => {
      const u = ulRef.current[store.sheetName];
      const g = u ? placedGraph(u) : null;
      if (!g) return u ? 'The underlay has no walls on plan layers (A-WALL …) to import; trace it with WALL instead.' : 'This sheet has no DXF underlay: UNDERLAY puts one under it.';
      const s = store.sheet;
      if (Object.keys(s.walls).length && !force) return `Sheet ${store.sheetName} already has walls: IMPORT ! replaces them (UNDO brings them back).`;
      const sheet = toSheet(g);
      if (!store.edit(`Import ${u!.name}`, () => ({ sheet, sel: {} }))) return 'Not imported';
      setUnderlays({ ...ulRef.current, [store.sheetName]: { ...u!, opacity: Math.min(u!.opacity, 0.3) } });
      setLoads((x) => x + 1);
      return `Imported ${Object.keys(sheet.walls).length} walls, ${Object.keys(sheet.openings).length} openings and ${Object.keys(sheet.rooms).length} room names. CHECK lists anything to fix.`;
    },
    check: () => {
      if (!check.issues.length) return ['✓ Ready to frame: no problems found.'];
      return [
        check.ready ? `✓ Ready to frame, with ${warns} warning${warns === 1 ? '' : 's'}:` : `✗ ${blocks} blocking problem${blocks === 1 ? '' : 's'}, ${warns} warning${warns === 1 ? '' : 's'}:`,
        ...check.issues.slice(0, 40).map((i) => `  ${i.severity === 'block' ? '✗' : '!'} ${i.sheet ? `[${i.sheet}] ` : ''}${i.message}`),
        ...(check.issues.length > 40 ? [`  … and ${check.issues.length - 40} more`] : []),
        'NEXT goes to each in turn.',
      ];
    },
    sheet: (name) => {
      const names = Object.keys(store.doc.sheets);
      if (name === null) {
        return ['Sheets:', ...names.map((n) => {
          const on = store.doc.levels.filter((l) => l.sheet === n).map((l) => l.name);
          return `  ${n === store.sheetName ? '●' : ' '} ${n.padEnd(14)} ${on.length ? `levels ${on.join(', ')}` : 'no level stands on it'}`;
        })];
      }
      const hit = names.find((n) => n.toLowerCase() === name.toLowerCase()) ?? names.filter((n) => n.toLowerCase().startsWith(name.toLowerCase()))[0];
      if (!hit) return `No sheet "${name}". Sheets: ${names.join(', ')}`;
      tools.cancel();
      store.setSheet(hit);
      setLoads((n) => n + 1);
      return `Sheet: ${hit}`;
    },
    selectAll: () => {
      const s = store.sheet;
      const sel = { walls: Object.keys(s.walls), openings: Object.keys(s.openings), rooms: Object.keys(s.rooms), zones: Object.keys(s.zones) };
      store.setSel(sel);
      return `Selected ${selCount(sel)} items`;
    },
  };

  return {
    picker, setPicker, loadTemplate, saveNow,
    underlay: underlays[store.sheetName] as Underlay | undefined,
    store, tools, daids, setDaids, check, sheetCheck, sheetIssues, blocks, warns, commands, loadDoc, showIssue, nextIssue,
    /** changes when the view should fit the drawing again */
    fitKey: `${loads}:${store.sheetName}`,
  };
}

export type DraftWorkspace = ReturnType<typeof useDraftWorkspace>;
