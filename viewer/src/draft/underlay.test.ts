import { describe, expect, it } from 'vitest';
import { calibrate, placedGraph, rotateAbout, toModel, translate, type Underlay, type Xf } from './underlay';

const near = (a: number[], b: number[]) => a.forEach((v, i) => expect(v).toBeCloseTo(b[i], 9));

describe('underlay placement', () => {
  const xf: Xf = { origin: [2, 1], scale: 0.5, rot: 30 };

  it('calibrate keeps the first point and makes the second the given distance away', () => {
    const p1 = toModel(xf, [10, 4]), p2 = toModel(xf, [30, 4]);   // 20 px apart → 10 m at scale 0.5
    const c = calibrate(xf, p1, p2, 4.2);
    near(toModel(c, [10, 4]), p1);
    const q2 = toModel(c, [30, 4]);
    expect(Math.hypot(q2[0] - p1[0], q2[1] - p1[1])).toBeCloseTo(4.2, 9);
    expect(() => calibrate(xf, p1, p1, 3)).toThrow();
  });

  it('align moves a picked point onto its target; rotate keeps the base fixed', () => {
    const p = toModel(xf, [7, 9]);
    near(toModel(translate(xf, p, [100, 50]), [7, 9]), [100, 50]);
    const r = rotateAbout(xf, p, 90);
    near(toModel(r, [7, 9]), p);
    expect(r.rot).toBe(120);
  });

  it('imported walls follow the underlay', () => {
    const u: Underlay = {
      kind: 'dxf', name: 'x.dxf', xf: { origin: [10, 0], scale: 2, rot: 0 }, xf0: { origin: [0, 0], scale: 1, rot: 0 }, opacity: 1, visible: true,
      dxf: {
        units: 'mm', paths: [], texts: [], layers: {}, bounds: [[0, 0], [1, 1]], points: 0, graph_info: null,
        graph: { nodes: { a: { x: 0, y: 0 }, b: { x: 3, y: 0 } }, walls: { w: { a: 'a', b: 'b', t: 0.115 } }, openings: { o: { wall: 'w', kind: 'door', start: 1, end: 1.5 } }, rooms: { r: { seed: [1, 1], name: 'Hall' } }, zones: {}, notes: [] },
      },
    };
    const g = placedGraph(u)!;
    expect(g.nodes!.b).toEqual({ x: 16, y: 0 });
    expect(g.walls!.w.t).toBeCloseTo(0.23);
    expect(g.openings!.o).toMatchObject({ start: 2, end: 3 });
    expect(g.rooms!.r.seed).toEqual([12, 2]);
  });
});
