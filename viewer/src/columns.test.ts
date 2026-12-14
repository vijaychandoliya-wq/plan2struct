import { describe, expect, it } from 'vitest';
import { circleRing, columnSize, isCircular } from './lib';

describe('circular columns', () => {
  const round = { shape: { kind: 'circle', D: 0.45 } };
  const square = { shape: { kind: 'rect', b: 0.3, d: 0.45 } };

  it('are recognised from the results shape', () => {
    expect(isCircular(round)).toBe(true);
    expect(isCircular(square)).toBe(false);
    expect(isCircular({})).toBe(false);            // results written before shapes were recorded
  });

  it('show a diameter, a rectangle shows both sizes', () => {
    expect(columnSize(round, 450, 450)).toBe('Ø450');
    expect(columnSize(square, 300, 450)).toBe('300 × 450');
  });

  it('give a closed ring of points on the circle for the 3D prism', () => {
    const ring = circleRing(10, 20, 0.25, 32);
    expect(ring).toHaveLength(32);
    for (const [x, y] of ring) expect(Math.hypot(x - 10, y - 20)).toBeCloseTo(0.25, 9);
  });
});
