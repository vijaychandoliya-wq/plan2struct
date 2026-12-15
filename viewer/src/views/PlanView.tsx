import { usePalette } from '../theme/ThemeContext';
import {
  useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState,
  type MouseEvent as RMouseEvent, type PointerEvent as RPointerEvent, type ReactNode, type Ref,
} from 'react';
import type { Beam, BeamLevel, Column, ColumnStorey, Footing, Panel, Results, Selection, Slab, Wall } from '../types';
import {
  stateColor,
  beamLevelAt,
  beamColorValue,
  columnStoreyAt,
  fmt,
  fmtInt,
  columnSize,
  footingColumns,
  footingOutlines,
  isCircular,
  strapCorners,
  memberColor,
  reviewState,
  type ColorMode,
  type Index,
  type ReviewState,
} from '../lib';
import { Legend } from '../components/Legend';
import type { Aids, CanvasHandle, Layers, StatusOut } from '../cad/types';

interface Props {
  data: Results;
  idx: Index;
  level: string;
  selection: Selection | null;
  onSelect: (s: Selection | null) => void;
  colorMode: ColorMode;
  setColorMode: (m: ColorMode) => void;
  focus: { x: number; y: number; n: number } | null;
  layers: Layers;
  aids: Aids;
  legendOpen: boolean;
  setLegendOpen: (v: boolean) => void;
  /** the plan tab is in front */
  active: boolean;
  out: StatusOut;
  ref?: Ref<CanvasHandle>;
}

interface ViewState {
  cx: number;
  cy: number;
  /** pixels per metre */
  s: number;
}

const MIN_S = 4;
const MAX_S = 2000;

/** Plan y is up; SVG y is down. Everything is drawn at (x, -y) in metres. */
const Y = (y: number) => -y;

function darken(hex: string, amt: number): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  const f = (v: number) => Math.max(0, Math.min(255, Math.round(v * (1 - amt))));
  const r = f((n >> 16) & 255), g = f((n >> 8) & 255), b = f(n & 255);
  return `#${((r << 16) | (g << 8) | b).toString(16).padStart(6, '0')}`;
}

function wallPaths(walls: Wall[]): { solid: string; windows: string } {
  let solid = '';
  let windows = '';
  for (const w of walls) {
    const dx = w.x2 - w.x1, dy = w.y2 - w.y1;
    const L = Math.hypot(dx, dy);
    if (L < 1e-6) continue;
    const ux = dx / L, uy = dy / L;
    const nx = -uy * (w.t / 2), ny = ux * (w.t / 2);
    const ops = [...(w.openings ?? [])].sort((a, b) => a.start - b.start);
    const spans: [number, number][] = [];
    let at = 0;
    for (const o of ops) {
      const s0 = Math.max(0, Math.min(L, o.start));
      const s1 = Math.max(0, Math.min(L, o.end));
      if (s0 > at) spans.push([at, s0]);
      at = Math.max(at, s1);
      if (o.kind === 'window') {
        const ax = w.x1 + ux * s0, ay = w.y1 + uy * s0, bx = w.x1 + ux * s1, by = w.y1 + uy * s1;
        // window: two thin lines at the wall faces
        windows += `M${ax + nx * 0.5},${Y(ay + ny * 0.5)}L${bx + nx * 0.5},${Y(by + ny * 0.5)}`;
        windows += `M${ax - nx * 0.5},${Y(ay - ny * 0.5)}L${bx - nx * 0.5},${Y(by - ny * 0.5)}`;
      }
    }
    if (at < L) spans.push([at, L]);
    for (const [a, b] of spans) {
      const ax = w.x1 + ux * a, ay = w.y1 + uy * a, bx = w.x1 + ux * b, by = w.y1 + uy * b;
      solid += `M${ax + nx},${Y(ay + ny)}L${bx + nx},${Y(by + ny)}L${bx - nx},${Y(by - ny)}L${ax - nx},${Y(ay - ny)}Z`;
    }
  }
  return { solid, windows };
}

function niceScale(s: number): number {
  const cands = [0.25, 0.5, 1, 2, 5, 10, 20, 50];
  for (const c of cands) if (c * s >= 60) return c;
  return 50;
}

/** Drawing-grid spacing in metres: the finest step that keeps lines at least 14 px apart. */
function gridStep(s: number): number {
  for (const c of [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100]) if (c * s >= 14) return c;
  return 100;
}

/** CSS pixels per metre at 1:1 (96 px per inch). */
const PX_PER_M = 96 / 0.0254;

/** "1:120" style ratio, two significant figures. */
function plotRatio(s: number): string {
  const r = PX_PER_M / s;
  if (r < 1) return `${(1 / r).toPrecision(2)}:1`;
  const p = 10 ** Math.max(0, Math.floor(Math.log10(r)) - 1);
  return `1:${Math.round(r / p) * p}`;
}

interface SnapPoint { x: number; y: number; kind: 'cen' | 'end' | 'int'; label: string }
const SNAP_PX = 12;

interface ColItem { c: Column; st: ColumnStorey; below: boolean; state: ReviewState }
interface BeamItem { b: Beam; bl: BeamLevel; state: ReviewState }

export function PlanView(props: Props) {
  const pal = usePalette();
  const { data, idx, level, selection, onSelect, colorMode, setColorMode, focus, layers, aids, legendOpen, setLegendOpen, active, out, ref } = props;
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const xhRef = useRef<HTMLDivElement>(null);
  const snapRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const sizeRef = useRef(size);
  sizeRef.current = size;
  const [view, setView] = useState<ViewState | null>(null);

  const lv = idx.levelByName.get(level) ?? idx.levels[0];

  /* ---------------- sizing & view ---------------- */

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

  const fitView = useCallback((): ViewState | null => {
    const { w, h } = sizeRef.current;
    if (w < 2 || h < 2) return null;
    const [x0, y0, x1, y1] = idx.extents;
    const pad = 2.2; // m, room for grid bubbles
    const ew = x1 - x0 + 2 * pad, eh = y1 - y0 + 2 * pad;
    const s = Math.max(MIN_S, Math.min(MAX_S, Math.min(w / ew, h / eh) * 0.96));
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, s };
  }, [idx]);

  // Keep the drawing fitted to the canvas until the user pans or zooms.
  const userMoved = useRef(false);
  useEffect(() => {
    if (size.w > 1 && (!view || !userMoved.current)) setView(fitView());
  }, [size, fitView]);

  useEffect(() => {
    if (!focus) return;
    userMoved.current = true;
    setView((v) => (v ? { ...v, cx: focus.x, cy: focus.y, s: Math.max(v.s, 40) } : v));
  }, [focus]);

  // wheel zoom about the cursor (native listener: React's wheel handler is passive)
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

  const zoomBy = (k: number) => {
    userMoved.current = true;
    setView((v) => (v ? { ...v, s: Math.max(MIN_S, Math.min(MAX_S, v.s * k)) } : v));
  };
  const fit = useCallback(() => {
    userMoved.current = false;
    setView(fitView());
  }, [fitView]);

  useImperativeHandle(ref, () => ({ zoom: zoomBy, fit }), [fit]);

  // Plot scale in the status bar, while the plan is in front.
  useEffect(() => {
    if (!active) return;
    if (out.scale.current) out.scale.current.textContent = view ? `≈ ${plotRatio(view.s)}` : '';
    if (out.coords.current && !out.coords.current.dataset.live) out.coords.current.textContent = '—';
  }, [view, active, out]);

  // A new level changes Z: clear the readout until the cursor moves again.
  useEffect(() => {
    const c = out.coords.current;
    if (active && c) {
      delete c.dataset.live;
      c.textContent = '—';
    }
  }, [level, active, out]);

  /* ---------------- pan, click, crosshair & snap ---------------- */

  const drag = useRef<{ sx: number; sy: number; lx: number; ly: number; moved: boolean; id: number } | null>(null);
  const suppressClick = useRef(false);
  const lastMiddle = useRef(0);

  const onPointerDown = (e: RPointerEvent<SVGSVGElement>) => {
    if (e.button === 1) {
      // middle button: pan at once; a double middle-click zooms to extents
      e.preventDefault();
      const now = performance.now();
      if (now - lastMiddle.current < 350) fit();
      lastMiddle.current = now;
      drag.current = { sx: e.clientX, sy: e.clientY, lx: e.clientX, ly: e.clientY, moved: true, id: e.pointerId };
      svgRef.current?.setPointerCapture(e.pointerId);
      wrapRef.current?.classList.add('panning');
      return;
    }
    if (e.button !== 0) return;
    drag.current = { sx: e.clientX, sy: e.clientY, lx: e.clientX, ly: e.clientY, moved: false, id: e.pointerId };
  };

  const hideCursor = () => {
    if (xhRef.current) xhRef.current.style.display = 'none';
    if (snapRef.current) snapRef.current.style.display = 'none';
  };

  const onPointerMove = (e: RPointerEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    const d = drag.current;
    if (view && svg) {
      const r = svg.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      let wx = view.cx + (mx - size.w / 2) / view.s;
      let wy = view.cy - (my - size.h / 2) / view.s;
      const xh = xhRef.current;
      if (xh) {
        xh.style.display = aids.crosshair && !d?.moved ? 'block' : 'none';
        xh.style.setProperty('--mx', `${mx}px`);
        xh.style.setProperty('--my', `${my}px`);
      }
      let hit: SnapPoint | null = null;
      if (aids.snap && !d?.moved) {
        let best = (SNAP_PX / view.s) ** 2;
        for (const p of snaps) {
          const dd = (p.x - wx) ** 2 + (p.y - wy) ** 2;
          if (dd < best) { best = dd; hit = p; }
        }
      }
      const sn = snapRef.current;
      if (sn) {
        if (hit) {
          sn.style.display = 'block';
          sn.dataset.kind = hit.kind;
          sn.style.setProperty('--sx', `${(hit.x - view.cx) * view.s + size.w / 2}px`);
          sn.style.setProperty('--sy', `${(view.cy - hit.y) * view.s + size.h / 2}px`);
          const tip = sn.querySelector('.snap-tip');
          if (tip) tip.textContent = hit.label;
          wx = hit.x; wy = hit.y;
        } else {
          sn.style.display = 'none';
        }
      }
      const c = out.coords.current;
      if (c) {
        c.dataset.live = '1';
        c.textContent = `${wx.toFixed(3)}, ${wy.toFixed(3)}, ${fmt(lv?.z ?? 0, 3)}`;
      }
    }
    if (!d) return;
    if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) > 4) {
      d.moved = true;
      svg?.setPointerCapture(d.id);
      wrapRef.current?.classList.add('panning');
      hideCursor();
    }
    if (d.moved) {
      const dx = e.clientX - d.lx, dy = e.clientY - d.ly;
      d.lx = e.clientX; d.ly = e.clientY;
      userMoved.current = true;
      setView((v) => (v ? { ...v, cx: v.cx - dx / v.s, cy: v.cy + dy / v.s } : v));
    }
  };
  const onPointerUp = (e: RPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    if (d?.moved) {
      suppressClick.current = e.button === 0;
      svgRef.current?.releasePointerCapture(e.pointerId);
    }
    wrapRef.current?.classList.remove('panning');
    drag.current = null;
  };
  const onPointerLeave = () => {
    if (!drag.current) hideCursor();
    const c = out.coords.current;
    if (c) delete c.dataset.live;
  };
  const onClick = (e: RMouseEvent<SVGSVGElement>) => {
    if (suppressClick.current) {
      suppressClick.current = false;
      return;
    }
    const t = (e.target as Element).closest('[data-sel]');
    if (!t) {
      onSelect(null);
      return;
    }
    const [kind, id, lvl] = (t.getAttribute('data-sel') ?? '').split('|');
    if (kind && id) onSelect({ kind: kind as Selection['kind'], id, level: lvl || undefined });
  };

  /* ---------------- level content ---------------- */

  const content = useMemo(() => {
    const sheet = lv?.sheet ? data.drawings?.[lv.sheet] ?? null : null;
    const cols: ColItem[] = [];
    if (lv) {
      for (const c of data.columns) {
        const at = columnStoreyAt(c, lv);
        if (at) cols.push({ c, st: at.storey, below: at.below, state: reviewState(at.storey.status, at.storey.checks) });
      }
    }
    const beams: BeamItem[] = [];
    for (const b of data.beams) {
      const bl = beamLevelAt(b, level);
      if (bl) beams.push({ b, bl, state: reviewState(bl.status, bl.checks) });
    }
    const slabs: Slab[] = idx.slabsByLevel.get(level) ?? [];
    const undesigned: Panel[] = slabs.length
      ? (data.panels ?? []).filter((p) => (p.kind === 'stair' || p.kind === 'lift') && !slabs.some((s) => s.id === p.id))
      : [];
    const footings: Footing[] = lv?.kind === 'foundation' ? data.footings : [];
    const tank = data.project.tank && data.project.tank.level === level ? data.project.tank : null;
    const walls = sheet ? wallPaths(sheet.walls ?? []) : null;
    return { sheet, cols, beams, slabs, undesigned, footings, tank, walls };
  }, [data, idx, level, lv]);

  const grid = data.grids ?? { x: [], y: [] };

  // Object snap: column centres, beam ends, footing centres, then grid intersections.
  const snaps = useMemo(() => {
    const pts: SnapPoint[] = [];
    for (const { c } of content.cols) pts.push({ x: c.x, y: c.y, kind: 'cen', label: `Centre · column ${c.id}` });
    for (const f of content.footings) pts.push({ x: f.x, y: f.y, kind: 'cen', label: `Centre · footing ${f.id}` });
    for (const { b } of content.beams) {
      pts.push({ x: b.x1, y: b.y1, kind: 'end', label: `Endpoint · beam ${b.id}` });
      pts.push({ x: b.x2, y: b.y2, kind: 'end', label: `Endpoint · beam ${b.id}` });
    }
    for (const [gx, x] of grid.x) for (const [gy, y] of grid.y) pts.push({ x, y, kind: 'int', label: `Intersection · grid ${gx}/${gy}` });
    return pts;
  }, [content, grid]);

  /* ---------------- render ---------------- */

  const ready = view && size.w > 1;
  const s = view?.s ?? 1;
  const px = 1 / s;
  // Below ~28 px/m labels of beams, slabs and rooms overlap: show column labels only.
  const sparse = s >= 28;
  const showLabels = layers.labels && sparse;
  const viewBox = view ? `${view.cx - size.w / 2 / s} ${-view.cy - size.h / 2 / s} ${size.w / s} ${size.h / s}` : '0 0 1 1';

  const sel = selection;
  const isSel = (kind: Selection['kind'], id: string, lvl?: string) =>
    !!sel && sel.kind === kind && sel.id === id && (kind !== 'slab' || sel.level === lvl);

  // Drawing grid over the visible window: minor lines, and every fifth as a major line.
  const gridPaths = (() => {
    if (!view || !aids.grid || size.w < 2) return null;
    const step = gridStep(s);
    const vx0 = view.cx - size.w / 2 / s, vx1 = view.cx + size.w / 2 / s;
    const vy0 = view.cy - size.h / 2 / s, vy1 = view.cy + size.h / 2 / s;
    let minor = '', major = '';
    for (let i = Math.ceil(vx0 / step); i * step <= vx1; i++) {
      const seg = `M${i * step},${Y(vy0)}V${Y(vy1)}`;
      if (i % 5 === 0) major += seg; else minor += seg;
    }
    for (let j = Math.ceil(vy0 / step); j * step <= vy1; j++) {
      const seg = `M${vx0},${Y(j * step)}H${vx1}`;
      if (j % 5 === 0) major += seg; else minor += seg;
    }
    return { minor, major };
  })();
  const [ex0, ey0, ex1, ey1] = idx.extents;
  const gx0 = Math.min(ex0, ...grid.x.map((g) => g[1])) - 0.9;
  const gx1 = Math.max(ex1, ...grid.x.map((g) => g[1])) + 0.9;
  const gy0 = Math.min(ey0, ...grid.y.map((g) => g[1])) - 0.9;
  const gy1 = Math.max(ey1, ...grid.y.map((g) => g[1])) + 0.9;
  const bubbleR = 10 * px;

  const markers: ReactNode[] = [];
  const marker = (key: string, x: number, y: number, state: ReviewState) => {
    if (state === 'ok') return;
    const r = (state === 'fail' ? 7 : 6) * px;
    markers.push(
      <g key={key} className={`mk mk-${state}`} pointerEvents="none">
        <circle cx={x} cy={Y(y)} r={r} fill={stateColor(pal, state)} stroke={pal.planHalo} strokeWidth={1.5 * px} />
        <text x={x} y={Y(y)} dy="0.35em" textAnchor="middle" fontSize={10 * px} fill={pal.onStatus} fontWeight={700}>
          {state === 'fail' ? '✗' : '!'}
        </text>
      </g>,
    );
  };

  const plotRect = content.sheet?.rects?.['A-PLOT']?.[0] ?? data.project.plot;

  const colorLabel = colorMode === 'util' ? 'Utilisation' : 'Status';

  return (
    <div className="plan">
      <div className={`plan-canvas ${aids.crosshair ? 'xh-on' : ''}`} ref={wrapRef}>
        <svg
          ref={svgRef}
          className="plan-svg"
          width={size.w}
          height={size.h}
          viewBox={viewBox}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onPointerLeave={onPointerLeave}
          onMouseDown={(e) => { if (e.button === 1) e.preventDefault(); }}
          onClick={onClick}
          role="img"
          aria-label={`Structural plan at ${level}`}
        >
          <defs>
            <pattern id="hatch" patternUnits="userSpaceOnUse" width={0.3} height={0.3} patternTransform="rotate(45)">
              <line x1={0} y1={0} x2={0} y2={0.3} stroke={pal.planLeader} strokeWidth={0.03} />
            </pattern>
          </defs>
          {ready && (
            <>
              {gridPaths && (
                <g className="model-grid" pointerEvents="none" shapeRendering="crispEdges">
                  <path d={gridPaths.minor} stroke={pal.modelGrid} strokeWidth={1 * px} fill="none" />
                  <path d={gridPaths.major} stroke={pal.modelGridMajor} strokeWidth={1 * px} fill="none" />
                </g>
              )}
              {/* plot & architectural rectangles */}
              {plotRect && (
                <rect
                  x={plotRect[0]} y={Y(plotRect[3])} width={plotRect[2] - plotRect[0]} height={plotRect[3] - plotRect[1]}
                  fill="none" stroke={pal.planDash} strokeWidth={1 * px} strokeDasharray={`${8 * px} ${4 * px} ${2 * px} ${4 * px}`}
                />
              )}
              {layers.walls && content.sheet && (
                <g className="arch" pointerEvents="none">
                  {Object.entries(content.sheet.rects ?? {}).filter(([k]) => k !== 'A-PLOT').flatMap(([k, rs]) =>
                    rs.filter((r): r is [number, number, number, number] => !!r).map((r, i) => (
                      <rect key={`${k}${i}`} x={r[0]} y={Y(r[3])} width={r[2] - r[0]} height={r[3] - r[1]}
                        fill="none" stroke={pal.planDashFaint} strokeWidth={1 * px} strokeDasharray={`${3 * px} ${3 * px}`} />
                    )),
                  )}
                  {content.walls && <path d={content.walls.solid} fill={pal.planWall} stroke={pal.planWallEdge} strokeWidth={0.5 * px} />}
                  {content.walls && <path d={content.walls.windows} fill="none" stroke={pal.planWindow} strokeWidth={0.8 * px} />}
                  {showLabels && (content.sheet.labels ?? []).map((l, i) => (
                    <text key={i} x={l.x} y={Y(l.y)} textAnchor="middle" className="arch-label" fontSize={9.5 * px}>{l.text}</text>
                  ))}
                </g>
              )}

              {/* slabs */}
              {layers.slabs && (
                <g className="slabs">
                  {content.undesigned.map((p) => (
                    <g key={`u${p.id}`} pointerEvents="none">
                      <rect x={p.x0} y={Y(p.y1)} width={p.x1 - p.x0} height={p.y1 - p.y0} fill="url(#hatch)" stroke={pal.planHatch} strokeWidth={1 * px} />
                      {showLabels && (
                        <text x={(p.x0 + p.x1) / 2} y={Y((p.y0 + p.y1) / 2) - 11 * px} textAnchor="middle" className="lbl lbl-slab" fontSize={10 * px} strokeWidth={3 * px}>
                          <tspan fontWeight={700}>{p.id}</tspan> {p.kind}
                          <tspan x={(p.x0 + p.x1) / 2} dy="1.2em">not designed</tspan>
                        </text>
                      )}
                    </g>
                  ))}
                  {content.slabs.map((sl) => {
                    const st = reviewState(sl.status, sl.checks);
                    const fill = memberColor(pal, colorMode, st, null);
                    const selected = isSel('slab', sl.id, sl.level);
                    return (
                      <g key={sl.id} data-sel={`slab|${sl.id}|${sl.level}`} className="hit">
                        <title>{`${sl.id} @ ${sl.level}${sl.label ? ` · ${sl.label}` : ''}\n${sl.kind}, D ${fmtInt(sl.D)} mm, ${fmtInt(sl.lx)} × ${fmtInt(sl.ly)}\n${sl.case}\nstatus: ${sl.status}`}</title>
                        <rect
                          x={sl.x0} y={Y(sl.y1)} width={sl.x1 - sl.x0} height={sl.y1 - sl.y0}
                          fill={fill} fillOpacity={colorMode === 'status' || st === 'fail' ? 0.22 : 0.28}
                          stroke={selected ? pal.planSelect : pal.planBeam} strokeWidth={(selected ? 2.5 : 0.8) * px}
                          strokeDasharray={selected ? undefined : `${4 * px} ${3 * px}`}
                        />
                        {showLabels && (
                          <text x={(sl.x0 + sl.x1) / 2} y={Y((sl.y0 + sl.y1) / 2) - 11 * px} textAnchor="middle" className="lbl lbl-slab" fontSize={10 * px} strokeWidth={3 * px}>
                            <tspan fontWeight={700}>{sl.id}</tspan> · {fmtInt(sl.D)}
                          </text>
                        )}
                      </g>
                    );
                  })}
                  {content.tank && (
                    <g pointerEvents="none">
                      <rect
                        x={content.tank.rect[0]} y={Y(content.tank.rect[3])}
                        width={content.tank.rect[2] - content.tank.rect[0]} height={content.tank.rect[3] - content.tank.rect[1]}
                        fill="none" stroke={pal.planDashStrong} strokeWidth={1.2 * px} strokeDasharray={`${6 * px} ${3 * px}`}
                      />
                      <text x={(content.tank.rect[0] + content.tank.rect[2]) / 2} y={Y((content.tank.rect[1] + content.tank.rect[3]) / 2)}
                        textAnchor="middle" className="lbl lbl-slab" fontSize={10 * px} strokeWidth={3 * px}>
                        water tank {fmt(content.tank.load, 1)} kN/m²
                      </text>
                    </g>
                  )}
                </g>
              )}

              {/* grids */}
              {layers.grids && (
                <g className="grids" pointerEvents="none">
                  {grid.x.map(([name, x]) => (
                    <g key={`gx${name}`}>
                      <line x1={x} y1={Y(gy0)} x2={x} y2={Y(gy1)} stroke={pal.planGrid} strokeWidth={0.8 * px} strokeDasharray={`${14 * px} ${3 * px} ${3 * px} ${3 * px}`} />
                      {[gy1 + bubbleR, gy0 - bubbleR].map((yy, i) => (
                        <g key={i}>
                          <circle cx={x} cy={Y(yy)} r={bubbleR} fill={pal.planBubble} stroke={pal.planBubbleStroke} strokeWidth={1 * px} />
                          <text x={x} y={Y(yy)} dy="0.36em" textAnchor="middle" fontSize={10.5 * px} className="grid-label">{name}</text>
                        </g>
                      ))}
                    </g>
                  ))}
                  {grid.y.map(([name, y]) => (
                    <g key={`gy${name}`}>
                      <line x1={gx0} y1={Y(y)} x2={gx1} y2={Y(y)} stroke={pal.planGrid} strokeWidth={0.8 * px} strokeDasharray={`${14 * px} ${3 * px} ${3 * px} ${3 * px}`} />
                      {[gx0 - bubbleR, gx1 + bubbleR].map((xx, i) => (
                        <g key={i}>
                          <circle cx={xx} cy={Y(y)} r={bubbleR} fill={pal.planBubble} stroke={pal.planBubbleStroke} strokeWidth={1 * px} />
                          <text x={xx} y={Y(y)} dy="0.36em" textAnchor="middle" fontSize={10.5 * px} className="grid-label">{name}</text>
                        </g>
                      ))}
                    </g>
                  ))}
                </g>
              )}

              {/* footings */}
              {layers.footings && content.footings.length > 0 && (
                <g className="footings">
                  {content.footings.map((f) => {
                    const st = reviewState(f.status, f.checks);
                    const fill = memberColor(pal, colorMode, st, null);
                    const selected = isSel('footing', f.id);
                    marker(`mf${f.id}`, f.x + f.Bx / 2, f.y + f.By / 2, st);
                    const cols = footingColumns(f);
                    const ring = (pts: [number, number][]) => `M${pts.map(([x, y]) => `${x},${Y(y)}`).join('L')}Z`;
                    const outline = footingOutlines(f);
                    const edge = selected ? pal.planSelect : pal.planColumnStroke;
                    const r = f.reactions as { R1?: number; R2?: number } | undefined;
                    const tip = [
                      `${f.id} under ${cols.join(', ')}${f.type_label ? ` · ${f.type_label}` : ''}`,
                      `${fmt(f.Bx, 2)} × ${fmt(f.By, 2)} m, D ${fmtInt(f.D)} mm`,
                      `bars ${f.bars_x} / ${f.bars_y}`,
                      ...(f.strap ? [`strap ${fmtInt(f.strap.b * 1000)} × ${fmtInt(f.strap.D)} mm${r?.R1 !== undefined ? `, R1 ${fmt(r.R1, 0)} kN, R2 ${fmt(r.R2, 0)} kN` : ''}`] : []),
                      ...(f.detail?.piles ? [`${f.detail.piles.n} piles ${fmtInt(f.detail.piles.D)} mm × ${fmt(f.detail.piles.L, 1)} m, worst ${fmt(f.detail.piles.loads.R_max, 0)} of ${fmt(f.detail.piles.capacity.Qsafe, 0)} kN`] : []),
                      ...(f.pressure ? [`pressure ${fmt(f.pressure.q_min, 0)} to ${fmt(f.pressure.q_max, 0)} kN/m²${f.pressure.uniform ? ' (uniform)' : ''}`] : []),
                      `status: ${f.status}`,
                    ].join('\n');
                    const lx = Math.min(...outline.flat().map((p) => p[0])), ly = Math.min(...outline.flat().map((p) => p[1]));
                    return (
                      <g key={f.id} data-sel={`footing|${f.id}|`} className="hit">
                        <title>{tip}</title>
                        {outline.map((poly, i) => (
                          <path key={i} d={ring(poly)} fill={fill} fillOpacity={0.45} stroke={edge} strokeWidth={(selected ? 2.5 : 1) * px} />
                        ))}
                        {(f.detail?.piles?.layout ?? []).map((p, i) => (
                          <circle key={`pile${i}`} cx={p.x} cy={Y(p.y)} r={p.D / 2000} fill="none" stroke={edge} strokeWidth={1 * px} strokeDasharray={`${3 * px} ${2 * px}`} />
                        ))}
                        {f.strap && (
                          <path d={ring(strapCorners(f.strap))} fill={fill} fillOpacity={0.25} stroke={edge}
                            strokeWidth={(selected ? 2 : 1) * px} strokeDasharray={`${5 * px} ${3 * px}`} />
                        )}
                        {layers.labels && (
                          <text x={lx + 3 * px} y={Y(ly) - 4 * px} className="lbl" fontSize={9.5 * px} strokeWidth={3 * px}>
                            {f.id}
                          </text>
                        )}
                      </g>
                    );
                  })}
                </g>
              )}

              {/* beams */}
              {layers.beams && (
                <g className="beams">
                  {content.beams.map(({ b, bl, state }) => {
                    const L = Math.hypot(b.x2 - b.x1, b.y2 - b.y1);
                    if (L < 1e-6) return null;
                    const ux = (b.x2 - b.x1) / L, uy = (b.y2 - b.y1) / L;
                    const hw = bl.b / 2000;
                    const nx = -uy * hw, ny = ux * hw;
                    const color = memberColor(pal, colorMode, state, beamColorValue(bl));
                    const edge = darken(color, 0.25);
                    const selected = isSel('beam', b.id);
                    const p1 = `M${b.x1 + nx},${Y(b.y1 + ny)}L${b.x2 + nx},${Y(b.y2 + ny)}`;
                    const p2 = `M${b.x1 - nx},${Y(b.y1 - ny)}L${b.x2 - nx},${Y(b.y2 - ny)}`;
                    const poly = `${p1}L${b.x2 - nx},${Y(b.y2 - ny)}L${b.x1 - nx},${Y(b.y1 - ny)}Z`;
                    const mx = (b.x1 + b.x2) / 2, my = (b.y1 + b.y2) / 2;
                    // label sits on the +normal side, reading left-to-right / bottom-to-top
                    const vertical = Math.abs(uy) > Math.abs(ux);
                    const off = hw + 8 * px;
                    const lx = mx + (vertical ? -off : 0), ly = my + (vertical ? 0 : off);
                    marker(`mb${b.id}`, mx + (vertical ? off : 0), my + (vertical ? 0 : -off), state);
                    return (
                      <g key={b.id} data-sel={`beam|${b.id}|${bl.level}`} className="hit">
                        <title>{`${b.id} @ ${bl.level} (line ${b.line})\n${fmtInt(bl.b)} × ${fmtInt(bl.D)} mm, L ${fmtInt(bl.L)} mm\nbottom ${bl.bottom}, top ${bl.top_cont} (+${bl.top_L} / +${bl.top_R})\nsection util ${fmt(bl.section_util, 2)} · steel req/prov ${fmt(bl.util, 2)} · status ${bl.status}${b.note ? `\n${b.note}` : ''}`}</title>
                        {/* fat transparent hit target */}
                        <path d={`M${b.x1},${Y(b.y1)}L${b.x2},${Y(b.y2)}`} stroke="transparent" strokeWidth={Math.max(bl.b / 1000, 10 * px)} fill="none" />
                        <path d={poly} fill={color} fillOpacity={0.5} stroke="none" />
                        <path d={p1 + p2} stroke={selected ? pal.planSelect : edge} strokeWidth={(selected ? 2.5 : 1.3) * px} fill="none" />
                        {!b.on_wall && (
                          <path d={`M${b.x1},${Y(b.y1)}L${b.x2},${Y(b.y2)}`} stroke={edge} strokeWidth={0.8 * px} strokeDasharray={`${4 * px} ${3 * px}`} fill="none" />
                        )}
                        {showLabels && (
                          <text
                            x={lx} y={Y(ly)} dy="0.35em" textAnchor="middle"
                            transform={vertical ? `rotate(-90 ${lx} ${Y(ly)})` : undefined}
                            className={`lbl lbl-beam ${state === 'fail' ? 'lbl-fail' : ''}`} fontSize={9.5 * px} strokeWidth={3 * px}
                          >
                            {b.id}
                          </text>
                        )}
                      </g>
                    );
                  })}
                </g>
              )}

              {/* columns */}
              {layers.columns && (
                <g className="columns">
                  {content.cols.map(({ c, st, state }) => {
                    const bw = (st.b || c.b * 1000) / 1000, dd = (st.d || c.d * 1000) / 1000;
                    const color = memberColor(pal, colorMode, state, st.util);
                    const selected = isSel('column', c.id);
                    const round = isCircular(c);
                    marker(`mc${c.id}`, c.x + bw / 2, c.y + dd / 2, state);
                    return (
                      <g key={c.id} data-sel={`column|${c.id}|${st.level}`} className="hit">
                        <title>{`${c.id} · ${st.storey}\n${columnSize(c, st.b, st.d)} mm, ${st.main}, ties ${st.ties}\nutil ${fmt(st.util, 2)} · status ${st.status}`}</title>
                        {selected && (round
                          ? <circle cx={c.x} cy={Y(c.y)} r={bw / 2 + 4 * px} fill="none" stroke={pal.planHighlight} strokeWidth={2 * px} />
                          : <rect x={c.x - bw / 2 - 4 * px} y={Y(c.y + dd / 2) - 4 * px} width={bw + 8 * px} height={dd + 8 * px}
                              fill="none" stroke={pal.planHighlight} strokeWidth={2 * px} />)}
                        {round
                          ? <circle cx={c.x} cy={Y(c.y)} r={bw / 2} fill={color} stroke={selected ? pal.planSelect : pal.planFootingStroke} strokeWidth={(selected ? 2 : 1) * px} />
                          : <rect
                              x={c.x - bw / 2} y={Y(c.y + dd / 2)} width={bw} height={dd}
                              fill={color} stroke={selected ? pal.planSelect : pal.planFootingStroke} strokeWidth={(selected ? 2 : 1) * px}
                            />}
                        {layers.labels && (
                          <text x={c.x - bw / 2 - 3 * px} y={Y(c.y - dd / 2) + 3 * px} dy="0.7em" textAnchor="end"
                            className={`lbl lbl-col ${state === 'fail' ? 'lbl-fail' : ''}`} fontSize={9.5 * px} strokeWidth={3 * px}>
                            {c.id}
                          </text>
                        )}
                      </g>
                    );
                  })}
                </g>
              )}

              {markers}
            </>
          )}
        </svg>

        <div className="crosshair" ref={xhRef} aria-hidden="true">
          <span className="xh-h" />
          <span className="xh-v" />
          <span className="xh-box" />
        </div>
        <div className="snap-mark" ref={snapRef} aria-hidden="true">
          <svg viewBox="-8 -8 16 16" width="16" height="16">
            <rect className="sm-end" x="-6" y="-6" width="12" height="12" />
            <circle className="sm-cen" r="6.5" />
            <path className="sm-int" d="M-6 -6L6 6M6 -6L-6 6" />
          </svg>
          <span className="snap-tip" />
        </div>

        <div className="vp-label">
          <span className="vp-chip">Plan</span>
          <span className="vp-chip" title={`${lv?.kind ?? ''}, sheet ${lv?.sheet ?? '—'}`}>
            {lv?.name} · {lv && lv.z >= 0 ? '+' : ''}{fmt(lv?.z, 3)}
          </span>
          <button
            type="button"
            className="vp-chip vp-btn"
            onClick={() => setColorMode(colorMode === 'util' ? 'status' : 'util')}
            title="Colour members by utilisation or by status (COLOR)"
          >
            {colorLabel}
          </button>
          {ready && layers.labels && !sparse && <span className="vp-hint">zoom in for beam and slab labels</span>}
        </div>

        <div className="vp-overlay-tr">
          {legendOpen ? (
            <div className="overlay-card">
              <button type="button" className="overlay-close" onClick={() => setLegendOpen(false)} aria-label="Hide legend">×</button>
              <Legend colorMode={colorMode} setColorMode={setColorMode} />
            </div>
          ) : (
            <button type="button" className="vp-chip vp-btn" onClick={() => setLegendOpen(true)}>Legend</button>
          )}
        </div>

        <svg className="ucs" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true">
          <path d="M12 52H52" stroke={pal.axisX} strokeWidth="2" />
          <path d="M56 52l-8-4v8z" fill={pal.axisX} />
          <path d="M12 52V12" stroke={pal.axisY} strokeWidth="2" />
          <path d="M12 8l-4 8h8z" fill={pal.axisY} />
          <rect x="8" y="48" width="8" height="8" fill="none" stroke={pal.crosshair} strokeWidth="1.2" />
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
