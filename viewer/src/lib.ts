import type { Palette } from './theme/palette';

import type {
  Beam,
  BeamLevel,
  Check,
  Column,
  ColumnStorey,
  Footing,
  Level,
  MemberStatus,
  Results,
  Selection,
  Slab,
} from './types';

/* ------------------------------------------------------------------ */
/* Formatting                                                          */
/* ------------------------------------------------------------------ */

export const DASH = '–';

/** A column drawn and designed as a circle (results shape.kind "circle", D in m; b = d = D). */
export function isCircular(c: Pick<Column, 'shape'>): boolean {
  return c.shape?.kind === 'circle';
}

/** A column's size as text: "Ø450" for a circle (mm), "300 × 450" for a rectangle. */
export function columnSize(c: Pick<Column, 'shape'>, b: number, d: number): string {
  return isCircular(c) ? `Ø${fmtInt(b)}` : size(b, d);
}

/** A closed polygon approximating a circle, for the 3D prism. */
export function circleRing(x: number, y: number, r: number, n = 32): [number, number][] {
  return Array.from({ length: n }, (_, i) => [x + r * Math.cos((2 * Math.PI * i) / n), y + r * Math.sin((2 * Math.PI * i) / n)] as [number, number]);
}

/** The columns a footing carries; results written before phase D name only one. */
export function footingColumns(f: Footing): string[] {
  return f.columns?.length ? f.columns : [f.column];
}

/** The plan polygons of a footing: the engine's outlines, else the Bx × By rectangle about (x, y). */
export function footingOutlines(f: Footing): [number, number][][] {
  if (f.outlines?.length) return f.outlines;
  const x0 = f.x - f.Bx / 2, x1 = f.x + f.Bx / 2, y0 = f.y - f.By / 2, y1 = f.y + f.By / 2;
  return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]];
}

/** The four corners of a strap beam, from its centre-line and width. */
export function strapCorners(s: NonNullable<Footing['strap']>): [number, number][] {
  const L = Math.hypot(s.x2 - s.x1, s.y2 - s.y1) || 1;
  const nx = -(s.y2 - s.y1) / L * s.b / 2, ny = (s.x2 - s.x1) / L * s.b / 2;
  return [[s.x1 + nx, s.y1 + ny], [s.x2 + nx, s.y2 + ny], [s.x2 - nx, s.y2 - ny], [s.x1 - nx, s.y1 - ny]];
}

export function fmt(v: number | null | undefined, dp = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return DASH;
  return v.toLocaleString('en-IN', { minimumFractionDigits: dp, maximumFractionDigits: dp });
}

export function fmtInt(v: number | null | undefined): string {
  return fmt(v, 0);
}

export function pct(v: number | null | undefined, dp = 1): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return DASH;
  return `${fmt(v * 100, dp)} %`;
}

/** "400 × 450" from mm values. */
export function size(b: number, d: number): string {
  return `${fmtInt(b)} × ${fmtInt(d)}`;
}

/* ------------------------------------------------------------------ */
/* Colour scales                                                       */
/* ------------------------------------------------------------------ */

export interface UtilBin {
  max: number;
  color: string;
  label: string;
}

/**
 * Stepped utilisation scale in the active palette: low to high ratios, then over 1.0 in amber.
 * Red is NOT part of this scale: it is reserved for status != 'ok'.
 */
export function utilBins(p: Palette): UtilBin[] {
  return [
    { max: 0.6, color: p.utilLow, label: '≤ 0.60' },
    { max: 0.8, color: p.utilMid, label: '0.60 – 0.80' },
    { max: 1.0, color: p.utilHigh, label: '0.80 – 1.00' },
    { max: Infinity, color: p.utilOver, label: '> 1.00' },
  ];
}

export function utilColor(p: Palette, u: number | null | undefined): string {
  if (u === null || u === undefined || !Number.isFinite(u)) return p.utilNone;
  const bins = utilBins(p);
  for (const b of bins) if (u <= b.max + 1e-9) return b.color;
  return bins[bins.length - 1].color;
}

/** Review state of a member: failing, passing with advisories, or clean. */
export type ReviewState = 'fail' | 'warn' | 'ok';

export function stateColor(p: Palette, state: ReviewState): string {
  if (state === 'fail') return p.error;
  if (state === 'warn') return p.warn;
  return p.valid;
}

export const STATE_LABEL: Record<ReviewState, string> = {
  ok: 'Pass',
  warn: 'Pass, with advisories',
  fail: 'Fails',
};

export function isAdvisory(c: Check): boolean {
  return !c.ok && !!c.warn;
}

export function isFailure(c: Check): boolean {
  return !c.ok && !c.warn;
}

export function reviewState(status: MemberStatus, checks: Check[] | undefined): ReviewState {
  if (status !== 'ok') return 'fail';
  const cs = checks ?? [];
  if (cs.some(isFailure)) return 'fail';
  if (cs.some(isAdvisory)) return 'warn';
  return 'ok';
}

export function worstState(states: ReviewState[]): ReviewState {
  if (states.includes('fail')) return 'fail';
  if (states.includes('warn')) return 'warn';
  return 'ok';
}

export type ColorMode = 'util' | 'status';

/** Ratio used to colour a beam: section util (absent in older files). */
export function beamColorValue(bl: BeamLevel): number | null {
  return bl.section_util ?? null;
}

/**
 * Fill colour of a member. In utilisation mode a failing member is always red,
 * whatever its ratio; otherwise the ratio picks the bin.
 */
export function memberColor(
  p: Palette,
  mode: ColorMode,
  state: ReviewState,
  util: number | null | undefined,
): string {
  if (mode === 'status') return stateColor(p, state);
  if (state === 'fail') return p.error;
  return utilColor(p, util);
}

/* ------------------------------------------------------------------ */
/* Indexing                                                            */
/* ------------------------------------------------------------------ */

export interface Index {
  levels: Level[];
  levelByName: Map<string, Level>;
  columnById: Map<string, Column>;
  beamById: Map<string, Beam>;
  /** key `${level}:${id}` */
  slabByKey: Map<string, Slab>;
  slabsByLevel: Map<string, Slab[]>;
  footingById: Map<string, Footing>;
  footingByColumn: Map<string, Footing>;
  /** plan extents [x0, y0, x1, y1] of everything structural + plot */
  extents: [number, number, number, number];
}

export function slabKey(level: string, id: string): string {
  return `${level}:${id}`;
}

export function buildIndex(r: Results): Index {
  const levels = r.project.levels ?? [];
  const levelByName = new Map(levels.map((l) => [l.name, l]));
  const columnById = new Map(r.columns.map((c) => [c.id, c]));
  const beamById = new Map(r.beams.map((b) => [b.id, b]));
  const slabByKey = new Map<string, Slab>();
  const slabsByLevel = new Map<string, Slab[]>();
  for (const s of r.slabs) {
    slabByKey.set(slabKey(s.level, s.id), s);
    const arr = slabsByLevel.get(s.level) ?? [];
    arr.push(s);
    slabsByLevel.set(s.level, arr);
  }
  const footingById = new Map(r.footings.map((f) => [f.id, f]));
  const footingByColumn = new Map<string, Footing>();
  for (const f of r.footings) for (const c of footingColumns(f)) footingByColumn.set(c, f);

  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const add = (x: number, y: number) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
  };
  for (const c of r.columns) add(c.x, c.y);
  for (const b of r.beams) { add(b.x1, b.y1); add(b.x2, b.y2); }
  for (const s of r.slabs) { add(s.x0, s.y0); add(s.x1, s.y1); }
  for (const f of r.footings) for (const poly of footingOutlines(f)) for (const [px, py] of poly) add(px, py);
  if (r.project.plot) { add(r.project.plot[0], r.project.plot[1]); add(r.project.plot[2], r.project.plot[3]); }
  if (!Number.isFinite(x0)) { x0 = 0; y0 = 0; x1 = 10; y1 = 10; }

  return {
    levels, levelByName, columnById, beamById, slabByKey, slabsByLevel,
    footingById, footingByColumn, extents: [x0, y0, x1, y1],
  };
}

/**
 * Column storey drawn on the plan of `level`: the storey that starts at that
 * level (matches the architectural sheet standing on it). For the top level,
 * which has no storey above, the storey that ends there.
 */
export function columnStoreyAt(c: Column, level: Level): { storey: ColumnStorey; below: boolean } | null {
  const above = c.storeys.find((s) => s.level === level.name);
  if (above) return { storey: above, below: false };
  const below = c.storeys.find((s) => Math.abs(s.z1 - level.z) < 1e-6);
  if (below) return { storey: below, below: true };
  return null;
}

export function beamLevelAt(b: Beam, level: string): BeamLevel | undefined {
  return b.levels.find((l) => l.level === level);
}

export function columnState(c: Column): ReviewState {
  return worstState(c.storeys.map((s) => reviewState(s.status, s.checks)));
}

export function beamState(b: Beam): ReviewState {
  return worstState(b.levels.map((l) => reviewState(l.status, l.checks)));
}

export function selKey(s: Selection | null): string {
  if (!s) return '';
  return `${s.kind}|${s.id}|${s.level ?? ''}`;
}

export function sameMember(a: Selection | null, kind: Selection['kind'], id: string): boolean {
  return !!a && a.kind === kind && a.id === id;
}

/** Plan position of a selection, for "locate on plan". */
export function selectionPoint(r: Results, idx: Index, s: Selection): [number, number] | null {
  switch (s.kind) {
    case 'column': {
      const c = idx.columnById.get(s.id);
      return c ? [c.x, c.y] : null;
    }
    case 'beam': {
      const b = idx.beamById.get(s.id);
      return b ? [(b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2] : null;
    }
    case 'slab': {
      const sl = s.level ? idx.slabByKey.get(slabKey(s.level, s.id)) : r.slabs.find((x) => x.id === s.id);
      return sl ? [(sl.x0 + sl.x1) / 2, (sl.y0 + sl.y1) / 2] : null;
    }
    case 'footing': {
      const f = idx.footingById.get(s.id);
      return f ? [f.x, f.y] : null;
    }
  }
}

/** Default plan level for a selection, when it has none. */
export function defaultLevelFor(r: Results, idx: Index, s: Selection): string | undefined {
  if (s.level) return s.level;
  if (s.kind === 'footing') return r.project.levels.find((l) => l.kind === 'foundation')?.name;
  if (s.kind === 'beam') return idx.beamById.get(s.id)?.levels[0]?.level;
  if (s.kind === 'column') return idx.columnById.get(s.id)?.storeys[0]?.level;
  return undefined;
}

/** Ordering for note severities. */
export const SEVERITY_ORDER = ['error', 'warning', 'limit', 'info'];

export function severityRank(s: string): number {
  const i = SEVERITY_ORDER.indexOf(s);
  return i < 0 ? SEVERITY_ORDER.length : i;
}

export const DRIFT_LIMIT = 0.004;
