/**
 * Rooms from walls: the closed areas the wall centre-lines enclose.
 *
 * The centre-lines are cut where they cross or where one wall ends on another, wall ends that lead
 * nowhere are trimmed off, and each closed cycle is traced with the half-edge rule (turn as far
 * right as possible at every vertex). Counter-clockwise cycles are areas; clockwise ones are the
 * outlines of separate groups of walls, which become holes in the area around them.
 *
 * Room names keep their identity through edits by their seed point: after every edit each name is
 * found in the area that contains its seed.
 */
import type { Sheet } from './graph';
import { EPS, TOL, area, bbox, boxesTouch, dist, inside, lineIntersect, perp, project, segIntersect, signedArea, sub, unit, type Vec } from './geom';

export interface Face {
  /** a key stable while the outline is unchanged */
  key: string;
  /** counter-clockwise, on the wall centre-lines */
  ring: Vec[];
  holes: Vec[][];
  /** walls along each edge of `ring` (ring[i] → ring[i+1]) */
  edgeWalls: string[];
  /** centre-line area less holes, m² */
  area: number;
  /** area inside the wall faces, m² */
  clearArea: number;
  walls: string[];
}

interface Seg {
  wall: string;
  a: Vec;
  b: Vec;
}

const key = (p: Vec): string => `${Math.round(p[0] / TOL)},${Math.round(p[1] / TOL)}`;

/** Centre-line pieces between every crossing and every point where a wall end touches a wall. */
export function planarize(s: Sheet): Seg[] {
  const segs: Seg[] = [];
  for (const [id, w] of Object.entries(s.walls)) {
    const a = s.nodes[w.a], b = s.nodes[w.b];
    if (!a || !b) continue;
    const pa: Vec = [a.x, a.y], pb: Vec = [b.x, b.y];
    if (dist(pa, pb) > EPS) segs.push({ wall: id, a: pa, b: pb });
  }
  const boxes = segs.map((g) => bbox([g.a, g.b]));
  // sort by x so the pair loop can stop early; fine for thousands of walls
  const order = segs.map((_, i) => i).sort((i, j) => boxes[i].x0 - boxes[j].x0);
  const cuts: number[][] = segs.map(() => []);
  for (let oi = 0; oi < order.length; oi++) {
    const i = order[oi];
    for (let oj = oi + 1; oj < order.length; oj++) {
      const j = order[oj];
      if (boxes[j].x0 > boxes[i].x1 + TOL) break;
      if (!boxesTouch(boxes[i], boxes[j])) continue;
      const A = segs[i], B = segs[j];
      const hit = segIntersect(A.a, A.b, B.a, B.b, TOL);
      if (hit) {
        cuts[i].push(hit.t);
        cuts[j].push(hit.u);
        continue;
      }
      // collinear or parallel: an end of one lying on the other still joins them
      for (const [P, Q, ci] of [[B.a, A, i], [B.b, A, i], [A.a, B, j], [A.b, B, j]] as [Vec, Seg, number][]) {
        const pr = project(P, Q.a, Q.b);
        if (pr.dist <= TOL) cuts[ci].push(pr.t);
      }
    }
  }
  const out: Seg[] = [];
  segs.forEach((g, i) => {
    const ts = [0, 1, ...cuts[i]].sort((x, y) => x - y);
    const L = dist(g.a, g.b);
    for (let k = 0; k < ts.length - 1; k++) {
      if ((ts[k + 1] - ts[k]) * L < TOL) continue;
      const p: Vec = [g.a[0] + (g.b[0] - g.a[0]) * ts[k], g.a[1] + (g.b[1] - g.a[1]) * ts[k]];
      const q: Vec = [g.a[0] + (g.b[0] - g.a[0]) * ts[k + 1], g.a[1] + (g.b[1] - g.a[1]) * ts[k + 1]];
      out.push({ wall: g.wall, a: p, b: q });
    }
  });
  return out;
}

interface HalfEdge {
  from: number;
  to: number;
  wall: string;
  angle: number;
  twin: number;
  next: number;
  used: boolean;
}

export function findFaces(s: Sheet): Face[] {
  const segs = planarize(s);
  // vertices, merged within TOL
  const vid = new Map<string, number>();
  const verts: Vec[] = [];
  const vertex = (p: Vec): number => {
    const k = key(p);
    let v = vid.get(k);
    if (v === undefined) { v = verts.length; verts.push(p); vid.set(k, v); }
    return v;
  };
  const edges = new Map<string, { u: number; v: number; wall: string }>();
  for (const g of segs) {
    const u = vertex(g.a), v = vertex(g.b);
    if (u === v) continue;
    const ek = u < v ? `${u}-${v}` : `${v}-${u}`;
    if (!edges.has(ek)) edges.set(ek, { u, v, wall: g.wall });
  }
  // trim ends that lead nowhere, repeatedly
  const adj: Set<string>[] = verts.map(() => new Set());
  for (const [ek, e] of edges) { adj[e.u].add(ek); adj[e.v].add(ek); }
  const stack = verts.map((_, i) => i).filter((i) => adj[i].size === 1);
  while (stack.length) {
    const i = stack.pop()!;
    if (adj[i].size !== 1) continue;
    const ek = [...adj[i]][0];
    const e = edges.get(ek)!;
    edges.delete(ek);
    adj[e.u].delete(ek);
    adj[e.v].delete(ek);
    const o = e.u === i ? e.v : e.u;
    if (adj[o].size === 1) stack.push(o);
  }
  // half-edges, sorted counter-clockwise around each vertex
  const he: HalfEdge[] = [];
  const out: number[][] = verts.map(() => []);
  for (const e of edges.values()) {
    const i = he.length;
    const d1 = sub(verts[e.v], verts[e.u]);
    he.push({ from: e.u, to: e.v, wall: e.wall, angle: Math.atan2(d1[1], d1[0]), twin: i + 1, next: -1, used: false });
    he.push({ from: e.v, to: e.u, wall: e.wall, angle: Math.atan2(-d1[1], -d1[0]), twin: i, next: -1, used: false });
    out[e.u].push(i);
    out[e.v].push(i + 1);
  }
  for (const list of out) list.sort((x, y) => he[x].angle - he[y].angle);
  const pos = new Map<number, number>();
  out.forEach((list) => list.forEach((h, k) => pos.set(h, k)));
  for (let i = 0; i < he.length; i++) {
    // arriving at `to` along i, leave by the edge just clockwise of the way back
    const t = he[i].twin;
    const list = out[he[i].to];
    const k = pos.get(t)!;
    he[i].next = list[(k - 1 + list.length) % list.length];
  }
  const cycles: { ring: Vec[]; walls: string[]; a: number }[] = [];
  for (let i = 0; i < he.length; i++) {
    if (he[i].used) continue;
    const ring: Vec[] = [];
    const walls: string[] = [];
    let h = i, guard = 0;
    while (!he[h].used && guard++ < he.length + 1) {
      he[h].used = true;
      ring.push(verts[he[h].from]);
      walls.push(he[h].wall);
      h = he[h].next;
    }
    if (ring.length >= 3) cycles.push(simplify(ring, walls));
  }
  const faces = cycles.filter((c) => c.a > EPS);
  const outers = cycles.filter((c) => c.a < -EPS);
  const result: Face[] = faces.map((c) => ({
    key: '', ring: c.ring, holes: [], edgeWalls: c.walls, area: c.a, clearArea: 0,
    walls: [...new Set(c.walls)],
  }));
  // a group of walls standing inside an area is a hole in it
  for (const o of outers) {
    const p = o.ring[0];
    let best: Face | null = null;
    for (const f of result) {
      if (f.ring.some((q) => dist(q, p) < TOL)) continue;   // its own enclosing outline
      if (inside(p, f.ring) && (!best || f.area < best.area)) best = f;
    }
    if (best) { best.holes.push([...o.ring].reverse()); best.area -= area(o.ring); }
  }
  for (const f of result) {
    f.clearArea = clearArea(s, f);
    const b = bbox(f.ring);
    f.key = `${b.x0.toFixed(3)},${b.y0.toFixed(3)},${b.x1.toFixed(3)},${b.y1.toFixed(3)},${f.area.toFixed(3)}`;
  }
  return result;
}

/** Drop vertices where the outline runs straight on along the same wall's line. */
function simplify(ring: Vec[], walls: string[]): { ring: Vec[]; walls: string[]; a: number } {
  let r = ring, w = walls;
  for (let changed = true; changed && r.length > 3;) {
    changed = false;
    for (let i = 0; i < r.length; i++) {
      const prev = r[(i - 1 + r.length) % r.length], p = r[i], next = r[(i + 1) % r.length];
      const pr = project(p, prev, next);
      if (pr.dist < 1e-7 && pr.t > 0 && pr.t < 1 && w[(i - 1 + w.length) % w.length] === w[i]) {
        r = r.filter((_, k) => k !== i);
        w = w.filter((_, k) => k !== i);
        changed = true;
        break;
      }
    }
  }
  return { ring: r, walls: w, a: signedArea(r) };
}

/** Area inside the wall faces: each edge moved in by half its wall's thickness. */
export function clearArea(s: Sheet, f: Face): number {
  const n = f.ring.length;
  const half = f.edgeWalls.map((w) => (s.walls[w]?.t ?? 0) / 2);
  const lines = f.ring.map((p, i) => {
    const q = f.ring[(i + 1) % n];
    const d = unit(sub(q, p));
    const nrm = perp(d);   // inward: the ring runs counter-clockwise
    return { p: [p[0] + nrm[0] * half[i], p[1] + nrm[1] * half[i]] as Vec, d };
  });
  const inner: Vec[] = [];
  for (let i = 0; i < n; i++) {
    const A = lines[(i - 1 + n) % n], B = lines[i];
    const x = lineIntersect(A.p, A.d, B.p, B.d);
    if (x) inner.push(x);
    else { inner.push(project(B.p, A.p, [A.p[0] + A.d[0], A.p[1] + A.d[1]]).point); inner.push(B.p); }
  }
  const a = signedArea(inner);
  const perim = f.ring.reduce((sum, p, i) => sum + dist(p, f.ring[(i + 1) % n]) * half[i], 0);
  const fallback = Math.max(0, f.area - perim);
  if (!(a > 0) || a > Math.abs(signedArea(f.ring)) + EPS) return fallback;
  return Math.max(0, a - f.holes.reduce((sum, h) => sum + area(h), 0));
}

export interface RoomFit {
  /** room id -> index into faces, or null when the seed is in no area */
  face: Map<string, number | null>;
  /** face index -> the room ids named in it */
  names: Map<number, string[]>;
}

/** Find each room name's area: the smallest one whose outline holds its seed (and no hole does). */
export function fitRooms(s: Sheet, faces: Face[]): RoomFit {
  const face = new Map<string, number | null>();
  const names = new Map<number, string[]>();
  for (const [id, r] of Object.entries(s.rooms)) {
    let best = -1;
    faces.forEach((f, i) => {
      if (!inside(r.seed, f.ring) || f.holes.some((h) => inside(r.seed, h))) return;
      if (best < 0 || f.area < faces[best].area) best = i;
    });
    face.set(id, best < 0 ? null : best);
    if (best >= 0) names.set(best, [...(names.get(best) ?? []), id]);
  }
  return { face, names };
}
