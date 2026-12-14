import { describe, expect, it } from 'vitest';
import { buildIndex, footingColumns, footingOutlines, strapCorners } from './lib';
import type { Footing, Results } from './types';

/** A results file reduced to what the index reads: two columns under one trapezoidal footing, one pad, no beams. */
function results(footings: Partial<Footing>[]): Results {
  const base = { type: 'fdn.isolated.pad', status: 'ok', checks: [], combined_with: [], bars_x: '', bars_y: '', P_service: 0, Pu: 0, qu: 0, D: 500 };
  return {
    project: { name: 't', levels: [], plot: null },
    columns: [{ id: 'C1', x: 0, y: 0, storeys: [] }, { id: 'C2', x: 4, y: 0, storeys: [] }, { id: 'C3', x: 9, y: 0, storeys: [] }],
    beams: [], slabs: [],
    footings: footings.map((f) => ({ ...base, ...f })),
  } as unknown as Results;
}

describe('footings that carry several columns', () => {
  it('older results name one column and a Bx x By rectangle', () => {
    const f = { id: 'F1', column: 'C1', x: 1, y: 2, Bx: 2, By: 3 } as Footing;
    expect(footingColumns(f)).toEqual(['C1']);
    expect(footingOutlines(f)).toEqual([[[0, 0.5], [2, 0.5], [2, 3.5], [0, 3.5]]]);
  });

  it('takes the engine outlines and columns when it writes them', () => {
    const trap: [number, number][] = [[-0.5, -1], [4.5, -0.6], [4.5, 0.6], [-0.5, 1]];
    const f = { id: 'F1', column: 'C1', columns: ['C1', 'C2'], outlines: [trap], x: 2, y: 0, Bx: 5, By: 2 } as Footing;
    expect(footingColumns(f)).toEqual(['C1', 'C2']);
    expect(footingOutlines(f)).toEqual([trap]);
  });

  it('indexes the footing under each of its columns and fits the view to the outline', () => {
    const trap: [number, number][] = [[-0.5, -1], [4.5, -0.6], [4.5, 0.6], [-0.5, 1]];
    const idx = buildIndex(results([
      { id: 'F1', column: 'C1', columns: ['C1', 'C2'], outlines: [trap], x: 2, y: 0, Bx: 5, By: 2 },
      { id: 'F3', column: 'C3', x: 9, y: 0, Bx: 1, By: 1 },
    ]));
    expect(idx.footingByColumn.get('C1')?.id).toBe('F1');
    expect(idx.footingByColumn.get('C2')?.id).toBe('F1');
    expect(idx.footingByColumn.get('C3')?.id).toBe('F3');
    const [x0, y0, x1, y1] = idx.extents;
    expect(x0).toBeCloseTo(-0.5);
    expect(x1).toBeCloseTo(9.5);
    expect(y0).toBeCloseTo(-1);
    expect(y1).toBeCloseTo(1);
  });

  it('draws a strap beam as a rectangle on its centre-line', () => {
    const corners = strapCorners({ x1: 0, y1: 0, x2: 6, y2: 0, b: 0.4, D: 700 });
    expect(corners).toEqual([[0, 0.2], [6, 0.2], [6, -0.2], [0, -0.2]]);
    const diag = strapCorners({ x1: 0, y1: 0, x2: 0, y2: 5, b: 0.6, D: 700 });
    expect(diag[0][0]).toBeCloseTo(-0.3);
    expect(diag[2][0]).toBeCloseTo(0.3);
  });
});
