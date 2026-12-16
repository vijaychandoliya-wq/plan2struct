import { describe, expect, it } from 'vitest';
import type { ProjectDoc, StructureDoc } from '../draft/model';
import { PROJECT_SCHEMA } from '../draft/model';
import { CATALOG, badge, findType, groupsOf, paramFor, paramsFor, parseParam, paramOf, resolveType, typeInfo } from './catalog';
import { checkStructure } from './check';
import {
  addBeam, addColumn, addSlab, archKey, combineFootings, emptyStructure, eraseMembers, footingOf, gridsOf, moveMembers,
  rotateColumns, setLocked, setParam, setShape, setType, splitFooting,
} from './structure';

/** A 2 x 1 bay frame: columns at (0,0) (4,0) (8,0) (0,4) (4,4) (8,4), beams all round and across, two slabs. */
function bay(): StructureDoc {
  let st = emptyStructure();
  for (const x of [0, 4, 8]) for (const y of [0, 4]) st = addColumn(st, [x, y]).st;
  st = addBeam(st, [0, 0], [8, 0]).st;
  st = addBeam(st, [0, 4], [8, 4]).st;
  for (const x of [0, 4, 8]) st = addBeam(st, [x, 0], [x, 4]).st;
  st = addSlab(st, [0, 0], [4, 4]).st;
  st = addSlab(st, [4, 0], [8, 4]).st;
  return st;
}

function doc(st: StructureDoc | null): ProjectDoc {
  return {
    schema: PROJECT_SCHEMA, name: 't', levels: [{ name: 'Plinth', z: 0, kind: 'plinth', sheet: 'p' }, { name: 'Roof', z: 3, kind: 'roof' }],
    sheets: { p: { nodes: { n1: { x: 0, y: 0 }, n2: { x: 8, y: 0 } }, walls: { w1: { a: 'n1', b: 'n2', t: 0.23 } } } },
    structure: st,
  };
}

describe('catalog', () => {
  it('lists every type under a group, with a badge', () => {
    for (const fam of CATALOG.families) {
      const n = groupsOf(fam).reduce((k, g) => k + g.types.length, 0);
      expect(n).toBe(CATALOG.types.filter((t) => t.family === fam).length);
    }
    expect(badge(typeInfo('col.rc.tied')!)).toBe('Designed');
    expect(badge(typeInfo('col.rc.helical')!)).toBe('Designed');          // designed since phase E
    expect(badge(typeInfo('fdn.pile.cap')!)).toBe('Designed');            // designed since phase G3
    expect(badge(typeInfo('fdn.raft.beam_slab')!)).toBe('Planned · phase G');
  });

  it('resolves default and auto types as the engine does', () => {
    const d = doc(null);
    expect(resolveType(d, 'column', 'default').key).toBe('col.rc.tied');
    expect(resolveType(d, 'footing', undefined)).toMatchObject({ key: 'fdn.isolated.pad', source: 'auto' });
    expect(resolveType(d, 'slab', 'default', 'cantilever').key).toBe('slab.cantilever');
    expect(resolveType(d, 'column', 'col.steel')).toMatchObject({ key: 'col.steel', source: 'user' });
    expect(findType('col.rc.h')?.key).toBe('col.rc.helical');
    expect(findType('Strap (cantilever)')?.key).toBe('fdn.strap');
  });

  it('parses parameter values with their limits', () => {
    const b = paramOf(typeInfo('col.rc.tied')!, 'b')!;
    expect(parseParam(b, '450')).toEqual({ value: 0.45 });
    expect(parseParam(b, 'auto')).toEqual({ value: 'auto' });
    expect(parseParam(b, '0.1')).toHaveProperty('error');
    const end = paramOf(typeInfo('beam.rc')!, 'end_a')!;
    expect(parseParam(end, 'PINNED')).toEqual({ value: 'pinned' });
    expect(parseParam(end, 'hinged')).toHaveProperty('error');
  });
});

describe('structure edits', () => {
  it('adds columns with their own footing and locks what the user adds', () => {
    const st = bay();
    expect(Object.keys(st.columns!)).toEqual(['C1', 'C2', 'C3', 'C4', 'C5', 'C6']);
    expect(footingOf(st, 'C4')).toBe('F4');
    expect(st.columns!.C1.locked).toBe(true);
    expect(() => addColumn(st, [0.3, 0])).toThrow(/0.6 m/);
    expect(gridsOf(st)).toEqual({ x: [['1', 0], ['2', 4], ['3', 8]], y: [['A', 0], ['B', 4]] });
  });

  it('splits a beam where columns stand on it, and a beam drawn onto the middle of another', () => {
    const st = bay();
    // the 8 m beams were split at the middle columns
    const along0 = Object.values(st.beams!).filter((b) => b.y1 === 0 && b.y2 === 0);
    expect(along0).toHaveLength(2);
    // a column dropped on the middle of a beam splits it too
    const { st: s2 } = addColumn(st, [2, 0]);
    expect(Object.values(s2.beams!).filter((b) => b.y1 === 0 && b.y2 === 0)).toHaveLength(3);
    // a secondary beam from mid-span to mid-span splits both carrying beams
    const { st: s3, ids } = addBeam(st, [2, 0], [2, 4]);
    expect(ids).toHaveLength(1);
    expect(Object.values(s3.beams!).filter((b) => b.y1 === 4 && b.y2 === 4)).toHaveLength(3);
    expect(checkStructure(doc(s3)).filter((i) => i.code === 'GEO-SPLIT')).toEqual([]);
  });

  it('moves a column with the beam ends and slab corners on it', () => {
    const st = bay();
    const moved = moveMembers(st, { columns: ['C3'] }, [0.5, 0]);   // C3 is at (4, 0)
    expect(moved.columns!.C3).toMatchObject({ x: 4.5, y: 0, locked: true });
    const touching = Object.values(moved.beams!).filter((b) => (b.x1 === 4.5 && b.y1 === 0) || (b.x2 === 4.5 && b.y2 === 0));
    expect(touching.length).toBe(3);
    expect(moved.source).toBe('manual');
  });

  it('erases a column with its footing, and keeps a combined footing for the rest', () => {
    let st = bay();
    st = combineFootings(st, ['C1', 'C3']).st;
    const fid = footingOf(st, 'C1')!;
    expect(st.footings![fid].columns).toEqual(['C1', 'C3']);
    expect(footingOf(st, 'C3')).toBe(fid);
    const gone = eraseMembers(st, { columns: ['C1', 'C2'] });
    expect(gone.footings![fid].columns).toEqual(['C3']);
    expect(footingOf(gone, 'C2')).toBeNull();
    const back = splitFooting(st, fid);
    expect(footingOf(back, 'C1')).not.toBe(footingOf(back, 'C3'));
  });

  it('rotates, sets types, parameters and shapes', () => {
    let st = setParam(bay(), 'column', ['C1'], 'b', 0.35);
    expect(st.columns!.C1).toMatchObject({ b: 0.35, params: { b: 0.35 } });
    st = rotateColumns(st, ['C1']);
    expect(st.columns!.C1).toMatchObject({ b: 0.45, d: 0.35, params: { d: 0.35 } });
    st = setParam(st, 'column', ['C1'], 'd', 'auto');
    expect(st.columns!.C1.params).toEqual({});
    st = setType(st, 'column', ['C2'], 'col.rc.helical', typeInfo('col.rc.helical')!);
    expect(checkStructure(doc(st)).some((i) => i.code === 'TYP-SHAPE' && i.sel.columns?.includes('C2'))).toBe(true);
    st = setShape(st, ['C2'], 'circle', [0.45]);
    expect(st.columns!.C2).toMatchObject({ shape: 'circle', b: 0.45, d: 0.45 });
    expect(checkStructure(doc(st)).some((i) => i.code === 'TYP-SHAPE')).toBe(false);
    expect(checkStructure(doc(st)).some((i) => i.code === 'TYP-STATUS' && i.sel.columns?.includes('C2'))).toBe(false);   // a designed type
    expect(checkStructure(doc(st)).some((i) => i.code === 'SHP-STATUS')).toBe(false);                                      // circles are designed
    st = setType(st, 'column', ['C2'], 'col.steel', typeInfo('col.steel')!);
    expect(checkStructure(doc(st)).some((i) => i.code === 'TYP-STATUS' && i.sel.columns?.includes('C2'))).toBe(true);
    st = setLocked(st, { columns: ['C2'] }, false);
    expect(st.columns!.C2.locked).toBe(false);
  });
});

describe('check model', () => {
  it('finds no errors in a closed frame', () => {
    expect(checkStructure(doc(bay())).filter((i) => i.severity === 'error')).toEqual([]);
  });

  it('reports slab edges with no beam, skewed beams and lone columns', () => {
    let st = bay();
    st = eraseMembers(st, { beams: Object.entries(st.beams!).filter(([, b]) => b.x1 === 8 && b.x2 === 8).map(([k]) => k) });
    st = addBeam(st, [0, 0], [3, 2]).st;
    st = addColumn(st, [20, 20]).st;
    const codes = checkStructure(doc(st)).map((i) => i.code);
    expect(codes).toContain('GEO-EDGE');
    expect(codes).toContain('GEO-SKEW');
    expect(codes).toContain('GEO-LONE');
  });

  it('applies the footing rules', () => {
    let st = bay();
    st = setType(st, 'footing', ['F1'], 'fdn.combined.rect', typeInfo('fdn.combined.rect')!);
    expect(checkStructure(doc(st)).some((i) => i.code === 'RUL-TWO+')).toBe(true);
    const { st: s2, id } = combineFootings(st, ['C1', 'C2']);
    const s3 = setType(s2, 'footing', [id], 'fdn.strap', typeInfo('fdn.strap')!);
    expect(checkStructure(doc(s3)).filter((i) => i.code.startsWith('RUL-'))).toEqual([]);
    const s4 = setType(s2, 'footing', [id], 'fdn.raft.flat', typeInfo('fdn.raft.flat')!);
    expect(checkStructure(doc(s4)).some((i) => i.code === 'RUL-ALL')).toBe(true);
    const s5 = setParam(st, 'footing', ['F2'], 'Bx', 9);
    expect(checkStructure(doc(s5)).some((i) => i.code === 'PAR-RANGE')).toBe(true);
  });

  it('gives a designed footing type its own parameters only, as the engine does', () => {
    const names = (key: string) => paramsFor('footing', typeInfo(key)!).map((p) => p.name);
    expect(names('fdn.isolated.pad')).toEqual(['Bx', 'By', 'D']);
    expect(names('fdn.combined.rect')).toEqual(expect.arrayContaining(['Bx', 'By', 'D']));
    expect(names('fdn.strap')).toEqual(expect.arrayContaining(['D', 'strap_b', 'strap_D']));
    expect(names('fdn.strap')).not.toContain('Bx');
    expect(names('fdn.combined.trapezoidal')).not.toContain('By');
    expect(names('fdn.raft.flat')).toEqual(['D', 'method', 'proj']);  // designed (phases G1, G2): thickness, the rigid or flexible method and the projection
    expect(names('fdn.strip.column')).toEqual(['B', 'D', 'proj']);    // designed (phase G2): a beam on springs of its own width, depth and projection
    expect(names('fdn.raft.beam_slab')).toEqual(['Bx', 'By', 'D']);   // planned: the family sizes, for reference
    expect(names('fdn.pile.cap')).toEqual(['pile', 'Dp', 'L', 'n', 'D']); // designed (phase G3): pile type, diameter, length, number and the cap depth
    expect(names('slab.ribbed')).toEqual(['t', 'bw', 's', 'Df', 'block']);   // designed (phase G5): depth, rib width, spacing, topping, filler blocks
    expect(names('slab.waffle_flat')).toContain('head');                         // the solid head round each column
  });

  it('takes the family sizes on any type, as the engine does', () => {
    let st = combineFootings(bay(), ['C1', 'C2']).st;
    const fid = Object.keys(st.footings ?? {}).find((k) => (st.footings ?? {})[k].columns.length === 2)!;
    st = setParam(st, 'footing', [fid], 'D', 600);
    st = setType(st, 'footing', [fid], 'fdn.strap', typeInfo('fdn.strap')!);
    expect((st.footings ?? {})[fid].params).toMatchObject({ D: 600 });
    expect(checkStructure(doc(st)).filter((i) => i.code.startsWith('PAR-'))).toEqual([]);
    expect(paramFor('slab', typeInfo('slab.waffle')!, 't')?.unit).toBe('mm');
    expect(paramFor('column', typeInfo('col.steel')!, 'b')?.max).toBe(0.9);      // the column's b runs to a circle's 0.90 m
    expect(paramFor('beam', typeInfo('beam.rc')!, 'Bx')).toBeUndefined();
  });

  it('every catalogue type can be given to a member of its family', () => {
    const base = bay();
    for (const t of CATALOG.types) {
      const id = { column: 'C1', beam: 'B1', slab: 'S1', footing: 'F1' }[t.family];
      const st = setType(base, t.family, [id], t.key, t);
      const m = (st[`${t.family}s` as 'columns'] ?? {})[id];
      expect(m.type).toBe(t.key);
      const issues = checkStructure(doc(st));
      if (t.status !== 'designed') expect(issues.some((i) => i.code === 'TYP-STATUS')).toBe(true);
    }
  });
});

describe('archKey', () => {
  it('changes with the walls, not with the structure or key order', () => {
    const d = doc(bay());
    const k = archKey(d);
    expect(archKey({ ...d, structure: null })).toBe(k);
    const reordered = { ...d, sheets: { p: { walls: d.sheets.p.walls, nodes: d.sheets.p.nodes } } };
    expect(archKey(reordered)).toBe(k);
    const moved = { ...d, sheets: { p: { ...d.sheets.p, nodes: { ...d.sheets.p.nodes, n2: { x: 9, y: 0 } } } } };
    expect(archKey(moved)).not.toBe(k);
  });
});
