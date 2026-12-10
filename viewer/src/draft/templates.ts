/**
 * Starting points for a new project: a blank sheet, house plans, a row of shops, and the G+4
 * sample. Plans are written as wall centre-lines, openings by a point on their wall, and room
 * names by a point inside the room, then built with the kernel so they obey its rules.
 */
import { STYLES, addOpening, addRoom, addWall, addZone, emptySheet, fitOpening, rectPoly, wallAt, type Sheet, type Vec, type ZoneKind } from './kernel';
import { PROJECT_SCHEMA, type ProjectDoc } from './model';
import { toGraph } from './store';

export type TemplateKey = 'blank' | '1bhk' | '2bhk' | '3bhk' | 'shops' | 'g4';

export interface TemplateInfo {
  key: TemplateKey;
  label: string;
  help: string;
}

export const TEMPLATES: TemplateInfo[] = [
  { key: 'blank', label: 'Blank', help: 'One empty sheet; plinth, first floor and roof' },
  { key: '1bhk', label: '1BHK house', help: '7.8 × 7.2 m, ground + 1, living, bedroom, kitchen, toilet, utility' },
  { key: '2bhk', label: '2BHK house', help: '10.8 × 8.4 m, ground + 1, two bedrooms and a balcony' },
  { key: '3bhk', label: '3BHK house', help: '12.0 × 10.2 m, ground + 1, three bedrooms off a passage' },
  { key: 'shops', label: 'Row of shops', help: '18 × 12 m, three 6 m shops, 4 m storeys' },
  { key: 'g4', label: 'G+4 apartments (sample)', help: 'The bundled sample: stilt parking and four floors of two 2BHK flats' },
];

interface PlanSpec {
  /** x0, y0, x1, y1, thickness (default 230 mm) */
  walls: [number, number, number, number, number?][];
  /** a style from STYLES at a point on its wall */
  openings: [string, number, number][];
  rooms: [string, number, number][];
  zones?: [ZoneKind, number, number, number, number][];
}

/** Build a sheet from a spec; throws if a piece does not fit, so a broken template fails its test. */
export function buildSheet(spec: PlanSpec): Sheet {
  let s = emptySheet();
  for (const [x0, y0, x1, y1, t = 0.23] of spec.walls) s = addWall(s, [x0, y0], [x1, y1], t).sheet;
  for (const [tag, x, y] of spec.openings) {
    const st = STYLES[tag];
    const at: Vec = [x, y];
    const hit = wallAt(s, at, 0.01);
    if (!hit) throw new Error(`template: no wall under ${tag} at ${x}, ${y}`);
    const fit = fitOpening(s, hit.wall, hit.d, st.width);
    if (!fit) throw new Error(`template: ${tag} at ${x}, ${y} does not fit`);
    s = addOpening(s, { wall: hit.wall, kind: st.kind, start: fit.start, end: fit.end, sill: st.sill, head: st.head }).sheet;
  }
  for (const [name, x, y] of spec.rooms) s = addRoom(s, [x, y], name).sheet;
  for (const [kind, x0, y0, x1, y1] of spec.zones ?? []) s = addZone(s, kind, rectPoly([x0, y0], [x1, y1])).sheet;
  return s;
}

const T2 = 0.115;

const PLANS: Record<'1bhk' | '2bhk' | '3bhk' | 'shops', PlanSpec> = {
  '1bhk': {
    walls: [
      [0, 0, 7.8, 0], [7.8, 0, 7.8, 7.2], [7.8, 7.2, 0, 7.2], [0, 7.2, 0, 0],
      [0, 4.2, 7.8, 4.2],
      [4.5, 0, 4.5, 4.2, T2], [4.5, 4.2, 4.5, 7.2, T2], [6.3, 4.2, 6.3, 7.2, T2],
    ],
    openings: [
      ['MD', 1.8, 0], ['W2', 0, 2.1], ['W1', 7.8, 2.1], ['W2', 2.25, 7.2],
      ['D1', 3.6, 4.2], ['D1', 4.5, 3.0], ['D2', 5.4, 4.2], ['D2', 7.05, 4.2], ['V1', 5.4, 7.2], ['V1', 7.05, 7.2],
    ],
    rooms: [['Living', 2.25, 2.1], ['Kitchen', 6.15, 2.1], ['Bedroom', 2.25, 5.7], ['Toilet', 5.4, 5.7], ['Utility', 7.05, 5.7]],
  },
  '2bhk': {
    walls: [
      [0, 0, 10.8, 0], [10.8, 0, 10.8, 8.4], [10.8, 8.4, 0, 8.4], [0, 8.4, 0, 0],
      [0, 4.8, 10.8, 4.8],
      [7.2, 0, 7.2, 4.8], [4.2, 4.8, 4.2, 8.4], [6.0, 4.8, 6.0, 8.4, T2],
    ],
    openings: [
      ['MD', 1.8, 0], ['W2', 0, 2.4], ['W2', 4.8, 0], ['W1', 9.0, 0], ['W1', 10.8, 2.4], ['D1', 7.2, 3.6],
      ['D1', 3.3, 4.8], ['D2', 5.1, 4.8], ['D1', 6.6, 4.8],
      ['W2', 2.1, 8.4], ['V1', 5.1, 8.4], ['W2', 8.4, 8.4], ['W1', 10.8, 6.6],
    ],
    rooms: [['Living', 3.6, 2.4], ['Kitchen', 9.0, 2.4], ['Bedroom 1', 2.1, 6.6], ['Toilet', 5.1, 6.6], ['Bedroom 2', 8.4, 6.6]],
    zones: [['balcony', 6.0, 8.4, 10.8, 9.6]],
  },
  '3bhk': {
    walls: [
      [0, 0, 12, 0], [12, 0, 12, 10.2], [12, 10.2, 0, 10.2], [0, 10.2, 0, 0],
      [0, 4.5, 12, 4.5], [0, 5.7, 12, 5.7],
      [6.6, 0, 6.6, 4.5], [9.6, 0, 9.6, 4.5, T2],
      [4.2, 5.7, 4.2, 10.2], [5.7, 5.7, 5.7, 10.2, T2], [9.0, 5.7, 9.0, 10.2],
    ],
    openings: [
      ['MD', 1.5, 0], ['W2', 4.5, 0], ['W1', 8.1, 0], ['V1', 10.8, 0], ['W2', 0, 2.25],
      ['O1', 3.3, 4.5], ['D1', 8.1, 4.5], ['D2', 10.8, 4.5],
      ['D1', 3.0, 5.7], ['D2', 4.95, 5.7], ['D1', 7.35, 5.7], ['D1', 10.5, 5.7],
      ['W2', 2.1, 10.2], ['V1', 4.95, 10.2], ['W2', 7.35, 10.2], ['W2', 10.5, 10.2], ['W1', 12, 7.95], ['W1', 0, 7.95],
    ],
    rooms: [
      ['Living', 3.3, 2.25], ['Kitchen', 8.1, 2.25], ['Toilet 2', 10.8, 2.25], ['Passage', 9.0, 5.1],
      ['Bedroom 1', 2.1, 7.95], ['Toilet 1', 4.95, 7.95], ['Bedroom 2', 7.35, 7.95], ['Bedroom 3', 10.5, 7.95],
    ],
  },
  shops: {
    walls: [
      [0, 0, 18, 0], [18, 0, 18, 12], [18, 12, 0, 12], [0, 12, 0, 0],
      [6, 0, 6, 12], [12, 0, 12, 12],
    ],
    openings: [
      ['O1', 1.6, 0], ['O1', 4.4, 0], ['O1', 7.6, 0], ['O1', 10.4, 0], ['O1', 13.6, 0], ['O1', 16.4, 0],
      ['W1', 3, 12], ['W1', 9, 12], ['W1', 15, 12],
    ],
    rooms: [['Shop 1', 3, 6], ['Shop 2', 9, 6], ['Shop 3', 15, 6]],
  },
};

function houseDoc(name: string, sheet: Sheet, storey: number): ProjectDoc {
  return {
    schema: PROJECT_SCHEMA,
    id: null,
    name,
    revision: 0,
    units: 'm',
    levels: [
      { name: 'Plinth', z: 0, kind: 'plinth', sheet: 'plan' },
      { name: 'First', z: storey, kind: 'floor', sheet: 'plan' },
      { name: 'Roof', z: 2 * storey, kind: 'roof', sheet: null },
    ],
    sheets: { plan: toGraph(sheet) },
    structure_sheet: 'plan',
    parapet_height: 1,
  };
}

/** A template as a project document. The G+4 sample comes from the server, so this is async. */
export async function templateDoc(key: TemplateKey, blank: () => ProjectDoc): Promise<ProjectDoc> {
  switch (key) {
    case 'blank': return blank();
    case '1bhk': return houseDoc('1BHK house', buildSheet(PLANS['1bhk']), 3.0);
    case '2bhk': return houseDoc('2BHK house', buildSheet(PLANS['2bhk']), 3.0);
    case '3bhk': return houseDoc('3BHK house', buildSheet(PLANS['3bhk']), 3.0);
    case 'shops': return houseDoc('Row of shops', buildSheet(PLANS.shops), 4.0);
    case 'g4': {
      const r = await fetch('./sample/project.json');
      if (!r.ok) throw new Error(`could not load the sample project (HTTP ${r.status})`);
      return (await r.json()) as ProjectDoc;
    }
  }
}

export const templateKey = (word: string): TemplateKey | null => {
  const w = word.toLowerCase().replace(/[^a-z0-9]/g, '');
  const hit = TEMPLATES.find((t) => t.key === w || t.label.toLowerCase().replace(/[^a-z0-9]/g, '').startsWith(w));
  return w === 'g4' || w === 'sample' ? 'g4' : hit?.key ?? null;
};

export const PLAN_SPECS = PLANS;
