import { describe, expect, it } from 'vitest';
import { addSheet, addStorey, checkLevels, removeLevel, removeSheet, renameSheet, setLevel } from './levels';
import { blankDoc } from './workspace';

describe('level and sheet edits', () => {
  it('adds a storey under the roof and lifts the roof', () => {
    const d = addStorey(blankDoc('t'));
    expect(d.levels.map((l) => [l.name, l.z, l.kind, l.sheet])).toEqual([
      ['Plinth', 0, 'plinth', 'plan'], ['First', 3, 'floor', 'plan'], ['Second', 6, 'floor', 'plan'], ['Roof', 9, 'roof', null],
    ]);
  });

  it('refuses levels the engine would reject', () => {
    const d = blankDoc('t');
    expect(() => setLevel(d, 'First', { z: 0 })).toThrow(/z = 0/);
    expect(() => setLevel(d, 'First', { name: 'Plinth' })).toThrow(/two levels/);
    expect(() => setLevel(d, 'First', { name: 'Foundation' })).toThrow(/Foundation/);
    expect(() => setLevel(d, 'First', { kind: 'plinth' })).toThrow(/exactly one plinth/);
    expect(() => setLevel(d, 'Plinth', { z: 10 })).toThrow(/lowest/);
    expect(() => removeLevel(d, 'Plinth')).toThrow(/cannot be removed/);
    expect(() => checkLevels(d)).not.toThrow();
  });

  it('renames a sheet everywhere it is used', () => {
    const d = renameSheet(addSheet(blankDoc('t'), 'upper', 'plan'), 'plan', 'ground');
    expect(Object.keys(d.sheets).sort()).toEqual(['ground', 'upper']);
    expect(d.levels.filter((l) => l.sheet === 'ground').map((l) => l.name)).toEqual(['Plinth', 'First']);
    expect(d.structure_sheet).toBe('ground');
  });

  it('keeps a sheet that levels stand on', () => {
    const d = addSheet(blankDoc('t'), 'spare');
    expect(() => removeSheet(d, 'plan')).toThrow(/stand on plan/);
    expect(Object.keys(removeSheet(d, 'spare').sheets)).toEqual(['plan']);
    expect(() => addSheet(d, 'spare')).toThrow(/already/);
    expect(() => addSheet(d, '')).toThrow(/sheet name/);
  });
});
