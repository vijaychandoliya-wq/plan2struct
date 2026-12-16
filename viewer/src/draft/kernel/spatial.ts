/** A uniform grid over the walls, so "which walls are near this point" does not scan them all. */
import type { Sheet } from './graph';
import { TOL, type Box, type Vec } from './geom';

export interface WallIndex {
  /** walls whose bounding box comes within r of p (a superset: check the exact distance) */
  near(p: Vec, r?: number): string[];
  inBox(b: Box): string[];
}

export function wallIndex(s: Sheet, cell = 2): WallIndex {
  const cells = new Map<string, string[]>();
  const k = (i: number, j: number) => `${i},${j}`;
  for (const [id, w] of Object.entries(s.walls)) {
    const A = s.nodes[w.a], B = s.nodes[w.b];
    if (!A || !B) continue;
    const pad = w.t / 2 + TOL;
    const i0 = Math.floor((Math.min(A.x, B.x) - pad) / cell), i1 = Math.floor((Math.max(A.x, B.x) + pad) / cell);
    const j0 = Math.floor((Math.min(A.y, B.y) - pad) / cell), j1 = Math.floor((Math.max(A.y, B.y) + pad) / cell);
    for (let i = i0; i <= i1; i++) {
      for (let j = j0; j <= j1; j++) {
        const key = k(i, j);
        const list = cells.get(key);
        if (list) list.push(id);
        else cells.set(key, [id]);
      }
    }
  }
  const inBox = (b: Box): string[] => {
    const out = new Set<string>();
    for (let i = Math.floor(b.x0 / cell); i <= Math.floor(b.x1 / cell); i++) {
      for (let j = Math.floor(b.y0 / cell); j <= Math.floor(b.y1 / cell); j++) for (const id of cells.get(k(i, j)) ?? []) out.add(id);
    }
    return [...out];
  };
  return {
    inBox,
    near: (p, r = TOL) => inBox({ x0: p[0] - r, y0: p[1] - r, x1: p[0] + r, y1: p[1] + r }),
  };
}
