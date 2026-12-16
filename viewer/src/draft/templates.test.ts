import { describe, expect, it } from 'vitest';
import { checkDoc, checkSheet } from './kernel';
import { PLAN_SPECS, buildSheet, templateDoc } from './templates';
import { blankDoc } from './workspace';
import sample from '../../public/sample/project.json';
import type { ProjectDoc } from './model';

describe('templates', () => {
  for (const [key, spec] of Object.entries(PLAN_SPECS)) {
    it(`${key} builds with every room closed and named`, async () => {
      const s = buildSheet(spec);
      const c = checkSheet(s);
      expect(c.issues.filter((i) => i.severity === 'block')).toEqual([]);
      expect(c.issues.filter((i) => i.code === 'orphan-room' || i.code === 'unnamed-room').map((i) => i.message)).toEqual([]);
      expect(c.faces.length).toBe(spec.rooms.length);
      expect(Object.keys(s.openings).length).toBe(spec.openings.length);
      const doc = await templateDoc(key as '1bhk', blankDoc);
      expect(checkDoc(doc).ready).toBe(true);
    });
  }

  it('the G+4 sample project is ready to frame', () => {
    const c = checkDoc(sample as unknown as ProjectDoc);
    expect(c.issues.filter((i) => i.severity === 'block')).toEqual([]);
    expect(c.ready).toBe(true);
  });
});
