/**
 * Drafting tools as small state machines. A tool takes clicks (snapped points, with what is under
 * the cursor) and typed input from the command line, and returns the edit to make. No React here:
 * the canvas and the command line both drive the same functions, so every tool can be used by
 * mouse or by keyboard.
 */
import {
  DEFAULT_STYLE, STYLES, addOpening, addRectRoom, addRoom, addWall, addZone, copyItems, deleteItems, dist,
  directDistance, extendWall, fitOpening, jambGaps, joinWalls, mirror, mirrorItems, moveItems, offsetWall, parsePoint,
  project, rectPoly, rotate, rotateItems, splitWall, sub, trimWall, wallEnds, type OpeningKind, type OpeningStyle,
  type Selection, type Sheet, type Vec, type WallHit, type ZoneKind,
} from './kernel';
import { calibrate, translate, type Xf } from './underlay';

export type ToolId =
  | 'select' | 'wall' | 'roomrect' | 'door' | 'window' | 'opening' | 'room' | 'zone'
  | 'move' | 'copy' | 'rotate' | 'mirror' | 'offset' | 'trim' | 'extend' | 'split' | 'join' | 'erase'
  | 'calibrate' | 'ualign';

export const THICKNESSES = [0.115, 0.15, 0.23, 0.3];
export const ZONE_KINDS: ZoneKind[] = ['balcony', 'stair', 'lift', 'parking', 'drive', 'plot'];

/** What is under the cursor, worked out by the canvas from the kernel's geometry. */
export interface Hit {
  wall?: WallHit;
  opening?: string;
  room?: string;
  zone?: string;
  node?: string;
}

export interface ToolState {
  id: ToolId;
  step: number;
  pts: Vec[];
  picks: string[];
  t: number;
  style: OpeningStyle;
  zone: ZoneKind;
  poly: boolean;
  dist: number;
  /** what move/copy/rotate/mirror/erase act on */
  sel: Selection;
}

export interface Edit {
  label: string;
  fn: (s: Sheet) => Sheet | { sheet: Sheet; sel?: Selection };
}

export interface ToolResult {
  /** null: the tool has finished */
  state: ToolState | null;
  edit?: Edit;
  msg?: string;
  err?: string;
  /** the text was not understood: the caller may try it as a command */
  unknown?: boolean;
  /** a change to the active sheet's underlay placement */
  underlay?: { label: string; fn: (xf: Xf) => Xf };
}

export interface Preview {
  /** ghost walls: [a, b, thickness] */
  walls?: [Vec, Vec, number][];
  /** thin construction lines */
  lines?: [Vec, Vec][];
  poly?: Vec[];
  opening?: { a: Vec; b: Vec; kind: OpeningKind; ok: boolean };
  /** transform for drawing the selection as a ghost (move, copy, rotate, mirror) */
  xform?: (p: Vec) => Vec;
  label?: { at: Vec; text: string };
  /** walls to highlight (picked boundaries, picked walls) */
  picked?: string[];
}

const LABEL: Record<ToolId, string> = {
  select: 'Select', wall: 'Wall', roomrect: 'Room rectangle', door: 'Door', window: 'Window', opening: 'Opening',
  room: 'Room name', zone: 'Zone', move: 'Move', copy: 'Copy', rotate: 'Rotate', mirror: 'Mirror', offset: 'Offset',
  trim: 'Trim', extend: 'Extend', split: 'Split', join: 'Join', erase: 'Erase',
  calibrate: 'Calibrate underlay', ualign: 'Align underlay',
};
export const toolLabel = (id: ToolId) => LABEL[id];

const NEEDS_SEL: ToolId[] = ['move', 'copy', 'rotate', 'mirror'];

const isEmpty = (s: Selection) => !(s.walls?.length || s.rooms?.length || s.zones?.length || s.openings?.length || s.nodes?.length);
const fmtM = (v: number) => `${v.toFixed(3).replace(/\.?0+$/, '')} m`;
const angleDeg = (a: Vec, b: Vec) => (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;

export function newTool(id: ToolId, sel: Selection, prev?: ToolState | null, arg?: string): ToolState {
  const kind: OpeningKind | null = id === 'door' ? 'door' : id === 'window' ? 'window' : id === 'opening' ? 'opening' : null;
  const zone = (ZONE_KINDS.find((z) => arg && z.startsWith(arg.toLowerCase())) ?? prev?.zone ?? 'balcony') as ZoneKind;
  return {
    id,
    step: 0,
    pts: [],
    picks: [],
    t: prev?.t ?? 0.23,
    style: kind ? (prev?.style.kind === kind ? prev.style : STYLES[DEFAULT_STYLE[kind]]) : prev?.style ?? STYLES.D1,
    zone,
    poly: false,
    dist: prev?.dist ?? 1,
    sel: NEEDS_SEL.includes(id) || id === 'erase' ? sel : {},
  };
}

/** What the command line shows while the tool waits. */
export function prompt(st: ToolState): string {
  const t = `${Math.round(st.t * 1000)} mm`;
  switch (st.id) {
    case 'wall':
      return st.step === 0
        ? `WALL first point, or type x,y  [Thickness ${t}]`
        : `WALL next point, length, @dx,dy or @len<angle  [Thickness ${t} · Close · Undo · Enter to end]`;
    case 'roomrect':
      return st.step === 0 ? `ROOMRECT first corner  [Thickness ${t}]` : st.step === 1 ? 'ROOMRECT other corner, or size as 4.2x3.6' : 'ROOMRECT room name, or Enter for the default';
    case 'door': case 'window': case 'opening':
      return `${st.id.toUpperCase()} click a wall to place ${st.style.tag} (${fmtM(st.style.width)} wide)  [type a width, or ${Object.keys(STYLES).filter((k) => STYLES[k].kind === st.style.kind).join(' / ')}]`;
    case 'room':
      return st.step === 0 ? 'ROOM click inside a closed room' : 'ROOM name, or Enter for the default';
    case 'zone':
      return st.poly
        ? `ZONE ${st.zone}: next corner, Enter to close`
        : st.step === 0 ? `ZONE ${st.zone}: first corner  [Polygon · ${ZONE_KINDS.join(' / ')}]` : `ZONE ${st.zone}: other corner`;
    case 'move': case 'copy':
      if (isEmpty(st.sel)) return `${st.id.toUpperCase()} pick what to ${st.id}`;
      return st.step === 0 ? `${st.id.toUpperCase()} base point` : `${st.id.toUpperCase()} second point, length or @dx,dy${st.id === 'copy' ? '  [Enter to end]' : ''}`;
    case 'rotate':
      if (isEmpty(st.sel)) return 'ROTATE pick what to rotate';
      return st.step === 0 ? 'ROTATE base point' : 'ROTATE angle in degrees, or a point';
    case 'mirror':
      if (isEmpty(st.sel)) return 'MIRROR pick what to mirror';
      return st.step === 0 ? 'MIRROR first point of the mirror line' : 'MIRROR second point of the mirror line';
    case 'offset':
      return st.step === 0 ? `OFFSET distance <${st.dist}>` : st.step === 1 ? `OFFSET pick a wall  [distance ${fmtM(st.dist)}]` : 'OFFSET pick the side';
    case 'trim': return st.step === 0 ? 'TRIM pick the cutting wall' : 'TRIM pick the part to remove';
    case 'extend': return st.step === 0 ? 'EXTEND pick the boundary wall' : 'EXTEND pick the wall near the end to extend';
    case 'split': return 'SPLIT pick a wall where to split it';
    case 'join': return st.step === 0 ? 'JOIN pick the first wall' : 'JOIN pick the wall to join to it';
    case 'erase': return 'ERASE pick what to erase, Enter to end';
    case 'calibrate':
      return st.step === 0 ? 'CALIBRATE first point of a known length on the underlay'
        : st.step === 1 ? 'CALIBRATE second point' : `CALIBRATE real length between the points, m  [measured ${fmtM(dist(st.pts[0], st.pts[1]))}]`;
    case 'ualign': return st.step === 0 ? 'ALIGN pick a point on the underlay' : 'ALIGN pick where that point belongs';
    default: return '';
  }
}

/** Selection made by picking one thing under the cursor. */
function pickSel(hit: Hit): Selection | null {
  if (hit.opening) return { openings: [hit.opening] };
  if (hit.wall) return { walls: [hit.wall.wall] };
  if (hit.room) return { rooms: [hit.room] };
  if (hit.zone) return { zones: [hit.zone] };
  return null;
}

const nextRoomName = (s: Sheet) => `Room ${Object.keys(s.rooms).length + 1}`;

/** A click (or a typed point) at p, already snapped. */
export function point(st: ToolState, p: Vec, hit: Hit, s: Sheet): ToolResult {
  const next = (patch: Partial<ToolState>): ToolState => ({ ...st, ...patch });
  switch (st.id) {
    case 'wall': {
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      const a = st.pts[st.pts.length - 1];
      if (dist(a, p) < 0.01) return { state: st, err: 'pick a point away from the last one' };
      return { state: next({ pts: [...st.pts, p] }), edit: { label: 'Wall', fn: (sh) => addWall(sh, a, p, st.t).sheet } };
    }
    case 'roomrect': {
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      if (st.step === 1) {
        if (Math.abs(p[0] - st.pts[0][0]) < 0.3 || Math.abs(p[1] - st.pts[0][1]) < 0.3) return { state: st, err: 'both sides must be longer than 0.3 m' };
        return { state: next({ step: 2, pts: [st.pts[0], p] }) };
      }
      return { state: st };
    }
    case 'door': case 'window': case 'opening': {
      if (!hit.wall) return { state: st, err: 'click on a wall' };
      const w = hit.wall;
      const fit = fitOpening(s, w.wall, w.d, st.style.width);
      if (!fit) return { state: st, err: `no room for a ${fmtM(st.style.width)} ${st.style.kind} on that wall` };
      const spec = { wall: w.wall, kind: st.style.kind, start: fit.start, end: fit.end, sill: st.style.sill, head: st.style.head };
      return { state: st, edit: { label: `${st.style.tag} ${st.style.kind}`, fn: (sh) => { const r = addOpening(sh, spec); return { sheet: r.sheet, sel: { openings: [r.id] } }; } } };
    }
    case 'room':
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      return { state: st };
    case 'zone': {
      if (st.poly) return { state: next({ pts: [...st.pts, p], step: st.step + 1 }) };
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      const poly = rectPoly(st.pts[0], p);
      return { state: next({ step: 0, pts: [] }), edit: { label: `${st.zone} zone`, fn: (sh) => addZone(sh, st.zone, poly).sheet } };
    }
    case 'move': case 'copy': case 'rotate': case 'mirror': {
      if (isEmpty(st.sel)) {
        const sel = pickSel(hit);
        return sel ? { state: next({ sel }) } : { state: st, err: 'nothing there to pick' };
      }
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      const base = st.pts[0];
      if (st.id === 'move') return { state: null, edit: { label: 'Move', fn: (sh) => moveItems(sh, st.sel, sub(p, base)) } };
      if (st.id === 'copy') {
        const d = sub(p, base);
        return { state: st, edit: { label: 'Copy', fn: (sh) => copyItems(sh, st.sel, (q) => [q[0] + d[0], q[1] + d[1]]) } };
      }
      if (st.id === 'rotate') {
        const ang = Math.atan2(p[1] - base[1], p[0] - base[0]);
        return { state: null, edit: { label: 'Rotate', fn: (sh) => rotateItems(sh, st.sel, base, ang) } };
      }
      if (dist(base, p) < 0.01) return { state: st, err: 'pick a second point away from the first' };
      return { state: null, edit: { label: 'Mirror', fn: (sh) => mirrorItems(sh, st.sel, base, p) } };
    }
    case 'offset': {
      if (st.step === 0) return { state: next({ step: 1 }) };
      if (st.step === 1) return hit.wall ? { state: next({ step: 2, picks: [hit.wall.wall] }) } : { state: st, err: 'pick a wall' };
      const wid = st.picks[0];
      const [a, b] = wallEnds(s, wid);
      const side = project(p, a, b).off >= 0 ? 1 : -1;
      return { state: next({ step: 1, picks: [] }), edit: { label: 'Offset', fn: (sh) => offsetWall(sh, wid, side * st.dist).sheet } };
    }
    case 'trim': case 'extend': {
      if (!hit.wall) return { state: st, err: 'pick a wall' };
      if (st.step === 0) return { state: next({ step: 1, picks: [hit.wall.wall] }) };
      const boundary = st.picks[0], wid = hit.wall.wall;
      if (wid === boundary) return { state: st, err: 'pick a different wall' };
      return {
        state: st,
        edit: { label: st.id === 'trim' ? 'Trim' : 'Extend', fn: (sh) => (st.id === 'trim' ? trimWall(sh, wid, p, boundary) : extendWall(sh, wid, p, boundary)) },
      };
    }
    case 'split':
      if (!hit.wall) return { state: st, err: 'pick a wall' };
      return { state: st, edit: { label: 'Split', fn: (sh) => splitWall(sh, hit.wall!.wall, p).sheet } };
    case 'join': {
      if (!hit.wall) return { state: st, err: 'pick a wall' };
      if (st.step === 0) return { state: next({ step: 1, picks: [hit.wall.wall] }) };
      const a = st.picks[0], b = hit.wall.wall;
      return { state: next({ step: 0, picks: [] }), edit: { label: 'Join', fn: (sh) => joinWalls(sh, a, b) } };
    }
    case 'erase': {
      const sel = pickSel(hit);
      if (!sel) return { state: st, err: 'nothing there to erase' };
      return { state: st, edit: { label: 'Erase', fn: (sh) => deleteItems(sh, sel) } };
    }
    case 'calibrate':
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      if (st.step === 1) {
        if (dist(st.pts[0], p) < 1e-6) return { state: st, err: 'pick a second, different point' };
        return { state: next({ step: 2, pts: [st.pts[0], p] }) };
      }
      return { state: st, err: 'type the real length in metres' };
    case 'ualign': {
      if (st.step === 0) return { state: next({ step: 1, pts: [p] }) };
      const from = st.pts[0];
      return { state: null, underlay: { label: 'Align underlay', fn: (xf) => translate(xf, from, p) } };
    }
    default:
      return { state: st };
  }
}

/** Enter (or a right-click): finish the current step. */
export function enter(st: ToolState, s: Sheet): ToolResult {
  switch (st.id) {
    case 'roomrect':
      if (st.step === 2) return text(st, nextRoomName(s), s, null);
      return { state: null };
    case 'room':
      if (st.step === 1) return text(st, nextRoomName(s), s, null);
      return { state: null };
    case 'zone':
      if (st.poly && st.pts.length >= 3) {
        const poly = st.pts;
        return { state: { ...st, pts: [], step: 0 }, edit: { label: `${st.zone} zone`, fn: (sh) => addZone(sh, st.zone, poly).sheet } };
      }
      return { state: null };
    case 'offset':
      if (st.step === 0) return { state: { ...st, step: 1 } };
      return { state: null };
    case 'erase':
      if (!isEmpty(st.sel)) {
        const sel = st.sel;
        return { state: null, edit: { label: 'Erase', fn: (sh) => ({ sheet: deleteItems(sh, sel), sel: {} }) } };
      }
      return { state: null };
    default:
      return { state: null };
  }
}

/** Something typed while the tool waits: coordinates, a length, an option, or a name. */
export function text(st: ToolState, raw: string, s: Sheet, cursor: Vec | null): ToolResult {
  const t = raw.trim();
  const up = t.toUpperCase();
  const last = st.pts.length ? st.pts[st.pts.length - 1] : null;
  const num = /^-?\d*\.?\d+$/.test(t) ? Number(t) : null;

  // names come first where a name is asked for
  if ((st.id === 'roomrect' && st.step === 2) || (st.id === 'room' && st.step === 1)) {
    const name = t || nextRoomName(s);
    if (st.id === 'room') {
      const seed = st.pts[0];
      return { state: { ...st, step: 0, pts: [] }, edit: { label: `Room ${name}`, fn: (sh) => { const r = addRoom(sh, seed, name); return { sheet: r.sheet, sel: { rooms: [r.id] } }; } } };
    }
    const [p, q] = st.pts;
    return {
      state: { ...st, step: 0, pts: [] },
      edit: { label: `Room ${name}`, fn: (sh) => { const r = addRectRoom(sh, p, q, st.t, name); return { sheet: r.sheet, sel: { walls: r.walls, rooms: r.room ? [r.room] : [] } }; } },
    };
  }

  // thickness: T cycles the presets, T 115 or T 0.115 sets it
  if (st.id === 'wall' || st.id === 'roomrect') {
    const m = /^T\s*(\d*\.?\d+)?$/i.exec(t);
    if (m) {
      let v = m[1] ? Number(m[1]) : THICKNESSES[(THICKNESSES.findIndex((x) => Math.abs(x - st.t) < 1e-6) + 1) % THICKNESSES.length];
      if (v > 1.5) v /= 1000;
      if (!(v >= 0.05 && v <= 1)) return { state: st, err: 'thickness must be 50 to 1000 mm' };
      return { state: { ...st, t: v }, msg: `Thickness ${Math.round(v * 1000)} mm` };
    }
  }
  if (st.id === 'wall' && st.step > 0) {
    if (up === 'C' || up === 'CLOSE') {
      if (st.pts.length < 3) return { state: st, err: 'draw at least two walls before closing' };
      const a = st.pts[st.pts.length - 1], b = st.pts[0];
      return { state: null, edit: { label: 'Wall', fn: (sh) => addWall(sh, a, b, st.t).sheet } };
    }
    if (up === 'U' || up === 'UNDO') return { state: { ...st, pts: st.pts.slice(0, -1), step: st.pts.length > 1 ? 1 : 0 }, msg: 'undo' };
  }
  if (st.id === 'roomrect' && st.step === 1) {
    const m = /^(\d*\.?\d+)\s*[xX*]\s*(\d*\.?\d+)$/.exec(t);
    if (m) return point(st, [st.pts[0][0] + Number(m[1]), st.pts[0][1] + Number(m[2])], {}, s);
  }
  if (st.id === 'door' || st.id === 'window' || st.id === 'opening') {
    const style = STYLES[up];
    if (style) {
      if (style.kind !== st.style.kind) return { state: st, err: `${up} is a ${style.kind} style` };
      return { state: { ...st, style }, msg: `${style.tag}: ${fmtM(style.width)} wide, sill ${fmtM(style.sill)}, head ${fmtM(style.head)}` };
    }
    if (num !== null) {
      const w = num > 10 ? num / 1000 : num;
      if (!(w >= 0.3 && w <= 6)) return { state: st, err: 'width must be 0.3 to 6 m' };
      return { state: { ...st, style: { ...st.style, width: w, tag: `${st.style.kind[0].toUpperCase()}${Math.round(w * 100)}` } }, msg: `width ${fmtM(w)}` };
    }
  }
  if (st.id === 'zone') {
    if (up === 'P' || up === 'POLYGON') return { state: { ...st, poly: true, pts: [], step: 0 }, msg: 'polygon: click corners, Enter to close' };
    const k = ZONE_KINDS.find((z) => z.startsWith(t.toLowerCase()) && t);
    if (k) return { state: { ...st, zone: k }, msg: `zone kind ${k}` };
  }
  if (st.id === 'calibrate' && st.step === 2) {
    const m = /^(\d*\.?\d+)\s*(mm|m)?$/i.exec(t);
    if (!m) return { state: st, err: 'type the real length, e.g. 3.6 or 3600mm', unknown: !/^\d/.test(t) };
    const real = m[2]?.toLowerCase() === 'mm' ? Number(m[1]) / 1000 : Number(m[1]);
    const [p1, p2] = st.pts;
    if (!(real > 0)) return { state: st, err: 'the length must be above zero' };
    return { state: null, underlay: { label: 'Calibrate underlay', fn: (xf) => calibrate(xf, p1, p2, real) }, msg: `${fmtM(dist(p1, p2))} on the underlay is now ${fmtM(real)}` };
  }
  if (st.id === 'offset' && st.step === 0) {
    if (num === null || num <= 0) return { state: st, err: 'type a distance in metres' };
    return { state: { ...st, dist: num, step: 1 } };
  }
  if (st.id === 'rotate' && st.step === 1 && num !== null) {
    const base = st.pts[0];
    const rad = (num * Math.PI) / 180;
    return { state: null, edit: { label: 'Rotate', fn: (sh) => rotateItems(sh, st.sel, base, rad) } };
  }
  // a bare number is a length along the cursor's direction (direct distance entry)
  if (num !== null && last && cursor && ['wall', 'move', 'copy'].includes(st.id)) {
    if (num <= 0) return { state: st, err: 'type a positive length' };
    return point(st, directDistance(last, cursor, num), {}, s);
  }
  const p = parsePoint(t, last);
  if (p) return point(st, p, {}, s);
  return { state: st, err: `"${t}" is not a point, length or option here`, unknown: true };
}

/** What to draw while the tool waits, with the cursor at c. */
export function preview(st: ToolState, c: Vec | null, s: Sheet, hit: Hit): Preview {
  if (!c) return {};
  const last = st.pts.length ? st.pts[st.pts.length - 1] : null;
  switch (st.id) {
    case 'wall':
      if (!last) return {};
      return { walls: [[last, c, st.t]], label: { at: c, text: `${dist(last, c).toFixed(3)} m < ${angleDeg(last, c).toFixed(1)}°` } };
    case 'roomrect':
      if (st.step !== 1 || !last) return {};
      return {
        poly: rectPoly(last, c),
        label: { at: c, text: `${Math.abs(c[0] - last[0]).toFixed(2)} × ${Math.abs(c[1] - last[1]).toFixed(2)} m` },
      };
    case 'door': case 'window': case 'opening': {
      if (!hit.wall) return {};
      const w = hit.wall;
      const fit = fitOpening(s, w.wall, w.d, st.style.width);
      const [a, b] = wallEnds(s, w.wall);
      const u = [(b[0] - a[0]) / w.length, (b[1] - a[1]) / w.length];
      const at = (d: number): Vec => [a[0] + u[0] * d, a[1] + u[1] * d];
      if (!fit) return { opening: { a: at(Math.max(0, w.d - st.style.width / 2)), b: at(Math.min(w.length, w.d + st.style.width / 2)), kind: st.style.kind, ok: false } };
      const g = jambGaps(s, w.wall, fit.start, fit.end);
      return {
        opening: { a: at(fit.start), b: at(fit.end), kind: st.style.kind, ok: true },
        label: { at: c, text: `${st.style.tag} · ${g.before.toFixed(2)} | ${(fit.end - fit.start).toFixed(2)} | ${g.after.toFixed(2)} m` },
      };
    }
    case 'zone':
      if (st.poly) return st.pts.length ? { poly: [...st.pts, c] } : {};
      return st.step === 1 && last ? { poly: rectPoly(last, c), label: { at: c, text: st.zone } } : {};
    case 'move': case 'copy': {
      if (st.step !== 1 || !last) return {};
      const d = sub(c, last);
      return { xform: (p) => [p[0] + d[0], p[1] + d[1]], lines: [[last, c]], label: { at: c, text: `${dist(last, c).toFixed(3)} m` } };
    }
    case 'rotate': {
      if (st.step !== 1 || !last) return {};
      const ang = Math.atan2(c[1] - last[1], c[0] - last[0]);
      return { xform: (p) => rotate(p, last, ang), lines: [[last, c]], label: { at: c, text: `${((ang * 180) / Math.PI).toFixed(1)}°` } };
    }
    case 'mirror':
      if (st.step !== 1 || !last || dist(last, c) < 0.01) return {};
      return { xform: (p) => mirror(p, last, c), lines: [[last, c]] };
    case 'offset':
      return st.picks.length ? { picked: st.picks } : {};
    case 'calibrate': {
      const [a, b] = st.pts;
      if (!a) return {};
      const q = b ?? c;
      return { lines: [[a, q]], label: { at: q, text: `${dist(a, q).toFixed(3)} m on the underlay` } };
    }
    case 'ualign':
      return st.pts[0] ? { lines: [[st.pts[0], c]], xform: undefined, label: { at: c, text: 'move the underlay here' } } : {};
    case 'trim': case 'extend': case 'join':
      return st.picks.length ? { picked: st.picks } : {};
    default:
      return {};
  }
}
