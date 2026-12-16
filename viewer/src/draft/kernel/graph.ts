/**
 * Editing operations on one sheet's wall graph. Every operation returns a new sheet and leaves its
 * input untouched, so the undo stack can keep old sheets as they are.
 *
 * Walls run between shared nodes. A wall that ends on the middle of another wall (a tee) is not
 * split there: its end node just lies on the other wall, as the DXF reader produces it, so a drawn
 * plan and an imported one reach the engine in the same form.
 */
import type { OpeningSpec, PlanGraph, PlanNode, RoomSpec, WallSpec, ZoneSpec } from '../model';
import {
  EPS, TOL, add, dist, mirror, mul, project, rotate, segIntersect, snapVec, sub, unit, type Vec,
} from './geom';

export interface Sheet {
  nodes: Record<string, PlanNode>;
  walls: Record<string, WallSpec>;
  openings: Record<string, OpeningSpec>;
  rooms: Record<string, RoomSpec>;
  zones: Record<string, ZoneSpec>;
  notes: string[];
}

export type ZoneKind = ZoneSpec['kind'];
export type OpeningKind = OpeningSpec['kind'];

/** An operation that cannot be done as asked; the message is shown to the user. */
export class KernelError extends Error {}

export const emptySheet = (): Sheet => ({ nodes: {}, walls: {}, openings: {}, rooms: {}, zones: {}, notes: [] });

export function toSheet(g: PlanGraph | undefined | null): Sheet {
  return {
    nodes: { ...(g?.nodes ?? {}) },
    walls: { ...(g?.walls ?? {}) },
    openings: { ...(g?.openings ?? {}) },
    rooms: { ...(g?.rooms ?? {}) },
    zones: { ...(g?.zones ?? {}) },
    notes: [...(g?.notes ?? [])],
  };
}

/** The next free id with this prefix: w1, w2, … continuing after the highest one in use. */
export function nextId(map: Record<string, unknown>, prefix: string): string {
  let hi = 0;
  const re = new RegExp(`^${prefix}(\\d+)$`);
  for (const k of Object.keys(map)) {
    const m = re.exec(k);
    if (m) hi = Math.max(hi, Number(m[1]));
  }
  return `${prefix}${hi + 1}`;
}

export const nodeXY = (s: Sheet, id: string): Vec => {
  const n = s.nodes[id];
  if (!n) throw new KernelError(`unknown node ${id}`);
  return [n.x, n.y];
};

export function wallEnds(s: Sheet, wid: string): [Vec, Vec] {
  const w = s.walls[wid];
  if (!w) throw new KernelError(`unknown wall ${wid}`);
  return [nodeXY(s, w.a), nodeXY(s, w.b)];
}

export const wallLength = (s: Sheet, wid: string): number => {
  const [a, b] = wallEnds(s, wid);
  return dist(a, b);
};

/** Walls that end at a node. */
export function wallsAt(s: Sheet, nid: string): string[] {
  return Object.keys(s.walls).filter((k) => s.walls[k].a === nid || s.walls[k].b === nid);
}

export function nodeNear(s: Sheet, p: Vec, tol = TOL): string | null {
  let best: string | null = null, bd = tol;
  for (const [k, n] of Object.entries(s.nodes)) {
    const d = Math.hypot(n.x - p[0], n.y - p[1]);
    if (d <= bd) { bd = d; best = k; }
  }
  return best;
}

/** A node at p: an existing one within tol, or a new one. */
export function ensureNode(s: Sheet, p: Vec, tol = TOL): [Sheet, string] {
  const hit = nodeNear(s, p, tol);
  if (hit) return [s, hit];
  const id = nextId(s.nodes, 'n');
  const [x, y] = snapVec(p);
  return [{ ...s, nodes: { ...s.nodes, [id]: { x, y } } }, id];
}

/** The wall joining two nodes, in either direction. */
export function wallBetween(s: Sheet, a: string, b: string): string | null {
  for (const [k, w] of Object.entries(s.walls)) if ((w.a === a && w.b === b) || (w.a === b && w.b === a)) return k;
  return null;
}

export function addWall(s: Sheet, p: Vec, q: Vec, t: number, tol = TOL): { sheet: Sheet; id: string } {
  if (!(t > 0 && t <= 1)) throw new KernelError(`wall thickness ${t} m is out of range (0 to 1 m)`);
  if (dist(p, q) < Math.max(tol, EPS)) throw new KernelError('a wall needs two different points');
  let a: string, b: string;
  [s, a] = ensureNode(s, p, tol);
  [s, b] = ensureNode(s, q, tol);
  if (a === b) throw new KernelError('a wall needs two different points');
  const dup = wallBetween(s, a, b);
  if (dup) return { sheet: s, id: dup };
  const id = nextId(s.walls, 'w');
  return { sheet: { ...s, walls: { ...s.walls, [id]: { a, b, t } } }, id };
}

/** Walls along a polyline; closed joins the last point back to the first. */
export function addWallChain(s: Sheet, pts: Vec[], t: number, closed = false): { sheet: Sheet; ids: string[] } {
  const ids: string[] = [];
  const n = pts.length;
  for (let i = 0; i < n - 1 + (closed && n > 2 ? 1 : 0); i++) {
    const r = addWall(s, pts[i], pts[(i + 1) % n], t);
    s = r.sheet;
    ids.push(r.id);
  }
  return { sheet: s, ids };
}

/** Four walls around a rectangle, and a room named inside it. */
export function addRectRoom(s: Sheet, p: Vec, q: Vec, t: number, name?: string): { sheet: Sheet; walls: string[]; room?: string } {
  const x0 = Math.min(p[0], q[0]), x1 = Math.max(p[0], q[0]);
  const y0 = Math.min(p[1], q[1]), y1 = Math.max(p[1], q[1]);
  if (x1 - x0 < 0.3 || y1 - y0 < 0.3) throw new KernelError('a room needs both sides longer than 0.3 m');
  const r = addWallChain(s, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], t, true);
  s = r.sheet;
  if (!name) return { sheet: s, walls: r.ids };
  const room = addRoom(s, [(x0 + x1) / 2, (y0 + y1) / 2], name);
  return { sheet: room.sheet, walls: r.ids, room: room.id };
}

export function setWall(s: Sheet, wid: string, patch: Partial<Pick<WallSpec, 't'>>): Sheet {
  const w = s.walls[wid];
  if (!w) throw new KernelError(`unknown wall ${wid}`);
  if (patch.t !== undefined && !(patch.t > 0 && patch.t <= 1)) throw new KernelError(`wall thickness ${patch.t} m is out of range`);
  return { ...s, walls: { ...s.walls, [wid]: { ...w, ...patch } } };
}

/** Remove nodes no wall uses. */
export function pruneNodes(s: Sheet): Sheet {
  const used = new Set<string>();
  for (const w of Object.values(s.walls)) { used.add(w.a); used.add(w.b); }
  if (Object.keys(s.nodes).every((k) => used.has(k))) return s;
  const nodes: Record<string, PlanNode> = {};
  for (const [k, n] of Object.entries(s.nodes)) if (used.has(k)) nodes[k] = n;
  return { ...s, nodes };
}

export interface Selection {
  walls?: string[];
  openings?: string[];
  rooms?: string[];
  zones?: string[];
  nodes?: string[];
}

/** Delete walls (with their openings), openings, rooms, zones; nodes left unused go too. */
export function deleteItems(s: Sheet, sel: Selection): Sheet {
  const walls = { ...s.walls }, openings = { ...s.openings }, rooms = { ...s.rooms }, zones = { ...s.zones };
  const gone = new Set(sel.walls ?? []);
  for (const nid of sel.nodes ?? []) for (const k of wallsAt(s, nid)) gone.add(k);
  for (const k of gone) delete walls[k];
  for (const [k, o] of Object.entries(openings)) if (gone.has(o.wall)) delete openings[k];
  for (const k of sel.openings ?? []) delete openings[k];
  for (const k of sel.rooms ?? []) delete rooms[k];
  for (const k of sel.zones ?? []) delete zones[k];
  return pruneNodes({ ...s, walls, openings, rooms, zones });
}

/** Move one node; the walls on it follow. Joins it with a node already at the target. */
export function moveNode(s: Sheet, nid: string, p: Vec, tol = TOL): Sheet {
  if (!s.nodes[nid]) throw new KernelError(`unknown node ${nid}`);
  const [x, y] = snapVec(p);
  const other = nodeNear({ ...s, nodes: Object.fromEntries(Object.entries(s.nodes).filter(([k]) => k !== nid)) }, [x, y], tol);
  let out: Sheet = { ...s, nodes: { ...s.nodes, [nid]: { x, y } } };
  if (other) out = mergeNodes(out, other, nid);
  return out;
}

/** Make `drop` the same node as `keep`; walls that would collapse to a point are removed. */
export function mergeNodes(s: Sheet, keep: string, drop: string): Sheet {
  if (keep === drop) return s;
  const walls: Record<string, WallSpec> = {};
  const removed = new Set<string>();
  for (const [k, w] of Object.entries(s.walls)) {
    const nw = { ...w, a: w.a === drop ? keep : w.a, b: w.b === drop ? keep : w.b };
    if (nw.a === nw.b) { removed.add(k); continue; }
    walls[k] = nw;
  }
  // a second wall between the same two nodes duplicates the first
  const seen = new Map<string, string>();
  for (const [k, w] of Object.entries(walls)) {
    const key = [w.a, w.b].sort().join('|');
    if (seen.has(key)) { delete walls[k]; removed.add(k); } else seen.set(key, k);
  }
  const openings = Object.fromEntries(Object.entries(s.openings).filter(([, o]) => !removed.has(o.wall)));
  const nodes = { ...s.nodes };
  delete nodes[drop];
  return pruneNodes({ ...s, nodes, walls, openings });
}

/** The nodes a selection moves: its own nodes plus every end of its walls. */
export function selectionNodes(s: Sheet, sel: Selection): Set<string> {
  const out = new Set(sel.nodes ?? []);
  for (const k of sel.walls ?? []) {
    const w = s.walls[k];
    if (w) { out.add(w.a); out.add(w.b); }
  }
  return out;
}

/** Apply a point transform to the selected walls' nodes, rooms' seeds and zones' outlines. */
export function transformItems(s: Sheet, sel: Selection, f: (p: Vec) => Vec, flip = false): Sheet {
  const nodes = { ...s.nodes };
  for (const k of selectionNodes(s, sel)) {
    const n = s.nodes[k];
    const [x, y] = snapVec(f([n.x, n.y]));
    nodes[k] = { x, y };
  }
  const rooms = { ...s.rooms };
  for (const k of sel.rooms ?? []) if (rooms[k]) rooms[k] = { ...rooms[k], seed: snapVec(f(rooms[k].seed)) };
  const zones = { ...s.zones };
  for (const k of sel.zones ?? []) {
    if (!zones[k]) continue;
    const poly = zones[k].poly.map((p) => snapVec(f(p)));
    zones[k] = { ...zones[k], poly: flip ? poly.reverse() : poly };
  }
  // openings are measured from node a, and every transform here keeps distances, so they stay put
  return { ...s, nodes, rooms, zones };
}

export const moveItems = (s: Sheet, sel: Selection, delta: Vec): Sheet => transformItems(s, sel, (p) => add(p, delta));
export const rotateItems = (s: Sheet, sel: Selection, centre: Vec, angle: number): Sheet =>
  transformItems(s, sel, (p) => rotate(p, centre, angle));
export const mirrorItems = (s: Sheet, sel: Selection, a: Vec, b: Vec): Sheet => transformItems(s, sel, (p) => mirror(p, a, b), true);

/** Copy the selection, moved by f; copied wall ends join nodes already there. Returns the new ids. */
export function copyItems(s: Sheet, sel: Selection, f: (p: Vec) => Vec): { sheet: Sheet; sel: Selection } {
  const out: Required<Selection> = { walls: [], openings: [], rooms: [], zones: [], nodes: [] };
  const wallMap = new Map<string, string>();
  for (const k of sel.walls ?? []) {
    const w = s.walls[k];
    if (!w) continue;
    const r = addWall(s, f(nodeXY(s, w.a)), f(nodeXY(s, w.b)), w.t);
    s = r.sheet;
    wallMap.set(k, r.id);
    out.walls.push(r.id);
  }
  for (const o of Object.values(s.openings)) {
    const nw = wallMap.get(o.wall);
    if (!nw || Object.values(s.openings).some((x) => x.wall === nw && x.start === o.start)) continue;
    const id = nextId(s.openings, 'o');
    s = { ...s, openings: { ...s.openings, [id]: { ...o, wall: nw } } };
    out.openings.push(id);
  }
  for (const k of sel.rooms ?? []) {
    const r = s.rooms[k];
    if (!r) continue;
    const res = addRoom(s, f(r.seed), r.name);
    s = res.sheet;
    out.rooms.push(res.id);
  }
  for (const k of sel.zones ?? []) {
    const z = s.zones[k];
    if (!z) continue;
    const res = addZone(s, z.kind, z.poly.map(f));
    s = res.sheet;
    out.zones.push(res.id);
  }
  return { sheet: s, sel: out };
}

/** Split a wall at the point nearest p. Openings stay where they are; one that spans the point
 *  blocks the split. */
export function splitWall(s: Sheet, wid: string, p: Vec): { sheet: Sheet; node: string; walls: [string, string] } {
  const w = s.walls[wid];
  if (!w) throw new KernelError(`unknown wall ${wid}`);
  const [a, b] = wallEnds(s, wid);
  const pr = project(p, a, b);
  const L = dist(a, b);
  if (pr.d < 0.05 || pr.d > L - 0.05) throw new KernelError('split point is at the end of the wall');
  const ops = Object.entries(s.openings).filter(([, o]) => o.wall === wid);
  const hit = ops.find(([, o]) => o.start < pr.d && o.end > pr.d);
  if (hit) throw new KernelError(`the split point is inside opening ${hit[0]}`);
  let nid: string;
  [s, nid] = ensureNode(s, pr.point, EPS);
  const second = nextId(s.walls, 'w');
  const walls = { ...s.walls, [wid]: { ...w, b: nid }, [second]: { ...w, a: nid } };
  const openings = { ...s.openings };
  for (const [k, o] of ops) if (o.start >= pr.d) openings[k] = { ...o, wall: second, start: o.start - pr.d, end: o.end - pr.d };
  return { sheet: { ...s, walls, openings }, node: nid, walls: [wid, second] };
}

/** Join two walls that meet end to end in a straight line into one. */
export function joinWalls(s: Sheet, w1: string, w2: string): Sheet {
  const A = s.walls[w1], B = s.walls[w2];
  if (!A || !B) throw new KernelError('pick two walls');
  const shared = [A.a, A.b].find((n) => n === B.a || n === B.b);
  if (!shared) throw new KernelError(`${w1} and ${w2} do not share an end`);
  if (wallsAt(s, shared).length !== 2) throw new KernelError('another wall meets them at the joint');
  const a = A.a === shared ? A.b : A.a;
  const b = B.a === shared ? B.b : B.a;
  const pa = nodeXY(s, a), pb = nodeXY(s, b), ps = nodeXY(s, shared);
  if (project(ps, pa, pb).dist > TOL) throw new KernelError(`${w1} and ${w2} are not in line`);
  if (Math.abs(A.t - B.t) > EPS) throw new KernelError(`${w1} and ${w2} differ in thickness`);
  const offA = dist(pa, ps);
  const walls = { ...s.walls, [w1]: { a, b, t: A.t } };
  delete walls[w2];
  const openings = { ...s.openings };
  for (const [k, o] of Object.entries(s.openings)) {
    if (o.wall === w1 && A.a === shared) openings[k] = { ...o, start: offA - o.end, end: offA - o.start };
    if (o.wall === w2) {
      const fromShared = B.a === shared ? [o.start, o.end] : [dist(nodeXY(s, B.a), ps) - o.end, dist(nodeXY(s, B.a), ps) - o.start];
      openings[k] = { ...o, wall: w1, start: offA + fromShared[0], end: offA + fromShared[1] };
    }
  }
  return pruneNodes({ ...s, walls, openings });
}

/** A new wall parallel to wid, offset by d (positive to the left of a→b). */
export function offsetWall(s: Sheet, wid: string, d: number): { sheet: Sheet; id: string } {
  const [a, b] = wallEnds(s, wid);
  const n = mul([-(b[1] - a[1]), b[0] - a[0]], 1 / dist(a, b));
  return addWall(s, add(a, mul(n, d)), add(b, mul(n, d)), s.walls[wid].t);
}

/** Lengthen or shorten a wall at its end nearest `pick` so it meets the centre-line of `boundary`. */
export function extendWall(s: Sheet, wid: string, pick: Vec, boundary: string): Sheet {
  const w = s.walls[wid];
  if (!w || !s.walls[boundary]) throw new KernelError('pick a wall and a boundary wall');
  const [a, b] = wallEnds(s, wid);
  const [c, d] = wallEnds(s, boundary);
  const end = dist(pick, a) < dist(pick, b) ? 'a' : 'b';
  const fixed = end === 'a' ? b : a;
  const moving = end === 'a' ? a : b;
  const dir = unit(sub(moving, fixed));
  const far = add(fixed, mul(dir, 1e4));
  const hit = segIntersect(fixed, far, c, d, TOL);
  if (!hit) throw new KernelError(`${wid} does not meet ${boundary} when extended`);
  if (dist(fixed, hit.point) < 0.05) throw new KernelError('the wall would be too short');
  const nid = end === 'a' ? w.a : w.b;
  if (wallsAt(s, nid).length > 1) {
    // the end is shared: give this wall its own end node so the other walls stay put
    let nn: string;
    [s, nn] = ensureNode(s, hit.point, EPS);
    return pruneNodes({ ...s, walls: { ...s.walls, [wid]: { ...w, [end]: nn } } });
  }
  return moveNode(s, nid, hit.point);
}

/** Cut a wall back at the crossing with `boundary`, removing the part on the side of `pick`. */
export function trimWall(s: Sheet, wid: string, pick: Vec, boundary: string): Sheet {
  const w = s.walls[wid];
  if (!w || !s.walls[boundary]) throw new KernelError('pick a wall and a boundary wall');
  const [a, b] = wallEnds(s, wid);
  const [c, d] = wallEnds(s, boundary);
  const hit = segIntersect(a, b, c, d, TOL);
  if (!hit || hit.t < 1e-3 || hit.t > 1 - 1e-3) throw new KernelError(`${wid} does not cross ${boundary}`);
  const pickT = project(pick, a, b).t;
  const r = splitWall(s, wid, hit.point);
  return deleteItems(r.sheet, { walls: [pickT < hit.t ? r.walls[0] : r.walls[1]] });
}

export function addOpening(s: Sheet, spec: OpeningSpec): { sheet: Sheet; id: string } {
  if (!s.walls[spec.wall]) throw new KernelError(`unknown wall ${spec.wall}`);
  const L = wallLength(s, spec.wall);
  if (spec.start < -EPS || spec.end > L + EPS) throw new KernelError(`the opening does not fit on wall ${spec.wall} (${L.toFixed(2)} m)`);
  if (spec.end - spec.start < 0.1) throw new KernelError('an opening must be at least 0.1 m wide');
  for (const [k, o] of Object.entries(s.openings)) {
    if (o.wall === spec.wall && o.start < spec.end - EPS && spec.start < o.end - EPS) throw new KernelError(`it overlaps opening ${k}`);
  }
  const id = nextId(s.openings, 'o');
  return { sheet: { ...s, openings: { ...s.openings, [id]: spec } }, id };
}

export function setOpening(s: Sheet, oid: string, patch: Partial<OpeningSpec>): Sheet {
  const o = s.openings[oid];
  if (!o) throw new KernelError(`unknown opening ${oid}`);
  const rest = { ...s, openings: { ...s.openings } };
  delete rest.openings[oid];
  const r = addOpening(rest, { ...o, ...patch });
  const openings = { ...s.openings, [oid]: r.sheet.openings[r.id] };
  return { ...s, openings };
}

export function addRoom(s: Sheet, seed: Vec, name: string): { sheet: Sheet; id: string } {
  const n = name.trim();
  if (!n) throw new KernelError('a room needs a name');
  const id = nextId(s.rooms, 'r');
  return { sheet: { ...s, rooms: { ...s.rooms, [id]: { seed: snapVec(seed), name: n } } }, id };
}

export function renameRoom(s: Sheet, rid: string, name: string): Sheet {
  const r = s.rooms[rid];
  if (!r) throw new KernelError(`unknown room ${rid}`);
  const n = name.trim();
  if (!n) throw new KernelError('a room needs a name');
  return { ...s, rooms: { ...s.rooms, [rid]: { ...r, name: n } } };
}

export function addZone(s: Sheet, kind: ZoneKind, poly: Vec[]): { sheet: Sheet; id: string } {
  if (poly.length < 3) throw new KernelError('a zone needs at least three corners');
  const id = nextId(s.zones, 'z');
  return { sheet: { ...s, zones: { ...s.zones, [id]: { kind, poly: poly.map((p) => snapVec(p)) } } }, id };
}

/** A rectangle as a zone outline. */
export const rectPoly = (p: Vec, q: Vec): Vec[] => {
  const x0 = Math.min(p[0], q[0]), x1 = Math.max(p[0], q[0]), y0 = Math.min(p[1], q[1]), y1 = Math.max(p[1], q[1]);
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
};

