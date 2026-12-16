/** Plane geometry for the plan kernel. Points are [x, y] in metres. */

export type Vec = [number, number];

/** Two points closer than this are the same point (m). */
export const EPS = 1e-6;
/** Drawing tolerance: ends this close join, points this close to a line lie on it (m). */
export const TOL = 0.005;

export const add = (a: Vec, b: Vec): Vec => [a[0] + b[0], a[1] + b[1]];
export const sub = (a: Vec, b: Vec): Vec => [a[0] - b[0], a[1] - b[1]];
export const mul = (a: Vec, k: number): Vec => [a[0] * k, a[1] * k];
export const dot = (a: Vec, b: Vec): number => a[0] * b[0] + a[1] * b[1];
export const cross = (a: Vec, b: Vec): number => a[0] * b[1] - a[1] * b[0];
export const len = (a: Vec): number => Math.hypot(a[0], a[1]);
export const dist = (a: Vec, b: Vec): number => Math.hypot(a[0] - b[0], a[1] - b[1]);
/** Left normal (90° counter-clockwise). */
export const perp = (a: Vec): Vec => [-a[1], a[0]];
export const lerp = (a: Vec, b: Vec, t: number): Vec => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
export const same = (a: Vec, b: Vec, tol = EPS): boolean => dist(a, b) <= tol;

export function unit(a: Vec): Vec {
  const l = len(a);
  return l < EPS ? [0, 0] : [a[0] / l, a[1] / l];
}

export function rotate(p: Vec, centre: Vec, angle: number): Vec {
  const c = Math.cos(angle), s = Math.sin(angle);
  const dx = p[0] - centre[0], dy = p[1] - centre[1];
  return [centre[0] + dx * c - dy * s, centre[1] + dx * s + dy * c];
}

/** Mirror p in the line through a and b. */
export function mirror(p: Vec, a: Vec, b: Vec): Vec {
  const u = unit(sub(b, a));
  const q = sub(p, a);
  const along = mul(u, dot(q, u));
  return add(a, sub(mul(along, 2), q));
}

/** Round to 0.1 mm so editing does not accumulate float noise (3.9 stays 3.9, not 3.9000000000000004). */
export const snapNum = (v: number, step = 1e-4): number => {
  const inv = Math.round(1 / step);
  return Math.round(v * inv) / inv + 0;   // + 0 turns -0 into 0
};
export const snapVec = (p: Vec, step = 1e-4): Vec => [snapNum(p[0], step), snapNum(p[1], step)];

export interface Projection {
  /** parameter along a→b, clamped to 0..1 */
  t: number;
  /** distance along a→b from a, clamped */
  d: number;
  point: Vec;
  /** distance from p to the clamped point */
  dist: number;
  /** signed perpendicular offset of p, positive on the left of a→b */
  off: number;
}

export function project(p: Vec, a: Vec, b: Vec): Projection {
  const ab = sub(b, a);
  const L2 = dot(ab, ab);
  const L = Math.sqrt(L2);
  const raw = L2 < EPS * EPS ? 0 : dot(sub(p, a), ab) / L2;
  const t = Math.min(1, Math.max(0, raw));
  const point = lerp(a, b, t);
  const off = L < EPS ? 0 : cross(ab, sub(p, a)) / L;
  return { t, d: t * L, point, dist: dist(p, point), off };
}

/** Intersection of segments ab and cd: parameters t (on ab) and u (on cd), both in 0..1. Null if
 *  they do not meet or are parallel. */
export function segIntersect(a: Vec, b: Vec, c: Vec, d: Vec, tol = EPS): { t: number; u: number; point: Vec } | null {
  const r = sub(b, a), s = sub(d, c);
  const den = cross(r, s);
  if (Math.abs(den) < EPS * Math.max(1, len(r) * len(s))) return null;
  const ca = sub(c, a);
  const t = cross(ca, s) / den;
  const u = cross(ca, r) / den;
  const lr = len(r), ls = len(s);
  const tt = tol / Math.max(lr, EPS), tu = tol / Math.max(ls, EPS);
  if (t < -tt || t > 1 + tt || u < -tu || u > 1 + tu) return null;
  return { t: Math.min(1, Math.max(0, t)), u: Math.min(1, Math.max(0, u)), point: add(a, mul(r, t)) };
}

/** Intersection of the infinite lines p + s·r and q + t·s. Null if parallel. */
export function lineIntersect(p: Vec, r: Vec, q: Vec, s: Vec): Vec | null {
  const den = cross(r, s);
  if (Math.abs(den) < 1e-9 * Math.max(1, len(r) * len(s))) return null;
  const t = cross(sub(q, p), s) / den;
  return add(p, mul(r, t));
}

/** Signed area: positive when the ring runs counter-clockwise. */
export function signedArea(ring: Vec[]): number {
  let s = 0;
  for (let i = 0, n = ring.length; i < n; i++) {
    const a = ring[i], b = ring[(i + 1) % n];
    s += a[0] * b[1] - b[0] * a[1];
  }
  return s / 2;
}

export const area = (ring: Vec[]): number => Math.abs(signedArea(ring));

export function inside(p: Vec, ring: Vec[]): boolean {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

export function centroid(ring: Vec[]): Vec {
  const a = signedArea(ring);
  if (Math.abs(a) < EPS) {
    const n = Math.max(1, ring.length);
    return [ring.reduce((s, p) => s + p[0], 0) / n, ring.reduce((s, p) => s + p[1], 0) / n];
  }
  let cx = 0, cy = 0;
  for (let i = 0, n = ring.length; i < n; i++) {
    const p = ring[i], q = ring[(i + 1) % n];
    const k = p[0] * q[1] - q[0] * p[1];
    cx += (p[0] + q[0]) * k;
    cy += (p[1] + q[1]) * k;
  }
  return [cx / (6 * a), cy / (6 * a)];
}

export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export function bbox(pts: Vec[]): Box {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) {
    if (x < x0) x0 = x;
    if (y < y0) y0 = y;
    if (x > x1) x1 = x;
    if (y > y1) y1 = y;
  }
  return { x0, y0, x1, y1 };
}

export const boxesTouch = (a: Box, b: Box, tol = TOL): boolean =>
  a.x0 <= b.x1 + tol && b.x0 <= a.x1 + tol && a.y0 <= b.y1 + tol && b.y0 <= a.y1 + tol;

/** Angle of a direction in degrees, 0..180 (a wall has no sense of direction). */
export function axisAngle(a: Vec, b: Vec): number {
  const deg = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
  return ((deg % 180) + 180) % 180;
}

/** How far a segment is from the nearest of the X and Y axes, in degrees. */
export function skewDeg(a: Vec, b: Vec): number {
  const t = axisAngle(a, b) % 90;
  return Math.min(t, 90 - t);
}
