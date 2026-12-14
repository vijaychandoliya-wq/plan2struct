/**
 * The member type catalogue: every footing, column, beam and slab type the engine knows, with its
 * status, parameters and compatibility rules. catalog.json is generated from the engine's registry
 * (`python -m p2s schema`), so the viewer works without a server and cannot drift from the engine.
 */
import raw from './catalog.json';
import type { ProjectDoc } from '../draft/model';

export type Family = 'footing' | 'column' | 'beam' | 'slab';
export type Status = 'designed' | 'checked' | 'flagged' | 'planned';

export interface ParamInfo {
  name: string;
  label: string;
  unit: string;
  default: number | string | null;
  min: number | null;
  max: number | null;
  choices: string[];
  help: string;
  clause: string;
  status: Status;
  phase: string;
}

export interface TypeInfo {
  key: string;
  family: Family;
  label: string;
  group: string;
  status: Status;
  target: Status;
  phase: string;
  params: ParamInfo[];
  shapes: string[];
  codes: string[];
  analysis: string;
  summary: string;
  rules: string[];
}

export interface Catalog {
  schema: string;
  families: Family[];
  defaults: Record<Family, string>;
  rules: Record<string, { text: string; clause: string }>;
  types: TypeInfo[];
  shapes: { key: string; label: string; families: Family[]; status: Status; phase: string }[];
}

export const CATALOG = raw as unknown as Catalog;
const BY_KEY = new Map(CATALOG.types.map((t) => [t.key, t]));

export const FAMILY_LABEL: Record<Family, string> = { footing: 'Footing', column: 'Column', beam: 'Beam', slab: 'Slab' };

export function typeInfo(key: string): TypeInfo | undefined {
  return BY_KEY.get(key);
}

/** What `auto` resolves to today, per family; slabs depend on the panel's kind. */
const AUTO: Record<Family, string> = { footing: 'fdn.isolated.pad', column: 'col.rc.tied', beam: 'beam.rc', slab: 'slab.auto' };

export interface Resolved {
  key: string;
  info: TypeInfo;
  source: 'user' | 'default' | 'auto';
}

/** The type a member takes: its own when set, else the project default, else the engine's choice. */
export function resolveType(doc: Pick<ProjectDoc, 'defaults'>, family: Family, own: string | undefined, slabKind?: string): Resolved {
  if (own && own !== 'default' && BY_KEY.has(own)) return { key: own, info: BY_KEY.get(own)!, source: 'user' };
  if (family === 'slab' && slabKind === 'cantilever') return { key: 'slab.cantilever', info: BY_KEY.get('slab.cantilever')!, source: 'auto' };
  const d = doc.defaults?.[family] ?? CATALOG.defaults[family];
  if (d && d !== 'auto' && BY_KEY.has(d)) return { key: d, info: BY_KEY.get(d)!, source: 'default' };
  return { key: AUTO[family], info: BY_KEY.get(AUTO[family])!, source: 'auto' };
}

/** The types of a family in menu order, grouped as the catalogue groups them. */
export function groupsOf(family: Family): { group: string; types: TypeInfo[] }[] {
  const out: { group: string; types: TypeInfo[] }[] = [];
  for (const t of CATALOG.types) {
    if (t.family !== family) continue;
    const g = out.find((x) => x.group === t.group);
    if (g) g.types.push(t);
    else out.push({ group: t.group, types: [t] });
  }
  return out;
}

export const STATUS_TEXT: Record<Status, string> = {
  designed: 'Designed',
  checked: 'Checked only',
  flagged: 'Flagged',
  planned: 'Planned',
};

/** The badge for a type: its status, and the phase it is due in when it is not designed yet. */
export function badge(t: TypeInfo): string {
  return t.status === 'designed' ? STATUS_TEXT.designed : `${STATUS_TEXT[t.status]}${t.phase ? ` · phase ${t.phase}` : ''}`;
}

/** A parameter of a type, by name. */
export function paramOf(t: TypeInfo, name: string): ParamInfo | undefined {
  return t.params.find((p) => p.name.toLowerCase() === name.toLowerCase());
}

/** Sizes a member of any type can have fixed, with the limits of the family's designed type
 *  (the engine's FAMILY_SIZES and SIZED_BY). */
export const FAMILY_SIZES: Record<Family, string[]> = { column: ['b', 'd'], beam: ['b', 'D'], slab: ['t'], footing: ['Bx', 'By', 'D'] };
const SIZED_BY: Record<Family, string> = { column: 'col.rc.tied', beam: 'beam.rc', slab: 'slab.auto', footing: 'fdn.isolated.pad' };

/** The parameters a member of this type can carry. A designed type takes the ones it declares and no others (the
 *  engine's rule: a strap footing has no Bx or By); any other type takes its own, then the family's sizes it lacks. */
export function paramsFor(family: Family, t: TypeInfo): ParamInfo[] {
  if (t.status === 'designed' && t.params.length) return t.params;
  const own = new Set(t.params.map((p) => p.name));
  const sizes = (BY_KEY.get(SIZED_BY[family])?.params ?? []).filter((p) => FAMILY_SIZES[family].includes(p.name) && !own.has(p.name));
  return [...t.params, ...sizes];
}

/** A parameter a member of this type can carry, by name. */
export function paramFor(family: Family, t: TypeInfo, name: string): ParamInfo | undefined {
  return paramsFor(family, t).find((p) => p.name.toLowerCase() === name.toLowerCase());
}

/** Find a type by key, a unique key prefix, or its label (for the TYPE command). */
export function findType(word: string, family?: Family): TypeInfo | null {
  const w = word.toLowerCase();
  const pool = CATALOG.types.filter((t) => !family || t.family === family);
  const exact = pool.find((t) => t.key.toLowerCase() === w || t.label.toLowerCase() === w);
  if (exact) return exact;
  const pre = pool.filter((t) => t.key.toLowerCase().startsWith(w));
  return pre.length === 1 ? pre[0] : null;
}

/** Parameters with a unit of mm are kept in mm; the rest in their own unit. */
export function fmtParam(p: ParamInfo, v: number | string): string {
  if (typeof v === 'string') return v;
  return p.unit === 'mm' ? `${Math.round(v)} mm` : p.unit === 'm' ? `${+v.toFixed(3)} m` : `${v}`;
}

/** A value typed for a parameter, checked against its limits and choices. Returns the value or an error. */
export function parseParam(p: ParamInfo, text: string): { value: number | string } | { error: string } {
  const t = text.trim();
  if (t.toLowerCase() === 'auto') return { value: 'auto' };
  if (p.choices.length) {
    const hit = p.choices.find((c) => c.toLowerCase() === t.toLowerCase());
    return hit ? { value: hit } : { error: `${p.label} is one of ${p.choices.join(', ')}` };
  }
  let v = Number(t);
  if (!Number.isFinite(v)) return { error: `${p.label} takes a number in ${p.unit}, or AUTO` };
  // a size in m typed in mm (e.g. 450 for 0.45 m) is taken as mm
  if (p.unit === 'm' && v > 20) v /= 1000;
  if (p.min !== null && v < p.min) return { error: `${p.label} is at least ${p.min} ${p.unit}` };
  if (p.max !== null && v > p.max) return { error: `${p.label} is at most ${p.max} ${p.unit}` };
  return { value: v };
}
