/**
 * Live checks on a drawn plan, shown as badges on the drawing. A "block" stops the plan going to
 * design; a "warn" is drawn but does not stop it.
 */
import type { ProjectDoc } from '../model';
import type { Face, RoomFit } from './faces';
import { findFaces, fitRooms } from './faces';
import { type Sheet, toSheet, wallEnds } from './graph';
import { EPS, TOL, bbox, dist, project, type Vec } from './geom';
import { wallIndex } from './spatial';

export type Severity = 'block' | 'warn';

export interface Issue {
  code: 'zero-length' | 'duplicate' | 'opening-fit' | 'opening-overlap' | 'open-end' | 'short' | 'skew' | 'thickness'
    | 'unnamed-room' | 'orphan-room' | 'no-walls' | 'level-sheet';
  severity: Severity;
  message: string;
  at?: Vec;
  ids: string[];
  sheet?: string;
}

/** Wall thicknesses the engine reads as walls (m); the DXF reader uses the same range. */
export const T_MIN = 0.09, T_MAX = 0.4;
export const SHORT = 0.3;

/** The engine frames a wall only if it is within 20 mm, or about 1°, of the X or Y axis. */
export function isStraight(a: Vec, b: Vec): boolean {
  const dx = Math.abs(b[0] - a[0]), dy = Math.abs(b[1] - a[1]);
  return (dx > TOL && dy <= Math.max(0.02, 0.0175 * dx)) || (dy > TOL && dx <= Math.max(0.02, 0.0175 * dy));
}

export interface SheetCheck {
  issues: Issue[];
  faces: Face[];
  rooms: RoomFit;
}

export function checkSheet(s: Sheet, name?: string): SheetCheck {
  const issues: Issue[] = [];
  const add = (i: Omit<Issue, 'sheet'>) => issues.push(name ? { ...i, sheet: name } : i);
  const ids = Object.keys(s.walls);
  const ends = new Map(ids.map((k) => [k, wallEnds(s, k)] as const));
  for (const k of ids) {
    const [a, b] = ends.get(k)!;
    const L = dist(a, b);
    const mid: Vec = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    if (L < EPS) { add({ code: 'zero-length', severity: 'block', message: `wall ${k} has no length`, at: a, ids: [k] }); continue; }
    if (L < SHORT) add({ code: 'short', severity: 'warn', message: `wall ${k} is only ${(L * 1000).toFixed(0)} mm long`, at: mid, ids: [k] });
    if (!isStraight(a, b)) add({ code: 'skew', severity: 'warn', message: `wall ${k} is not on the X or Y axis, so it is drawn but not framed`, at: mid, ids: [k] });
    const t = s.walls[k].t;
    if (t < T_MIN - 1e-9 || t > T_MAX + 1e-9) {
      add({ code: 'thickness', severity: 'warn', message: `wall ${k} is ${(t * 1000).toFixed(0)} mm thick; walls of ${T_MIN * 1000}–${T_MAX * 1000} mm are read`, at: mid, ids: [k] });
    }
  }
  // two walls along the same line over more than a tolerance
  const index = wallIndex(s);
  const order = new Map(ids.map((k, i) => [k, i]));
  for (let i = 0; i < ids.length; i++) {
    const [a, b] = ends.get(ids[i])!;
    const bx = bbox([a, b]);
    for (const other of index.inBox({ x0: bx.x0 - TOL, y0: bx.y0 - TOL, x1: bx.x1 + TOL, y1: bx.y1 + TOL })) {
      const j = order.get(other)!;
      if (j <= i) continue;
      const [c, d] = ends.get(ids[j])!;
      const pc = project(c, a, b), pd = project(d, a, b);
      if (Math.abs(pc.off) > TOL || Math.abs(pd.off) > TOL) continue;
      const lo = Math.max(0, Math.min(pc.d, pd.d)), hi = Math.min(dist(a, b), Math.max(pc.d, pd.d));
      if (hi - lo > TOL) {
        add({ code: 'duplicate', severity: 'block', message: `walls ${ids[i]} and ${ids[j]} overlap along ${(hi - lo).toFixed(2)} m`, at: c, ids: [ids[i], ids[j]] });
      }
    }
  }
  // free ends: a node on one wall only, not resting on another wall
  const at = new Map<string, string[]>();
  for (const [k, w] of Object.entries(s.walls)) for (const n of [w.a, w.b]) at.set(n, [...(at.get(n) ?? []), k]);
  for (const [nid, n] of Object.entries(s.nodes)) {
    const on = at.get(nid) ?? [];
    if (on.length !== 1) continue;
    const p: Vec = [n.x, n.y];
    const rests = index.near(p).some((k) => k !== on[0] && project(p, ...ends.get(k)!).dist <= TOL);
    if (!rests) add({ code: 'open-end', severity: 'warn', message: `wall ${on[0]} ends in the open`, at: p, ids: [on[0], nid] });
  }
  // openings
  const byWall = new Map<string, [string, { start: number; end: number }][]>();
  for (const [k, o] of Object.entries(s.openings)) {
    if (!s.walls[o.wall]) continue;
    const L = dist(...ends.get(o.wall)!);
    const [a, b] = ends.get(o.wall)!;
    const t = (o.start + o.end) / 2 / Math.max(L, EPS);
    const at: Vec = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    if (o.start < -EPS || o.end > L + 1e-3) {
      add({ code: 'opening-fit', severity: 'block', message: `opening ${k} runs past the end of wall ${o.wall}`, at, ids: [k, o.wall] });
    }
    byWall.set(o.wall, [...(byWall.get(o.wall) ?? []), [k, o]]);
  }
  for (const list of byWall.values()) {
    list.sort((x, y) => x[1].start - y[1].start);
    for (let i = 1; i < list.length; i++) {
      if (list[i][1].start < list[i - 1][1].end - EPS) {
        add({ code: 'opening-overlap', severity: 'block', message: `openings ${list[i - 1][0]} and ${list[i][0]} overlap`, ids: [list[i - 1][0], list[i][0]] });
      }
    }
  }
  const faces = findFaces(s);
  const rooms = fitRooms(s, faces);
  faces.forEach((f, i) => {
    if (!rooms.names.has(i)) {
      const b = f.ring.reduce((m, p) => [m[0] + p[0] / f.ring.length, m[1] + p[1] / f.ring.length] as Vec, [0, 0] as Vec);
      add({ code: 'unnamed-room', severity: 'warn', message: `a ${f.clearArea.toFixed(1)} m² room has no name`, at: b, ids: f.walls });
    }
  });
  for (const [rid, fi] of rooms.face) {
    if (fi === null) add({ code: 'orphan-room', severity: 'warn', message: `room name "${s.rooms[rid].name}" is not inside a closed room`, at: s.rooms[rid].seed, ids: [rid] });
  }
  return { issues, faces, rooms };
}

/** Checks across the document: every sheet, plus the links between levels and sheets. */
export function checkDoc(doc: ProjectDoc): { issues: Issue[]; bySheet: Record<string, SheetCheck>; ready: boolean } {
  const bySheet: Record<string, SheetCheck> = {};
  const issues: Issue[] = [];
  for (const [name, g] of Object.entries(doc.sheets)) {
    bySheet[name] = checkSheet(toSheet(g), name);
    issues.push(...bySheet[name].issues);
  }
  for (const lv of doc.levels) {
    if (lv.sheet && !doc.sheets[lv.sheet]) {
      issues.push({ code: 'level-sheet', severity: 'block', message: `level ${lv.name} stands on sheet ${lv.sheet}, which does not exist`, ids: [lv.name] });
    }
  }
  const structure = doc.structure_sheet ?? Object.keys(doc.sheets)[0];
  if (!structure || !Object.keys(doc.sheets[structure]?.walls ?? {}).length) {
    issues.push({ code: 'no-walls', severity: 'block', message: `the structure sheet${structure ? ` ${structure}` : ''} has no walls to set out columns from`, ids: [], sheet: structure });
  }
  return { issues, bySheet, ready: !issues.some((i) => i.severity === 'block') };
}
