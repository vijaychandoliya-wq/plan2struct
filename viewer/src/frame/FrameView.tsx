/**
 * The Frame canvas: the structural plan of the structure sheet. Columns are drawn true to shape and
 * size, beams as their width in plan (plinth beams dashed), slab panels with a pattern for their type,
 * and footings with the symbol of their type. Colour by type ties each member to the legend; a type
 * the engine does not design yet carries its badge. Walls show faintly underneath.
 *
 * Pointer input: click or drag a window to select; the running tool gets snapped points. Pan with
 * the middle button or Space + drag, wheel zooms about the cursor.
 */
import {
  useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState,
  type PointerEvent as RPointerEvent, type ReactNode, type Ref,
} from 'react';
import type { Aids, StatusOut } from '../cad/types';
import type { ColumnSpec, FootingSpec, ProjectDoc, SlabSpec } from '../draft/model';
import { usePalette } from '../theme/ThemeContext';
import { CATALOG, badge, type Family } from './catalog';
import type { FrameIssue } from './check';
import {
  MAP_KEYS, bounds, colXY, ends, gridsOf, memberType, onInterior, parts, selCount, type FrameSel, type MapKey, type Vec,
} from './structure';
import type { ColorBy, FrameHandle, FrameTool } from './useFrame';

interface Props {
  doc: ProjectDoc;
  sel: FrameSel;
  setSel: (s: FrameSel) => void;
  tool: FrameTool | null;
  prompt: string;
  onPoint: (p: Vec) => void;
  onEnd: () => void;
  colorBy: ColorBy;
  issues: FrameIssue[];
  archChanged: boolean;
  onRegen: () => void;
  onKeep: () => void;
  busy: string | null;
  aids: Aids;
  active: boolean;
  out: StatusOut;
  fitKey: string;
  onStart: (cmd: string) => void;
  ref?: Ref<FrameHandle>;
}

interface ViewState { cx: number; cy: number; s: number }
type SnapKind = 'column' | 'end' | 'grid' | 'node' | 'corner' | 'on' | 'none';
interface Snap { p: Vec; kind: SnapKind }

const MIN_S = 4;
const MAX_S = 2000;
const APERTURE = 10;
const Y = (y: number) => -y;
const P = (p: Vec) => `${p[0]},${-p[1]}`;
const ring = (pts: Vec[]) => (pts.length ? `M${pts.map(P).join('L')}Z` : '');
const seg = (a: Vec, b: Vec) => `M${P(a)}L${P(b)}`;
const rect = (x0: number, y0: number, x1: number, y1: number): Vec[] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];

/** Distinct hues for colour by type; they read on both the dark and light model space. */
const HUES = ['#4f9dff', '#3fbf7f', '#f2a93b', '#ef6f5e', '#a98bf0', '#2cc4d8', '#e57cc0', '#9bc53d', '#d4b13f', '#7f9cc7', '#c98a5b', '#5fb3a1'];

export function typeColor(key: string, family: Family): string {
  const list = CATALOG.types.filter((t) => t.family === family);
  const i = list.findIndex((t) => t.key === key);
  // offset each family so a column and a beam type rarely share a hue
  const off = { column: 0, beam: 3, slab: 6, footing: 9 }[family];
  return HUES[((i < 0 ? 0 : i) + off) % HUES.length];
}

function gridStep(s: number): number {
  for (const c of [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100]) if (c * s >= 14) return c;
  return 100;
}
function niceScale(s: number): number {
  for (const c of [0.25, 0.5, 1, 2, 5, 10, 20, 50]) if (c * s >= 60) return c;
  return 50;
}

/** The plan size of a footing: fixed sizes when set, else a nominal pad around the column. */
function padSize(f: FootingSpec | undefined, c: ColumnSpec): [number, number] {
  const bx = typeof f?.params?.Bx === 'number' ? f.params.Bx : Math.max(1.2, c.b + 0.9);
  const by = typeof f?.params?.By === 'number' ? f.params.By : Math.max(1.2, c.d + 0.9);
  return [bx, by];
}

function inBox(p: Vec, b: { x0: number; y0: number; x1: number; y1: number }) {
  return p[0] >= b.x0 && p[0] <= b.x1 && p[1] >= b.y0 && p[1] <= b.y1;
}

type Drag =
  | { kind: 'pan'; lx: number; ly: number; id: number }
  | { kind: 'press'; sx: number; sy: number; id: number; at: Vec }
  | { kind: 'box'; id: number; at: Vec };

export function FrameView(props: Props) {
  const { doc, sel, setSel, tool, onPoint, colorBy, issues, aids, active, out, fitKey, ref } = props;
  const pal = usePalette();
  const st = doc.structure ?? null;
  const p = useMemo(() => parts(st), [st]);
  const sheet = doc.sheets[doc.structure_sheet ?? Object.keys(doc.sheets)[0]] ?? {};
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const sizeRef = useRef(size);
  sizeRef.current = size;
  const [view, setView] = useState<ViewState | null>(null);
  const viewRef = useRef(view);
  viewRef.current = view;
  const [cur, setCur] = useState<{ raw: Vec; snap: Snap } | null>(null);
  const cursorRef = useRef<Vec | null>(null);
  const [drag, setDragRaw] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const setDrag = (d: Drag | null) => { dragRef.current = d; setDragRaw(d); };
  const space = useRef(false);
  const userMoved = useRef(false);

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

  const docRef = useRef(doc);
  docRef.current = doc;
  const fitView = useCallback((): ViewState | null => {
    const { w, h } = sizeRef.current;
    if (w < 2 || h < 2) return null;
    const d = docRef.current;
    let b = bounds(d.structure);
    if (!b) {
      const sh = d.sheets[d.structure_sheet ?? Object.keys(d.sheets)[0]];
      const pts = Object.values(sh?.nodes ?? {});
      if (pts.length) b = { x0: Math.min(...pts.map((n) => n.x)), y0: Math.min(...pts.map((n) => n.y)), x1: Math.max(...pts.map((n) => n.x)), y1: Math.max(...pts.map((n) => n.y)) };
    }
    const bb = b ?? { x0: -2, y0: -2, x1: 16, y1: 12 };
    const pad = 3;
    const ew = Math.max(4, bb.x1 - bb.x0) + 2 * pad, eh = Math.max(4, bb.y1 - bb.y0) + 2 * pad;
    const sc = Math.max(MIN_S, Math.min(MAX_S, Math.min(w / ew, h / eh) * 0.94));
    return { cx: (bb.x0 + bb.x1) / 2, cy: (bb.y0 + bb.y1) / 2, s: sc };
  }, []);

  useEffect(() => { userMoved.current = false; }, [fitKey]);
  useEffect(() => {
    if (size.w > 1 && (!viewRef.current || !userMoved.current)) setView(fitView());
  }, [size, fitView, fitKey]);
  // the first structure to arrive fits the view
  const hadSt = useRef(!!st);
  useEffect(() => {
    if (st && !hadSt.current) { userMoved.current = false; setView(fitView()); }
    hadSt.current = !!st;
  }, [st, fitView]);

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
        const wx = v.cx + (mx - w / 2) / v.s, wy = v.cy - (my - h / 2) / v.s;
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
    show: (q: Vec) => { userMoved.current = true; setView((v) => (v ? { cx: q[0], cy: q[1], s: Math.max(v.s, 30) } : v)); },
  }), [fit]);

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

  useEffect(() => {
    if (active && out.scale.current) out.scale.current.textContent = view ? `${(100 / view.s).toFixed(1)} cm/px` : '';
  }, [view, active, out]);

  const s = view?.s ?? 1;
  const px = 1 / s;
  const ap = APERTURE * px;

  /* ---------- snapping and picking ---------- */

  const grids = useMemo(() => gridsOf(st), [st]);
  const snapPts = useMemo(() => {
    const out: { p: Vec; kind: SnapKind }[] = [];
    for (const c of Object.values(p.columns)) out.push({ p: colXY(c), kind: 'column' });
    for (const b of Object.values(p.beams)) for (const e of ends(b)) out.push({ p: e, kind: 'end' });
    for (const sl of Object.values(p.slabs)) for (const q of rect(sl.x0, sl.y0, sl.x1, sl.y1)) out.push({ p: q, kind: 'corner' });
    for (const n of Object.values(sheet.nodes ?? {})) out.push({ p: [n.x, n.y], kind: 'node' });
    for (const [, x] of grids.x) for (const [, y] of grids.y) out.push({ p: [x, y], kind: 'grid' });
    return out;
  }, [p, sheet, grids]);

  const snap = (raw: Vec): Snap => {
    if (!aids.snap) return { p: raw, kind: 'none' };
    let best: Snap = { p: raw, kind: 'none' };
    let bd = ap;
    const rank: Record<SnapKind, number> = { column: 0, end: 1, corner: 2, node: 3, grid: 4, on: 5, none: 9 };
    for (const c of snapPts) {
      const d = Math.hypot(c.p[0] - raw[0], c.p[1] - raw[1]);
      if (d < bd - 1e-9 || (Math.abs(d - bd) < 1e-9 && rank[c.kind] < rank[best.kind])) { bd = d; best = { p: c.p, kind: c.kind }; }
    }
    if (best.kind !== 'none') return best;
    // on a beam line
    for (const b of Object.values(p.beams)) {
      const [a, c] = ends(b);
      const horiz = Math.abs(a[1] - c[1]) < 1e-6;
      const q: Vec = horiz ? [raw[0], a[1]] : [a[0], raw[1]];
      if (Math.hypot(q[0] - raw[0], q[1] - raw[1]) <= ap && onInterior(q, a, c, 0)) return { p: q, kind: 'on' };
    }
    if (aids.grid) {
      const g = gridStep(s) >= 0.5 ? 0.05 : gridStep(s) / 2;
      return { p: [Math.round(raw[0] / g) * g, Math.round(raw[1] / g) * g], kind: 'none' };
    }
    return best;
  };

  /** What a click picks: the smallest thing under the cursor, columns before beams before slabs. */
  const pick = (q: Vec): FrameSel | null => {
    for (const [id, c] of Object.entries(p.columns)) {
      const r = c.shape === 'circle' ? c.b / 2 : 0;
      const hit = r ? Math.hypot(q[0] - c.x, q[1] - c.y) <= r + ap : Math.abs(q[0] - c.x) <= c.b / 2 + ap && Math.abs(q[1] - c.y) <= c.d / 2 + ap;
      if (hit) return { columns: [id] };
    }
    let bestB: string | null = null, bd = Infinity;
    for (const [id, b] of Object.entries(p.beams)) {
      const [a, c] = ends(b);
      const dx = c[0] - a[0], dy = c[1] - a[1];
      const L2 = dx * dx + dy * dy;
      const t = Math.max(0, Math.min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2));
      const d = Math.hypot(q[0] - (a[0] + t * dx), q[1] - (a[1] + t * dy));
      if (d <= b.b / 2 + ap && d < bd) { bd = d; bestB = id; }
    }
    if (bestB) return { beams: [bestB] };
    // footings: near their outline (they sit under the slabs)
    for (const [fid, f] of Object.entries(p.footings)) {
      for (const cid of f.columns) {
        const c = p.columns[cid];
        if (!c) continue;
        const [bx, by] = padSize(f, c);
        const dx = Math.abs(q[0] - c.x) - bx / 2, dy = Math.abs(q[1] - c.y) - by / 2;
        if (Math.abs(dx) <= ap && dy <= ap || Math.abs(dy) <= ap && dx <= ap) return { footings: [fid] };
      }
    }
    let bestS: string | null = null, ba = Infinity;
    for (const [id, sl] of Object.entries(p.slabs)) {
      if (!inBox(q, sl)) continue;
      const a = (sl.x1 - sl.x0) * (sl.y1 - sl.y0);
      if (a < ba) { ba = a; bestS = id; }
    }
    return bestS ? { slabs: [bestS] } : null;
  };

  const boxSelect = (a: Vec, b: Vec, crossing: boolean): FrameSel => {
    const bx = { x0: Math.min(a[0], b[0]), x1: Math.max(a[0], b[0]), y0: Math.min(a[1], b[1]), y1: Math.max(a[1], b[1]) };
    const outSel: FrameSel = {};
    const inside = (pts: Vec[]) => (crossing ? pts.some((q) => inBox(q, bx)) : pts.every((q) => inBox(q, bx)));
    const cols = Object.entries(p.columns).filter(([, c]) => inside([colXY(c)])).map(([k]) => k);
    const beams = Object.entries(p.beams).filter(([, x]) => inside(ends(x))).map(([k]) => k);
    const slabs = Object.entries(p.slabs).filter(([, x]) => inside(rect(x.x0, x.y0, x.x1, x.y1))).map(([k]) => k);
    if (cols.length) outSel.columns = cols;
    if (beams.length) outSel.beams = beams;
    if (slabs.length) outSel.slabs = slabs;
    return outSel;
  };

  const toWorld = (e: { clientX: number; clientY: number }): Vec | null => {
    const svg = svgRef.current, v = viewRef.current;
    if (!svg || !v) return null;
    const r = svg.getBoundingClientRect();
    return [v.cx + (e.clientX - r.left - size.w / 2) / v.s, v.cy - (e.clientY - r.top - size.h / 2) / v.s];
  };

  /** The point a tool gets: snapped, and for beams kept along X or Y from the last point. */
  const toolPoint = (raw: Vec): Snap => {
    const sn = snap(raw);
    if (tool?.id === 'beam' && tool.pts.length) {
      const a = tool.pts[tool.pts.length - 1];
      const q: Vec = Math.abs(sn.p[0] - a[0]) >= Math.abs(sn.p[1] - a[1]) ? [sn.p[0], a[1]] : [a[0], sn.p[1]];
      return { p: q, kind: q[0] === sn.p[0] && q[1] === sn.p[1] ? sn.kind : 'none' };
    }
    return sn;
  };

  const onPointerDown = (e: RPointerEvent<SVGSVGElement>) => {
    const w = toWorld(e);
    if (!w) return;
    if (e.button === 1 || (e.button === 0 && space.current)) {
      e.preventDefault();
      svgRef.current?.setPointerCapture(e.pointerId);
      setDrag({ kind: 'pan', lx: e.clientX, ly: e.clientY, id: e.pointerId });
      return;
    }
    if (e.button === 2 && tool) { e.preventDefault(); props.onEnd(); return; }
    if (e.button !== 0) return;
    setDrag({ kind: 'press', sx: e.clientX, sy: e.clientY, id: e.pointerId, at: w });
  };

  const onPointerMove = (e: RPointerEvent<SVGSVGElement>) => {
    const w = toWorld(e);
    if (!w) return;
    const d = dragRef.current;
    if (d?.kind === 'pan') {
      const dx = e.clientX - d.lx, dy = e.clientY - d.ly;
      setDrag({ ...d, lx: e.clientX, ly: e.clientY });
      userMoved.current = true;
      setView((v) => (v ? { ...v, cx: v.cx - dx / v.s, cy: v.cy + dy / v.s } : v));
      return;
    }
    if (d?.kind === 'press' && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) > 4) {
      svgRef.current?.setPointerCapture(d.id);
      setDrag(tool ? { kind: 'pan', lx: e.clientX, ly: e.clientY, id: d.id } : { kind: 'box', id: d.id, at: d.at });
    }
    const sn = tool ? toolPoint(w) : { p: w, kind: 'none' as SnapKind };
    cursorRef.current = sn.p;
    setCur({ raw: w, snap: sn });
    const el = out.coords.current;
    if (el && active) { el.dataset.live = '1'; el.textContent = `${sn.p[0].toFixed(3)}, ${sn.p[1].toFixed(3)}`; }
  };

  const onPointerUp = (e: RPointerEvent<SVGSVGElement>) => {
    const d = dragRef.current;
    setDrag(null);
    const w = toWorld(e);
    if (!d || !w) return;
    if (d.kind === 'box') {
      const add = boxSelect(d.at, w, w[0] < d.at[0]);
      setSel(e.shiftKey ? merge(sel, add) : add);
      return;
    }
    if (d.kind !== 'press') return;
    if (tool) { onPoint(toolPoint(w).p); return; }
    const hit = pick(w);
    if (e.shiftKey) setSel(hit ? toggle(sel, hit) : sel);
    else setSel(hit ?? {});
  };

  const onLeave = () => {
    setCur(null);
    cursorRef.current = null;
    const el = out.coords.current;
    if (el) delete el.dataset.live;
  };

  /* ---------- static drawing ---------- */

  const isSel = (k: MapKey, id: string) => !!sel[k]?.includes(id);
  const colorOf = (family: Family, m: { type?: string; kind?: string }): string => {
    if (colorBy === 'plain') return family === 'column' ? pal.planColumnStroke : family === 'beam' ? pal.planBeam : family === 'slab' ? pal.slab : pal.planFootingStroke;
    return typeColor(memberType(doc, family, m as never).key, family);
  };
  const showText = s >= 14;

  const wallsLayer = useMemo(() => {
    const nodes = sheet.nodes ?? {};
    let d = '';
    for (const w of Object.values(sheet.walls ?? {})) {
      const a = nodes[w.a], b = nodes[w.b];
      if (!a || !b) continue;
      const L = Math.hypot(b.x - a.x, b.y - a.y);
      if (L < 1e-6) continue;
      const nx = -(b.y - a.y) / L * w.t / 2, ny = (b.x - a.x) / L * w.t / 2;
      d += ring([[a.x + nx, a.y + ny], [b.x + nx, b.y + ny], [b.x - nx, b.y - ny], [a.x - nx, a.y - ny]]);
    }
    return <path d={d} fill={pal.planWall} fillOpacity={0.35} stroke={pal.planWallEdge} strokeOpacity={0.5} strokeWidth={0.5} vectorEffect="non-scaling-stroke" pointerEvents="none" />;
  }, [sheet, pal]);

  const gridLayer = useMemo(() => {
    const b = bounds(st);
    if (!b || (!grids.x.length && !grids.y.length)) return null;
    const ext = 2.2;
    const r = 0.38;
    const items: ReactNode[] = [];
    for (const [n, x] of grids.x) {
      items.push(<path key={`gx${n}`} d={seg([x, b.y0 - ext + r], [x, b.y1 + 0.6])} stroke={pal.planGrid} strokeWidth={1} strokeDasharray="12 3 2 3" vectorEffect="non-scaling-stroke" />);
      items.push(<circle key={`gxc${n}`} cx={x} cy={Y(b.y0 - ext)} r={r} fill={pal.planBubble} stroke={pal.planBubbleStroke} strokeWidth={1} vectorEffect="non-scaling-stroke" />);
      items.push(<text key={`gxt${n}`} x={x} y={Y(b.y0 - ext)} fontSize={0.36} textAnchor="middle" dominantBaseline="central" fill={pal.text}>{n}</text>);
    }
    for (const [n, y] of grids.y) {
      items.push(<path key={`gy${n}`} d={seg([b.x0 - ext + r, y], [b.x1 + 0.6, y])} stroke={pal.planGrid} strokeWidth={1} strokeDasharray="12 3 2 3" vectorEffect="non-scaling-stroke" />);
      items.push(<circle key={`gyc${n}`} cx={b.x0 - ext} cy={Y(y)} r={r} fill={pal.planBubble} stroke={pal.planBubbleStroke} strokeWidth={1} vectorEffect="non-scaling-stroke" />);
      items.push(<text key={`gyt${n}`} x={b.x0 - ext} y={Y(y)} fontSize={0.36} textAnchor="middle" dominantBaseline="central" fill={pal.text}>{n}</text>);
    }
    return <g pointerEvents="none" opacity={0.85}>{items}</g>;
  }, [st, grids, pal]);

  const badgeTag = (key: string, at: Vec, text: string, color: string) => (
    <g key={key} pointerEvents="none">
      <text x={at[0]} y={Y(at[1])} fontSize={9 * px} fontWeight={700} fill={color} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{text}</text>
    </g>
  );
  const shortBadge = (status: string, phase: string) => `${status.toUpperCase()}${phase ? ` ${phase}` : ''}`;

  const slabsLayer = (() => {
    const items: ReactNode[] = [];
    for (const [id, sl] of Object.entries(p.slabs)) {
      const r = memberType(doc, 'slab', sl);
      const col = colorOf('slab', sl);
      const kind = sl.kind ?? 'slab';
      const sel_ = isSel('slabs', id);
      const pts = rect(sl.x0, sl.y0, sl.x1, sl.y1);
      items.push(<path key={id} d={ring(pts)} fill={col} fillOpacity={kind === 'stair' || kind === 'lift' ? 0.06 : 0.14} stroke={sel_ ? pal.planSelect : col} strokeOpacity={sel_ ? 1 : 0.55} strokeWidth={sel_ ? 2 : 1} vectorEffect="non-scaling-stroke" />);
      // the type's pattern
      let pat = '';
      const w = sl.x1 - sl.x0, h = sl.y1 - sl.y0;
      const k = r.key;
      if (kind === 'stair' || kind === 'lift') pat = seg([sl.x0, sl.y0], [sl.x1, sl.y1]) + seg([sl.x0, sl.y1], [sl.x1, sl.y0]);
      else if (kind === 'cantilever') {
        for (let t = 0.3; t < w + h; t += 0.3) {
          const a: Vec = [sl.x0 + Math.min(t, w), sl.y0 + Math.max(0, t - w)];
          const b: Vec = [sl.x0 + Math.max(0, t - h), sl.y0 + Math.min(t, h)];
          pat += seg(a, b);
        }
      } else if (k === 'slab.ribbed' || k === 'slab.hollow_core' || k === 'slab.precast' || k === 'slab.composite_deck') {
        const step = k === 'slab.ribbed' ? 0.6 : 1.2;
        if (w <= h) for (let x = sl.x0 + step; x < sl.x1 - 0.05; x += step) pat += seg([x, sl.y0], [x, sl.y1]);
        else for (let y = sl.y0 + step; y < sl.y1 - 0.05; y += step) pat += seg([sl.x0, y], [sl.x1, y]);
      } else if (k === 'slab.waffle') {
        for (let x = sl.x0 + 0.9; x < sl.x1 - 0.05; x += 0.9) pat += seg([x, sl.y0], [x, sl.y1]);
        for (let y = sl.y0 + 0.9; y < sl.y1 - 0.05; y += 0.9) pat += seg([sl.x0, y], [sl.x1, y]);
      } else if (k === 'slab.flat_slab' || k === 'slab.flat_plate') {
        // drop panels (flat slab) or column strips at the column corners
        const dp = Math.min(w, h) / 3;
        for (const c of Object.values(p.columns)) {
          if (Math.abs(c.x - sl.x0) > 0.02 && Math.abs(c.x - sl.x1) > 0.02) continue;
          if (Math.abs(c.y - sl.y0) > 0.02 && Math.abs(c.y - sl.y1) > 0.02) continue;
          const x0 = Math.max(sl.x0, c.x - dp / 2), x1 = Math.min(sl.x1, c.x + dp / 2), y0 = Math.max(sl.y0, c.y - dp / 2), y1 = Math.min(sl.y1, c.y + dp / 2);
          if (k === 'slab.flat_slab') pat += ring(rect(x0, y0, x1, y1));
        }
        pat += seg([sl.x0 + w / 2, sl.y0], [sl.x0 + w / 2, sl.y1]) + seg([sl.x0, sl.y0 + h / 2], [sl.x1, sl.y0 + h / 2]);
      } else if (k === 'slab.one_way') {
        const c: Vec = [sl.x0 + w / 2, sl.y0 + h / 2];
        const short = w <= h;
        const a: Vec = short ? [sl.x0 + 0.2, c[1]] : [c[0], sl.y0 + 0.2], b: Vec = short ? [sl.x1 - 0.2, c[1]] : [c[0], sl.y1 - 0.2];
        pat += seg(a, b);
      } else if (k === 'slab.two_way') {
        pat += seg([sl.x0 + 0.2, sl.y0 + h / 2], [sl.x1 - 0.2, sl.y0 + h / 2]) + seg([sl.x0 + w / 2, sl.y0 + 0.2], [sl.x0 + w / 2, sl.y1 - 0.2]);
      }
      if (pat) items.push(<path key={`${id}p`} d={pat} fill="none" stroke={col} strokeOpacity={0.6} strokeWidth={1} strokeDasharray={k.startsWith('slab.flat') ? '6 3' : undefined} vectorEffect="non-scaling-stroke" />);
      if (showText) {
        const c: Vec = [sl.x0 + w / 2, sl.y0 + h / 2];
        const tParam = typeof sl.params?.t === 'number' ? ` t${sl.params.t}` : '';
        items.push(
          <text key={`${id}t`} x={c[0]} y={Y(c[1])} fontSize={10 * px} textAnchor="middle" dominantBaseline="central" fill={pal.textMuted} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">
            {id}{tParam}{sl.label && s >= 26 ? ` · ${sl.label}` : ''}
          </text>,
        );
        if (r.info.status !== 'designed') items.push(badgeTag(`${id}b`, [c[0] - 14 * px, c[1] - 12 * px], shortBadge(r.info.status, r.info.phase), pal.warnText));
      }
    }
    return <g pointerEvents="none">{items}</g>;
  })();

  const footingsLayer = (() => {
    const items: ReactNode[] = [];
    const covered = new Set<string>();
    for (const [fid, f] of Object.entries(p.footings)) {
      const cols = f.columns.map((c) => p.columns[c]).filter(Boolean) as ColumnSpec[];
      if (!cols.length) continue;
      f.columns.forEach((c) => covered.add(c));
      const r = memberType(doc, 'footing', f);
      const col = colorOf('footing', f);
      const sel_ = isSel('footings', fid);
      const stroke = sel_ ? pal.planSelect : col;
      const sw = sel_ ? 2 : 1.2;
      const k = r.key;
      let d = '';
      const pads = cols.map((c) => { const [bx, by] = padSize(cols.length === 1 ? f : undefined, c); return { c, x0: c.x - bx / 2, x1: c.x + bx / 2, y0: c.y - by / 2, y1: c.y + by / 2 }; });
      const all = { x0: Math.min(...pads.map((q) => q.x0)), x1: Math.max(...pads.map((q) => q.x1)), y0: Math.min(...pads.map((q) => q.y0)), y1: Math.max(...pads.map((q) => q.y1)) };
      if (k.startsWith('fdn.raft')) {
        d += ring(rect(all.x0, all.y0, all.x1, all.y1));
        if (k === 'fdn.raft.beam_slab') for (const [, x] of grids.x) d += seg([x, all.y0], [x, all.y1]);
      } else if (k === 'fdn.strap' && pads.length >= 2) {
        for (const q of pads) d += ring(rect(q.x0, q.y0, q.x1, q.y1));
        const [a, b] = [pads[0].c, pads[1].c];
        const horiz = Math.abs(a.x - b.x) >= Math.abs(a.y - b.y);
        const half = 0.15;
        const band: Vec[] = horiz ? rect(Math.min(a.x, b.x), a.y - half, Math.max(a.x, b.x), a.y + half) : rect(a.x - half, Math.min(a.y, b.y), a.x + half, Math.max(a.y, b.y));
        d += ring(band);
        const L = horiz ? Math.abs(b.x - a.x) : Math.abs(b.y - a.y);
        for (let t = 0.2; t < L; t += 0.25) {
          d += horiz ? seg([Math.min(a.x, b.x) + t, a.y - half], [Math.min(a.x, b.x) + t + 0.2, a.y + half]) : seg([a.x - half, Math.min(a.y, b.y) + t], [a.x + half, Math.min(a.y, b.y) + t + 0.2]);
        }
      } else if (k === 'fdn.combined.trapezoidal' && pads.length >= 2) {
        const horiz = all.x1 - all.x0 >= all.y1 - all.y0;
        const [lo, hi] = horiz ? [pads.reduce((m, q) => (q.c.x < m.c.x ? q : m)), pads.reduce((m, q) => (q.c.x > m.c.x ? q : m))]
          : [pads.reduce((m, q) => (q.c.y < m.c.y ? q : m)), pads.reduce((m, q) => (q.c.y > m.c.y ? q : m))];
        d += horiz ? ring([[all.x0, lo.y0], [all.x1, hi.y0 + (hi.y1 - hi.y0) * 0.15], [all.x1, hi.y1 - (hi.y1 - hi.y0) * 0.15], [all.x0, lo.y1]])
          : ring([[lo.x0, all.y0], [lo.x1, all.y0], [hi.x1 - (hi.x1 - hi.x0) * 0.15, all.y1], [hi.x0 + (hi.x1 - hi.x0) * 0.15, all.y1]]);
      } else if (cols.length > 1 || k.startsWith('fdn.combined') || k.startsWith('fdn.strip')) {
        d += ring(rect(all.x0, all.y0, all.x1, all.y1));
      } else {
        const q = pads[0];
        d += ring(rect(q.x0, q.y0, q.x1, q.y1));
        const c = q.c;
        const cx0 = c.x - c.b / 2 - 0.08, cx1 = c.x + c.b / 2 + 0.08, cy0 = c.y - c.d / 2 - 0.08, cy1 = c.y + c.d / 2 + 0.08;
        if (k === 'fdn.isolated.sloped') d += seg([q.x0, q.y0], [cx0, cy0]) + seg([q.x1, q.y0], [cx1, cy0]) + seg([q.x1, q.y1], [cx1, cy1]) + seg([q.x0, q.y1], [cx0, cy1]) + ring(rect(cx0, cy0, cx1, cy1));
        if (k === 'fdn.isolated.stepped') { const m = 0.5; d += ring(rect(q.x0 + (cx0 - q.x0) * m, q.y0 + (cy0 - q.y0) * m, q.x1 - (q.x1 - cx1) * m, q.y1 - (q.y1 - cy1) * m)); }
      }
      if (k === 'fdn.pile.cap') {
        const piles: ReactNode[] = [];
        const off = 0.45;
        pads.forEach((q, i) => {
          const centres: Vec[] = cols.length === 1 ? [[q.c.x - off, q.c.y - off], [q.c.x + off, q.c.y - off], [q.c.x + off, q.c.y + off], [q.c.x - off, q.c.y + off]] : [[q.c.x - off, q.c.y], [q.c.x + off, q.c.y]];
          centres.forEach((pc, j) => piles.push(<circle key={`${fid}pile${i}-${j}`} cx={pc[0]} cy={Y(pc[1])} r={0.2} fill="none" stroke={stroke} strokeWidth={1} vectorEffect="non-scaling-stroke" />));
        });
        items.push(<g key={`${fid}piles`}>{piles}</g>);
      }
      items.push(<path key={fid} d={d} fill={sel_ ? pal.planSelect : 'none'} fillOpacity={0.08} stroke={stroke} strokeWidth={sw} strokeDasharray={sel_ ? undefined : '7 3'} vectorEffect="non-scaling-stroke" />);
      if (showText && s >= 22) {
        items.push(<text key={`${fid}t`} x={all.x0 + 3 * px} y={Y(all.y0) - 3 * px} fontSize={9 * px} fill={col} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{fid}</text>);
      }
      if (showText && r.info.status !== 'designed') items.push(badgeTag(`${fid}b`, [all.x0 + 3 * px, all.y1 + 4 * px], shortBadge(r.info.status, r.info.phase), pal.warnText));
    }
    // a column with no footing listed stands on the project's default footing
    for (const [cid, c] of Object.entries(p.columns)) {
      if (covered.has(cid)) continue;
      const [bx, by] = padSize(undefined, c);
      items.push(<path key={`vf${cid}`} d={ring(rect(c.x - bx / 2, c.y - by / 2, c.x + bx / 2, c.y + by / 2))} fill="none" stroke={pal.planFootingStroke} strokeOpacity={0.5} strokeWidth={1} strokeDasharray="2 4" vectorEffect="non-scaling-stroke" />);
    }
    return <g pointerEvents="none">{items}</g>;
  })();

  const beamsLayer = (() => {
    const items: ReactNode[] = [];
    // plinth beams first (below), then floor beams
    const list = Object.entries(p.beams).sort(([, a], [, b]) => ((a.group ?? 'floor') === 'plinth' ? 0 : 1) - ((b.group ?? 'floor') === 'plinth' ? 0 : 1));
    for (const [id, b] of list) {
      const [a, c] = ends(b);
      const L = Math.hypot(c[0] - a[0], c[1] - a[1]);
      if (L < 1e-6) continue;
      const u: Vec = [(c[0] - a[0]) / L, (c[1] - a[1]) / L];
      const role = typeof b.params?.role === 'string' ? b.params.role : b.group === 'plinth' ? 'plinth' : 'floor';
      const wdt = role === 'lintel' ? Math.min(b.b, 0.15) : b.b;
      const n: Vec = [-u[1] * wdt / 2, u[0] * wdt / 2];
      const r = memberType(doc, 'beam', b);
      const col = colorOf('beam', b);
      const sel_ = isSel('beams', id);
      const plinth = (b.group ?? 'floor') === 'plinth';
      const band: Vec[] = [[a[0] + n[0], a[1] + n[1]], [c[0] + n[0], c[1] + n[1]], [c[0] - n[0], c[1] - n[1]], [a[0] - n[0], a[1] - n[1]]];
      items.push(
        <path
          key={id}
          d={ring(band)}
          fill={plinth ? 'none' : col}
          fillOpacity={0.55}
          stroke={sel_ ? pal.planSelect : col}
          strokeWidth={sel_ ? 2.2 : role === 'spandrel' ? 2.2 : 1}
          strokeDasharray={plinth ? '6 3' : undefined}
          vectorEffect="non-scaling-stroke"
        />,
      );
      // end conditions: a circle for pinned, a tick for a free end
      const endMark = (q: Vec, v: string | number | undefined, dir: number, k: string) => {
        if (v === 'pinned') items.push(<circle key={k} cx={q[0] + u[0] * dir * 0.18} cy={Y(q[1] + u[1] * dir * 0.18)} r={0.09} fill={pal.model} stroke={col} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />);
        if (v === 'free') items.push(<path key={k} d={seg([q[0] + n[0] * 2.2, q[1] + n[1] * 2.2], [q[0] - n[0] * 2.2, q[1] - n[1] * 2.2])} stroke={col} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
      };
      endMark(a, b.params?.end_a, 1, `${id}ea`);
      endMark(c, b.params?.end_b, -1, `${id}eb`);
      const mid: Vec = [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2];
      if (showText && s >= 30 && L * s > 60) {
        const horiz = Math.abs(u[0]) > 0.5;
        items.push(
          <text
            key={`${id}t`}
            x={mid[0] + (horiz ? 0 : (wdt / 2 + 4 * px))}
            y={Y(mid[1] + (horiz ? wdt / 2 + 4 * px : 0))}
            fontSize={9 * px}
            textAnchor={horiz ? 'middle' : 'start'}
            fill={pal.textMuted}
            stroke={pal.model}
            strokeWidth={3 * px}
            paintOrder="stroke"
          >
            {id}
          </text>,
        );
      }
      if (showText && r.info.status !== 'designed') items.push(badgeTag(`${id}b`, [mid[0] + 4 * px, mid[1] - 12 * px], shortBadge(r.info.status, r.info.phase), pal.warnText));
    }
    return <g pointerEvents="none">{items}</g>;
  })();

  const columnsLayer = (() => {
    const items: ReactNode[] = [];
    for (const [id, c] of Object.entries(p.columns)) {
      const r = memberType(doc, 'column', c);
      const col = colorOf('column', c);
      const sel_ = isSel('columns', id);
      const stroke = sel_ ? pal.planSelect : pal.planColumnStroke;
      if (c.shape === 'circle') items.push(<circle key={id} cx={c.x} cy={Y(c.y)} r={c.b / 2} fill={col} stroke={stroke} strokeWidth={sel_ ? 2.5 : 1} vectorEffect="non-scaling-stroke" />);
      else items.push(<path key={id} d={ring(rect(c.x - c.b / 2, c.y - c.d / 2, c.x + c.b / 2, c.y + c.d / 2))} fill={col} stroke={stroke} strokeWidth={sel_ ? 2.5 : 1} vectorEffect="non-scaling-stroke" />);
      if (r.info.status !== 'designed') {
        // a planned type is hatched across, so it reads without colour too
        items.push(<path key={`${id}h`} d={seg([c.x - c.b / 2, c.y - c.d / 2], [c.x + c.b / 2, c.y + c.d / 2]) + seg([c.x - c.b / 2, c.y + c.d / 2], [c.x + c.b / 2, c.y - c.d / 2])} stroke={pal.model} strokeWidth={1.2} vectorEffect="non-scaling-stroke" />);
      }
      if (showText) {
        items.push(<text key={`${id}t`} x={c.x + c.b / 2 + 3 * px} y={Y(c.y + c.d / 2) - 2 * px} fontSize={10 * px} fontWeight={600} fill={pal.text} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{id}</text>);
        if (r.info.status !== 'designed') items.push(badgeTag(`${id}b`, [c.x + c.b / 2 + 3 * px, c.y - c.d / 2 - 11 * px], shortBadge(r.info.status, r.info.phase), pal.warnText));
      }
      if (c.locked && s >= 25) {
        // a small padlock at the lower left
        const q: Vec = [c.x - c.b / 2 - 9 * px, c.y - c.d / 2 - 2 * px];
        items.push(
          <g key={`${id}lk`} stroke={pal.textSubtle} fill="none" strokeWidth={1} vectorEffect="non-scaling-stroke">
            <path d={`M${q[0] - 3 * px},${Y(q[1])}h${6 * px}v${-5 * px}h${-6 * px}z`} vectorEffect="non-scaling-stroke" />
            <path d={`M${q[0] - 2 * px},${Y(q[1]) - 5 * px}v${-2 * px}a${2 * px},${2 * px} 0 0 1 ${4 * px},0v${2 * px}`} vectorEffect="non-scaling-stroke" />
          </g>,
        );
      }
    }
    return <g pointerEvents="none">{items}</g>;
  })();

  const issuesLayer = (() => {
    if (!showText) return null;
    const seen = new Set<string>();
    const items: ReactNode[] = [];
    for (const i of issues) {
      if (!i.at) continue;
      const k = `${i.at[0].toFixed(2)},${i.at[1].toFixed(2)}`;
      if (seen.has(k)) continue;
      seen.add(k);
      const fill = i.severity === 'error' ? pal.error : pal.warn;
      const q: Vec = [i.at[0] + 10 * px, i.at[1] + 10 * px];
      items.push(
        <g key={`iss${items.length}`}>
          <title>{i.message}</title>
          <circle cx={q[0]} cy={Y(q[1])} r={7 * px} fill={fill} />
          <text x={q[0]} y={Y(q[1])} fontSize={10 * px} fontWeight={700} textAnchor="middle" dominantBaseline="central" fill={pal.onStatus}>{i.severity === 'error' ? '✗' : '!'}</text>
        </g>,
      );
    }
    return <g>{items}</g>;
  })();

  /* ---------- live: tool previews, box, snap ---------- */

  const live: ReactNode[] = [];
  const cp = cur?.snap.p ?? null;
  if (tool && cp) {
    if (tool.id === 'column') {
      live.push(<path key="gc" d={ring(rect(cp[0] - 0.15, cp[1] - 0.225, cp[0] + 0.15, cp[1] + 0.225))} fill={pal.accentText} fillOpacity={0.3} stroke={pal.accentText} strokeWidth={1} strokeDasharray="4 2" vectorEffect="non-scaling-stroke" />);
    } else if (tool.pts.length) {
      const a = tool.pts[tool.pts.length - 1];
      if (tool.id === 'beam' || tool.id === 'move') {
        live.push(<path key="rb" d={seg(a, cp)} stroke={pal.accentText} strokeWidth={tool.id === 'beam' ? 3 : 1} strokeDasharray={tool.id === 'move' ? '6 3' : undefined} vectorEffect="non-scaling-stroke" />);
        const L = Math.hypot(cp[0] - a[0], cp[1] - a[1]);
        live.push(<text key="rbl" x={cp[0] + 12 * px} y={Y(cp[1]) - 12 * px} fontSize={11 * px} fontWeight={600} fill={pal.accentText} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{L.toFixed(3)} m</text>);
        if (tool.id === 'move') {
          const d: Vec = [cp[0] - a[0], cp[1] - a[1]];
          for (const id of sel.columns ?? []) {
            const c = p.columns[id];
            if (c) live.push(<path key={`mv${id}`} d={ring(rect(c.x + d[0] - c.b / 2, c.y + d[1] - c.d / 2, c.x + d[0] + c.b / 2, c.y + d[1] + c.d / 2))} fill="none" stroke={pal.accentText} strokeDasharray="4 2" strokeWidth={1} vectorEffect="non-scaling-stroke" />);
          }
          for (const id of sel.beams ?? []) {
            const b = p.beams[id];
            if (b) live.push(<path key={`mvb${id}`} d={seg([b.x1 + d[0], b.y1 + d[1]], [b.x2 + d[0], b.y2 + d[1]])} stroke={pal.accentText} strokeDasharray="4 2" strokeWidth={2} vectorEffect="non-scaling-stroke" />);
          }
        }
      } else if (tool.id === 'slab') {
        live.push(<path key="rs" d={ring(rect(Math.min(a[0], cp[0]), Math.min(a[1], cp[1]), Math.max(a[0], cp[0]), Math.max(a[1], cp[1])))} fill={pal.accentText} fillOpacity={0.12} stroke={pal.accentText} strokeDasharray="5 3" strokeWidth={1} vectorEffect="non-scaling-stroke" />);
        live.push(<text key="rsl" x={cp[0] + 12 * px} y={Y(cp[1]) - 12 * px} fontSize={11 * px} fontWeight={600} fill={pal.accentText} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{Math.abs(cp[0] - a[0]).toFixed(2)} × {Math.abs(cp[1] - a[1]).toFixed(2)} m</text>);
      }
    }
    if (cur && cur.snap.kind !== 'none') {
      const [x, y] = cur.snap.p;
      const r = 6 * px;
      const k = cur.snap.kind;
      const glyph = k === 'column' || k === 'end' || k === 'corner' ? `M${x - r},${Y(y) - r}h${2 * r}v${2 * r}h${-2 * r}z`
        : k === 'grid' || k === 'node' ? `M${x - r},${Y(y) - r}L${x + r},${Y(y) + r}M${x + r},${Y(y) - r}L${x - r},${Y(y) + r}`
          : `M${x - r},${Y(y) - r}h${2 * r}L${x - r},${Y(y) + r}h${2 * r}z`;
      live.push(<path key="snap" d={glyph} fill="none" stroke={pal.snap} strokeWidth={2} vectorEffect="non-scaling-stroke" />);
      const tip = { column: 'Column', end: 'Beam end', corner: 'Slab corner', node: 'Wall junction', grid: 'Grid', on: 'On beam', none: '' }[k];
      live.push(<text key="snapt" x={x + 10 * px} y={Y(y) + 18 * px} fontSize={10 * px} fill={pal.snap} stroke={pal.model} strokeWidth={3 * px} paintOrder="stroke">{tip}</text>);
    }
  }
  if (drag?.kind === 'box' && cur) {
    const a = drag.at, b = cur.raw;
    const crossing = b[0] < a[0];
    live.push(<path key="box" d={ring([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]])} fill={crossing ? pal.valid : pal.accent} fillOpacity={0.08} stroke={crossing ? pal.valid : pal.accent} strokeDasharray={crossing ? '6 4' : undefined} strokeWidth={1} vectorEffect="non-scaling-stroke" />);
  }

  const gridPaths = useMemo(() => {
    if (!aids.grid || !view || size.w < 2) return null;
    const step = gridStep(view.s);
    const x0 = view.cx - size.w / 2 / view.s, x1 = view.cx + size.w / 2 / view.s;
    const y0 = view.cy - size.h / 2 / view.s, y1 = view.cy + size.h / 2 / view.s;
    let minor = '', major = '';
    for (let i = Math.ceil(x0 / step); i * step <= x1; i++) (i % 5 === 0 ? (major += `M${i * step},${Y(y0)}V${Y(y1)}`) : (minor += `M${i * step},${Y(y0)}V${Y(y1)}`));
    for (let j = Math.ceil(y0 / step); j * step <= y1; j++) (j % 5 === 0 ? (major += `M${x0},${Y(j * step)}H${x1}`) : (minor += `M${x0},${Y(j * step)}H${x1}`));
    return { minor, major };
  }, [aids.grid, view, size]);

  /* ---------- legend ---------- */

  const legend = useMemo(() => {
    if (colorBy !== 'type' || !st) return [];
    const rows = new Map<string, { family: Family; key: string; n: number }>();
    const add = (family: Family, m: { type?: string; kind?: string }) => {
      const r = memberType(doc, family, m as never);
      const k = `${family}:${r.key}`;
      const row = rows.get(k) ?? { family, key: r.key, n: 0 };
      row.n += 1;
      rows.set(k, row);
    };
    for (const c of Object.values(p.columns)) add('column', c);
    for (const b of Object.values(p.beams)) add('beam', b);
    for (const sl of Object.values(p.slabs)) add('slab', sl as SlabSpec);
    for (const f of Object.values(p.footings)) add('footing', f);
    return [...rows.values()];
  }, [colorBy, st, p, doc]);

  const viewBox = view ? `${view.cx - size.w / 2 / s} ${-view.cy - size.h / 2 / s} ${size.w / s} ${size.h / s}` : '0 0 1 1';
  const errors = issues.filter((i) => i.severity === 'error').length;
  const warns = issues.length - errors;
  const showCross = aids.crosshair && cur && !drag;
  const n = selCount(sel);

  return (
    <div className="plan draft-view frame-view">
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
          onPointerCancel={() => setDrag(null)}
          onPointerLeave={onLeave}
          onMouseDown={(e) => { if (e.button === 1) e.preventDefault(); }}
          onContextMenu={(e) => e.preventDefault()}
          role="img"
          aria-label="Structural plan"
        >
          {gridPaths && (
            <g pointerEvents="none" shapeRendering="crispEdges">
              <path d={gridPaths.minor} stroke={pal.modelGrid} strokeWidth={1} vectorEffect="non-scaling-stroke" />
              <path d={gridPaths.major} stroke={pal.modelGridMajor} strokeWidth={1} vectorEffect="non-scaling-stroke" />
            </g>
          )}
          {wallsLayer}
          {gridLayer}
          {slabsLayer}
          {footingsLayer}
          {beamsLayer}
          {columnsLayer}
          {issuesLayer}
          <g pointerEvents="none">{live}</g>
          {showCross && view && cur && (
            <g pointerEvents="none">
              <path d={`M${view.cx - size.w / s},${Y(cur.snap.p[1])}H${view.cx + size.w / s}M${cur.snap.p[0]},${-view.cy - size.h / s}V${-view.cy + size.h / s}`} stroke={pal.crosshair} strokeOpacity={0.5} strokeWidth={1} vectorEffect="non-scaling-stroke" />
              {!tool && <rect x={cur.raw[0] - 4 * px} y={Y(cur.raw[1]) - 4 * px} width={8 * px} height={8 * px} fill="none" stroke={pal.crosshair} strokeWidth={1} vectorEffect="non-scaling-stroke" />}
            </g>
          )}
        </svg>

        <div className="vp-label">
          <span className="vp-chip dv-mode fv-mode">Structure</span>
          {st && <span className="vp-chip" title="How the structure was made">{st.source === 'auto' ? 'as framed' : st.source === 'auto+edits' ? 'framed, edited' : 'drawn by hand'}</span>}
          {st && (errors > 0
            ? <span className="vp-chip dv-check dv-block" title="Problems to fix before DESIGN">✗ {errors}{warns ? ` · ! ${warns}` : ''}</span>
            : <span className="vp-chip dv-check dv-ok" title="Check model found nothing that stops a design run">✓ Ready to design{warns ? ` · ! ${warns}` : ''}</span>)}
          {props.busy && <span className="vp-chip" aria-live="polite">{props.busy}</span>}
        </div>

        {props.archChanged && (
          <div className="fv-banner" role="status">
            <span>The plan changed since it was framed.</span>
            <button type="button" className="btn btn-small" onClick={props.onRegen} title="Frame again; members you locked are kept (REGEN)">Regenerate</button>
            <button type="button" className="btn btn-small btn-ghost" onClick={props.onKeep} title="Keep the structure as it is">Keep</button>
          </div>
        )}

        {!st && !tool && (
          <div className="dv-empty">
            <p><b>No structure yet.</b> Frame the plan to place columns, beams, slab panels and footings, then edit them and pick their types.</p>
            <div className="dv-empty-btns">
              <button type="button" className="btn" onClick={() => props.onStart('AUTOFRAME')}>Frame the plan (AF)</button>
              <button type="button" className="btn btn-ghost" onClick={() => props.onStart('COLUMN')}>Draw columns (CN)</button>
            </div>
            <p className="muted">Framing runs on the Stambh3D server. Without one, draw with COLUMN, BEAM and SLAB.</p>
          </div>
        )}

        {legend.length > 0 && (
          <div className="fv-legend" aria-label="Colour by type">
            {(['column', 'beam', 'slab', 'footing'] as Family[]).map((fam) => {
              const rows = legend.filter((r) => r.family === fam);
              if (!rows.length) return null;
              return (
                <div key={fam} className="fv-leg-fam">
                  {rows.map((r) => {
                    const info = CATALOG.types.find((t) => t.key === r.key)!;
                    return (
                      <div key={r.key} className="fv-leg-row" title={`${info.summary}${info.codes.length ? ` — ${info.codes.join('; ')}` : ''}`}>
                        <span className="fv-swatch" style={{ background: typeColor(r.key, fam) }} />
                        <span className="fv-leg-label">{info.label}</span>
                        <span className="fv-leg-n">{r.n}</span>
                        {info.status !== 'designed' && <span className="fv-badge">{badge(info)}</span>}
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        )}

        <div className="dv-prompt" aria-live="polite">
          {tool ? props.prompt : n ? `${n} selected: TYPE, SET, SHAPE, ENDS, LOCK, MOVE, ROTATE or ERASE act on it.` : 'Select: click, or drag a window (left to right) or a crossing (right to left). Space + drag pans.'}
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

function merge(a: FrameSel, b: FrameSel): FrameSel {
  const out: FrameSel = { ...a };
  for (const k of MAP_KEYS) {
    const ids = [...new Set([...(a[k] ?? []), ...(b[k] ?? [])])];
    if (ids.length) out[k] = ids;
  }
  return out;
}

function toggle(a: FrameSel, b: FrameSel): FrameSel {
  const out: FrameSel = { ...a };
  for (const k of MAP_KEYS) {
    for (const id of b[k] ?? []) {
      const list = out[k] ?? [];
      out[k] = list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
    }
  }
  return out;
}
