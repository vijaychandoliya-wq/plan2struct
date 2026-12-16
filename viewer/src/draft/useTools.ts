/** Runs the drafting tools against the draft store: clicks from the canvas, typed input from the
 *  command line, Enter and Esc from either. */
import { useCallback, useRef, useState } from 'react';
import { deleteItems, type Vec } from './kernel';
import { selCount, type DraftStore } from './store';
import { enter as toolEnter, newTool, point, prompt as toolPrompt, text as toolText, toolLabel, type Hit, type ToolId, type ToolResult, type ToolState } from './tools';
import type { Xf } from './underlay';

export interface ToolOutput {
  ok: boolean;
  out: string[];
}

export interface DraftTools {
  tool: ToolState | null;
  prompt: string;
  start(id: ToolId, arg?: string): ToolOutput;
  click(p: Vec, hit: Hit): void;
  /** typed input for the running tool; null when no tool runs or it did not understand the text */
  input(line: string): ToolOutput | null;
  enter(): ToolOutput | null;
  cancel(): boolean;
  /** the last point the running tool took, for snaps that need one */
  last(): Vec | null;
  /** wall thickness for new walls (m) */
  thickness: number;
  setThickness(t: number): void;
}

export function useDraftTools(
  store: DraftStore,
  print: (lines: string[], kind: 'out' | 'err') => void,
  cursor: () => Vec | null,
  /** move the active sheet's underlay; returns an error message, or null */
  moveUnderlay: (label: string, fn: (xf: Xf) => Xf) => string | null,
): DraftTools {
  const [tool, setToolRaw] = useState<ToolState | null>(null);
  const [thickness, setT] = useState(0.23);
  const cur = useRef<ToolState | null>(null);
  const thick = useRef(0.23);
  const setTool = useCallback((t: ToolState | null) => {
    cur.current = t;
    setToolRaw(t);
    if (t && t.t !== thick.current) { thick.current = t.t; setT(t.t); }
  }, []);
  const setThickness = useCallback((t: number) => {
    thick.current = t;
    setT(t);
    if (cur.current) setTool({ ...cur.current, t });
  }, [setTool]);

  const apply = useCallback((r: ToolResult): ToolOutput => {
    const out: string[] = [];
    let ok = true;
    if (r.edit && !store.edit(r.edit.label, r.edit.fn)) {
      // the kernel refused the edit (its message is already printed): stay where we were
      return { ok: false, out };
    }
    if (r.underlay) {
      const err = moveUnderlay(r.underlay.label, r.underlay.fn);
      if (err) { setTool(null); return { ok: false, out: [err] }; }
      if (!r.state) out.push(`${r.underlay.label}: done`);
    }
    if (r.err) { ok = false; out.push(r.err); }
    if (r.msg) out.push(r.msg);
    setTool(r.state);
    if (!r.state && r.edit) out.push(`${r.edit.label}: done`);
    return { ok, out };
  }, [store, setTool, moveUnderlay]);

  const start = useCallback((id: ToolId, arg?: string): ToolOutput => {
    if (id === 'select') { setTool(null); return { ok: true, out: [] }; }
    if (id === 'erase' && selCount(store.sel) > 0) {
      const sel = store.sel;
      const n = selCount(sel);
      setTool(null);
      return store.edit('Erase', (s) => ({ sheet: deleteItems(s, sel), sel: {} })) ? { ok: true, out: [`Erased ${n} item${n === 1 ? '' : 's'}`] } : { ok: false, out: [] };
    }
    const st = { ...newTool(id, store.sel, cur.current, arg), t: thick.current };
    setTool(st);
    return { ok: true, out: [`${toolLabel(id)}: ${toolPrompt(st)}`] };
  }, [store, setTool]);

  const click = useCallback((p: Vec, hit: Hit) => {
    const st = cur.current;
    if (!st) return;
    const r = apply(point(st, p, hit, store.peek()));
    if (r.out.length) print(r.out, r.ok ? 'out' : 'err');
  }, [apply, store, print]);

  const input = useCallback((line: string): ToolOutput | null => {
    const st = cur.current;
    if (!st) return null;
    const r = toolText(st, line, store.peek(), cursor());
    if (r.unknown) return null;
    return apply(r);
  }, [apply, store, cursor]);

  const enter = useCallback((): ToolOutput | null => {
    const st = cur.current;
    if (!st) return null;
    return apply(toolEnter(st, store.peek()));
  }, [apply, store]);

  const cancel = useCallback((): boolean => {
    if (!cur.current) return false;
    setTool(null);
    return true;
  }, [setTool]);

  const last = useCallback((): Vec | null => {
    const st = cur.current;
    return st && st.pts.length ? st.pts[st.pts.length - 1] : null;
  }, []);

  return { tool, prompt: tool ? toolPrompt(tool) : '', start, click, input, enter, cancel, last, thickness, setThickness };
}
