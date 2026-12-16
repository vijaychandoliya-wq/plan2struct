/**
 * Wall outlines for drawing: each wall's centre-line widened to its thickness, with the ends cut so
 * walls meet cleanly.
 *
 * - Where walls share a node, each pair of neighbours (in angle order) meets at the crossing of
 *   their facing sides: a mitre at an L, the inside corners of a T or a cross. The node itself is
 *   added to each outline, so the junction is filled without a gap.
 * - Where a wall ends on the middle of another wall (a tee), its end is cut along that wall's face.
 * - A free end is cut square. Very sharp corners are cut square too (mitre limit).
 */
import type { Sheet } from './graph';
import { wallIndex, type WallIndex } from './spatial';
import { EPS, TOL, add, dist, dot, lineIntersect, mul, perp, project, sub, unit, type Vec } from './geom';

/** A mitre point further than this many thicknesses from its node is cut square instead. */
const MITRE_LIMIT = 3;

interface End {
  wall: string;
  /** direction pointing away from the node, along the wall */
  d: Vec;
  /** half thickness */
  h: number;
}

/** Corner points at one end of a wall, on its left and right as seen looking away from the node. */
interface Cut {
  left: Vec[];
  right: Vec[];
  node?: Vec;
}

export interface Outline {
  wall: string;
  /** counter-clockwise polygon */
  poly: Vec[];
  /** the two long sides, for drawing wall lines: [start, end] each */
  sides: [Vec, Vec][];
}

export function wallOutlines(s: Sheet): Map<string, Outline> {
  const ends = new Map<string, End[]>();
  for (const [id, w] of Object.entries(s.walls)) {
    const A = s.nodes[w.a], B = s.nodes[w.b];
    if (!A || !B) continue;
    const a: Vec = [A.x, A.y], b: Vec = [B.x, B.y];
    if (dist(a, b) < EPS) continue;
    const u = unit(sub(b, a));
    for (const [nid, d] of [[w.a, u], [w.b, mul(u, -1)]] as [string, Vec][]) {
      if (!ends.has(nid)) ends.set(nid, []);
      ends.get(nid)!.push({ wall: id, d, h: w.t / 2 });
    }
  }
  const cuts = new Map<string, Cut>();   // `${wall}|${node}`
  const index = wallIndex(s);
  for (const [nid, list] of ends) {
    const n = s.nodes[nid];
    const p: Vec = [n.x, n.y];
    // ends resting on the middle of another wall are cut along its face, however many there are
    const host = hostAt(s, index, nid, p);
    if (host || list.length === 1) {
      for (const e of list) cuts.set(`${e.wall}|${nid}`, (host && teeCut(host, p, e)) || square(p, e));
      continue;
    }
    list.sort((x, y) => Math.atan2(x.d[1], x.d[0]) - Math.atan2(y.d[1], y.d[0]));
    const m = list.length;
    const left: Vec[][] = list.map(() => []), right: Vec[][] = list.map(() => []);
    for (let i = 0; i < m; i++) {
      // wall i, and the next wall counter-clockwise: i's left side meets j's right side
      const j = (i + 1) % m;
      const ei = list[i], ej = list[j];
      const li = add(p, mul(perp(ei.d), ei.h));
      const rj = add(p, mul(perp(ej.d), -ej.h));
      const x = lineIntersect(li, ei.d, rj, ej.d);
      // parallel sides (walls in line) have no crossing: cut both square
      if (x && dist(x, p) <= MITRE_LIMIT * Math.max(ei.h, ej.h) * 2) {
        left[i].push(x);
        right[j].push(x);
      } else {
        left[i].push(li);
        right[j].push(rj);
      }
    }
    list.forEach((e, i) => cuts.set(`${e.wall}|${nid}`, { left: left[i], right: right[i], node: p }));
  }
  const out = new Map<string, Outline>();
  for (const [id, w] of Object.entries(s.walls)) {
    const ca = cuts.get(`${id}|${w.a}`), cb = cuts.get(`${id}|${w.b}`);
    if (!ca || !cb) continue;
    // looking from a along the wall, a's right is the wall's right side; at b it is the left side
    const aR = ca.right[0], aL = ca.left[0], bR = cb.right[0], bL = cb.left[0];
    const poly: Vec[] = [aR, bL];
    if (cb.node) poly.push(cb.node);
    poly.push(bR, aL);
    if (ca.node) poly.push(ca.node);
    out.set(id, { wall: id, poly, sides: [[aR, bL], [aL, bR]] });
  }
  return out;
}

function square(p: Vec, e: End): Cut {
  const n = mul(perp(e.d), e.h);
  return { left: [add(p, n)], right: [sub(p, n)] };
}

interface Host {
  a: Vec;
  u: Vec;
  t: number;
}

/** A wall whose middle (not an end) the node lies on. */
function hostAt(s: Sheet, index: WallIndex, nid: string, p: Vec): Host | null {
  for (const id of index.near(p)) {
    const w = s.walls[id];
    if (w.a === nid || w.b === nid) continue;
    const A = s.nodes[w.a], B = s.nodes[w.b];
    if (!A || !B) continue;
    const a: Vec = [A.x, A.y], b: Vec = [B.x, B.y];
    const pr = project(p, a, b);
    if (pr.dist > TOL || pr.t <= 0 || pr.t >= 1) continue;
    return { a, u: unit(sub(b, a)), t: w.t };
  }
  return null;
}

/** An end that stops on a host wall's centre-line: cut it along the host's face on its side.
 *  Null when the wall runs along the host (no crossing). */
function teeCut(h: Host, p: Vec, e: End): Cut | null {
  const n = perp(h.u);
  const side = dot(e.d, n) > 0 ? 1 : -1;
  if (Math.abs(dot(e.d, n)) < 1e-6) return null;
  const face = add(h.a, mul(n, (side * h.t) / 2));
  const l = add(p, mul(perp(e.d), e.h)), r = sub(p, mul(perp(e.d), e.h));
  const xl = lineIntersect(l, e.d, face, h.u), xr = lineIntersect(r, e.d, face, h.u);
  if (!xl || !xr) return null;
  return { left: [xl], right: [xr] };
}
