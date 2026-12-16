/** Edits to the project's levels and sheets. Each returns a new document or throws a readable
 *  error, so the store can apply it as one undoable step. */
import type { LevelSpec, PlanGraph, ProjectDoc } from './model';

const ORDINAL = ['First', 'Second', 'Third', 'Fourth', 'Fifth', 'Sixth', 'Seventh', 'Eighth', 'Ninth', 'Tenth', 'Eleventh', 'Twelfth'];

const byZ = (ls: LevelSpec[]) => [...ls].sort((a, b) => a.z - b.z);

/** The rules the engine enforces on levels, checked before the document changes. */
export function checkLevels(doc: ProjectDoc): void {
  const names = new Set<string>();
  const zs = new Set<number>();
  for (const l of doc.levels) {
    const n = l.name.trim();
    if (!n) throw new Error('a level needs a name');
    if (names.has(n)) throw new Error(`two levels are called ${n}`);
    if (n.toLowerCase() === 'foundation') throw new Error("'Foundation' is added below the plinth by the engine; use another name");
    const z = Math.round(l.z * 1000);
    if (zs.has(z)) throw new Error(`two levels are at z = ${l.z} m`);
    names.add(n);
    zs.add(z);
    if (l.sheet && !doc.sheets[l.sheet]) throw new Error(`level ${n}: there is no sheet ${l.sheet}`);
  }
  const plinths = doc.levels.filter((l) => l.kind === 'plinth');
  if (plinths.length !== 1) throw new Error('the project needs exactly one plinth level');
  const sorted = byZ(doc.levels);
  if (sorted[0].kind !== 'plinth') throw new Error('the plinth must be the lowest level');
}

const done = (doc: ProjectDoc): ProjectDoc => {
  const d = { ...doc, levels: byZ(doc.levels) };
  checkLevels(d);
  return d;
};

/** Add a storey on top of the highest floor; the roof and anything above it move up. */
export function addStorey(doc: ProjectDoc, height = 3.0): ProjectDoc {
  const ls = byZ(doc.levels);
  const roofIdx = ls.findIndex((l) => l.kind === 'roof');
  const below = roofIdx > 0 ? ls[roofIdx - 1] : ls[ls.length - 1];
  const z = +(below.z + height).toFixed(4);
  const used = new Set(ls.map((l) => l.name));
  const floors = ls.filter((l) => l.kind === 'floor').length;
  let name = ORDINAL[floors] ?? `Floor ${floors + 1}`;
  for (let i = 2; used.has(name); i++) name = `Floor ${floors + i}`;
  const sheet = below.kind === 'plinth' ? below.sheet ?? null : below.sheet ?? null;
  const levels = ls.map((l) => (roofIdx >= 0 && l.z >= ls[roofIdx].z ? { ...l, z: +(l.z + height).toFixed(4) } : l));
  levels.push({ name, z, kind: 'floor', sheet });
  return done({ ...doc, levels });
}

export function removeLevel(doc: ProjectDoc, name: string): ProjectDoc {
  const l = doc.levels.find((x) => x.name === name);
  if (!l) throw new Error(`no level ${name}`);
  if (l.kind === 'plinth') throw new Error('the plinth level cannot be removed');
  if (doc.tank?.level === name) throw new Error(`the water tank stands on ${name}; move it first`);
  return done({ ...doc, levels: doc.levels.filter((x) => x.name !== name) });
}

export function setLevel(doc: ProjectDoc, name: string, patch: Partial<LevelSpec>): ProjectDoc {
  const i = doc.levels.findIndex((x) => x.name === name);
  if (i < 0) throw new Error(`no level ${name}`);
  const next = { ...doc.levels[i], ...patch };
  if (patch.name !== undefined) next.name = patch.name.trim();
  const levels = doc.levels.map((l, k) => (k === i ? next : l));
  const tank = doc.tank && patch.name && doc.tank.level === name ? { ...doc.tank, level: next.name } : doc.tank;
  return done({ ...doc, levels, tank });
}

const SHEET_NAME = /^[A-Za-z0-9][A-Za-z0-9 _-]{0,31}$/;

export function addSheet(doc: ProjectDoc, name: string, copyFrom?: string): ProjectDoc {
  const n = name.trim();
  if (!SHEET_NAME.test(n)) throw new Error('a sheet name is 1–32 letters, digits, spaces, - or _');
  if (doc.sheets[n]) throw new Error(`there is already a sheet ${n}`);
  const src: PlanGraph = copyFrom ? doc.sheets[copyFrom] ?? {} : {};
  return { ...doc, sheets: { ...doc.sheets, [n]: structuredClone(src) } };
}

export function renameSheet(doc: ProjectDoc, from: string, to: string): ProjectDoc {
  const n = to.trim();
  if (n === from) return doc;
  if (!SHEET_NAME.test(n)) throw new Error('a sheet name is 1–32 letters, digits, spaces, - or _');
  if (doc.sheets[n]) throw new Error(`there is already a sheet ${n}`);
  const sheets: Record<string, PlanGraph> = {};
  for (const [k, v] of Object.entries(doc.sheets)) sheets[k === from ? n : k] = v;
  return {
    ...doc,
    sheets,
    levels: doc.levels.map((l) => (l.sheet === from ? { ...l, sheet: n } : l)),
    structure_sheet: doc.structure_sheet === from ? n : doc.structure_sheet,
  };
}

export function removeSheet(doc: ProjectDoc, name: string): ProjectDoc {
  if (!doc.sheets[name]) throw new Error(`no sheet ${name}`);
  if (Object.keys(doc.sheets).length === 1) throw new Error('a project needs at least one sheet');
  const on = doc.levels.filter((l) => l.sheet === name).map((l) => l.name);
  if (on.length) throw new Error(`levels ${on.join(', ')} stand on ${name}; give them another sheet first`);
  const sheets = { ...doc.sheets };
  delete sheets[name];
  return { ...doc, sheets, structure_sheet: doc.structure_sheet === name ? Object.keys(sheets)[0] : doc.structure_sheet };
}

/** The level below a level, or null for the plinth. */
export function levelBelow(doc: ProjectDoc, name: string): LevelSpec | null {
  const ls = byZ(doc.levels);
  const i = ls.findIndex((l) => l.name === name);
  return i > 0 ? ls[i - 1] : null;
}

export { byZ as sortLevels };
