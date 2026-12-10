/** Plans for the kernel tests: built with the kernel's own operations, so each is a valid sheet. */
import { addRectRoom, addRoom, addWall, addWallChain, emptySheet, type Sheet } from '../graph';
import type { Vec } from '../geom';
import samples from './sample-sheets.json';
import { toSheet } from '../graph';
import type { PlanGraph } from '../../model';

export interface Fixture {
  name: string;
  sheet: Sheet;
  /** expected number of closed rooms */
  faces: number;
  /** expected total centre-line area, m² */
  area?: number;
}

const T = 0.23;

/** Four walls, no name. */
function box(w: number, h: number, t = T): Sheet {
  return addRectRoom(emptySheet(), [0, 0], [w, h], t).sheet;
}

/** Four walls, named "Room" in the middle. */
function rect(w: number, h: number, t = T): Sheet {
  return addRectRoom(emptySheet(), [0, 0], [w, h], t, 'Room').sheet;
}

/** n × m rooms of a × b, walls shared */
export function grid(n: number, m: number, a = 3, b = 3, t = T): Sheet {
  let s = emptySheet();
  for (let i = 0; i <= n; i++) s = addWallChain(s, Array.from({ length: m + 1 }, (_, j) => [i * a, j * b] as Vec), t).sheet;
  for (let j = 0; j <= m; j++) s = addWallChain(s, Array.from({ length: n + 1 }, (_, i) => [i * a, j * b] as Vec), t).sheet;
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) s = addRoom(s, [i * a + a / 2, j * b + b / 2], `R${i}${j}`).sheet;
  return s;
}

function chain(pts: Vec[], closed = true, t = T): Sheet {
  return addWallChain(emptySheet(), pts, t, closed).sheet;
}

/** A rectangle split by a partition that ends on the long walls' middles (two tees, no shared nodes). */
function teeSplit(): Sheet {
  let s = rect(6, 4);
  s = addWall(s, [2.5, 0], [2.5, 4], 0.115).sheet;
  return s;
}

/** Two walls crossing with no node at the crossing, inside a box. */
function cross(): Sheet {
  let s = box(6, 6);
  s = addWall(s, [0, 3], [6, 3], T).sheet;
  s = addWall(s, [3, 0], [3, 6], T).sheet;
  return s;
}

/** A free-standing box inside a bigger room: a hole. */
function island(): Sheet {
  let s = box(10, 8);
  s = addRoom(s, [1, 1], 'Hall').sheet;
  s = addRectRoom(s, [4, 3], [6, 5], T, 'Shaft').sheet;
  return s;
}

/** A partition that stops short of the far wall: it must not close a room. */
function stub(): Sheet {
  let s = addRoom(box(6, 4), [1, 1], 'Room').sheet;
  s = addWall(s, [3, 0], [3, 2.5], 0.115).sheet;
  return s;
}

function bhk(n: 1 | 2 | 3): Sheet {
  // outer box; living + kitchen along the front, bedrooms behind, a toilet per bedroom
  const W = 3.6 * (n + 1), D = 9;
  let s = box(W, D);
  s = addWall(s, [0, 4.5], [W, 4.5], T).sheet;
  for (let i = 1; i <= n; i++) s = addWall(s, [3.6 * i, 4.5], [3.6 * i, D], T).sheet;
  s = addWall(s, [3.6 * n, 0], [3.6 * n, 4.5], T).sheet;
  for (let i = 0; i < n; i++) {
    s = addWall(s, [3.6 * i, 7], [3.6 * i + 1.8, 7], 0.115).sheet;
    s = addWall(s, [3.6 * i + 1.8, 7], [3.6 * i + 1.8, D], 0.115).sheet;
    s = addRoom(s, [3.6 * i + 1.8, 5.5], `Bedroom ${i + 1}`).sheet;
    s = addRoom(s, [3.6 * i + 0.9, 8], `Toilet ${i + 1}`).sheet;
  }
  s = addRoom(s, [3.6 * n + 1.8, 7], 'Dining').sheet;
  s = addRoom(s, [1.8 * n, 2], 'Living').sheet;
  s = addRoom(s, [3.6 * n + 1.8, 2], 'Kitchen').sheet;
  return s;
}

export const FIXTURES: Fixture[] = [
  { name: 'rect 3x3', sheet: rect(3, 3), faces: 1, area: 9 },
  { name: 'rect 4.2x3.6', sheet: rect(4.2, 3.6), faces: 1, area: 15.12 },
  { name: 'rect thin wall', sheet: rect(3, 2, 0.115), faces: 1, area: 6 },
  { name: 'rect thick wall', sheet: rect(5, 5, 0.3), faces: 1, area: 25 },
  { name: 'grid 1x2', sheet: grid(1, 2), faces: 2, area: 18 },
  { name: 'grid 2x2', sheet: grid(2, 2), faces: 4, area: 36 },
  { name: 'grid 3x2', sheet: grid(3, 2), faces: 6, area: 54 },
  { name: 'grid 4x4', sheet: grid(4, 4), faces: 16, area: 144 },
  { name: 'grid 5x3 uneven', sheet: grid(5, 3, 2.7, 4.2), faces: 15, area: 5 * 3 * 2.7 * 4.2 },
  { name: 'L shape', sheet: chain([[0, 0], [6, 0], [6, 3], [3, 3], [3, 6], [0, 6]]), faces: 1, area: 27 },
  { name: 'U shape', sheet: chain([[0, 0], [9, 0], [9, 6], [6, 6], [6, 3], [3, 3], [3, 6], [0, 6]]), faces: 1, area: 45 },
  { name: 'T shape', sheet: chain([[0, 3], [3, 3], [3, 0], [6, 0], [6, 3], [9, 3], [9, 6], [0, 6]]), faces: 1, area: 36 },
  { name: 'plus shape', sheet: chain([[3, 0], [6, 0], [6, 3], [9, 3], [9, 6], [6, 6], [6, 9], [3, 9], [3, 6], [0, 6], [0, 3], [3, 3]]), faces: 1, area: 45 },
  { name: 'triangle (skew)', sheet: chain([[0, 0], [6, 0], [0, 4]]), faces: 1, area: 12 },
  { name: 'tee split', sheet: teeSplit(), faces: 2, area: 24 },
  { name: 'cross, no node', sheet: cross(), faces: 4, area: 36 },
  { name: 'island', sheet: island(), faces: 2, area: 80 },
  { name: 'stub partition', sheet: stub(), faces: 1, area: 24 },
  { name: 'open chain', sheet: chain([[0, 0], [5, 0], [5, 4]], false), faces: 0 },
  { name: 'single wall', sheet: chain([[0, 0], [5, 0]], false), faces: 0 },
  { name: 'empty', sheet: emptySheet(), faces: 0 },
  { name: 'two separate boxes', sheet: addRectRoom(rect(3, 3), [5, 0], [8, 3], T, 'B').sheet, faces: 2, area: 18 },
  { name: 'boxes sharing a wall', sheet: addRectRoom(rect(3, 3), [3, 0], [6, 3], T, 'B').sheet, faces: 2, area: 18 },
  { name: 'box beside, offset', sheet: addRectRoom(rect(3, 3), [3, 1], [6, 4], T, 'B').sheet, faces: 2, area: 18 },
  { name: '1BHK', sheet: bhk(1), faces: 5, area: 7.2 * 9 },
  { name: '2BHK', sheet: bhk(2), faces: 7, area: 10.8 * 9 },
  { name: '3BHK', sheet: bhk(3), faces: 9, area: 14.4 * 9 },
  { name: 'big grid 15x15', sheet: grid(15, 15), faces: 225, area: 2025 },
];

export const SAMPLE_SHEETS: Record<string, Sheet> = Object.fromEntries(
  Object.entries((samples as unknown as { sheets: Record<string, PlanGraph> }).sheets).map(([k, g]) => [k, toSheet(g)]),
);
export const SAMPLE_DOC = (samples as unknown as { docs: Record<string, unknown> }).docs['g4-residential'];
