/** Doors, windows and openings on walls: finding the wall under the cursor, fitting an opening on
 *  it, and the distances to show while placing one. Positions are measured from the wall's node a. */
import type { OpeningKind, Sheet } from './graph';
import { add, dist, mul, project, sub, unit, type Vec } from './geom';
import { wallEnds } from './graph';

export interface OpeningStyle {
  kind: OpeningKind;
  width: number;
  sill: number;
  head: number;
  tag: string;
}

/** Default sizes (m). Windows up to 0.75 m wide are ventilators, as the DXF reader assumes. */
export const STYLES: Record<string, OpeningStyle> = {
  D1: { kind: 'door', width: 0.9, sill: 0, head: 2.1, tag: 'D1' },
  D2: { kind: 'door', width: 0.75, sill: 0, head: 2.1, tag: 'D2' },
  MD: { kind: 'door', width: 1.0, sill: 0, head: 2.1, tag: 'MD' },
  W1: { kind: 'window', width: 1.2, sill: 0.9, head: 2.1, tag: 'W1' },
  W2: { kind: 'window', width: 1.5, sill: 0.9, head: 2.1, tag: 'W2' },
  V1: { kind: 'window', width: 0.6, sill: 1.5, head: 2.1, tag: 'V1' },
  O1: { kind: 'opening', width: 1.0, sill: 0, head: 2.1, tag: 'O1' },
};
export const DEFAULT_STYLE: Record<OpeningKind, string> = { door: 'D1', window: 'W1', opening: 'O1' };

/** Clear distance kept between an opening and the wall's end (m). */
export const END_CLEAR = 0.1;

export interface WallHit {
  wall: string;
  /** distance along the wall from node a */
  d: number;
  /** signed distance from the centre-line, + on the left of a→b */
  off: number;
  point: Vec;
  length: number;
}

/** The wall whose body (or a margin around it) is under p. */
export function wallAt(s: Sheet, p: Vec, margin = 0.1): WallHit | null {
  let best: WallHit | null = null, bd = Infinity;
  for (const [id, w] of Object.entries(s.walls)) {
    const [a, b] = wallEnds(s, id);
    const pr = project(p, a, b);
    if (pr.dist > w.t / 2 + margin || pr.dist >= bd) continue;
    bd = pr.dist;
    best = { wall: id, d: pr.d, off: pr.off, point: pr.point, length: dist(a, b) };
  }
  return best;
}

export const openingsOn = (s: Sheet, wid: string) =>
  Object.entries(s.openings).filter(([, o]) => o.wall === wid).sort((x, y) => x[1].start - y[1].start);

/** Fit an opening of `width` centred at `d` on the wall, clear of its ends and of other openings
 *  (moved along the wall if it has to be). Null if there is no room for it. */
export function fitOpening(s: Sheet, wid: string, d: number, width: number, ignore?: string): { start: number; end: number } | null {
  const L = dist(...wallEnds(s, wid));
  if (width > L - 2 * END_CLEAR + 1e-9) return null;
  // free intervals along the wall
  const taken = openingsOn(s, wid).filter(([k]) => k !== ignore).map(([, o]) => [o.start, o.end] as [number, number]);
  const free: [number, number][] = [];
  let at = END_CLEAR;
  for (const [a, b] of taken) {
    if (a - at >= width - 1e-9) free.push([at, a]);
    at = Math.max(at, b);
  }
  if (L - END_CLEAR - at >= width - 1e-9) free.push([at, L - END_CLEAR]);
  let best: { start: number; end: number } | null = null, bd = Infinity;
  for (const [a, b] of free) {
    const start = Math.min(Math.max(d - width / 2, a), b - width);
    const miss = Math.abs(start + width / 2 - d);
    if (miss < bd) { bd = miss; best = { start: round(start), end: round(start + width) }; }
  }
  return best;
}

const round = (v: number) => Math.round(v * 1000) / 1000;

/** Distances to show while placing: from the opening's jambs to the nearest jamb or wall end on
 *  each side. */
export function jambGaps(s: Sheet, wid: string, start: number, end: number, ignore?: string): { before: number; after: number } {
  const L = dist(...wallEnds(s, wid));
  let before = start, after = L - end;
  for (const [k, o] of openingsOn(s, wid)) {
    if (k === ignore) continue;
    if (o.end <= start + 1e-9) before = Math.min(before, start - o.end);
    if (o.start >= end - 1e-9) after = Math.min(after, o.start - end);
  }
  return { before: round(before), after: round(after) };
}

/** The opening's two jamb points on the centre-line. */
export function openingPoints(s: Sheet, oid: string): [Vec, Vec] {
  const o = s.openings[oid];
  const [a, b] = wallEnds(s, o.wall);
  const u = unit(sub(b, a));
  return [add(a, mul(u, o.start)), add(a, mul(u, o.end))];
}
