import type { ColorMode } from '../lib';
import type { ThemeMode, ThemePreference } from '../theme/palette';
import type { Level } from '../types';
import type { SchedKind } from '../views/SchedulesView';
import { LAYERS, type Aids, type LayerKey, type Tab, type ViewPreset } from './types';
import { STYLES } from '../draft/kernel/openings';
import { ZONE_KINDS, type ToolId } from '../draft/tools';
import type { FrameToolId } from '../frame/useFrame';
import { CATALOG } from '../frame/catalog';

export type Workspace = 'draft' | 'frame' | 'results';

/** What the draft workspace offers the command line. */
export interface DraftCommands {
  /** a tool is running: typed text goes to it first */
  running: boolean;
  /** what the running tool asks for */
  prompt: string;
  start(tool: ToolId, args: string[]): string[];
  input(line: string): CommandResult | null;
  enter(): CommandResult | null;
  cancel(): boolean;
  undo(): string;
  redo(): string;
  ortho(on: boolean | 'toggle'): string;
  polar(step: number | 'toggle' | false): string;
  newDoc(template: string | null): string;
  addStorey(): string;
  templates: string[];
  exportDoc(): string;
  /** download a sheet as an architectural DXF (needs the server); null: the sheet on screen */
  exportDxf(sheet: string | null): string;
  underlay(args: string[]): string;
  importDxf(force: boolean): string;
  /** save to the Stambh3D server: a new revision, or a new project with `asNew` */
  saveDoc(asNew: boolean): string;
  /** list saved projects, or open one (`id` may be a prefix; `rev` an older revision) */
  projects(id: string | null, rev: number | null, discard: boolean): string;
  check(): string[];
  sheet(name: string | null): string | string[];
  sheets: string[];
  selectAll(): string;
}

/** What the Frame workspace offers the command line. */
export interface FrameCommands {
  running: boolean;
  prompt: string;
  start(tool: FrameToolId, args: string[]): string[];
  input(line: string): CommandResult | null;
  enter(): CommandResult | null;
  cancel(): boolean;
  autoframe(): string;
  design(): string;
  erase(): string;
  rotate(): string;
  lock(args: string[], on: boolean): string;
  type(args: string[]): string;
  set(args: string[]): string;
  shape(args: string[]): string;
  ends(args: string[]): string;
  defaults(args: string[]): string;
  select(args: string[]): string;
  footing(args: string[]): string;
  check(): string[];
  colorBy(mode: 'type' | 'plain'): string;
  nextIssue(step: 1 | -1): string;
  selectAll(): string;
}

/** What the command line can drive. App supplies it; every handler returns its message. */
export interface CommandContext {
  levels: Level[];
  level: string;
  setLevel(name: string): void;
  goTab(t: Tab): void;
  zoom(k: number): void;
  fit(): void;
  find(id: string): string;
  setLayers(keys: LayerKey[], on: boolean | 'toggle'): string;
  setColorMode(m: ColorMode): void;
  setTheme(p: ThemePreference): void;
  setCanvas(m: ThemeMode): void;
  preset(p: ViewPreset): void;
  setAid(a: keyof Aids, on: boolean | 'toggle'): string;
  openFile(): void;
  clear(): void;
  nextIssue(step: 1 | -1): string;
  schedule(k: SchedKind): void;
  modeCount: number;
  setMode(n: number | null): string;
  workspace: Workspace;
  setWorkspace(w: Workspace): string;
  draft: DraftCommands;
  frame: FrameCommands;
  /** the line to repeat when Enter is pressed on an empty command line */
  lastCommand?: string;
}

export interface CommandSpec {
  name: string;
  alias: string[];
  usage: string;
  help: string;
  /** completions for argument `i` (0-based) */
  args?: (ctx: CommandContext, i: number) => string[];
  run: (args: string[], ctx: CommandContext) => string | string[];
}

const ONOFF = ['ON', 'OFF'];
const PRESETS: ViewPreset[] = ['iso', 'top', 'front', 'side'];
const KINDS: SchedKind[] = ['columns', 'beams', 'slabs', 'footings', 'lintels', 'punching', 'quantities'];

const norm = (s: string) => s.trim().toLowerCase();

/** Exact match first, then a unique prefix. */
function pick<T extends string>(word: string, options: readonly T[]): T | null {
  const w = norm(word);
  const exact = options.find((o) => norm(o) === w);
  if (exact) return exact;
  const pre = options.filter((o) => norm(o).startsWith(w));
  return pre.length === 1 ? pre[0] : null;
}

function onOff(word: string | undefined): boolean | 'toggle' | null {
  if (!word) return 'toggle';
  const w = norm(word);
  if (w === 'on' || w === '1' || w === 'yes') return true;
  if (w === 'off' || w === '0' || w === 'no') return false;
  return null;
}

function layerKeys(word: string): LayerKey[] | null {
  const w = norm(word);
  if (w === 'all' || w === '*') return LAYERS.map((l) => l.key);
  const hit = LAYERS.find((l) => l.key === w || norm(l.code) === w || norm(l.label) === w);
  if (hit) return [hit.key];
  const pre = LAYERS.filter((l) => l.key.startsWith(w) || norm(l.code).startsWith(w));
  return pre.length === 1 ? [pre[0].key] : null;
}

function aid(a: keyof Aids, label: string, alias: string[]): CommandSpec {
  return {
    name: label,
    alias,
    usage: `${label} [ON|OFF]`,
    help: `Turn the drawing ${a === 'crosshair' ? 'crosshair cursor' : a === 'snap' ? 'object snap' : 'grid'} on or off`,
    args: () => ONOFF,
    run: ([w], ctx) => {
      const v = onOff(w);
      if (v === null) return `Expected ON or OFF, got "${w}".`;
      return ctx.setAid(a, v);
    },
  };
}

export const COMMANDS: CommandSpec[] = [
  {
    name: 'HELP', alias: ['?'], usage: 'HELP', help: 'List the commands',
    run: () => [
      'Commands (aliases in brackets):',
      ...COMMANDS.filter((c) => c.name !== 'HELP').map((c) => `  ${c.usage.padEnd(30)} ${c.help}${c.alias.length ? `  [${c.alias.join(', ')}]` : ''}`),
      'Tab completes, ↑/↓ recall earlier commands, Esc cancels.',
    ],
  },
  {
    name: 'OPEN', alias: ['O'], usage: 'OPEN', help: 'Open a results.json or a project.json',
    run: (_, ctx) => { ctx.openFile(); return 'Choose a results.json or project.json…'; },
  },
  {
    name: 'LEVEL', alias: ['LV'], usage: 'LEVEL [name|UP|DOWN]', help: 'Set the plan level, or list them',
    args: (ctx) => [...ctx.levels.map((l) => l.name), 'UP', 'DOWN'],
    run: (args, ctx) => {
      const names = ctx.levels.map((l) => l.name);
      const cur = names.indexOf(ctx.level);
      if (!args.length) {
        return ['Levels:', ...ctx.levels.map((l) => `  ${l.name === ctx.level ? '●' : ' '} ${l.name.padEnd(14)} ${l.kind.padEnd(11)} z = ${l.z.toFixed(3)} m`)];
      }
      const w = args.join(' ');
      let target: string | null = null;
      if (norm(w) === 'up' || w === '+') target = names[Math.min(names.length - 1, cur + 1)] ?? null;
      else if (norm(w) === 'down' || w === '-') target = names[Math.max(0, cur - 1)] ?? null;
      else target = pick(w, names);
      if (!target) return `No level "${w}". Levels: ${names.join(', ')}.`;
      ctx.setLevel(target);
      ctx.goTab('plan');
      return `Level: ${target}`;
    },
  },
  {
    name: 'PLAN', alias: ['PL'], usage: 'PLAN', help: 'Show the plan (model space)',
    run: (_, ctx) => { ctx.goTab('plan'); return 'Plan'; },
  },
  {
    name: '3D', alias: ['3DVIEW'], usage: '3D [ISO|TOP|FRONT|SIDE]', help: 'Show the 3D model',
    args: () => PRESETS.map((p) => p.toUpperCase()),
    run: ([w], ctx) => {
      ctx.goTab('3d');
      if (!w) return '3D model';
      const p = pick(norm(w), PRESETS);
      if (!p) return `Expected ISO, TOP, FRONT or SIDE, got "${w}".`;
      ctx.preset(p);
      return `3D model, ${p} view`;
    },
  },
  {
    name: 'VIEW', alias: ['V'], usage: 'VIEW ISO|TOP|FRONT|SIDE', help: 'Set the 3D camera',
    args: () => PRESETS.map((p) => p.toUpperCase()),
    run: ([w], ctx) => {
      const p = w ? pick(norm(w), PRESETS) : null;
      if (!p) return 'Usage: VIEW ISO|TOP|FRONT|SIDE';
      ctx.goTab('3d');
      ctx.preset(p);
      return `3D model, ${p} view`;
    },
  },
  {
    name: 'ANALYSIS', alias: ['AN'], usage: 'ANALYSIS', help: 'Show the analysis report',
    run: (_, ctx) => { ctx.goTab('analysis'); return 'Analysis report'; },
  },
  {
    name: 'SCHEDULE', alias: ['SCH'], usage: 'SCHEDULE [COLUMNS|BEAMS|SLABS|FOOTINGS|LINTELS|QUANTITIES]', help: 'Show a member schedule',
    args: () => KINDS.map((k) => k.toUpperCase()),
    run: ([w], ctx) => {
      if (!w) { ctx.goTab('schedules'); return 'Schedules'; }
      const k = pick(norm(w), KINDS);
      if (!k) return `No schedule "${w}". Choose ${KINDS.join(', ')}.`;
      ctx.schedule(k);
      return `Schedule: ${k}`;
    },
  },
  {
    name: 'NOTES', alias: ['NO'], usage: 'NOTES', help: 'Show engine notes and limitations',
    run: (_, ctx) => { ctx.goTab('notes'); return 'Notes'; },
  },
  {
    name: 'ZOOM', alias: ['Z'], usage: 'ZOOM [E|IN|OUT|factor]', help: 'Zoom the plan or 3D view (default: extents)',
    args: () => ['E', 'IN', 'OUT'],
    run: ([w], ctx) => {
      const v = norm(w ?? 'e');
      if (v === 'e' || v === 'extents' || v === 'all' || v === 'a') { ctx.fit(); return 'Zoom: extents'; }
      if (v === 'in' || v === '+') { ctx.zoom(1.5); return 'Zoom: in'; }
      if (v === 'out' || v === '-') { ctx.zoom(1 / 1.5); return 'Zoom: out'; }
      const k = Number(v.replace(/x$/, ''));
      if (Number.isFinite(k) && k > 0) { ctx.zoom(k); return `Zoom: ×${k}`; }
      return 'Usage: ZOOM [E|IN|OUT|factor]';
    },
  },
  {
    name: 'FIND', alias: ['F'], usage: 'FIND <member id>', help: 'Select a member and locate it',
    run: (args, ctx) => (args.length ? ctx.find(args.join(' ')) : 'Usage: FIND <member id>, e.g. FIND C4'),
  },
  {
    name: 'NEXT', alias: ['N'], usage: 'NEXT', help: 'Go to the next failing or advisory member',
    run: (_, ctx) => ctx.nextIssue(1),
  },
  {
    name: 'PREVIOUS', alias: ['PREV'], usage: 'PREVIOUS', help: 'Go to the previous failing or advisory member',
    run: (_, ctx) => ctx.nextIssue(-1),
  },
  {
    name: 'CLEAR', alias: ['DESELECT'], usage: 'CLEAR', help: 'Clear the selection',
    run: (_, ctx) => { ctx.clear(); return 'Selection cleared'; },
  },
  {
    name: 'LAYER', alias: ['LA'], usage: 'LAYER <name|ALL> [ON|OFF]', help: 'Show, hide or toggle a layer',
    args: (_, i) => (i === 0 ? [...LAYERS.map((l) => l.code), 'ALL'] : i === 1 ? ONOFF : []),
    run: (args, ctx) => {
      if (!args.length) return ['Layers:', ...LAYERS.map((l) => `  ${l.code.padEnd(8)} ${l.label}`), 'Usage: LAYER <name|ALL> [ON|OFF]'];
      const keys = layerKeys(args[0]);
      if (!keys) return `No layer "${args[0]}". Layers: ${LAYERS.map((l) => l.code).join(', ')}.`;
      const v = onOff(args[1]);
      if (v === null) return `Expected ON or OFF, got "${args[1]}".`;
      return ctx.setLayers(keys, v);
    },
  },
  {
    name: 'COLOR', alias: ['COLOUR', 'COL'], usage: 'COLOR UTIL|STATUS|TYPE|PLAIN', help: 'Colour members by utilisation or status (Results), or by type (Frame)',
    args: (ctx) => (ctx.workspace === 'frame' ? ['TYPE', 'PLAIN'] : ['UTIL', 'STATUS']),
    run: ([w], ctx) => {
      const v = norm(w ?? '');
      if (ctx.workspace === 'frame') {
        if (v.startsWith('t')) return ctx.frame.colorBy('type');
        if (v.startsWith('p') || v.startsWith('n')) return ctx.frame.colorBy('plain');
        return 'Usage: COLOR TYPE|PLAIN';
      }
      if (v.startsWith('u')) { ctx.setColorMode('util'); return 'Colour by utilisation'; }
      if (v.startsWith('s')) { ctx.setColorMode('status'); return 'Colour by status'; }
      return 'Usage: COLOR UTIL|STATUS';
    },
  },
  aid('grid', 'GRID', ['G']),
  aid('snap', 'SNAP', ['OSNAP', 'OS']),
  aid('crosshair', 'CROSSHAIR', ['XH']),
  {
    name: 'MODE', alias: ['MS'], usage: 'MODE <n>|OFF', help: 'Animate a mode shape in 3D',
    args: (ctx) => [...Array.from({ length: ctx.modeCount }, (_, i) => String(i + 1)), 'OFF'],
    run: ([w], ctx) => {
      if (!ctx.modeCount) return 'This results file has no mode shapes.';
      if (!w || norm(w) === 'off') return ctx.setMode(null);
      const n = Number(w);
      if (!Number.isInteger(n) || n < 1 || n > ctx.modeCount) return `Choose a mode from 1 to ${ctx.modeCount}, or OFF.`;
      return ctx.setMode(n - 1);
    },
  },
  {
    name: 'THEME', alias: ['TH'], usage: 'THEME LIGHT|DARK|SYSTEM', help: 'Set the interface theme',
    args: () => ['LIGHT', 'DARK', 'SYSTEM'],
    run: ([w], ctx) => {
      const v = w ? pick(norm(w), ['light', 'dark', 'system'] as const) : null;
      if (!v) return 'Usage: THEME LIGHT|DARK|SYSTEM';
      ctx.setTheme(v);
      return `Theme: ${v}`;
    },
  },
  {
    name: 'BACKGROUND', alias: ['BG'], usage: 'BACKGROUND DARK|LIGHT', help: 'Model-space background',
    args: () => ['DARK', 'LIGHT'],
    run: ([w], ctx) => {
      const v = w ? pick(norm(w), ['dark', 'light'] as const) : null;
      if (!v) return 'Usage: BACKGROUND DARK|LIGHT';
      ctx.setCanvas(v);
      return `Model space: ${v}`;
    },
  },
];

/* ---------------- draft workspace ---------------- */

function tool(name: string, alias: string[], id: ToolId, usage: string, help: string, args?: CommandSpec['args']): CommandSpec {
  return {
    name, alias, usage, help, args,
    run: (a, ctx) => {
      if (ctx.workspace !== 'frame') return ctx.draft.start(id, a);
      // the modify verbs that also make sense on the structure
      if (id === 'move') return ctx.frame.start('move', a);
      if (id === 'rotate') return ctx.frame.rotate();
      if (id === 'erase') return ctx.frame.erase();
      return `${name} draws the plan: DRAW switches to the Draw workspace.`;
    },
  };
}

/** Run a Frame command, switching to the Frame workspace first if needed. */
function inFrame(ctx: CommandContext, fn: () => string | string[]): string[] {
  const pre = ctx.workspace === 'frame' ? [] : [ctx.setWorkspace('frame')];
  const r = fn();
  return [...pre, ...(Array.isArray(r) ? r : [r])];
}

function frameTool(name: string, alias: string[], id: FrameToolId, usage: string, help: string, args?: CommandSpec['args']): CommandSpec {
  return { name, alias, usage, help, args, run: (a, ctx) => inFrame(ctx, () => ctx.frame.start(id, a)) };
}

const STYLE_TAGS = (kind: string) => Object.keys(STYLES).filter((k) => STYLES[k].kind === kind);

COMMANDS.push(
  {
    name: 'DRAW', alias: ['DRAFT', 'DF', 'EDIT'], usage: 'DRAW', help: 'Draw or edit the plan (Draw workspace)',
    run: (_, ctx) => ctx.setWorkspace('draft'),
  },
  {
    name: 'FRAME', alias: ['FR', 'STRUCTURE'], usage: 'FRAME', help: 'Edit the structure and member types (Frame workspace)',
    run: (_, ctx) => ctx.setWorkspace('frame'),
  },
  {
    name: 'RESULTS', alias: ['RES'], usage: 'RESULTS', help: 'Review design results (Results workspace)',
    run: (_, ctx) => ctx.setWorkspace('results'),
  },
  tool('WALL', ['W'], 'wall', 'WALL [thickness mm]', 'Draw walls on their centre-lines'),
  tool('ROOMRECT', ['RR', 'RECT'], 'roomrect', 'ROOMRECT', 'Draw a rectangular room from two corners'),
  tool('DOOR', ['DR'], 'door', 'DOOR [D1|D2|MD|width]', 'Place doors on walls', () => STYLE_TAGS('door')),
  tool('WINDOW', ['WN', 'WIN'], 'window', 'WINDOW [W1|W2|V1|width]', 'Place windows on walls', () => STYLE_TAGS('window')),
  tool('OPENING', ['OP'], 'opening', 'OPENING [width]', 'Place plain openings on walls'),
  tool('ROOM', ['RM'], 'room', 'ROOM', 'Name a closed room'),
  tool('ZONE', ['ZN'], 'zone', `ZONE [${ZONE_KINDS.join('|').toUpperCase()}]`, 'Mark a balcony, stair, lift, parking or plot area', () => ZONE_KINDS.map((k) => k.toUpperCase())),
  tool('MOVE', ['M'], 'move', 'MOVE', 'Move the selection'),
  tool('COPY', ['CO', 'CP'], 'copy', 'COPY', 'Copy the selection'),
  tool('ROTATE', ['RO'], 'rotate', 'ROTATE', 'Rotate the selection'),
  tool('MIRROR', ['MI'], 'mirror', 'MIRROR', 'Mirror the selection'),
  tool('OFFSET', ['OF'], 'offset', 'OFFSET [distance]', 'Copy a wall at a distance'),
  tool('TRIM', ['TR'], 'trim', 'TRIM', 'Cut a wall back to another'),
  tool('EXTEND', ['EX'], 'extend', 'EXTEND', 'Extend a wall to another'),
  tool('SPLIT', ['BR', 'BREAK'], 'split', 'SPLIT', 'Split a wall at a point'),
  tool('JOIN', ['J'], 'join', 'JOIN', 'Join two walls in line'),
  tool('ERASE', ['E', 'DEL'], 'erase', 'ERASE', 'Erase the selection, or pick things to erase'),
  {
    name: 'SELECT', alias: ['SEL'], usage: 'SELECT [ALL]', help: 'End the running tool; SELECT ALL picks the whole sheet',
    args: () => ['ALL'],
    run: (args, ctx) => {
      if (ctx.workspace === 'frame') return ctx.frame.select(args);
      if (ctx.workspace !== 'draft') return args.length ? ctx.find(args.join(' ')) : 'Usage: SELECT <member id>';
      if (args[0] && norm(args[0]) === 'all') return ctx.draft.selectAll();
      ctx.draft.cancel();
      return 'Select';
    },
  },
  { name: 'UNDO', alias: ['U'], usage: 'UNDO', help: 'Undo the last edit (Ctrl+Z)', run: (_, ctx) => ctx.draft.undo() },
  { name: 'REDO', alias: [], usage: 'REDO', help: 'Redo (Ctrl+Y)', run: (_, ctx) => ctx.draft.redo() },
  {
    name: 'ORTHO', alias: ['OR'], usage: 'ORTHO [ON|OFF]', help: 'Keep new walls on the X and Y axes (F8)', args: () => ONOFF,
    run: ([w], ctx) => {
      const v = onOff(w);
      return v === null ? `Expected ON or OFF, got "${w}".` : ctx.draft.ortho(v);
    },
  },
  {
    name: 'POLAR', alias: ['PO'], usage: 'POLAR [15|30|45|90|OFF]', help: 'Track angles in steps (F10)', args: () => ['15', '30', '45', '90', 'OFF'],
    run: ([w], ctx) => {
      if (!w) return ctx.draft.polar('toggle');
      if (norm(w) === 'off') return ctx.draft.polar(false);
      const v = Number(w);
      return v > 0 && v <= 90 ? ctx.draft.polar(v) : 'Usage: POLAR [15|30|45|90|OFF]';
    },
  },
  { name: 'CHECK', alias: ['CK'], usage: 'CHECK', help: 'Check the plan (Draw) or the structure and its types (Frame)', run: (_, ctx) => (ctx.workspace === 'frame' ? ctx.frame.check() : ctx.draft.check()) },
  {
    name: 'SHEET', alias: ['SH'], usage: 'SHEET [name]', help: 'Draw on another sheet, or list them', args: (ctx) => ctx.draft.sheets,
    run: (args, ctx) => ctx.draft.sheet(args.length ? args.join(' ') : null),
  },
  {
    name: 'NEW', alias: [], usage: 'NEW [BLANK|1BHK|2BHK|3BHK|SHOPS|G4]', help: 'Start a project from a template (UNDO brings the old one back)',
    args: (ctx) => ctx.draft.templates,
    run: (args, ctx) => ctx.draft.newDoc(args.length ? args.join(' ') : null),
  },
  { name: 'STOREY', alias: ['LEVEL+', 'ADDLEVEL'], usage: 'STOREY', help: 'Add a 3 m storey under the roof', run: (_, ctx) => ctx.draft.addStorey() },
  {
    name: 'EXPORT', alias: ['SAVEAS'], usage: 'EXPORT [DXF [sheet]]',
    help: 'Download the project as project.json, or a sheet as an architectural DXF (EXPORT DXF)',
    run: (args, ctx) => (args[0]?.toUpperCase() === 'DXF' ? ctx.draft.exportDxf(args[1] ?? null) : ctx.draft.exportDoc()),
  },
  {
    name: 'UNDERLAY', alias: ['UL', 'TRACE'], usage: 'UNDERLAY [ON | OFF | FADE n | ROTATE deg | RESET | STOREY name | REMOVE]',
    help: 'Put a DXF, an architect\'s IFC or an image under this sheet to trace over',
    args: () => ['ON', 'OFF', 'FADE', 'ROTATE', 'RESET', 'STOREY', 'REMOVE'],
    run: (args, ctx) => ctx.draft.underlay(args),
  },
  { name: 'CALIBRATE', alias: ['CAL'], usage: 'CALIBRATE', help: 'Scale the underlay: pick two points and type their real distance', run: (a, ctx) => ctx.draft.start('calibrate', a) },
  { name: 'ALIGN', alias: ['UA'], usage: 'ALIGN', help: 'Move the underlay: pick a point on it, then where it belongs', run: (a, ctx) => ctx.draft.start('ualign', a) },
  { name: 'IMPORT', alias: ['IM'], usage: 'IMPORT [!]', help: "Put the DXF or IFC underlay's walls, openings and room names on this sheet", run: (a, ctx) => ctx.draft.importDxf(a[0] === '!') },
  {
    name: 'SAVE', alias: [], usage: 'SAVE [NEW]', help: 'Save to the Stambh3D server as a new revision (NEW: as a new project)',
    args: () => ['NEW'],
    run: (args, ctx) => ctx.draft.saveDoc(args[0]?.toUpperCase() === 'NEW'),
  },
  {
    name: 'PROJECTS', alias: ['PJ'], usage: 'PROJECTS [id [revision]] [!]', help: 'List projects saved on the server, or open one (! drops unsaved changes)',
    run: (args, ctx) => {
      const discard = args.includes('!');
      const rest = args.filter((a) => a !== '!');
      const rev = rest[1] !== undefined ? Number(rest[1]) : null;
      if (rev !== null && !(Number.isInteger(rev) && rev > 0)) return 'Revision is a whole number, e.g. PROJECTS 3f2a 2';
      return ctx.draft.projects(rest[0] ?? null, rev, discard);
    },
  },
);

/* ---------------- frame workspace ---------------- */

COMMANDS.push(
  {
    name: 'AUTOFRAME', alias: ['AF'], usage: 'AUTOFRAME', help: 'Frame the plan: columns, beams, slabs and footings (needs the server)',
    run: (_, ctx) => inFrame(ctx, () => ctx.frame.autoframe()),
  },
  {
    name: 'REGEN', alias: ['REGENERATE', 'RG'], usage: 'REGEN', help: 'Frame the plan again, keeping locked members',
    run: (_, ctx) => inFrame(ctx, () => ctx.frame.autoframe()),
  },
  frameTool('COLUMN', ['CN'], 'column', 'COLUMN', 'Place columns'),
  frameTool('BEAM', ['BM'], 'beam', 'BEAM [PLINTH]', 'Draw beams along X or Y, point to point', () => ['PLINTH']),
  frameTool('SLAB', ['SB'], 'slab', 'SLAB', 'Draw a slab panel from two corners'),
  {
    name: 'TYPE', alias: ['TY'], usage: 'TYPE [members] <type|DEFAULT>', help: 'Give members a type, e.g. TYPE C4 col.rc.helical',
    args: () => ['DEFAULT', ...CATALOG.types.map((t) => t.key)],
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.type(a)),
  },
  {
    name: 'SET', alias: [], usage: 'SET [members] <param> <value|AUTO>', help: 'Fix a parameter, or hand it back to the engine (AUTO)',
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.set(a)),
  },
  {
    name: 'SHAPE', alias: [], usage: 'SHAPE [columns] CIRCLE [D] | RECT [b [d]]', help: 'Column shape and size',
    args: () => ['CIRCLE', 'RECT'],
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.shape(a)),
  },
  {
    name: 'ENDS', alias: [], usage: 'ENDS [beams] <start> [far]', help: 'Beam end conditions: AUTO (rigid), PINNED or FREE',
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.ends(a)),
  },
  {
    name: 'LOCK', alias: ['LK'], usage: 'LOCK [members]', help: 'Keep members as they are when the structure is regenerated',
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.lock(a, true)),
  },
  {
    name: 'UNLOCK', alias: ['ULK'], usage: 'UNLOCK [members]', help: 'Let Regenerate replace members',
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.lock(a, false)),
  },
  {
    name: 'FOOTING', alias: ['FT'], usage: 'FOOTING COMBINE|SPLIT', help: 'One footing under the selected columns, or split a shared one',
    args: () => ['COMBINE', 'SPLIT'],
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.footing(a)),
  },
  {
    name: 'DEFAULTS', alias: ['DEF'], usage: 'DEFAULTS [family type|AUTO]', help: 'Project default type per member family',
    args: () => ['FOOTING', 'COLUMN', 'BEAM', 'SLAB'],
    run: (a, ctx) => inFrame(ctx, () => ctx.frame.defaults(a)),
  },
  {
    name: 'DESIGN', alias: ['DS', 'RUN'], usage: 'DESIGN', help: 'Save, then design this revision on the server and show the results',
    run: (_, ctx) => ctx.frame.design(),
  },
);

function findCommand(word: string): CommandSpec | null {
  const w = word.toUpperCase();
  const exact = COMMANDS.find((c) => c.name === w || c.alias.includes(w));
  if (exact) return exact;
  const pre = COMMANDS.filter((c) => c.name.startsWith(w));
  return pre.length === 1 ? pre[0] : null;
}

export interface CommandResult {
  ok: boolean;
  out: string[];
}

export function execute(line: string, ctx: CommandContext): CommandResult {
  if (ctx.workspace === 'draft' && ctx.draft.running) {
    const r = ctx.draft.input(line);
    if (r) return r;
  }
  if (ctx.workspace === 'frame' && ctx.frame.running) {
    const r = ctx.frame.input(line);
    if (r) return r;
  }
  const [head, ...args] = line.trim().split(/\s+/);
  if (!head) return { ok: true, out: [] };
  const cmd = findCommand(head);
  if (!cmd) return { ok: false, out: [`Unknown command "${head.toUpperCase()}". Type HELP for the list.`] };
  const r = cmd.run(args, ctx);
  return { ok: true, out: Array.isArray(r) ? r : [r] };
}

export interface Suggestion {
  /** the whole line after completion */
  value: string;
  label: string;
  help: string;
}

/** Completions for the line as typed: command names first, then the arguments of the command. */
export function suggest(line: string, ctx: CommandContext): Suggestion[] {
  const m = /^(\S*)(\s+(.*))?$/.exec(line.trimStart());
  if (!m) return [];
  const head = m[1];
  if (m[2] === undefined) {
    if (!head) return [];
    const w = head.toUpperCase();
    return COMMANDS.filter((c) => c.name.startsWith(w) || c.alias.some((a) => a.startsWith(w)))
      .slice(0, 8)
      .map((c) => ({ value: `${c.name} `, label: c.usage, help: c.help }));
  }
  const cmd = findCommand(head);
  if (!cmd?.args) return [];
  const rest = m[3] ?? '';
  const parts = rest.split(/\s+/);
  const last = parts.pop() ?? '';
  // LEVEL takes a name with spaces: complete on the whole remainder.
  const whole = cmd.name === 'LEVEL';
  const typed = norm(whole ? rest : last);
  const i = whole ? 0 : parts.length;
  // Only LAYER takes a second argument.
  if (i > 0 && cmd.name !== 'LAYER') return [];
  const prefix = `${cmd.name} ${whole ? '' : parts.map((p) => `${p} `).join('')}`;
  return cmd.args(ctx, i)
    .filter((a) => norm(a).startsWith(typed) && norm(a) !== typed)
    .slice(0, 8)
    .map((a) => ({ value: `${prefix}${a}`, label: a, help: cmd.usage }));
}
