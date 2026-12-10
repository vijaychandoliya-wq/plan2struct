import { describe, expect, it } from 'vitest';
import { FIXTURES, SAMPLE_SHEETS, grid } from './__fixtures__/plans';
import {
  KernelError, addOpening, addRectRoom, addRoom, addWall, addWallChain, checkSheet, copyItems, deleteItems,
  emptySheet, extendWall, findFaces, fitOpening, fitRooms, jambGaps, joinWalls, mirrorItems, moveItems, moveNode,
  offsetWall, openingPoints, parsePoint, project, rotateItems, segIntersect, signedArea, snapPoint, splitWall,
  trimWall, wallAt, wallEnds, wallLength, wallOutlines, isStraight, constrain, type Sheet, type Vec,
} from './index';

const close = (a: number, b: number, tol = 1e-6) => expect(Math.abs(a - b)).toBeLessThan(tol);
const closeVec = (a: Vec, b: Vec, tol = 1e-6) => { close(a[0], b[0], tol); close(a[1], b[1], tol); };

describe('geometry', () => {
  it('projects and intersects', () => {
    const pr = project([1, 1], [0, 0], [4, 0]);
    expect(pr.d).toBe(1);
    expect(pr.off).toBe(1);
    const x = segIntersect([0, 0], [4, 0], [2, -1], [2, 1])!;
    closeVec(x.point, [2, 0]);
    expect(segIntersect([0, 0], [4, 0], [0, 1], [4, 1])).toBeNull();
    expect(signedArea([[0, 0], [2, 0], [2, 1], [0, 1]])).toBe(2);
  });

  it('reads typed points', () => {
    expect(parsePoint('3,4', null)).toEqual([3, 4]);
    expect(parsePoint('@1,2', [3, 4])).toEqual([4, 6]);
    closeVec(parsePoint('@2<90', [1, 1])!, [1, 3]);
    closeVec(parsePoint('5<0', [9, 9])!, [5, 0]);
    expect(parsePoint('hello', null)).toBeNull();
  });

  it('tells straight walls from skewed ones as the engine does', () => {
    expect(isStraight([0, 0], [5, 0])).toBe(true);
    expect(isStraight([0, 0], [5, 0.015])).toBe(true);    // within 20 mm
    expect(isStraight([0, 0], [10, 0.15])).toBe(true);    // within about 1°
    expect(isStraight([0, 0], [5, 0.5])).toBe(false);
  });
});

describe('graph operations', () => {
  it('joins wall ends drawn on the same point', () => {
    const { sheet } = addWallChain(emptySheet(), [[0, 0], [4, 0], [4, 3], [0, 3.002]], 0.23, true);
    expect(Object.keys(sheet.walls)).toHaveLength(4);
    expect(Object.keys(sheet.nodes)).toHaveLength(4);       // [0, 3.002] is a corner of its own: the chain closes back to [0, 0]
  });

  it('does not duplicate a wall drawn twice', () => {
    let s = addWall(emptySheet(), [0, 0], [4, 0], 0.23).sheet;
    const r = addWall(s, [4, 0], [0, 0], 0.23);
    expect(Object.keys(r.sheet.walls)).toHaveLength(1);
    s = r.sheet;
    expect(() => addWall(s, [1, 1], [1, 1], 0.23)).toThrow(KernelError);
    expect(() => addWall(s, [1, 1], [2, 1], 0)).toThrow(KernelError);
  });

  it('splits and joins walls, keeping openings in place', () => {
    let s = addWall(emptySheet(), [0, 0], [10, 0], 0.23).sheet;
    s = addOpening(s, { wall: 'w1', kind: 'door', start: 1, end: 2, sill: 0, head: 2.1 }).sheet;
    s = addOpening(s, { wall: 'w1', kind: 'window', start: 6, end: 7.2, sill: 0.9, head: 2.1 }).sheet;
    expect(() => splitWall(s, 'w1', [1.5, 0])).toThrow(/inside opening/);
    const r = splitWall(s, 'w1', [4, 0.1]);
    s = r.sheet;
    expect(wallLength(s, 'w1')).toBe(4);
    expect(s.openings.o2).toMatchObject({ wall: r.walls[1], start: 2, end: 3.2 });
    closeVec(openingPoints(s, 'o2')[0], [6, 0]);
    s = joinWalls(s, 'w1', r.walls[1]);
    expect(Object.keys(s.walls)).toEqual(['w1']);
    expect(s.openings.o2).toMatchObject({ wall: 'w1', start: 6, end: 7.2 });
  });

  it('joins walls drawn in opposite directions', () => {
    let s = addWall(emptySheet(), [4, 0], [0, 0], 0.23).sheet;           // w1 runs 4 -> 0
    s = addWall(s, [4, 0], [10, 0], 0.23).sheet;                          // w2 runs 4 -> 10
    s = addOpening(s, { wall: 'w1', kind: 'door', start: 0.5, end: 1.4, sill: 0, head: 2.1 }).sheet;   // x 3.5..2.6
    s = addOpening(s, { wall: 'w2', kind: 'door', start: 1, end: 2, sill: 0, head: 2.1 }).sheet;       // x 5..6
    s = joinWalls(s, 'w1', 'w2');
    const [a, b] = wallEnds(s, 'w1');
    closeVec(a, [0, 0]);
    closeVec(b, [10, 0]);
    const xs = (o: string) => openingPoints(s, o).map((p) => p[0]).sort((x, y) => x - y);
    expect(xs('o1').map((v) => +v.toFixed(6))).toEqual([2.6, 3.5]);
    expect(xs('o2').map((v) => +v.toFixed(6))).toEqual([5, 6]);
  });

  it('moves, rotates, mirrors and copies without moving openings along their walls', () => {
    let s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.23, 'Bed').sheet;
    s = addOpening(s, { wall: 'w1', kind: 'door', start: 1, end: 1.9, sill: 0, head: 2.1 }).sheet;
    const all = { walls: Object.keys(s.walls), rooms: ['r1'] };
    const moved = moveItems(s, all, [10, 5]);
    closeVec(openingPoints(moved, 'o1')[0], [11, 5]);
    expect(moved.rooms.r1.seed).toEqual([12, 6.5]);
    const turned = rotateItems(s, all, [0, 0], Math.PI / 2);
    closeVec(openingPoints(turned, 'o1')[0], [0, 1], 1e-3);
    const flipped = mirrorItems(s, all, [0, 0], [0, 1]);
    closeVec(openingPoints(flipped, 'o1')[0], [-1, 0], 1e-3);
    const c = copyItems(s, all, (p) => [p[0] + 4, p[1]]);
    expect(Object.keys(c.sheet.walls)).toHaveLength(7);                   // the shared wall is not doubled
    expect(c.sel.openings).toHaveLength(1);
    expect(Object.keys(c.sheet.rooms)).toHaveLength(2);
  });

  it('moving a node onto another merges them', () => {
    let s = addWallChain(emptySheet(), [[0, 0], [4, 0], [4, 3]], 0.23).sheet;
    s = addWall(s, [0, 3], [3.9, 3], 0.23).sheet;
    const end = Object.entries(s.nodes).find(([, n]) => n.x === 3.9)![0];
    s = moveNode(s, end, [4, 3.001]);
    expect(Object.keys(s.nodes)).toHaveLength(4);
    expect(checkSheet(s).issues.filter((i) => i.code === 'open-end')).toHaveLength(2);
  });

  it('deletes walls with their openings and unused nodes', () => {
    let s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.23).sheet;
    s = addOpening(s, { wall: 'w2', kind: 'window', start: 1, end: 2, sill: 0.9, head: 2.1 }).sheet;
    s = deleteItems(s, { walls: ['w2', 'w3'] });
    expect(Object.keys(s.walls)).toEqual(['w1', 'w4']);
    expect(Object.keys(s.openings)).toHaveLength(0);
    expect(Object.keys(s.nodes)).toHaveLength(3);
  });

  it('offsets, extends and trims', () => {
    let s = addWall(emptySheet(), [0, 0], [5, 0], 0.23).sheet;
    s = offsetWall(s, 'w1', 3).sheet;
    closeVec(wallEnds(s, 'w2')[0], [0, 3]);
    s = addWall(s, [8, -1], [8, 4], 0.23).sheet;                           // w3, a boundary
    s = extendWall(s, 'w1', [4.9, 0], 'w3');
    closeVec(wallEnds(s, 'w1')[1], [8, 0]);
    s = addWall(s, [6, -1], [6, 5], 0.23).sheet;                           // w4 crosses w1
    expect(() => trimWall(s, 'w4', [6, 4.5], 'w2')).toThrow(/does not cross/);   // w2 stops at x = 5
    s = trimWall(s, 'w4', [6, -0.5], 'w1');
    const stem = Object.keys(s.walls).find((k) => wallEnds(s, k).every((p) => p[0] === 6))!;
    expect(wallEnds(s, stem).map((p) => p[1]).sort()).toEqual([0, 5]);
    expect(Object.values(s.nodes).some((n) => n.x === 6 && n.y === -1)).toBe(false);
  });
});

describe('rooms from walls', () => {
  for (const f of FIXTURES) {
    it(`${f.name}: ${f.faces} room(s)`, () => {
      const faces = findFaces(f.sheet);
      expect(faces).toHaveLength(f.faces);
      if (f.area !== undefined) close(faces.reduce((s, x) => s + x.area, 0), f.area, 1e-6);
      for (const x of faces) {
        expect(signedArea(x.ring)).toBeGreaterThan(0);
        expect(x.clearArea).toBeLessThan(x.area + 1e-9);
        expect(x.clearArea).toBeGreaterThan(0);
      }
      // every room name lands in a room
      const fit = fitRooms(f.sheet, faces);
      for (const [rid, fi] of fit.face) expect(fi, `${f.name} ${f.sheet.rooms[rid].name}`).not.toBeNull();
    });
  }

  it('clear area is inside the wall faces', () => {
    const s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.2).sheet;
    close(findFaces(s)[0].clearArea, 3.8 * 2.8);
    const mixed = addWallChain(emptySheet(), [[0, 0], [4, 0], [4, 3], [0, 3]], 0.2, true).sheet;
    mixed.walls.w1 = { ...mixed.walls.w1, t: 0.3 };
    close(findFaces(mixed)[0].clearArea, 3.8 * (3 - 0.15 - 0.1));
  });

  it('a room keeps its name through a wall edit', () => {
    let s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.23, 'Kitchen').sheet;
    const corner = Object.entries(s.nodes).find(([, n]) => n.x === 4 && n.y === 3)![0];
    s = moveNode(s, corner, [5, 3]);
    const faces = findFaces(s);
    const fit = fitRooms(s, faces);
    expect(fit.face.get('r1')).toBe(0);
    close(faces[0].area, 13.5);
  });

  it('finds the rooms of the sample building', () => {
    for (const name of ['g4-residential/typical', 'g4-residential/terrace', 'g4-from-dxf/typical']) {
      const s = SAMPLE_SHEETS[name];
      const faces = findFaces(s);
      const fit = fitRooms(s, faces);
      const lost = [...fit.face].filter(([, f]) => f === null).map(([r]) => s.rooms[r].name);
      expect(lost, name).toEqual([]);
      expect(faces.length, name).toBeGreaterThan(0);
    }
  });

  it('is fast enough for big plans', () => {
    const s = grid(15, 15);                                           // 480 walls
    findFaces(s);
    const t0 = performance.now();
    for (let i = 0; i < 5; i++) findFaces(s);
    const ms = (performance.now() - t0) / 5;
    expect(ms).toBeLessThan(40);                                      // budget 10 ms in the browser; CI machines vary
  });
});

describe('wall outlines', () => {
  const total = (s: Sheet) => [...wallOutlines(s).values()].reduce((a, o) => a + signedArea(o.poly), 0);

  it('tile a closed box exactly', () => {
    const s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.2).sheet;
    const outs = wallOutlines(s);
    expect(outs.size).toBe(4);
    for (const o of outs.values()) expect(signedArea(o.poly)).toBeGreaterThan(0);
    close(total(s), 4.2 * 3.2 - 3.8 * 2.8);                          // outer minus inner
  });

  it('cut a tee stem along the host face', () => {
    let s = addWall(emptySheet(), [0, 0], [6, 0], 0.2).sheet;
    s = addWall(s, [3, 0], [3, 4], 0.1).sheet;                       // ends on w1's centre-line, no shared node
    const stem = wallOutlines(s).get('w2')!;
    const ys = stem.poly.map((p) => p[1]);
    close(Math.min(...ys), 0.1);                                      // starts at w1's face, not its centre
    close(signedArea(stem.poly), 0.1 * 3.9);
  });

  it('meet at a shared T node without gaps or overlaps', () => {
    const s = addWallChain(emptySheet(), [[0, 0], [3, 0], [6, 0]], 0.2).sheet;
    const s2 = addWall(s, [3, 0], [3, 4], 0.2).sheet;
    close(total(s2), 6 * 0.2 + 0.2 * 3.9);
  });

  it('cover the grid fixtures: outline area equals wall length × thickness, less the joints', () => {
    const s = grid(3, 3, 3, 3, 0.2);
    // every wall piece contributes L·t; each of the 16 joints is counted once in the tiling
    const L = Object.keys(s.walls).reduce((a, k) => a + wallLength(s, k), 0);
    const joints = Object.keys(s.nodes).length;
    const outer = 9.2 * 9.2, inner = 9 * 2.8 * 2.8;
    close(total(s), outer - inner, 1e-6);
    expect(L * 0.2).toBeGreaterThan(total(s) - joints * 0.04);
  });

  it('keep every outline on the sample sheets valid', () => {
    for (const [name, s] of Object.entries(SAMPLE_SHEETS)) {
      for (const o of wallOutlines(s).values()) expect(signedArea(o.poly), `${name} ${o.wall}`).toBeGreaterThan(0);
    }
  });
});

describe('openings', () => {
  const base = () => addRectRoom(emptySheet(), [0, 0], [5, 4], 0.23).sheet;

  it('finds the wall under the cursor', () => {
    const hit = wallAt(base(), [2, 0.05])!;
    expect(hit.wall).toBe('w1');
    close(hit.d, 2);
    expect(wallAt(base(), [2, 2])).toBeNull();
  });

  it('fits openings clear of the ends and of each other', () => {
    let s = base();
    expect(fitOpening(s, 'w1', 0.1, 0.9)).toEqual({ start: 0.1, end: 1 });
    expect(fitOpening(s, 'w1', 4.95, 0.9)).toEqual({ start: 4, end: 4.9 });
    s = addOpening(s, { wall: 'w1', kind: 'door', start: 2, end: 3, sill: 0, head: 2.1 }).sheet;
    expect(fitOpening(s, 'w1', 2.4, 0.9)).toEqual({ start: 1.1, end: 2 });
    expect(fitOpening(s, 'w1', 2.6, 0.9)).toEqual({ start: 3, end: 3.9 });
    expect(fitOpening(s, 'w1', 2.5, 6)).toBeNull();
    expect(jambGaps(s, 'w1', 3.5, 4.4)).toEqual({ before: 0.5, after: 0.6 });
    expect(() => addOpening(s, { wall: 'w1', kind: 'door', start: 2.5, end: 3.4, sill: 0, head: 2.1 })).toThrow(/overlaps/);
  });
});

describe('snaps', () => {
  const s = addRoom(addRectRoom(emptySheet(), [0, 0], [4, 3], 0.2).sheet, [2, 1.5], 'Room').sheet;

  it('prefers endpoints, then midpoints, then the nearest wall', () => {
    expect(snapPoint(s, [0.1, 0.05], { aperture: 0.3 })).toMatchObject({ kind: 'endpoint', point: [0, 0] });
    expect(snapPoint(s, [2.1, 0.05], { aperture: 0.3 })).toMatchObject({ kind: 'midpoint', point: [2, 0] });
    expect(snapPoint(s, [1.2, 0.02], { aperture: 0.3 }).kind).toBe('nearest');
    expect(snapPoint(s, [1.2, 0.11], { aperture: 0.3 })).toMatchObject({ kind: 'face' });
    expect(snapPoint(s, [2, 1.5], { aperture: 0.3, grid: 0.5 })).toMatchObject({ kind: 'grid', point: [2, 1.5] });
  });

  it('snaps perpendicular from the last point', () => {
    const r = snapPoint(s, [3.95, 1.2], { aperture: 0.3, from: [1, 1], kinds: new Set(['perpendicular']) });
    expect(r).toMatchObject({ kind: 'perpendicular', point: [4, 1] });
  });

  it('constrains with ortho and polar', () => {
    expect(constrain([5, 0.4], { aperture: 0, from: [0, 0], ortho: true })!.point).toEqual([5, 0]);
    const p = constrain([3, 3.2], { aperture: 0, from: [0, 0], polar: 45 })!.point;
    close(p[0], p[1]);
  });
});

describe('checks', () => {
  it('passes the sample sheets with no blocking issue', () => {
    for (const [name, s] of Object.entries(SAMPLE_SHEETS)) {
      if (name === 'giraffe360') continue;
      const blocks = checkSheet(s).issues.filter((i) => i.severity === 'block');
      expect(blocks, name).toEqual([]);
    }
  });

  it('flags the openings past the wall end in the giraffe360 drawing', () => {
    const codes = checkSheet(SAMPLE_SHEETS.giraffe360).issues.map((i) => i.code);
    expect(codes).toContain('opening-fit');
  });

  it('reports each kind of problem', () => {
    let s = addRectRoom(emptySheet(), [0, 0], [4, 3], 0.23).sheet;             // unnamed
    s = addWall(s, [6, 0], [6.2, 0], 0.23).sheet;                               // short, open ends
    s = addWall(s, [8, 0], [10, 1], 0.23).sheet;                                // skew
    s = addWall(s, [12, 0], [15, 0], 0.5).sheet;                                // thick
    s = addWall(s, [13, 0], [17, 0], 0.23).sheet;                               // overlaps the thick one
    s = addRoom(s, [20, 20], 'Lost').sheet;                                     // orphan
    const codes = new Set(checkSheet(s).issues.map((i) => i.code));
    for (const c of ['unnamed-room', 'short', 'open-end', 'skew', 'thickness', 'duplicate', 'orphan-room']) expect(codes, c).toContain(c);
  });
});

describe('wall outlines at a node on another wall', () => {
  it('stop two walls meeting on a host wall at its faces', () => {
    let s = addWall(emptySheet(), [0, 0], [8, 0], 0.2).sheet;      // host
    s = addWall(s, [4, 0], [4, 3], 0.2).sheet;                       // above
    s = addWall(s, [4, 0], [4, -3], 0.2).sheet;                      // below, sharing the node
    const outs = wallOutlines(s);
    close(signedArea(outs.get('w2')!.poly), 0.2 * 2.9);
    close(signedArea(outs.get('w3')!.poly), 0.2 * 2.9);
  });
});
