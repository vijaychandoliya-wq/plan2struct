/**
 * The draft canvas: draws one sheet of the project (walls, openings, rooms, zones, live check
 * badges) and turns pointer input into tool points and selections. Pan with the middle button,
 * Space + drag, or any drag while a tool runs; the wheel zooms about the cursor.
 */
import {
  useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState,
  type MouseEvent as RMouseEvent, type PointerEvent as RPointerEvent, type ReactNode, type Ref,
} from 'react';
import type { Aids, CanvasHandle, StatusOut } from '../cad/types';
import { usePalette } from '../theme/ThemeContext';
import type { Palette } from '../theme/palette';
import {
  add, bbox, constrain, inside, moveNode, mul, nodeXY, openingPoints, perp, project, segIntersect, snapPoint, sub, unit,
  wallAt, wallEnds, wallOutlines, type Box, type Issue, type Selection, type Sheet, type SheetCheck, type Snap, type SnapKind, type Vec,
} from './kernel';
import { selCount, type DraftStore } from './store';
import { preview as toolPreview, type Hit } from './tools';
import type { DraftTools } from './useTools';
import { svgTransform, underlayBounds, type Underlay } from './underlay';

export interface DraftAids {
  ortho: boolean;
  /** polar tracking step in degrees, 0 = off */
  polar: number;
}

export interface DraftHandle extends CanvasHandle {
  /** the cursor's (snapped) model point, for lengths typed on the command line */
  cursor(): Vec | null;
  /** centre the view on a point */
  show(p: Vec): void;
}

interface Props {
  store: DraftStore;
  tools: DraftTools;
  check: SheetCheck | undefined;
  issues: Issue[];
  aids: Aids;
  daids: DraftAids;
  active: boolean;
  out: StatusOut;
  /** changes when a different document or sheet comes in, to fit the view again */
  fitKey: string;
  onStart: (cmd: string) => void;
  /** the active sheet's drawing to trace over, if any */
  underlay?: Underlay;
  ref?: Ref<DraftHandle>;
}

interface ViewState { cx: number; cy: number; s: number }

const MIN_S = 4;
const MAX_S = 2000;
const APERTURE_PX = 10;
const Y = (y: number) => -y;
const P = (p: Vec) => `${p[0]},${-p[1]}`;
const ring = (pts: Vec[]) => (pts.length ? `M${pts.map(P).join('L')}Z` : '');
const seg = (a: Vec, b: Vec) => `M${P(a)}L${P(b)}`;

/** The rectangle of a wall piece from a to b, t thick. */
function band(a: Vec, b: Vec, t: number): Vec[] {
  const n = mul(perp(unit(sub(b, a))), t / 2);
  return [add(a, n), add(b, n), sub(b, n), sub(a, n)];
}

function gridStep(s: number): number {
  for (const c of [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100]) if (c * s >= 14) return c;
  return 100;
}
function niceScale(s: number): number {
  for (const c of [0.25, 0.5, 1, 2, 5, 10, 20, 50]) if (c * s >= 60) return c;
  return 50;
}

const SNAP_TIP: Partial<Record<SnapKind, string>> = {
  endpoint: 'Endpoint', midpoint: 'Midpoint', intersection: 'Intersection', perpendicular: 'Perpendicular',
  face: 'Wall face', nearest: 'Nearest', grid: 'Grid', ortho: 'Ortho', polar: 'Polar',
};

/* ---------------- hit testing ---------------- */

function hitTest(s: Sheet, check: SheetCheck | undefined, p: Vec, ap: number): Hit {
  const hit: Hit = {};
  let best = Infinity;
  for (const [oid, o] of Object.entries(s.openings)) {
    const w = s.walls[o.wall];
    if (!w) continue;
    const [a, b] = openingPoints(s, oid);
    const pr = project(p, a, b);
    if (pr.dist <= w.t / 2 + ap && pr.dist < best) { best = pr.dist; hit.opening = oid; }
  }
  const wh = wallAt(s, p, ap);
  if (wh) hit.wall = wh;
  if (check) {
    let fa = Infinity;
    check.faces.forEach((f, i) => {
      const ids = check.rooms.names.get(i);
      if (!ids || f.area >= fa || !inside(p, f.ring) || f.holes.some((h) => inside(p, h))) return;
      fa = f.area;
      hit.room = ids[0];
    });
  }
  // a name outside any closed room is picked near its label
  if (!hit.room) {
    for (const [rid, r] of Object.entries(s.rooms)) {
      if (Math.hypot(r.seed[0] - p[0], r.seed[1] - p[1]) <= ap * 3) { hit.room = rid; break; }
    }
  }
  let za = Infinity;
  for (const [zid, z] of Object.entries(s.zones)) {
    const poly = z.poly as Vec[];
    if (!inside(p, poly)) continue;
    const b = bbox(poly);
    const a = (b.x1 - b.x0) * (b.y1 - b.y0);
    if (a < za) { za = a; hit.zone = zid; }
  }
  return hit;
}

/** What a click selects: an opening before its wall, a wall before the room it bounds. */
function hitSel(hit: Hit): Selection | null {
  if (hit.opening) return { openings: [hit.opening] };
  if (hit.wall) return { walls: [hit.wall.wall] };
  if (hit.room) return { rooms: [hit.room] };
  if (hit.zone) return { zones: [hit.zone] };
  return null;
}

function toggleSel(cur: Selection, add: Selection): Selection {
  const out: Selection = { ...cur };
  for (const k of ['walls', 'openings', 'rooms', 'zones', 'nodes'] as const) {
    for (const id of add[k] ?? []) {
      const list = out[k] ?? [];
      out[k] = list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
    }
  }
  return out;
}

const inBox = (p: Vec, b: Box) => p[0] >= b.x0 && p[0] <= b.x1 && p[1] >= b.y0 && p[1] <= b.y1;

function segTouchesBox(a: Vec, c: Vec, b: Box): boolean {
  if (inBox(a, b) || inBox(c, b)) return true;
  const k: Vec[] = [[b.x0, b.y0], [b.x1, b.y0], [b.x1, b.y1], [b.x0, b.y1]];
  for (let i = 0; i < 4; i++) if (segIntersect(a, c, k[i], k[(i + 1) % 4])) return true;
  return false;
}

/** Window selection (drag left to right) takes what is wholly inside; crossing (right to left)
 *  also takes what the box touches. */
function boxSelect(s: Sheet, b: Box, crossing: boolean): Selection {
  const walls: string[] = [], openings: string[] = [], rooms: string[] = [], zones: string[] = [];
  for (const id of Object.keys(s.walls)) {
    const [a, c] = wallEnds(s, id);
    if (crossing ? segTouchesBox(a, c, b) : inBox(a, b) && inBox(c, b)) walls.push(id);
  }
  for (const id of Object.keys(s.openings)) {
    if (!s.walls[s.openings[id].wall]) continue;
    const [a, c] = openingPoints(s, id);
    if (crossing ? segTouchesBox(a, c, b) : inBox(a, b) && inBox(c, b)) openings.push(id);
  }
  for (const [id, r] of Object.entries(s.rooms)) if (inBox(r.seed as Vec, b)) rooms.push(id);
  for (const [id, z] of Object.entries(s.zones)) {
    const poly = z.poly as Vec[];
    if (crossing ? poly.some((p, i) => segTouchesBox(p, poly[(i + 1) % poly.length], b)) : poly.every((p) => inBox(p, b))) zones.push(id);
  }
  return { walls, openings, rooms, zones };
}

/* ---------------- static drawing ---------------- */

function zoneStyle(pal: Palette, kind: string): { fill: string; stroke: string; dash?: string } {
  switch (kind) {
    case 'plot': return { fill: 'none', stroke: pal.planDashStrong, dash: '10 3 2 3' };
    case 'balcony': return { fill: pal.utilLow, stroke: pal.utilLow };
    case 'stair': return { fill: pal.utilMid, stroke: pal.utilMid };
    case 'lift': return { fill: pal.utilHigh, stroke: pal.utilHigh };
    default: return { fill: pal.planHatch, stroke: pal.planDashStrong, dash: '4 3' };
  }
}

function openingSymbols(s: Sheet) {
  let gaps = '', lines = '', dashed = '';
  for (const [oid, o] of Object.entries(s.openings)) {
    const w = s.walls[o.wall];
    if (!w) continue;
    const [A, B] = openingPoints(s, oid);
    const L = Math.hypot(B[0] - A[0], B[1] - A[1]);
    if (L < 1e-6) continue;
    const u = unit(sub(B, A));
    const n = perp(u);
    const h = w.t / 2;
    gaps += ring(band(A, B, w.t * 1.02));
    const fa = add(A, mul(n, h)), fb = add(B, mul(n, h));
    const ga = sub(A, mul(n, h)), gb = sub(B, mul(n, h));
    lines += seg(fa, ga) + seg(fb, gb);   // jambs
    if (o.kind === 'window') {
      lines += seg(fa, fb) + seg(ga, gb) + seg(A, B);
    } else if (o.kind === 'door') {
      // leaf hinged at the near jamb, opening to the left of a→b, with its swing
      const tip = add(fa, mul(n, L));
      lines += seg(fa, tip);
      let arc = `M${P(tip)}`;
      for (let i = 1; i <= 12; i++) {
        const a = (Math.PI / 2) * (1 - i / 12);
        arc += `L${P(add(fa, add(mul(u, L * Math.cos(a)), mul(n, L * Math.sin(a)))))}`;
      }
      dashed += arc;
    } else {
      dashed += seg(fa, fb) + seg(ga, gb);
    }
  }
  return { gaps, lines, dashed };
}

/* ---------------- component ---------------- */

type Drag =
  | { kind: 'pan'; lx: number; ly: number; id: number }
  | { kind: 'press'; sx: number; sy: number; id: number; at: Vec }
  | { kind: 'box'; sx: number; sy: number; id: number; at: Vec }
  | { kind: 'grip'; node: string; id: number; sx: number; sy: number; moved: boolean };

interface Cursor { raw: Vec; snap: Snap; hit: Hit; mx: number; my: number }

export function DraftView({ store, tools, check, issues, aids, daids, active, out, fitKey, onStart, underlay, ref }: Props) {
  const pal = usePalette();
  const sheet = store.sheet;
  const sel = store.sel;
  const tool = tools.tool;
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const sizeRef = useRef(size);
  sizeRef.current = size;
  const [view, setView] = useState<ViewState | null>(null);
  const viewRef = useRef(view);
  viewRef.current = view;
  const [cur, setCur] = useState<Cursor | null>(null);
  const cursorRef = useRef<Vec | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const space = useRef(false);
  const lastMiddle = useRef(0);

  const setDragBoth = (d: Drag | null) => { dragRef.current = d; setDrag(d); };

  /* ---------- sizing, fit, zoom ---------- */

  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const r = el.getBoundingClientRect();
      setSize({ w: Math.max(1, Math.round(r.width)), h: Math.max(1, Math.round(r.height)) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const sheetRef = useRef(sheet);
  sheetRef.current = sheet;
  const underlayRef = useRef(underlay);
  underlayRef.current = underlay;
  const fitView = useCallback((): ViewState | null => {
    const { w, h } = sizeRef.current;
    if (w < 2 || h < 2) return null;
    const s = sheetRef.current;
    const pts: Vec[] = [...Object.values(s.nodes).map((n) => [n.x, n.y] as Vec), ...Object.values(s.zones).flatMap((z) => z.poly as Vec[])];
    const u = underlayRef.current;
    if (u?.visible) pts.push(...underlayBounds(u));
    const b = pts.length ? bbox(pts) : { x0: -2, y0: -2, x1: 16, y1: 12 };
    const pad = 1.5;
    const ew = Math.max(4, b.x1 - b.x0) + 2 * pad, eh = Math.max(4, b.y1 - b.y0) + 2 * pad;
    const sc = Math.max(MIN_S, Math.min(MAX_S, Math.min(w / ew, h / eh) * 0.94));
    return { cx: (b.x0 + b.x1) / 2, cy: (b.y0 + b.y1) / 2, s: sc };
  }, []);

  const userMoved = useRef(false);
  // an underlay that arrives (or is placed) refits the view, unless the user has moved it
  useEffect(() => {
    if (!underlay) return;
    userMoved.current = false;
  }, [underlay?.name, underlay?.xf0]);
  useEffect(() => { userMoved.current = false; }, [fitKey]);
  useEffect(() => {
    if (size.w > 1 && (!viewRef.current || !userMoved.current)) setView(fitView());
  }, [size, fitView, fitKey]);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = svg.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const k = Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0015));
      userMoved.current = true;
      setView((v) => {
        if (!v) return v;
        const { w, h } = sizeRef.current;
        const wx = v.cx + (mx - w / 2) / v.s;
        const wy = v.cy - (my - h / 2) / v.s;
        const s = Math.max(MIN_S, Math.min(MAX_S, v.s * k));
        return { s, cx: wx - (mx - w / 2) / s, cy: wy + (my - h / 2) / s };
      });
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, []);

  const fit = useCallback(() => { userMoved.current = false; setView(fitView()); }, [fitView]);
  useImperativeHandle(ref, () => ({
    zoom: (k: number) => { userMoved.current = true; setView((v) => (v ? { ...v, s: Math.max(MIN_S, Math.min(MAX_S, v.s * k)) } : v)); },
    fit,
    cursor: () => cursorRef.current,
    show: (p: Vec) => { userMoved.current = true; setView((v) => (v ? { cx: p[0], cy: p[1], s: Math.max(v.s, 40) } : v)); },
  }), [fit]);

  // Space held over the drawing pans
  useEffect(() => {
    const editing = (t: EventTarget | null) => {
      const el = t as HTMLElement | null;
      return !!el && (el.isContentEditable || el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT');
    };
    const down = (e: KeyboardEvent) => { if (e.key === ' ' && !editing(e.target) && active) { space.current = true; e.preventDefault(); } };
    const up = (e: KeyboardEvent) => { if (e.key === ' ') space.current = false; };
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); };
  }, [active]);

  // plot scale readout
  useEffect(() => {
    if (!active) return;
    if (out.scale.current) out.scale.current.textContent = view ? `${(1 / view.s * 100).toFixed(1)} cm/px` : '';
  }, [view, active, out]);

  /* ---------- pointer ---------- */

  const s = view?.s ?? 1;
  const px = 1 / s;
  const ap = APERTURE_PX * px;

  const toWorld = (e: { clientX: number; clientY: number }): { p: Vec; mx: number; my: number } | null => {
    const svg = svgRef.current, v = viewRef.current;
    if (!svg || !v) return null;
    const r = svg.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    return { p: [v.cx + (mx - size.w / 2) / v.s, v.cy - (my - size.h / 2) / v.s], mx, my };
  };

  const locate = (raw: Vec, mx: number, my: number, from: Vec | null, snapping: boolean): Cursor => {
    let snap: Snap = { point: raw, kind: 'none' };
    const o = { aperture: ap, from, ortho: daids.ortho, polar: daids.polar, grid: aids.grid ? gridStep(s) : 0 };
    if (snapping && aids.snap) snap = snapPoint(sheet, raw, o);
    else if (snapping) snap = constrain(raw, o) ?? snap;
    const hit = hitTest(sheet, check, snapping && snap.kind !== 'none' ? snap.point : raw, ap);
    return { raw, snap, hit, mx, my };
  };

  const onPointerDown = (e: RPointerEvent<SVGSVGElement>) => {
    const w = toWorld(e);
    if (!w) return;
    if (e.button === 1 || (e.button === 0 && space.current)) {
      e.preventDefault();
      if (e.button === 1) {
        const now = performance.now();
        if (now - lastMiddle.current < 350) fit();
        lastMiddle.current = now;
      }
      svgRef.current?.setPointerCapture(e.pointerId);
      setDragBoth({ kind: 'pan', lx: e.clientX, ly: e.clientY, id: e.pointerId });
      return;
    }
    if (e.button !== 0) return;
    if (!tool && sel.walls?.length) {
      // a grip on a selected wall's end stretches it
      const grips = new Set(sel.walls.flatMap((id) => (sheet.walls[id] ? [sheet.walls[id].a, sheet.walls[id].b] : [])));
      for (const nid of grips) {
        const q = nodeXY(sheet, nid);
        if (Math.hypot(q[0] - w.p[0], q[1] - w.p[1]) <= ap) {
          svgRef.current?.setPointerCapture(e.pointerId);
          setDragBoth({ kind: 'grip', node: nid, id: e.pointerId, sx: e.clientX, sy: e.clientY, moved: false });
          return;
        }
      }
    }
    setDragBoth({ kind: 'press', sx: e.clientX, sy: e.clientY, id: e.pointerId, at: w.p });
  };

  const onPointerMove = (e: RPointerEvent<SVGSVGElement>) => {
    const w = toWorld(e);
    if (!w) return;
    const d = dragRef.current;
    if (d?.kind === 'pan') {
      const dx = e.clientX - d.lx, dy = e.clientY - d.ly;
      setDragBoth({ ...d, lx: e.clientX, ly: e.clientY });
      userMoved.current = true;
      setView((v) => (v ? { ...v, cx: v.cx - dx / v.s, cy: v.cy + dy / v.s } : v));
      return;
    }
    if (d?.kind === 'press' && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) > 4) {
      svgRef.current?.setPointerCapture(d.id);
      if (tool) setDragBoth({ kind: 'pan', lx: e.clientX, ly: e.clientY, id: d.id });
      else setDragBoth({ kind: 'box', sx: d.sx, sy: d.sy, id: d.id, at: d.at });
    }
    if (d?.kind === 'grip' && !d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) > 3) setDragBoth({ ...d, moved: true });
    const snapping = !!tool || d?.kind === 'grip';
    const from = d?.kind === 'grip' ? null : tools.last();
    const c = locate(w.p, w.mx, w.my, from, snapping);
    cursorRef.current = c.snap.point;
    setCur(c);
    const el = out.coords.current;
    if (el && active) {
      el.dataset.live = '1';
      el.textContent = `${c.snap.point[0].toFixed(3)}, ${c.snap.point[1].toFixed(3)}`;
    }
  };

  const onPointerUp = (e: RPointerEvent<SVGSVGElement>) => {
    const d = dragRef.current;
    setDragBoth(null);
    if (!d) return;
    try { svgRef.current?.releasePointerCapture(e.pointerId); } catch { /* not captured */ }
    const w = toWorld(e);
    if (!w) return;
    if (d.kind === 'press') {
      if (tool) {
        const c = locate(w.p, w.mx, w.my, tools.last(), true);
        tools.click(c.snap.point, c.hit);
      } else {
        const pick = hitSel(hitTest(sheet, check, w.p, ap));
        if (e.shiftKey || e.ctrlKey || e.metaKey) { if (pick) store.setSel(toggleSel(sel, pick)); }
        else store.setSel(pick ?? {});
      }
    } else if (d.kind === 'box') {
      const b: Box = { x0: Math.min(d.at[0], w.p[0]), y0: Math.min(d.at[1], w.p[1]), x1: Math.max(d.at[0], w.p[0]), y1: Math.max(d.at[1], w.p[1]) };
      const got = boxSelect(sheet, b, w.p[0] < d.at[0]);
      store.setSel(e.shiftKey ? toggleSel(sel, got) : got);
    } else if (d.kind === 'grip' && d.moved) {
      const c = locate(w.p, w.mx, w.my, null, true);
      store.edit('Stretch', (sh) => moveNode(sh, d.node, c.snap.point));
    }
  };

  const onLeave = () => {
    if (!dragRef.current) setCur(null);
    const el = out.coords.current;
    if (el) delete el.dataset.live;
  };

  const onContext = (e: RMouseEvent) => {
    e.preventDefault();
    if (tool) tools.enter();
  };

  /* ---------- memoised drawing ---------- */

  const underlayPath = useMemo(
    () => underlay?.dxf?.paths.map((p) => `M${p.pts.map((q) => `${q[0]},${q[1]}`).join('L')}${p.closed ? 'Z' : ''}`).join('') ?? '',
    [underlay?.dxf],
  );
  const underlayLayer = useMemo(() => {
    if (!underlay?.visible) return null;
    const { xf, image, dxf } = underlay;
    return (
      <g className="dv-underlay" transform={svgTransform(xf)} opacity={underlay.opacity} pointerEvents="none">
        {image && (
          <image href={image.url} x={0} y={-image.h} width={image.w} height={image.h} transform="scale(1,-1)" preserveAspectRatio="none" />
        )}
        {dxf && <path d={underlayPath} fill="none" stroke={pal.textMuted} strokeWidth={1} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />}
        {dxf?.texts.map((t, i) => (
          <text key={i} transform={`translate(${t.at[0]},${t.at[1]}) scale(1,-1) rotate(${-t.rot})`} fontSize={t.h} fill={pal.textMuted}>{t.text}</text>
        ))}
      </g>
    );
  }, [underlay, underlayPath, pal]);

  const outlines = useMemo(() => wallOutlines(sheet), [sheet]);
  const wallPath = useMemo(() => [...outlines.values()].map((o) => ring(o.poly)).join(''), [outlines]);
  const symbols = useMemo(() => openingSymbols(sheet), [sheet]);

  const gridPaths = useMemo(() => {
    if (!view || !aids.grid || size.w < 2) return null;
    const step = gridStep(view.s);
    const vx0 = view.cx - size.w / 2 / view.s, vx1 = view.cx + size.w / 2 / view.s;
    const vy0 = view.cy - size.h / 2 / view.s, vy1 = view.cy + size.h / 2 / view.s;
    let minor = '', major = '';
    for (let i = Math.ceil(vx0 / step); i * step <= vx1; i++) {
      const sg = `M${i * step},${Y(vy0)}V${Y(vy1)}`;
      if (i % 5 === 0) major += sg; else minor += sg;
    }
    for (let j = Math.ceil(vy0 / step); j * step <= vy1; j++) {
      const sg = `M${vx0},${Y(j * step)}H${vx1}`;
      if (j % 5 === 0) major += sg; else minor += sg;
    }
    return { minor, major };
  }, [view, aids.grid, size]);

  const zonesLayer = useMemo(() => (
    <g className="dv-zones" pointerEvents="none">
      {Object.entries(sheet.zones).map(([id, z]) => {
        const st = zoneStyle(pal, z.kind);
        const poly = z.poly as Vec[];
        const b = bbox(poly);
        return (
          <g key={id}>
            <path d={ring(poly)} fill={st.fill} fillOpacity={0.16} stroke={st.stroke} strokeWidth={1.2} strokeDasharray={st.dash} vectorEffect="non-scaling-stroke" />
            <text x={(b.x0 + b.x1) / 2} y={Y(b.y1) + 13 * px} textAnchor="middle" fontSize={10 * px} fill={st.stroke} opacity={0.9}>{z.kind}</text>
          </g>
        );
      })}
    </g>
  ), [sheet, pal, px]);

  const roomsLayer = useMemo(() => {
    const areaOf = new Map<string, number>();
    if (check) for (const [rid, fi] of check.rooms.face) if (fi !== null) areaOf.set(rid, check.faces[fi].clearArea);
    return (
      <g className="dv-rooms" pointerEvents="none">
        {Object.entries(sheet.rooms).map(([id, r]) => {
          const a = areaOf.get(id);
          return (
            <g key={id}>
              <text x={r.seed[0]} y={Y(r.seed[1])} textAnchor="middle" fontSize={12 * px} fontWeight={600} fill={a === undefined ? pal.warnText : pal.text} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{r.name}</text>
              <text x={r.seed[0]} y={Y(r.seed[1]) + 14 * px} textAnchor="middle" fontSize={10 * px} fill={pal.textMuted} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">
                {a === undefined ? 'not in a closed room' : `${a.toFixed(2)} m²`}
              </text>
            </g>
          );
        })}
      </g>
    );
  }, [sheet, check, pal, px]);

  const wallsLayer = useMemo(() => (
    <g className="dv-walls" pointerEvents="none">
      {/* outline under fill: the fill hides the shared edges, so joins come out clean */}
      <path d={wallPath} fill={pal.text} stroke={pal.text} strokeWidth={2.2} strokeLinejoin="miter" vectorEffect="non-scaling-stroke" />
      <path d={wallPath} fill={pal.planWallEdge} />
      <path d={symbols.gaps} fill={pal.model} />
      <path d={symbols.lines} fill="none" stroke={pal.text} strokeWidth={1} vectorEffect="non-scaling-stroke" />
      <path d={symbols.dashed} fill="none" stroke={pal.textMuted} strokeWidth={1} strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
    </g>
  ), [wallPath, symbols, pal]);

  const badgesLayer = useMemo(() => (
    <g className="dv-issues">
      {issues.filter((i) => i.at).map((i, k) => {
        const at = i.at!;
        const r = (i.severity === 'block' ? 8 : 7) * px;
        return (
          <g key={k} transform={`translate(${at[0]},${Y(at[1])})`}>
            <title>{i.message}</title>
            <circle r={r} fill={i.severity === 'block' ? pal.error : pal.warn} stroke={pal.model} strokeWidth={1.5 * px} />
            <text dy="0.35em" textAnchor="middle" fontSize={10 * px} fontWeight={700} fill={pal.onStatus}>{i.severity === 'block' ? '✗' : '!'}</text>
          </g>
        );
      })}
    </g>
  ), [issues, pal, px]);

  const selLayer = useMemo(() => {
    if (!selCount(sel)) return null;
    const parts: ReactNode[] = [];
    const grips = new Set<string>();
    for (const id of sel.walls ?? []) {
      const o = outlines.get(id);
      const w = sheet.walls[id];
      if (!o || !w) continue;
      parts.push(<path key={`w${id}`} d={ring(o.poly)} fill={pal.accentText} fillOpacity={0.22} stroke={pal.accentText} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
      grips.add(w.a); grips.add(w.b);
    }
    for (const id of sel.openings ?? []) {
      const o = sheet.openings[id];
      const w = o && sheet.walls[o.wall];
      if (!w) continue;
      const [a, b] = openingPoints(sheet, id);
      parts.push(<path key={`o${id}`} d={ring(band(a, b, w.t + 4 * px))} fill="none" stroke={pal.accentText} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
    }
    for (const id of sel.zones ?? []) {
      const z = sheet.zones[id];
      if (z) parts.push(<path key={`z${id}`} d={ring(z.poly as Vec[])} fill={pal.accentText} fillOpacity={0.1} stroke={pal.accentText} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
    }
    for (const id of sel.rooms ?? []) {
      const r = sheet.rooms[id];
      if (!r) continue;
      const fi = check?.rooms.face.get(id);
      if (fi !== undefined && fi !== null && check) {
        parts.push(<path key={`rf${id}`} d={ring(check.faces[fi].ring)} fill={pal.accentText} fillOpacity={0.08} stroke={pal.accentText} strokeWidth={1.5} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />);
      }
      parts.push(<circle key={`r${id}`} cx={r.seed[0]} cy={Y(r.seed[1])} r={4 * px} fill={pal.accentText} />);
    }
    for (const nid of grips) {
      const q = nodeXY(sheet, nid);
      parts.push(<rect key={`g${nid}`} x={q[0] - 4 * px} y={Y(q[1]) - 4 * px} width={8 * px} height={8 * px} fill={pal.accent} stroke={pal.model} strokeWidth={px} />);
    }
    return <g className="dv-sel" pointerEvents="none">{parts}</g>;
  }, [sel, sheet, outlines, check, pal, px]);

  /* ---------- live layer: preview, hover, snap, box ---------- */

  const live: ReactNode[] = [];
  const point = cur?.snap.point ?? null;
  if (cur && !drag && !tool) {
    const h = hitSel(cur.hit);
    const id = h?.walls?.[0];
    if (id && outlines.get(id)) live.push(<path key="hov" d={ring(outlines.get(id)!.poly)} fill="none" stroke={pal.accentText} strokeOpacity={0.6} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />);
    if (h?.openings?.[0]) {
      const o = sheet.openings[h.openings[0]];
      const w = sheet.walls[o.wall];
      const [a, b] = openingPoints(sheet, h.openings[0]);
      live.push(<path key="hovo" d={ring(band(a, b, w.t))} fill="none" stroke={pal.accentText} strokeOpacity={0.6} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />);
    }
  }
  if (tool && point) {
    const pv = toolPreview(tool, point, sheet, cur!.hit);
    const ghost = (k: string, pts: Vec[]) => <path key={k} d={ring(pts)} fill={pal.accentText} fillOpacity={0.18} stroke={pal.accentText} strokeWidth={1} strokeDasharray="5 3" vectorEffect="non-scaling-stroke" />;
    pv.walls?.forEach(([a, b, t], i) => { if (Math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-6) live.push(ghost(`pw${i}`, band(a, b, t))); });
    if (pv.poly) live.push(<path key="pp" d={ring(pv.poly)} fill={pal.accentText} fillOpacity={0.1} stroke={pal.accentText} strokeWidth={1} strokeDasharray="5 3" vectorEffect="non-scaling-stroke" />);
    pv.lines?.forEach(([a, b], i) => live.push(<path key={`pl${i}`} d={seg(a, b)} stroke={pal.snap} strokeWidth={1} strokeDasharray="2 3" vectorEffect="non-scaling-stroke" />));
    if (pv.opening) {
      const w = cur!.hit.wall ? sheet.walls[cur!.hit.wall.wall] : null;
      const t = (w?.t ?? 0.2) + 6 * px;
      live.push(<path key="po" d={ring(band(pv.opening.a, pv.opening.b, t))} fill={pv.opening.ok ? pal.accentText : pal.error} fillOpacity={0.3} stroke={pv.opening.ok ? pal.accentText : pal.error} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />);
    }
    if (pv.picked) {
      for (const id of pv.picked) {
        const o = outlines.get(id);
        if (o) live.push(<path key={`pk${id}`} d={ring(o.poly)} fill={pal.snap} fillOpacity={0.25} stroke={pal.snap} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
      }
    }
    if (pv.xform) {
      const f = pv.xform;
      for (const id of tool.sel.walls ?? []) {
        const w = sheet.walls[id];
        if (!w) continue;
        const [a, b] = wallEnds(sheet, id);
        live.push(ghost(`xw${id}`, band(f(a), f(b), w.t)));
      }
      for (const id of tool.sel.zones ?? []) {
        const z = sheet.zones[id];
        if (z) live.push(<path key={`xz${id}`} d={ring((z.poly as Vec[]).map(f))} fill="none" stroke={pal.accentText} strokeDasharray="5 3" strokeWidth={1} vectorEffect="non-scaling-stroke" />);
      }
      for (const id of tool.sel.rooms ?? []) {
        const r = sheet.rooms[id];
        if (r) { const q = f(r.seed as Vec); live.push(<circle key={`xr${id}`} cx={q[0]} cy={Y(q[1])} r={4 * px} fill={pal.accentText} />); }
      }
    }
    if (pv.label) {
      const at = pv.label.at;
      live.push(
        <text key="lab" x={at[0] + 14 * px} y={Y(at[1]) - 14 * px} fontSize={11 * px} fill={pal.accentText} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke" fontWeight={600}>{pv.label.text}</text>,
      );
    }
  }
  if (drag?.kind === 'grip' && drag.moved && point) {
    const at = point;
    for (const [id, w] of Object.entries(sheet.walls)) {
      if (w.a !== drag.node && w.b !== drag.node) continue;
      const [a, b] = wallEnds(sheet, id);
      live.push(<path key={`gw${id}`} d={ring(band(w.a === drag.node ? at : a, w.b === drag.node ? at : b, w.t))} fill={pal.accentText} fillOpacity={0.18} stroke={pal.accentText} strokeWidth={1} strokeDasharray="5 3" vectorEffect="non-scaling-stroke" />);
    }
  }
  if (drag?.kind === 'box' && cur) {
    const a = drag.at, b = cur.raw;
    const crossing = b[0] < a[0];
    live.push(
      <path
        key="box"
        d={ring([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]])}
        fill={crossing ? pal.valid : pal.accent}
        fillOpacity={0.08}
        stroke={crossing ? pal.valid : pal.accent}
        strokeDasharray={crossing ? '6 4' : undefined}
        strokeWidth={1}
        vectorEffect="non-scaling-stroke"
      />,
    );
  }
  if (cur && (tool || drag?.kind === 'grip') && cur.snap.kind !== 'none') {
    const [x, y] = cur.snap.point;
    const r = 6 * px;
    const k = cur.snap.kind;
    let glyph = '';
    if (k === 'endpoint') glyph = `M${x - r},${Y(y) - r}h${2 * r}v${2 * r}h${-2 * r}z`;
    else if (k === 'midpoint') glyph = `M${x},${Y(y) - r}L${x + r},${Y(y) + r}L${x - r},${Y(y) + r}z`;
    else if (k === 'intersection') glyph = `M${x - r},${Y(y) - r}L${x + r},${Y(y) + r}M${x + r},${Y(y) - r}L${x - r},${Y(y) + r}`;
    else if (k === 'perpendicular') glyph = `M${x - r},${Y(y) + r}h${2 * r}M${x},${Y(y) + r}v${-2 * r}`;
    else if (k === 'face' || k === 'nearest') glyph = `M${x - r},${Y(y) - r}h${2 * r}L${x - r},${Y(y) + r}h${2 * r}z`;
    else if (k === 'grid') glyph = `M${x - r / 2},${Y(y)}h${r}M${x},${Y(y) - r / 2}v${r}`;
    const from = tools.last();
    if ((k === 'ortho' || k === 'polar') && from) {
      const u = unit(sub(cur.snap.point, from));
      const far = add(cur.snap.point, mul(u, 2000 * px));
      live.push(<path key="trk" d={seg(from, far)} stroke={pal.snap} strokeWidth={1} strokeDasharray="1 4" vectorEffect="non-scaling-stroke" />);
    }
    if (glyph) live.push(<path key="snap" d={glyph} fill="none" stroke={pal.snap} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
    const tip = SNAP_TIP[k];
    if (tip) live.push(<text key="snapt" x={x + 10 * px} y={Y(y) + 18 * px} fontSize={10 * px} fill={pal.snap} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{tip}</text>);
  }

  /* ---------- render ---------- */

  const viewBox = view ? `${view.cx - size.w / 2 / s} ${-view.cy - size.h / 2 / s} ${size.w / s} ${size.h / s}` : '0 0 1 1';
  const empty = Object.keys(sheet.walls).length === 0 && Object.keys(sheet.zones).length === 0;
  const blocks = issues.filter((i) => i.severity === 'block').length;
  const warns = issues.length - blocks;
  const showCross = aids.crosshair && cur && !drag;

  return (
    <div className="plan draft-view">
      <div className={`plan-canvas ${showCross ? 'xh-on' : ''} ${drag?.kind === 'pan' ? 'panning' : ''} ${tool ? 'dv-tool' : ''}`} ref={wrapRef}>
        <svg
          ref={svgRef}
          className="plan-svg"
          width={size.w}
          height={size.h}
          viewBox={viewBox}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => setDragBoth(null)}
          onPointerLeave={onLeave}
          onMouseDown={(e) => { if (e.button === 1) e.preventDefault(); }}
          onContextMenu={onContext}
          role="img"
          aria-label={`Draft plan, sheet ${store.sheetName}`}
        >
          {gridPaths && (
            <g pointerEvents="none" shapeRendering="crispEdges">
              <path d={gridPaths.minor} stroke={pal.modelGrid} strokeWidth={1} vectorEffect="non-scaling-stroke" />
              <path d={gridPaths.major} stroke={pal.modelGridMajor} strokeWidth={1} vectorEffect="non-scaling-stroke" />
            </g>
          )}
          {underlayLayer}
          {zonesLayer}
          {wallsLayer}
          {roomsLayer}
          {selLayer}
          {badgesLayer}
          <g pointerEvents="none">{live}</g>
          {showCross && view && (
            <g pointerEvents="none">
              <path
                d={`M${view.cx - size.w / s},${Y(cur.snap.point[1])}H${view.cx + size.w / s}M${cur.snap.point[0]},${-view.cy - size.h / s}V${-view.cy + size.h / s}`}
                stroke={pal.crosshair}
                strokeOpacity={0.5}
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
              />
              {!tool && <rect x={cur.raw[0] - 4 * px} y={Y(cur.raw[1]) - 4 * px} width={8 * px} height={8 * px} fill="none" stroke={pal.crosshair} strokeWidth={1} vectorEffect="non-scaling-stroke" />}
            </g>
          )}
        </svg>

        <div className="vp-label">
          <span className="vp-chip dv-mode">Drawing</span>
          <span className="vp-chip" title="The sheet being drawn">{store.sheetName}</span>
          {blocks > 0 ? (
            <span className="vp-chip dv-check dv-block" title="Blocking problems must be fixed before framing">✗ {blocks} blocking{warns ? ` · ! ${warns}` : ''}</span>
          ) : (
            <span className="vp-chip dv-check dv-ok" title="No blocking problems in the project">✓ Ready to frame{warns ? ` · ! ${warns}` : ''}</span>
          )}
        </div>

        {empty && !tool && underlay?.visible && (
          <div className="dv-empty dv-empty-slim">
            <span>Trace the underlay:</span>
            {underlay.dxf?.graph && <button type="button" className="btn" onClick={() => onStart('IMPORT')}>Import its walls</button>}
            <button type="button" className={underlay.dxf?.graph ? 'btn btn-ghost' : 'btn'} onClick={() => onStart('WALL')}>Wall (W)</button>
            {underlay.image && <button type="button" className="btn btn-ghost" onClick={() => onStart('CALIBRATE')}>Calibrate</button>}
          </div>
        )}
        {empty && !tool && !underlay?.visible && (
          <div className="dv-empty">
            <p><b>This sheet is empty.</b> Draw walls on their centre-lines; rooms are found from closed outlines.</p>
            <div className="dv-empty-btns">
              <button type="button" className="btn" onClick={() => onStart('ROOMRECT')}>Room rectangle (RR)</button>
              <button type="button" className="btn btn-ghost" onClick={() => onStart('WALL')}>Wall (W)</button>
            </div>
            <p className="muted">Click points, or type them: <code>4.2</code> along the cursor, <code>@3,0</code> relative, <code>@4&lt;90</code> polar. Enter or right-click ends.</p>
          </div>
        )}

        <div className="dv-prompt" aria-live="polite">
          {tool ? tools.prompt : 'Select: click, or drag a window (left to right) or a crossing (right to left). Space + drag pans.'}
        </div>

        <svg className="ucs" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true">
          <path d="M12 52H52" stroke={pal.axisX} strokeWidth="2" />
          <path d="M56 52l-8-4v8z" fill={pal.axisX} />
          <path d="M12 52V12" stroke={pal.axisY} strokeWidth="2" />
          <path d="M12 8l-4 8h8z" fill={pal.axisY} />
          <text x="52" y="44" fill={pal.axisX}>X</text>
          <text x="20" y="14" fill={pal.axisY}>Y</text>
        </svg>
        <div className="plan-overlay-br">
          {view && (
            <div className="scalebar" aria-hidden="true">
              <span className="scalebar-bar" style={{ width: niceScale(view.s) * view.s }} />
              <span>{niceScale(view.s)} m</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
