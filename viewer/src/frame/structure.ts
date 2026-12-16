/**
 * Editing the structural scheme (`ProjectDoc.structure`): columns, beams, slab panels and footings.
 *
 * Every function returns a new StructureDoc and never mutates its input, so the draft store's undo
 * works unchanged. A member the user edits gets `locked: true`, so Regenerate keeps it (plan 4.2).
 * Beams meet only at their ends, as the engine's frame needs: a beam drawn onto the middle of another
 * splits it there.
 */
import type { BeamSpec, ColumnSpec, FootingSpec, ProjectDoc, SlabSpec, StructureDoc } from '../draft/model';
import { paramFor, resolveType, type Family, type TypeInfo } from './catalog';

export type Vec = [number, number];

export interface FrameSel {
  columns?: string[];
  beams?: string[];
  slabs?: string[];
  footings?: string[];
}

export const FAMILY_KEY = { column: 'columns', beam: 'beams', slab: 'slabs', footing: 'footings' } as const;
export const KEY_FAMILY = { columns: 'column', beams: 'beam', slabs: 'slab', footings: 'footing' } as const;
export type MapKey = keyof typeof KEY_FAMILY;
export const MAP_KEYS: MapKey[] = ['columns', 'beams', 'slabs', 'footings'];

/** m: points closer than this are the same point */
export const TOL = 0.01;
/** m: columns closer than this are one column drawn twice (engine: scheme.MERGE_DIST) */
export const MERGE_DIST = 0.6;
export const NEW_COLUMN = { b: 0.3, d: 0.45 };
export const NEW_BEAM = { floor: { b: 0.23, D: 0.45 }, plinth: { b: 0.23, D: 0.4 } };

type Member = ColumnSpec | BeamSpec | SlabSpec | FootingSpec;

export interface Parts {
  columns: Record<string, ColumnSpec>;
  beams: Record<string, BeamSpec>;
  slabs: Record<string, SlabSpec>;
  footings: Record<string, FootingSpec>;
}

export function parts(st: StructureDoc | null | undefined): Parts {
  return { columns: st?.columns ?? {}, beams: st?.beams ?? {}, slabs: st?.slabs ?? {}, footings: st?.footings ?? {} };
}

export function emptyStructure(): StructureDoc {
  return { source: 'manual', arch: '', columns: {}, beams: {}, slabs: {}, footings: {} };
}

export function selCount(s: FrameSel): number {
  return MAP_KEYS.reduce((n, k) => n + (s[k]?.length ?? 0), 0);
}

/** Drop ids that no longer exist. */
export function pruneSel(s: FrameSel, st: StructureDoc | null | undefined): FrameSel {
  const p = parts(st);
  const out: FrameSel = {};
  for (const k of MAP_KEYS) {
    const ids = s[k]?.filter((id) => id in p[k]);
    if (ids?.length) out[k] = ids;
  }
  return out;
}

/* ---------------- geometry ---------------- */

const near = (a: Vec, b: Vec, tol = TOL) => Math.abs(a[0] - b[0]) <= tol && Math.abs(a[1] - b[1]) <= tol;
export const ends = (b: BeamSpec): [Vec, Vec] => [[b.x1, b.y1], [b.x2, b.y2]];
export const colXY = (c: ColumnSpec): Vec => [c.x, c.y];

/** Is p on segment a-b, away from both ends? */
export function onInterior(p: Vec, a: Vec, b: Vec, tol = TOL): boolean {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const L2 = dx * dx + dy * dy;
  if (L2 < 1e-12) return false;
  const t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2;
  const L = Math.sqrt(L2);
  if (t * L <= tol || (1 - t) * L <= tol) return false;
  const qx = a[0] + t * dx, qy = a[1] + t * dy;
  return Math.hypot(p[0] - qx, p[1] - qy) <= tol;
}

export const isOrtho = (b: BeamSpec) => Math.abs(b.x1 - b.x2) <= 1e-6 || Math.abs(b.y1 - b.y2) <= 1e-6;
export const beamLength = (b: BeamSpec) => Math.hypot(b.x2 - b.x1, b.y2 - b.y1);

export function bounds(st: StructureDoc | null | undefined): { x0: number; y0: number; x1: number; y1: number } | null {
  const p = parts(st);
  const xs: number[] = [], ys: number[] = [];
  for (const c of Object.values(p.columns)) { xs.push(c.x - c.b / 2, c.x + c.b / 2); ys.push(c.y - c.d / 2, c.y + c.d / 2); }
  for (const b of Object.values(p.beams)) { xs.push(b.x1, b.x2); ys.push(b.y1, b.y2); }
  for (const s of Object.values(p.slabs)) { xs.push(s.x0, s.x1); ys.push(s.y0, s.y1); }
  if (!xs.length) return null;
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

/** Grid lines through the columns, named as the engine names them: 1, 2, … along X and A, B, … along Y. */
export function gridsOf(st: StructureDoc | null | undefined): { x: [string, number][]; y: [string, number][] } {
  const r = (v: number) => Math.round(v * 1000) / 1000;
  const cols = Object.values(parts(st).columns);
  const xs = [...new Set(cols.map((c) => r(c.x)))].sort((a, b) => a - b);
  const ys = [...new Set(cols.map((c) => r(c.y)))].sort((a, b) => a - b);
  const yName = (i: number) => (i < 26 ? String.fromCharCode(65 + i) : `A${i - 25}`);
  return { x: xs.map((x, i) => [String(i + 1), x]), y: ys.map((y, i) => [yName(i), y]) };
}

/** The footing a column stands on, if one is listed. */
export function footingOf(st: StructureDoc | null | undefined, cid: string): string | null {
  for (const [fid, f] of Object.entries(parts(st).footings)) if (f.columns.includes(cid)) return fid;
  return null;
}

/* ---------------- ids ---------------- */

/** The next free mark with this prefix: one more than the highest used. */
export function nextId(prefix: string, ...maps: Record<string, unknown>[]): string {
  let n = 0;
  const re = new RegExp(`^${prefix}(\\d+)$`);
  for (const m of maps) for (const k of Object.keys(m)) {
    const hit = re.exec(k);
    if (hit) n = Math.max(n, Number(hit[1]));
  }
  return `${prefix}${n + 1}`;
}

/* ---------------- edits ---------------- */

/** Mark the structure edited: auto becomes auto+edits. */
function edited(st: StructureDoc): StructureDoc {
  return st.source === 'auto' ? { ...st, source: 'auto+edits' } : st;
}

function withMaps(st: StructureDoc, p: Partial<Parts>): StructureDoc {
  return edited({ ...st, ...p });
}

const lock = <T extends Member>(m: T): T => (m.locked ? m : { ...m, locked: true });

export function addColumn(st: StructureDoc, at: Vec, size = NEW_COLUMN): { st: StructureDoc; id: string } {
  const p = parts(st);
  for (const [cid, c] of Object.entries(p.columns)) {
    if (Math.hypot(c.x - at[0], c.y - at[1]) < MERGE_DIST) throw new Error(`${cid} is ${Math.hypot(c.x - at[0], c.y - at[1]).toFixed(2)} m away: columns need ${MERGE_DIST} m between them`);
  }
  const id = nextId('C', p.columns);
  const col: ColumnSpec = { x: at[0], y: at[1], b: size.b, d: size.d, locked: true, note: 'added in the structure editor' };
  const fid = !(`F${id.slice(1)}` in p.footings) ? `F${id.slice(1)}` : nextId('F', p.footings);
  // a column landing on the middle of a beam splits it, so the beam rests on the column
  let beams = p.beams;
  for (const [bid, b] of Object.entries(p.beams)) {
    const [a, c] = ends(b);
    if (onInterior(at, a, c)) beams = splitBeam(beams, bid, at);
  }
  return {
    st: withMaps(st, { columns: { ...p.columns, [id]: col }, beams, footings: { ...p.footings, [fid]: { columns: [id] } } }),
    id,
  };
}

/** Split beam `bid` at point `at` (on its interior): the beam keeps the first part, a new mark the rest. */
export function splitBeam(beams: Record<string, BeamSpec>, bid: string, at: Vec): Record<string, BeamSpec> {
  const b = beams[bid];
  const nid = nextId(b.group === 'plinth' ? 'PB' : 'B', beams);
  return {
    ...beams,
    [bid]: { ...b, x2: at[0], y2: at[1], locked: true },
    [nid]: { ...b, x1: at[0], y1: at[1], locked: true },
  };
}

/** Add a beam from a to b. It splits beams it lands on, and is itself split where columns or
 *  other beam ends lie along it. */
export function addBeam(st: StructureDoc, a: Vec, b: Vec, group: 'floor' | 'plinth' = 'floor', size = NEW_BEAM[group]): { st: StructureDoc; ids: string[] } {
  if (Math.hypot(b[0] - a[0], b[1] - a[1]) < 0.1) throw new Error('A beam needs two points at least 0.1 m apart');
  const p = parts(st);
  let beams = p.beams;
  for (const end of [a, b]) {
    for (const [bid, x] of Object.entries(beams)) {
      if (x.group !== group) continue;
      const [p1, p2] = ends(x);
      if (onInterior(end, p1, p2)) { beams = splitBeam(beams, bid, end); break; }
    }
  }
  for (const [bid, x] of Object.entries(beams)) {
    if (x.group !== group) continue;
    const [p1, p2] = ends(x);
    if ((near(p1, a) && near(p2, b)) || (near(p1, b) && near(p2, a))) throw new Error(`${bid} is already there`);
  }
  // points along the new beam where it must be split
  const cuts: Vec[] = [];
  for (const c of Object.values(p.columns)) if (onInterior(colXY(c), a, b)) cuts.push(colXY(c));
  for (const x of Object.values(beams)) {
    if (x.group !== group) continue;
    for (const e of ends(x)) if (onInterior(e, a, b) && !cuts.some((q) => near(q, e))) cuts.push(e);
  }
  const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const along = (q: Vec) => ((q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1])) / L;
  const pts = [a, ...cuts.sort((q, r) => along(q) - along(r)), b];
  const ids: string[] = [];
  for (let i = 0; i + 1 < pts.length; i++) {
    const id = nextId(group === 'plinth' ? 'PB' : 'B', beams);
    beams = { ...beams, [id]: { x1: pts[i][0], y1: pts[i][1], x2: pts[i + 1][0], y2: pts[i + 1][1], b: size.b, D: size.D, group, locked: true } };
    ids.push(id);
  }
  return { st: withMaps(st, { beams }), ids };
}

export function addSlab(st: StructureDoc, a: Vec, b: Vec): { st: StructureDoc; id: string } {
  const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0]), y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1]);
  if (x1 - x0 < 0.3 || y1 - y0 < 0.3) throw new Error('A slab panel needs two corners at least 0.3 m apart each way');
  const p = parts(st);
  const id = nextId('S', p.slabs);
  return { st: withMaps(st, { slabs: { ...p.slabs, [id]: { x0, y0, x1, y1, kind: 'slab', locked: true } } }), id };
}

/** Move the selection by d. Unselected beams with an end on something that moved stretch to follow;
 *  an unselected slab whose corners all follow (one edge moved square to itself) stretches too. */
export function moveMembers(st: StructureDoc, sel: FrameSel, d: Vec): StructureDoc {
  if (!selCount(sel) || (Math.abs(d[0]) < 1e-9 && Math.abs(d[1]) < 1e-9)) return st;
  const p = parts(st);
  const movedPts: Vec[] = [];
  const columns = { ...p.columns };
  for (const id of sel.columns ?? []) {
    const c = columns[id];
    if (!c) continue;
    movedPts.push(colXY(c));
    columns[id] = lock({ ...c, x: c.x + d[0], y: c.y + d[1] });
  }
  const beams = { ...p.beams };
  const selB = new Set(sel.beams ?? []);
  for (const id of selB) {
    const b = beams[id];
    if (!b) continue;
    movedPts.push(...ends(b));
    beams[id] = lock({ ...b, x1: b.x1 + d[0], y1: b.y1 + d[1], x2: b.x2 + d[0], y2: b.y2 + d[1] });
  }
  const follows = (q: Vec) => movedPts.some((m) => near(m, q));
  for (const [id, b] of Object.entries(p.beams)) {
    if (selB.has(id)) continue;
    const m1 = follows([b.x1, b.y1]), m2 = follows([b.x2, b.y2]);
    if (!m1 && !m2) continue;
    const nb = { ...b };
    if (m1) { nb.x1 += d[0]; nb.y1 += d[1]; }
    if (m2) { nb.x2 += d[0]; nb.y2 += d[1]; }
    if (Math.hypot(nb.x2 - nb.x1, nb.y2 - nb.y1) > 0.05) beams[id] = lock(nb);
  }
  const slabs = { ...p.slabs };
  const selS = new Set(sel.slabs ?? []);
  for (const [id, s] of Object.entries(p.slabs)) {
    if (selS.has(id)) { slabs[id] = lock({ ...s, x0: s.x0 + d[0], x1: s.x1 + d[0], y0: s.y0 + d[1], y1: s.y1 + d[1] }); continue; }
    const corners: Vec[] = [[s.x0, s.y0], [s.x1, s.y0], [s.x1, s.y1], [s.x0, s.y1]];
    const moved = corners.map(follows);
    if (!moved.some(Boolean)) continue;
    const nc = corners.map((q, i) => (moved[i] ? [q[0] + d[0], q[1] + d[1]] as Vec : q));
    const xs = [...new Set(nc.map((q) => Math.round(q[0] * 1e4)))], ys = [...new Set(nc.map((q) => Math.round(q[1] * 1e4)))];
    if (xs.length !== 2 || ys.length !== 2) continue;      // would no longer be a rectangle
    const [x0, x1] = xs.map((v) => v / 1e4).sort((a, b) => a - b), [y0, y1] = ys.map((v) => v / 1e4).sort((a, b) => a - b);
    if (x1 - x0 > 0.3 && y1 - y0 > 0.3) slabs[id] = lock({ ...s, x0, x1, y0, y1 });
  }
  return withMaps(st, { columns, beams, slabs });
}

/** Erase the selection. A column takes its footing with it (or leaves a combined footing). */
export function eraseMembers(st: StructureDoc, sel: FrameSel): StructureDoc {
  if (!selCount(sel)) return st;
  const p = parts(st);
  const drop = <T>(m: Record<string, T>, ids: string[] | undefined) => {
    if (!ids?.length) return m;
    const out = { ...m };
    for (const id of ids) delete out[id];
    return out;
  };
  const columns = drop(p.columns, sel.columns);
  let footings = drop(p.footings, sel.footings);
  const gone = new Set(sel.columns ?? []);
  if (gone.size) {
    const next: Record<string, FootingSpec> = {};
    for (const [fid, f] of Object.entries(footings)) {
      const cols = f.columns.filter((c) => !gone.has(c));
      if (cols.length === f.columns.length) next[fid] = f;
      else if (cols.length) next[fid] = { ...f, columns: cols, locked: true };
    }
    footings = next;
  }
  return withMaps(st, { columns, beams: drop(p.beams, sel.beams), slabs: drop(p.slabs, sel.slabs), footings });
}

/** Turn columns a quarter turn: b and d swap, fixed sizes too. */
export function rotateColumns(st: StructureDoc, ids: string[]): StructureDoc {
  const p = parts(st);
  const columns = { ...p.columns };
  for (const id of ids) {
    const c = columns[id];
    if (!c || c.shape === 'circle') continue;
    const params = { ...(c.params ?? {}) };
    const pb = params.b, pd = params.d;
    delete params.b; delete params.d;
    if (pd !== undefined) params.b = pd;
    if (pb !== undefined) params.d = pb;
    columns[id] = lock({ ...c, b: c.d, d: c.b, params });
  }
  return withMaps(st, { columns });
}

export function setLocked(st: StructureDoc, sel: FrameSel, on: boolean): StructureDoc {
  const p = parts(st);
  const next: Partial<Parts> = {};
  for (const k of MAP_KEYS) {
    if (!sel[k]?.length) continue;
    const m: Record<string, Member> = { ...p[k] };
    for (const id of sel[k]!) if (m[id]) m[id] = { ...m[id], locked: on };
    (next as Record<MapKey, unknown>)[k] = m;
  }
  return { ...st, ...next };
}

/** The member's own size field a parameter mirrors, so the drawing shows a fixed size. */
const SIZE_FIELD: Partial<Record<Family, string[]>> = { column: ['b', 'd'], beam: ['b', 'D'] };

/** Set (or with 'auto', clear) a parameter on members of one family. Sizes in m are also drawn. */
export function setParam(st: StructureDoc, family: Family, ids: string[], name: string, value: number | string): StructureDoc {
  const k = FAMILY_KEY[family];
  const m: Record<string, Member> = { ...parts(st)[k] };
  for (const id of ids) {
    const x = m[id];
    if (!x) continue;
    const params = { ...(x.params ?? {}) };
    if (value === 'auto') delete params[name];
    else params[name] = value;
    let nx = { ...x, params } as Member;
    if (typeof value === 'number' && SIZE_FIELD[family]?.includes(name)) {
      nx = { ...nx, [name]: value } as Member;
      if (family === 'column' && (nx as ColumnSpec).shape === 'circle') nx = { ...nx, b: value, d: value } as Member;
    }
    m[id] = lock(nx);
  }
  return withMaps(st, { [k]: m } as Partial<Parts>);
}

/** Give members a type ('default' = the project default). Parameters the new type does not have are dropped. */
export function setType(st: StructureDoc, family: Family, ids: string[], key: string, info: TypeInfo | null): StructureDoc {
  const k = FAMILY_KEY[family];
  const m: Record<string, Member> = { ...parts(st)[k] };
  for (const id of ids) {
    const x = m[id];
    if (!x) continue;
    const params: Record<string, number | string> = {};
    for (const [n, v] of Object.entries(x.params ?? {})) if (!info || paramFor(family, info, n)) params[n] = v;
    m[id] = lock({ ...x, type: key, params } as Member);
  }
  return withMaps(st, { [k]: m } as Partial<Parts>);
}

export function setShape(st: StructureDoc, ids: string[], shape: 'rect' | 'circle', size?: [number, number?]): StructureDoc {
  const p = parts(st);
  const columns = { ...p.columns };
  for (const id of ids) {
    const c = columns[id];
    if (!c) continue;
    if (shape === 'circle') {
      const D = size?.[0] ?? Math.max(c.b, c.d);
      columns[id] = lock({ ...c, shape, b: D, d: D });
    } else {
      const b = size?.[0] ?? c.b, d = size?.[1] ?? size?.[0] ?? c.d;
      columns[id] = lock({ ...c, shape: 'rect', b, d });
    }
  }
  return withMaps(st, { columns });
}

/** One footing under all these columns (for combined, strap or raft types). */
export function combineFootings(st: StructureDoc, cols: string[]): { st: StructureDoc; id: string } {
  if (cols.length < 2) throw new Error('Select two or more columns to put on one footing');
  const p = parts(st);
  const footings: Record<string, FootingSpec> = {};
  let keep: string | null = null;
  for (const [fid, f] of Object.entries(p.footings)) {
    const rest = f.columns.filter((c) => !cols.includes(c));
    if (rest.length === f.columns.length) footings[fid] = f;
    else {
      keep ??= fid;
      if (rest.length) footings[fid] = { ...f, columns: rest, locked: true };
    }
  }
  const id = keep && !(keep in footings) ? keep : nextId('F', p.footings, footings);
  const prev = keep ? p.footings[keep] : undefined;
  footings[id] = { columns: [...cols], type: prev?.type ?? 'default', locked: true };
  return { st: withMaps(st, { footings }), id };
}

/** Each column of a shared footing back on its own footing. */
export function splitFooting(st: StructureDoc, fid: string): StructureDoc {
  const p = parts(st);
  const f = p.footings[fid];
  if (!f || f.columns.length < 2) return st;
  const footings = { ...p.footings };
  delete footings[fid];
  for (const c of f.columns) {
    const id = !(`F${c.slice(1)}` in footings) ? `F${c.slice(1)}` : nextId('F', footings);
    footings[id] = { columns: [c], locked: true };
  }
  return withMaps(st, { footings });
}

/* ---------------- the architecture it was framed from ---------------- */

function canon(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(canon);
  if (v && typeof v === 'object') {
    const o = v as Record<string, unknown>;
    return Object.fromEntries(Object.keys(o).sort().map((k) => [k, canon(o[k])]));
  }
  if (typeof v === 'number') return Math.round(v * 1e4) / 1e4;
  return v;
}

/** A fingerprint of what framing reads: the levels and the sheets they stand on. */
export function archKey(doc: ProjectDoc): string {
  const used = new Set(doc.levels.map((l) => l.sheet).filter(Boolean) as string[]);
  if (doc.structure_sheet) used.add(doc.structure_sheet);
  const sheets = Object.fromEntries([...used].sort().map((n) => [n, doc.sheets[n] ?? null]));
  const text = JSON.stringify(canon({ levels: doc.levels, structure_sheet: doc.structure_sheet ?? null, sheets, site: doc.site ?? null }));
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return `a${h.toString(16).padStart(8, '0')}`;
}

/** The type a member resolves to (see catalog.resolveType). */
export function memberType(doc: ProjectDoc, family: Family, m: Member) {
  return resolveType(doc, family, m.type, family === 'slab' ? (m as SlabSpec).kind : undefined);
}
