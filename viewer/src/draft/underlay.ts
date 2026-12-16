/**
 * A drawing under the plan to trace over: a DXF or an architect's IFC (line work in metres, read by
 * the server) or an image (pixels). Either is placed by a transform, model = origin + scale · R(rot) · local, which
 * CALIBRATE (two points and their real distance) and ALIGN (a point and where it belongs) adjust.
 * Underlays are a drawing aid: they are not part of the project document.
 */
import { apiUpload } from './api';
import type { Vec } from './kernel';
import type { PlanGraph } from './model';

export interface Xf {
  origin: Vec;
  scale: number;
  /** degrees, anticlockwise */
  rot: number;
}

export interface DxfData {
  units: string;
  paths: { layer: string; pts: Vec[]; closed: boolean }[];
  texts: { at: Vec; h: number; rot: number; text: string }[];
  layers: Record<string, number>;
  bounds: [Vec, Vec];
  points: number;
  graph: PlanGraph | null;
  graph_info: { walls: number; openings: number; rooms: number; warnings: string[] } | null;
  /** only from an IFC: the storey shown, all the storeys, the turn that squared the model up, and what was not read */
  source?: 'ifc';
  storey?: string;
  storeys?: { name: string; elevation: number; walls: number; openings: number; rooms: number }[];
  rotation?: number;
  ignored?: Record<string, number>;
}

export interface Underlay {
  kind: 'dxf' | 'image';
  name: string;
  xf: Xf;
  /** the placement it arrived with, for UNDERLAY RESET */
  xf0: Xf;
  opacity: number;
  visible: boolean;
  dxf?: DxfData;
  /** the IFC the data came from, kept so that UNDERLAY STOREY can read another storey of it */
  file?: File;
  image?: { url: string; w: number; h: number };
}

export const IDENTITY: Xf = { origin: [0, 0], scale: 1, rot: 0 };

export function toModel(xf: Xf, [u, v]: Vec): Vec {
  const a = (xf.rot * Math.PI) / 180;
  const c = Math.cos(a) * xf.scale, s = Math.sin(a) * xf.scale;
  return [xf.origin[0] + c * u - s * v, xf.origin[1] + s * u + c * v];
}

/** Scale about p1 so that the distance p1–p2 becomes `real`. */
export function calibrate(xf: Xf, p1: Vec, p2: Vec, real: number): Xf {
  const d = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
  if (!(d > 1e-9) || !(real > 0)) throw new Error('pick two different points and give a distance above zero');
  const k = real / d;
  return { ...xf, scale: xf.scale * k, origin: [p1[0] + k * (xf.origin[0] - p1[0]), p1[1] + k * (xf.origin[1] - p1[1])] };
}

export const translate = (xf: Xf, from: Vec, to: Vec): Xf => ({ ...xf, origin: [xf.origin[0] + to[0] - from[0], xf.origin[1] + to[1] - from[1]] });

export function rotateAbout(xf: Xf, base: Vec, deg: number): Xf {
  const a = (deg * Math.PI) / 180;
  const c = Math.cos(a), s = Math.sin(a);
  const dx = xf.origin[0] - base[0], dy = xf.origin[1] - base[1];
  return { ...xf, rot: (((xf.rot + deg) % 360) + 360) % 360, origin: [base[0] + c * dx - s * dy, base[1] + s * dx + c * dy] };
}

/** SVG transform for a group whose children are in local, y-up coordinates (the canvas draws y as -y). */
export const svgTransform = (xf: Xf) => `translate(${xf.origin[0]},${-xf.origin[1]}) rotate(${-xf.rot}) scale(${xf.scale},${-xf.scale})`;

/** Model-space corners of the underlay, to fit the view to it. */
export function underlayBounds(u: Underlay): [Vec, Vec] {
  const [[x0, y0], [x1, y1]] = u.dxf ? u.dxf.bounds : [[0, 0], [u.image!.w, u.image!.h]] as [Vec, Vec];
  const pts = ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]] as Vec[]).map((p) => toModel(u.xf, p));
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  return [[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]];
}

/** The DXF's walls moved onto the underlay's current placement. */
export function placedGraph(u: Underlay): PlanGraph | null {
  const g = u.dxf?.graph;
  if (!g) return null;
  const xf = u.xf, k = xf.scale;
  const P = (p: Vec): [number, number] => toModel(xf, p);
  const map = <T, R>(m: Record<string, T> | undefined, f: (v: T) => R) => Object.fromEntries(Object.entries(m ?? {}).map(([id, v]) => [id, f(v)]));
  return {
    nodes: map(g.nodes, (n) => { const [x, y] = P([n.x, n.y]); return { x, y }; }),
    walls: map(g.walls, (w) => ({ ...w, t: w.t * k })),
    openings: map(g.openings, (o) => ({ ...o, start: o.start * k, end: o.end * k })),
    rooms: map(g.rooms, (r) => ({ ...r, seed: P(r.seed) })),
    zones: map(g.zones, (z) => ({ ...z, poly: z.poly.map(P) })),
    notes: g.notes ?? [],
  };
}

/** Read a picked file into an underlay. DXF and IFC go to the server; images stay in the browser. */
export async function readUnderlay(file: File, storey?: string): Promise<Underlay> {
  const lower = file.name.toLowerCase();
  if (lower.endsWith('.dxf')) {
    const dxf = await apiUpload<DxfData>('/api/underlay/dxf', file);
    return { kind: 'dxf', name: file.name, xf: IDENTITY, xf0: IDENTITY, opacity: 0.55, visible: true, dxf };
  }
  if (lower.endsWith('.ifc')) {
    const dxf = await apiUpload<DxfData>(`/api/underlay/ifc${storey ? `?storey=${encodeURIComponent(storey)}` : ''}`, file);
    return { kind: 'dxf', name: file.name, xf: IDENTITY, xf0: IDENTITY, opacity: 0.55, visible: true, dxf, file };
  }
  if (!/\.(png|jpe?g|webp|gif|bmp)$/.test(lower)) throw new Error(`${file.name}: an underlay is a .dxf, an .ifc or an image (PNG, JPEG, WebP)`);
  const url = URL.createObjectURL(file);
  const size = await new Promise<{ w: number; h: number }>((ok, fail) => {
    const img = new Image();
    img.onload = () => ok({ w: img.naturalWidth, h: img.naturalHeight });
    img.onerror = () => fail(new Error(`${file.name} could not be read as an image`));
    img.src = url;
  }).catch((e) => { URL.revokeObjectURL(url); throw e; });
  // a guess until CALIBRATE: the image 20 m wide, its lower-left corner at the origin
  const xf: Xf = { origin: [0, 0], scale: 20 / size.w, rot: 0 };
  return { kind: 'image', name: file.name, xf, xf0: xf, opacity: 0.5, visible: true, image: { url, ...size } };
}

export function disposeUnderlay(u: Underlay | undefined) {
  if (u?.image) URL.revokeObjectURL(u.image.url);
}
