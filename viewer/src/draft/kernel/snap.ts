/**
 * Object snaps and drafting constraints, in the order a CAD user expects them to win:
 * endpoint, midpoint, intersection, perpendicular, wall face, nearest, then grid. With nothing to
 * snap to, ortho or polar tracking constrains the point's direction from the last point.
 */
import type { Sheet } from './graph';
import { add, dist, dot, mul, perp, project, segIntersect, sub, unit, type Vec } from './geom';

export type SnapKind = 'endpoint' | 'midpoint' | 'intersection' | 'perpendicular' | 'face' | 'nearest' | 'grid' | 'ortho' | 'polar' | 'none';

export const SNAP_ORDER: SnapKind[] = ['endpoint', 'midpoint', 'intersection', 'perpendicular', 'face', 'nearest', 'grid'];

export interface SnapOptions {
  /** search radius in model units (m); the viewport passes a fixed number of screen pixels */
  aperture: number;
  /** the previous point, for perpendicular snaps and ortho/polar */
  from?: Vec | null;
  ortho?: boolean;
  /** polar tracking step in degrees; 0 = off */
  polar?: number;
  /** grid spacing in m; 0 = off */
  grid?: number;
  /** object snap kinds that are on */
  kinds?: Set<SnapKind>;
}

export interface Snap {
  point: Vec;
  kind: SnapKind;
  /** the wall or node the snap is on */
  ref?: string;
}

const ALL = new Set<SnapKind>(SNAP_ORDER);

export function snapPoint(s: Sheet, p: Vec, o: SnapOptions): Snap {
  const kinds = o.kinds ?? ALL;
  const ap = o.aperture;
  const cands: Snap[] = [];
  const walls: { id: string; a: Vec; b: Vec; t: number }[] = [];
  for (const [id, w] of Object.entries(s.walls)) {
    const A = s.nodes[w.a], B = s.nodes[w.b];
    if (!A || !B) continue;
    const a: Vec = [A.x, A.y], b: Vec = [B.x, B.y];
    // skip walls nowhere near the cursor
    if (project(p, a, b).dist > ap + w.t) continue;
    walls.push({ id, a, b, t: w.t });
  }
  if (kinds.has('endpoint')) {
    for (const [id, n] of Object.entries(s.nodes)) if (Math.hypot(n.x - p[0], n.y - p[1]) <= ap) cands.push({ point: [n.x, n.y], kind: 'endpoint', ref: id });
  }
  for (const w of walls) {
    if (kinds.has('midpoint')) {
      const m: Vec = [(w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2];
      if (dist(m, p) <= ap) cands.push({ point: m, kind: 'midpoint', ref: w.id });
    }
    if (kinds.has('perpendicular') && o.from) {
      const pr = project(o.from, w.a, w.b);
      if (pr.t > 0 && pr.t < 1 && dist(pr.point, p) <= ap) cands.push({ point: pr.point, kind: 'perpendicular', ref: w.id });
    }
    if (kinds.has('face')) {
      const n = perp(unit(sub(w.b, w.a)));
      for (const sgn of [1, -1]) {
        const off = mul(n, (sgn * w.t) / 2);
        const pr = project(p, add(w.a, off), add(w.b, off));
        if (pr.dist <= ap) cands.push({ point: pr.point, kind: 'face', ref: w.id });
      }
    }
    if (kinds.has('nearest')) {
      const pr = project(p, w.a, w.b);
      if (pr.dist <= ap) cands.push({ point: pr.point, kind: 'nearest', ref: w.id });
    }
  }
  if (kinds.has('intersection')) {
    for (let i = 0; i < walls.length; i++) {
      for (let j = i + 1; j < walls.length; j++) {
        const x = segIntersect(walls[i].a, walls[i].b, walls[j].a, walls[j].b);
        if (x && dist(x.point, p) <= ap) cands.push({ point: x.point, kind: 'intersection', ref: walls[i].id });
      }
    }
  }
  let best: Snap | null = null;
  for (const kind of SNAP_ORDER.slice(0, 6)) {
    const mine = cands.filter((c) => c.kind === kind);
    if (!mine.length) continue;
    mine.sort((x, y) => dist(x.point, p) - dist(y.point, p));
    // face and nearest compete on distance: the closer line wins
    if (kind === 'face') {
      const near = cands.filter((c) => c.kind === 'nearest').sort((x, y) => dist(x.point, p) - dist(y.point, p))[0];
      if (near && dist(near.point, p) < dist(mine[0].point, p)) { best = near; break; }
    }
    best = mine[0];
    break;
  }
  if (best) return best;
  const constrained = constrain(p, o);
  if (constrained) return constrained;
  if (o.grid && kinds.has('grid')) {
    const g = o.grid;
    return { point: [Math.round(p[0] / g) * g, Math.round(p[1] / g) * g], kind: 'grid' };
  }
  return { point: p, kind: 'none' };
}

/** Ortho or polar: the point on the nearest allowed ray from `from`, at the cursor's distance along
 *  it (rounded to the grid step when the grid is on). */
export function constrain(p: Vec, o: SnapOptions): Snap | null {
  if (!o.from || !(o.ortho || o.polar)) return null;
  const step = o.ortho ? 90 : o.polar!;
  const v = sub(p, o.from);
  if (Math.hypot(v[0], v[1]) < 1e-9) return null;
  const ang = (Math.atan2(v[1], v[0]) * 180) / Math.PI;
  const snapped = (Math.round(ang / step) * step * Math.PI) / 180;
  const u: Vec = [Math.cos(snapped), Math.sin(snapped)];
  let d = dot(v, u);
  if (o.grid) d = Math.round(d / o.grid) * o.grid;
  return { point: add(o.from, mul(u, d)), kind: o.ortho ? 'ortho' : 'polar' };
}

/** Direct distance entry: a typed length along the direction from `from` towards the cursor. */
export function directDistance(from: Vec, toward: Vec, length: number): Vec {
  const u = unit(sub(toward, from));
  return add(from, mul(u[0] === 0 && u[1] === 0 ? [1, 0] : u, length));
}

/**
 * Typed coordinates, as in CAD: "x,y" absolute; "@dx,dy" relative to the last point;
 * "@len<angle" polar from the last point (degrees counter-clockwise from +X).
 */
export function parsePoint(text: string, last: Vec | null): Vec | null {
  const t = text.trim().replace(/\s+/g, '');
  const rel = t.startsWith('@');
  const body = rel ? t.slice(1) : t;
  let m = /^(-?\d*\.?\d+)<(-?\d*\.?\d+)$/.exec(body);
  if (m) {
    const base: Vec = rel && last ? last : [0, 0];
    const L = Number(m[1]), a = (Number(m[2]) * Math.PI) / 180;
    return [base[0] + L * Math.cos(a), base[1] + L * Math.sin(a)];
  }
  m = /^(-?\d*\.?\d+),(-?\d*\.?\d+)$/.exec(body);
  if (m) {
    const x = Number(m[1]), y = Number(m[2]);
    if (rel) return last ? [last[0] + x, last[1] + y] : [x, y];
    return [x, y];
  }
  return null;
}
