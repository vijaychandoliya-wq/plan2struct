/**
 * Check model: the compatibility rules of the member types (plan 5.3) and the geometry the engine's
 * frame needs, without designing. The engine runs the same checks again before a design run
 * (p2s.frame.check); here they run on every edit so problems show at once.
 *
 * Errors stop a design run; warnings do not.
 */
import type { ProjectDoc, StructureDoc } from '../draft/model';
import { CATALOG, STATUS_TEXT, paramsFor, typeInfo, type Family } from './catalog';
import { MERGE_DIST, TOL, colXY, ends, isOrtho, memberType, onInterior, parts, type FrameSel, type Vec } from './structure';

export interface FrameIssue {
  severity: 'error' | 'warning';
  code: string;
  message: string;
  sel: FrameSel;
  at?: Vec;
}

const one = (family: Family, id: string): FrameSel => ({ [`${family}s`]: [id] } as FrameSel);

/** Is the segment a-b (along X or Y) covered along its whole length by beams of the group? */
function covered(st: StructureDoc, a: Vec, b: Vec, group: 'floor' | 'plinth'): boolean {
  const horiz = Math.abs(a[1] - b[1]) <= TOL;
  const lo = horiz ? Math.min(a[0], b[0]) : Math.min(a[1], b[1]);
  const hi = horiz ? Math.max(a[0], b[0]) : Math.max(a[1], b[1]);
  const spans: [number, number][] = [];
  for (const bm of Object.values(parts(st).beams)) {
    if ((bm.group ?? 'floor') !== group) continue;
    if (horiz && Math.abs(bm.y1 - a[1]) <= TOL && Math.abs(bm.y2 - a[1]) <= TOL) spans.push([Math.min(bm.x1, bm.x2), Math.max(bm.x1, bm.x2)]);
    if (!horiz && Math.abs(bm.x1 - a[0]) <= TOL && Math.abs(bm.x2 - a[0]) <= TOL) spans.push([Math.min(bm.y1, bm.y2), Math.max(bm.y1, bm.y2)]);
  }
  spans.sort((p, q) => p[0] - q[0]);
  let at = lo;
  for (const [s, e] of spans) {
    if (s > at + TOL) break;
    at = Math.max(at, e);
    if (at >= hi - TOL) return true;
  }
  return at >= hi - TOL;
}

export function checkStructure(doc: ProjectDoc): FrameIssue[] {
  const st = doc.structure;
  if (!st) return [];
  const p = parts(st);
  const out: FrameIssue[] = [];
  const err = (code: string, message: string, sel: FrameSel, at?: Vec) => out.push({ severity: 'error', code, message, sel, at });
  const warn = (code: string, message: string, sel: FrameSel, at?: Vec) => out.push({ severity: 'warning', code, message, sel, at });
  const nCols = Object.keys(p.columns).length;
  if (!nCols) err('FRM-EMPTY', 'The structure has no columns: AUTOFRAME frames the plan, or COLUMN places them', {});

  const rule = (k: string) => CATALOG.rules[k]?.text ?? k;
  const where = (family: Family, id: string): Vec | undefined => {
    if (family === 'column') { const c = p.columns[id]; return c ? colXY(c) : undefined; }
    if (family === 'beam') { const b = p.beams[id]; return b ? [(b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2] : undefined; }
    if (family === 'slab') { const s = p.slabs[id]; return s ? [(s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2] : undefined; }
    const f = p.footings[id];
    const c = f && p.columns[f.columns[0]];
    return c ? colXY(c) : undefined;
  };

  // ---- types and parameters
  const families: [Family, Record<string, { type?: string; params?: Record<string, number | string>; kind?: string }>][] = [
    ['column', p.columns], ['beam', p.beams], ['slab', p.slabs], ['footing', p.footings],
  ];
  for (const [family, members] of families) {
    for (const [id, m] of Object.entries(members)) {
      const sel = one(family, id), at = where(family, id);
      if (m.type && m.type !== 'default') {
        const t = typeInfo(m.type);
        if (!t) { err('TYP-UNKNOWN', `${id}: no member type "${m.type}"`, sel, at); continue; }
        if (t.family !== family) { err('TYP-FAMILY', `${id}: ${t.label} is a ${t.family} type, not a ${family} type`, sel, at); continue; }
      }
      const r = memberType(doc, family, m as never);
      const t = r.info;
      if (t.status !== 'designed') warn('TYP-STATUS', `${id}: ${t.label} is ${STATUS_TEXT[t.status].toLowerCase()}${t.phase ? ` (phase ${t.phase})` : ''}: its loads are carried, it is not designed`, sel, at);
      for (const [name, v] of Object.entries(m.params ?? {})) {
        if (v === 'auto') continue;
        const pi = paramsFor(family, t).find((x) => x.name === name);
        if (!pi) { err('PAR-UNKNOWN', `${id}: ${t.label} has no parameter "${name}"`, sel, at); continue; }
        if (pi.choices.length) {
          if (!pi.choices.includes(String(v))) err('PAR-CHOICE', `${id}: ${pi.label} is one of ${pi.choices.join(', ')}`, sel, at);
        } else if (typeof v !== 'number') err('PAR-VALUE', `${id}: ${pi.label} takes a number in ${pi.unit}`, sel, at);
        else if ((pi.min !== null && v < pi.min - 1e-9) || (pi.max !== null && v > pi.max + 1e-9)) {
          err('PAR-RANGE', `${id}: ${pi.label} ${v} ${pi.unit} is outside ${pi.min ?? '…'}–${pi.max ?? '…'} ${pi.unit}`, sel, at);
        }
      }
      // compatibility rules
      if (family === 'column') {
        const shape = p.columns[id].shape ?? 'rect';
        if (t.shapes.length && !t.shapes.includes(shape)) {
          err('TYP-SHAPE', `${id}: ${t.label} takes ${t.shapes.join(' or ')} columns, not ${shape === 'circle' ? 'circular' : 'rectangular'} ones${t.rules.includes('circle') ? ` (${rule('circle')}: SHAPE ${id} CIRCLE)` : ''}`, sel, at);
        }
        if (shape === 'circle' && t.status === 'designed') warn('SHP-STATUS', `${id}: circular columns are analysed, but designed only from phase E`, sel, at);
      }
      if (family === 'footing') {
        const n = p.footings[id].columns.length;
        if (t.rules.includes('one_column') && n !== 1) err('RUL-ONE', `${id}: ${rule('one_column')}; it has ${n}`, sel, at);
        if (t.rules.includes('two_or_more_columns') && n < 2) err('RUL-TWO+', `${id}: ${rule('two_or_more_columns')}: select its columns and FOOTING COMBINE`, sel, at);
        if (t.rules.includes('two_columns') && n !== 2) err('RUL-TWO', `${id}: ${rule('two_columns')}; it has ${n}`, sel, at);
        if (t.rules.includes('all_columns') && n !== nCols) err('RUL-ALL', `${id}: ${rule('all_columns')}; it has ${n} of ${nCols}`, sel, at);
        if (t.rules.includes('pile_data')) err('RUL-PILE', `${id}: ${rule('pile_data')}`, sel, at);
      }
      if (family === 'slab' && t.rules.includes('no_beams_inside')) {
        const s = p.slabs[id];
        const inner = Object.entries(p.beams).filter(([, b]) => (b.group ?? 'floor') === 'floor' && (
          (Math.abs(b.y1 - b.y2) <= TOL && (Math.abs(b.y1 - s.y0) <= TOL || Math.abs(b.y1 - s.y1) <= TOL) && Math.max(b.x1, b.x2) > s.x0 + TOL && Math.min(b.x1, b.x2) < s.x1 - TOL)
          || (Math.abs(b.x1 - b.x2) <= TOL && (Math.abs(b.x1 - s.x0) <= TOL || Math.abs(b.x1 - s.x1) <= TOL) && Math.max(b.y1, b.y2) > s.y0 + TOL && Math.min(b.y1, b.y2) < s.y1 - TOL)
        ));
        if (inner.length) warn('RUL-FLAT', `${id}: ${rule('no_beams_inside')} (${inner.slice(0, 4).map(([k]) => k).join(', ')}${inner.length > 4 ? ', …' : ''})`, sel, at);
      }
    }
  }

  // ---- geometry
  const cols = Object.entries(p.columns);
  for (let i = 0; i < cols.length; i++) {
    for (let j = i + 1; j < cols.length; j++) {
      const [a, ca] = cols[i], [b, cb] = cols[j];
      const d = Math.hypot(ca.x - cb.x, ca.y - cb.y);
      if (d < MERGE_DIST) err('GEO-CLOSE', `${a} and ${b} are ${d.toFixed(2)} m apart: columns need ${MERGE_DIST} m between them`, { columns: [a, b] }, colXY(ca));
    }
  }
  const beams = Object.entries(p.beams);
  for (const [id, b] of beams) {
    const [a, c] = ends(b);
    const at: Vec = [(b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2];
    if (!isOrtho(b)) err('GEO-SKEW', `${id} is not along X or Y: only X and Y beams are analysed until phase E`, { beams: [id] }, at);
    for (const [cid, col] of cols) {
      if (onInterior(colXY(col), a, c)) err('GEO-SPLIT', `${cid} stands on the middle of ${id}: split ${id} there so it rests on the column`, { beams: [id], columns: [cid] }, colXY(col));
    }
    for (const [oid, o] of beams) {
      if (oid === id || (o.group ?? 'floor') !== (b.group ?? 'floor')) continue;
      for (const e of ends(o)) {
        if (onInterior(e, a, c)) err('GEO-SPLIT', `${oid} ends on the middle of ${id}: split ${id} there so the two are joined`, { beams: [id, oid] }, e);
      }
    }
  }
  for (const [cid, col] of cols) {
    const q = colXY(col);
    const reached = beams.some(([, b]) => ends(b).some((e) => Math.abs(e[0] - q[0]) <= TOL && Math.abs(e[1] - q[1]) <= TOL));
    if (!reached) warn('GEO-LONE', `${cid} is not framed by any beam`, { columns: [cid] }, q);
  }
  for (const [sid, s] of Object.entries(p.slabs)) {
    const kind = s.kind ?? 'slab';
    const at: Vec = [(s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2];
    const edges: Record<'S' | 'N' | 'W' | 'E', [Vec, Vec]> = {
      S: [[s.x0, s.y0], [s.x1, s.y0]], N: [[s.x0, s.y1], [s.x1, s.y1]], W: [[s.x0, s.y0], [s.x0, s.y1]], E: [[s.x1, s.y0], [s.x1, s.y1]],
    };
    // a cantilever rests on the building edge it projects from: the opposite side of its own rectangle
    const need = kind === 'slab' ? (['S', 'N', 'W', 'E'] as const)
      : kind === 'cantilever' && s.edge ? ([({ S: 'N', N: 'S', W: 'E', E: 'W' } as const)[s.edge]])
        : [];
    for (const e of need) {
      if (!covered(st, edges[e][0], edges[e][1], 'floor')) {
        err('GEO-EDGE', `${sid}: its ${{ S: 'south', N: 'north', W: 'west', E: 'east' }[e]} edge has no beam along its whole length, so part of its load has nowhere to go`, { slabs: [sid] }, at);
      }
    }
  }
  return out;
}

/** Errors first, then warnings, each in member order. */
export function sortIssues(list: FrameIssue[]): FrameIssue[] {
  return [...list.filter((i) => i.severity === 'error'), ...list.filter((i) => i.severity === 'warning')];
}
