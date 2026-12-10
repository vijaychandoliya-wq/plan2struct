/**
 * The draft editor's state: the project document, which sheet is being drawn, what is selected,
 * and an undo stack.
 *
 * Every edit replaces the document with a new one (the kernel never mutates), so undo is just a
 * stack of earlier documents; unchanged parts are shared between them.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { PlanGraph, ProjectDoc } from './model';
import { PROJECT_SCHEMA } from './model';
import { toSheet, type Selection, type Sheet } from './kernel';

const STORE_KEY = 'plan2struct-draft';
const UNDO_LIMIT = 200;

export interface DraftState {
  doc: ProjectDoc;
  sheet: string;
  sel: Selection;
}

export const EMPTY_SEL: Selection = {};

export function selCount(s: Selection): number {
  return (s.walls?.length ?? 0) + (s.openings?.length ?? 0) + (s.rooms?.length ?? 0) + (s.zones?.length ?? 0) + (s.nodes?.length ?? 0);
}

/** A sheet as stored in the document: empty maps are dropped, so files stay small. */
export function toGraph(s: Sheet): PlanGraph {
  const g: PlanGraph = { nodes: s.nodes, walls: s.walls };
  if (Object.keys(s.openings).length) g.openings = s.openings;
  if (Object.keys(s.rooms).length) g.rooms = s.rooms;
  if (Object.keys(s.zones).length) g.zones = s.zones;
  if (s.notes.length) g.notes = s.notes;
  return g;
}

/** Remove selection ids that no longer exist after an edit. */
function pruneSel(sel: Selection, s: Sheet): Selection {
  const keep = (ids: string[] | undefined, m: Record<string, unknown>) => ids?.filter((k) => k in m);
  return { walls: keep(sel.walls, s.walls), openings: keep(sel.openings, s.openings), rooms: keep(sel.rooms, s.rooms), zones: keep(sel.zones, s.zones), nodes: keep(sel.nodes, s.nodes) };
}

export function loadStored(): ProjectDoc | null {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return null;
    const d = JSON.parse(raw) as ProjectDoc;
    return d && d.schema === PROJECT_SCHEMA && d.sheets ? d : null;
  } catch {
    return null;
  }
}

export function firstSheet(doc: ProjectDoc): string {
  return doc.structure_sheet ?? Object.keys(doc.sheets)[0] ?? '';
}

export interface DraftStore {
  doc: ProjectDoc;
  sheetName: string;
  sheet: Sheet;
  sel: Selection;
  /** the active sheet as of the last edit, even before React re-renders */
  peek(): Sheet;
  canUndo: boolean;
  canRedo: boolean;
  /** the last edit's label, for the undo button's tooltip */
  lastEdit: string;
  dirty: boolean;
  setSheet(name: string): void;
  setSel(sel: Selection): void;
  /** edit the active sheet; returns false if the edit threw (the message goes to `onError`) */
  edit(label: string, fn: (s: Sheet) => Sheet | { sheet: Sheet; sel?: Selection }): boolean;
  /** edit the document itself (levels, sheets, basis) */
  editDoc(label: string, fn: (d: ProjectDoc) => ProjectDoc): boolean;
  /** replace the document (new, open, template); clears undo */
  load(doc: ProjectDoc, label: string): void;
  undo(): string | null;
  redo(): string | null;
  markSaved(): void;
  /** record the server's id and revision without an undo step; marks the document saved only if it
   *  is still `sent` (the user may have kept drawing while the save was on its way) */
  stamp(id: string, revision: number, sent: ProjectDoc): void;
}

export function useDraftStore(initial: ProjectDoc, onError: (msg: string) => void): DraftStore {
  const [state, setStateRaw] = useState<DraftState>(() => ({ doc: initial, sheet: firstSheet(initial), sel: EMPTY_SEL }));
  // the current state, read and written synchronously so edits in one tick chain correctly and no
  // side effect runs inside a React updater (StrictMode runs those twice)
  const cur = useRef(state);
  const setState = useCallback((next: DraftState) => {
    cur.current = next;
    setStateRaw(next);
  }, []);
  const undoStack = useRef<{ doc: ProjectDoc; label: string }[]>([]);
  const redoStack = useRef<{ doc: ProjectDoc; label: string }[]>([]);
  const saved = useRef<ProjectDoc>(initial);
  const [, setVersion] = useState(0);
  const bump = () => setVersion((v) => v + 1);

  // keep a copy in the browser so a reload does not lose work
  useEffect(() => {
    const t = window.setTimeout(() => {
      try { window.localStorage.setItem(STORE_KEY, JSON.stringify(state.doc)); } catch { /* storage full or blocked */ }
    }, 400);
    return () => window.clearTimeout(t);
  }, [state.doc]);

  const sheet = useMemo(() => toSheet(state.doc.sheets[state.sheet]), [state.doc, state.sheet]);

  const commit = useCallback((next: DraftState, label: string) => {
    undoStack.current.push({ doc: cur.current.doc, label });
    if (undoStack.current.length > UNDO_LIMIT) undoStack.current.shift();
    redoStack.current = [];
    setState(next);
    bump();
  }, [setState]);

  const edit = useCallback<DraftStore['edit']>((label, fn) => {
    const st = cur.current;
    const before = toSheet(st.doc.sheets[st.sheet]);
    let r: Sheet | { sheet: Sheet; sel?: Selection };
    try {
      r = fn(before);
    } catch (e) {
      onError((e as Error).message);
      return false;
    }
    const next = 'nodes' in r ? { sheet: r, sel: undefined } : r;
    if (next.sheet === before) return true;
    const doc: ProjectDoc = { ...st.doc, sheets: { ...st.doc.sheets, [st.sheet]: toGraph(next.sheet) } };
    commit({ ...st, doc, sel: pruneSel(next.sel ?? st.sel, next.sheet) }, label);
    return true;
  }, [commit, onError]);

  const editDoc = useCallback<DraftStore['editDoc']>((label, fn) => {
    const st = cur.current;
    let doc: ProjectDoc;
    try {
      doc = fn(st.doc);
    } catch (e) {
      onError((e as Error).message);
      return false;
    }
    if (doc === st.doc) return true;
    const sheetName = doc.sheets[st.sheet] ? st.sheet : firstSheet(doc);
    commit({ doc, sheet: sheetName, sel: sheetName === st.sheet ? st.sel : EMPTY_SEL }, label);
    return true;
  }, [commit, onError]);

  const load = useCallback((doc: ProjectDoc, _label: string) => {
    undoStack.current = [];
    redoStack.current = [];
    saved.current = doc;
    setState({ doc, sheet: firstSheet(doc), sel: EMPTY_SEL });
    bump();
  }, [setState]);

  const step = useCallback((from: typeof undoStack, to: typeof undoStack): string | null => {
    const top = from.current.pop();
    if (!top) return null;
    const st = cur.current;
    to.current.push({ doc: st.doc, label: top.label });
    const sheetName = top.doc.sheets[st.sheet] ? st.sheet : firstSheet(top.doc);
    setState({ doc: top.doc, sheet: sheetName, sel: pruneSel(st.sel, toSheet(top.doc.sheets[sheetName])) });
    bump();
    return top.label;
  }, [setState]);

  const stamp = useCallback((id: string, revision: number, sent: ProjectDoc) => {
    // earlier states of the same project learn its id too, so UNDO and then SAVE does not make a copy;
    // the walk stops at a "New …" step, beyond which the states belong to another project
    const mark = (stack: { doc: ProjectDoc; label: string }[]) => {
      for (let i = stack.length - 1; i >= 0; i--) {
        const e = stack[i];
        if (e.label.startsWith('New ') || (e.doc.id && e.doc.id !== id)) break;
        if (!e.doc.id) stack[i] = { ...e, doc: { ...e.doc, id } };
      }
    };
    mark(undoStack.current);
    mark(redoStack.current);
    const st = cur.current;
    const doc = { ...st.doc, id, revision };
    if (st.doc === sent || st.doc === saved.current) saved.current = doc;
    setState({ ...st, doc });
    bump();
  }, [setState]);

  return {
    doc: state.doc,
    sheetName: state.sheet,
    sheet,
    sel: state.sel,
    peek: () => toSheet(cur.current.doc.sheets[cur.current.sheet]),
    canUndo: undoStack.current.length > 0,
    canRedo: redoStack.current.length > 0,
    lastEdit: undoStack.current.at(-1)?.label ?? '',
    dirty: state.doc !== saved.current,
    setSheet: (name) => { const st = cur.current; if (st.doc.sheets[name] && name !== st.sheet) setState({ ...st, sheet: name, sel: EMPTY_SEL }); },
    setSel: (sel) => setState({ ...cur.current, sel }),
    edit,
    editDoc,
    load,
    undo: () => step(undoStack, redoStack),
    redo: () => step(redoStack, undoStack),
    markSaved: () => { saved.current = cur.current.doc; bump(); },
    stamp,
  };
}
