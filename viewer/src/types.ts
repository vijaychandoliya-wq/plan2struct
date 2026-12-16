/**
 * Types for the Stambh3D engine output, schemas `plan2struct/results@1` and `@2`.
 * results@2 only adds fields (member types, parameters, classification, geometry3d),
 * all optional here so results@1 files still load.
 *
 * Written against a real results.json (engine 0.1.0). Units, unless noted:
 *   plan coordinates, levels, storey heights ........ m
 *   member sizes inside design arrays (b, d, D, L) .. mm
 *   forces ........................................... kN
 *   moments .......................................... kN·m
 *   steel areas ...................................... mm²
 *   pressures / loads per area ....................... kN/m²
 *
 * The exporter rounds every float to 4 dp and writes non-finite floats as
 * `null`, so a few numeric fields that can be missing are typed `number | null`.
 */

export const SCHEMA_ID = 'plan2struct/results@2';
/** Every results schema this viewer reads. */
export const SCHEMA_IDS: readonly string[] = ['plan2struct/results@1', SCHEMA_ID];

/* ---- results@2: member types ---------------------------------------- */

/** user: set on the member; default: the project's default for the family; auto: chosen by the engine. */
export type TypeSource = 'user' | 'default' | 'auto';

/** A sized parameter: `auto` = sized by the engine, `fixed` = set by the user. */
export interface ParamValue {
  value: number | string;
  mode: 'auto' | 'fixed';
}

export interface TypeAssignment {
  /** a key of /api/catalog, e.g. "fdn.isolated.pad" */
  type: string;
  type_label?: string;
  type_source: TypeSource;
  type_reason: string;
}

/** Fields results@2 adds to every column, beam, slab and footing. */
export interface Typed extends Partial<TypeAssignment> {
  /** units as the member's own fields: columns and beams m, slab t and footing D mm, footing Bx/By m */
  params?: Record<string, ParamValue>;
}

export type XY = [number, number];

/** Absolute coordinates in m, so a viewer can draw any member type without knowing it. */
export type Geometry3D =
  | { kind: 'prism'; storeys: { level: string; z0: number; z1: number; profile: XY[] }[] }
  | { kind: 'beam'; path: XY[]; levels: { level: string; z_top: number; b: number; D: number }[] }
  | { kind: 'slab'; z_top: number; t: number; poly: XY[]; drop?: number; rib?: { kind: 'oneway' | 'waffle'; bw: number; s: number; df: number; head: number; along: 'X' | 'Y' | 'both' } }
  | { kind: 'box'; z_top: number; depth: number; profile: XY[] };

export interface TypesSummary {
  catalog: string;
  defaults: Record<string, string> | null;
  families: Record<string, TypeAssignment>;
}

/** One code check. `warn: true` with `ok: false` is an advisory, not a failure. */
export interface Check {
  ok: boolean;
  text: string;
  warn?: boolean;
}

/** Engine status strings seen in the design modules: ok | fail | combine (footings). */
export type MemberStatus = 'ok' | 'fail' | 'combine' | (string & {});

export type LevelKind = 'foundation' | 'plinth' | 'floor' | 'roof';

export interface Level {
  name: string;
  /** Level of the floor, m (top of footing for Foundation). */
  z: number;
  kind: LevelKind | (string & {});
  /** Architectural sheet whose walls stand on this level; null for Foundation. */
  sheet: string | null;
  /** Height of the storey above this level, m. */
  storey_height: number;
}

export interface DesignBasis {
  zone: string;
  soil: number;
  importance: number;
  response_reduction: number;
  frame_type: string;
  basic_wind_speed: number;
  terrain: number;
  force_coefficient: number;
  sbc: number;
  sbc_seismic_increase: number;
  /** phase G1: subgrade modulus of a 300 mm plate, kN/m³ (IS 2950 App. B); 0 or absent = derived from the SBC and marked assumed */
  ks?: number;
  /** phase G1: how ks scales with the foundation width, and which IS 1904 settlement limits apply */
  soil_kind?: 'granular' | 'cohesive' | (string & {});
  /** phase G1: analyse the building on soil springs under the columns, from the footing sizes, instead of fixed bases */
  soil_springs?: boolean;
  /** phase G3: the soil profile for bored piles, top down from the pile cut-off level (design basis; absent = none given) */
  pile_layers?: PileLayer[];
  /** phase G3: safe load of a tested pile, kN (IS 2911 Part 4); 0 or absent = the static formula on pile_layers */
  pile_capacity?: number;
  fck_beam: number;
  fck_column: number;
  fck_slab: number;
  fck_footing: number;
  fy: number;
  exposure: string;
  cover_slab: number;
  cover_beam: number;
  cover_column: number;
  cover_footing: number;
  floor_finish: number;
  terrace_finish: number;
  sunk_fill: number;
  /** phase F2: kN/m³, fill over a slab dropped by a set depth */
  sunk_density?: number;
  stair_dead: number;
  wall_material: string;
  open_storey_factor: number;
  max_span: number;
  foundation_depth: number;
  footing_thickness_min: number;
  min_column: [number, number];
  /** phase F2: IS 13920 cl 9 joint shear check, and column growth to pass it */
  joint_shear?: boolean;
  [extra: string]: unknown;
}

/** [x0, y0, x1, y1] in metres. */
export type Rect = [number, number, number, number];

export interface Tank {
  level: string;
  /** kN/m² */
  load: number;
  note: string;
  rect: Rect;
}

export interface Project {
  name: string;
  basis: DesignBasis;
  levels: Level[];
  plot: Rect | null;
  structure_sheet?: string;
  tank: Tank | null;
  /** Slab thickness per level name, m. */
  slab_thickness: Record<string, number>;
}

export interface Opening {
  kind: 'door' | 'window' | 'opening' | (string & {});
  /** Distance along the wall from (x1, y1), m. */
  start: number;
  end: number;
  sill: number;
  head: number;
}

export interface Wall {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  /** thickness, m */
  t: number;
  openings: Opening[];
}

export interface DrawingLabel {
  text: string;
  x: number;
  y: number;
}

export interface Drawing {
  walls: Wall[];
  labels: DrawingLabel[];
  /** Layer name (e.g. A-PLOT, A-STAIR) to rectangles. Entries may be null. */
  rects: Record<string, (Rect | null)[]>;
  warnings: string[];
}

/** [grid name, position in m] */
export type GridLine = [string, number];

export interface Grids {
  x: GridLine[];
  y: GridLine[];
}

export interface Panel {
  id: string;
  kind: 'slab' | 'stair' | 'lift' | 'cantilever' | (string & {});
  label: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  occupancy: Record<string, unknown> | string;
  support_beam: string | null;
  edge: string | null;
}

export interface Governing {
  P: number | null;
  Mx: number | null;
  My: number | null;
  combo: string | null;
  end: string | null;
}

export interface TieDetail {
  dia: number;
  s_lo: number;
  s_out: number;
  lo: number;
  legs_long: number;
  legs_short: number;
  /** rectangular ties: the longer hoop leg spacing, mm */
  h?: number;
  Ash: number;
  /** circular columns: closed hoops or one helix */
  kind?: 'hoop' | 'helix';
  /** circular columns: diameter to the outside of the hoop, mm */
  Dk?: number;
  /** helix: the 1.05 factor of IS 456 cl 39.4 was earned */
  bonus?: boolean;
  [extra: string]: unknown;
}

/** How a column's governing load sits against 0.05 of its size (IS 456 cl 39.3, results: per storey). */
export interface LoadingClass {
  class: 'axial' | 'uniaxial' | 'biaxial' | 'tension' | 'none';
  /** mm, eccentricity along X and Y, never below the minimum eccentricity of cl 25.4 */
  ex: number | null;
  ey: number | null;
}

export interface ColumnStorey {
  /** Name of the level at the bottom of this storey. */
  level: string;
  /** e.g. "Plinth to First" */
  storey: string;
  z0: number;
  z1: number;
  /** mm, along global X */
  b: number;
  /** mm, along global Y */
  d: number;
  /** bar mark, e.g. "14-12" (number-diameter) */
  main: string;
  ties: string;
  /** mm² */
  asc: number;
  /** steel percentage */
  p: number;
  /** biaxial interaction ratio, IS 456 cl 39.6 (<= 1 passes) */
  util: number;
  status: MemberStatus;
  governing: Governing;
  Vu: number;
  tie_detail: TieDetail | null;
  checks: Check[];
  /** phase E: axial, uniaxial or biaxial, from the governing load */
  loading?: LoadingClass | null;
  /** results@2: IS 456 cl 25.1.2, from either axis */
  slender?: boolean;
  /** phase F2: the joint at the top of this storey, one row per axis of beams that frame into it (IS 13920 cl 9) */
  joint_shear?: JointShear[];
}

export interface JointShear {
  /** "Level:ColumnId" of the joint, and the level */
  joint: string;
  level: string;
  /** direction of the beams, as for the strong column / weak beam rows */
  dir: 'X' | 'Y' | (string & {});
  /** kN: shear across the joint, and the strength of its concrete */
  Vj: number;
  Vc: number;
  ratio: number;
  ok: boolean;
  /** faces of the joint confined by beams, and the coefficient of sqrt(fck) Aej that gives */
  faces: number;
  coef: number;
  /** mm: effective breadth of the joint, column depth along the beams, effective area */
  bj: number;
  wj: number;
  Aej: number;
  /** kN: pull of the beam bars at 1.25 fy, and the column shear taken off it */
  T: number;
  Vcol: number;
  sway: string;
}

/** A lintel over a wall opening (phase F2). Not a frame member: simply supported in the wall. */
export interface Lintel {
  id: string;
  /** plan sheet the wall is on, and the levels whose walls it serves */
  plan: string;
  levels: string[];
  kind: string;
  /** wall end points, and the opening along it: [x1, y1, x2, y2] in m */
  wall: [number, number, number, number];
  line: [number, number, number, number];
  /** mm */
  wall_t: number;
  span: number;
  bearing?: number;
  b: number;
  D: number;
  d?: number;
  /** m: opening sill and head height; mm: wall above the head */
  sill: number;
  head: number;
  h_above_head: number;
  /** kN·m, kN */
  Mu: number;
  Vu: number;
  R?: number;
  bearing_stress?: number;
  ast_req?: number;
  ast_prov?: number;
  util?: number;
  text: { bottom: string; top: string; stirrups: string };
  status: MemberStatus;
  checks: Check[];
  fail?: string;
}

export interface Column extends Typed {
  id: string;
  x: number;
  y: number;
  /** m, along global X */
  b: number;
  /** m, along global Y */
  d: number;
  reason: string;
  storeys: ColumnStorey[];
  shape?: { kind: 'rect'; b: number; d: number } | { kind: string; [k: string]: unknown };
  classification?: { slender_storeys: string[] };
  geometry3d?: Geometry3D;
}

export interface HogSag {
  hog: number;
  sag: number;
}

export interface BeamLevel {
  level: string;
  z: number;
  /** mm */
  b: number;
  /** mm, overall depth */
  D: number;
  /** centre-to-centre length, mm */
  L: number;
  /** clear span, mm */
  Lc: number;
  bottom: string;
  top_cont: string;
  top_L: string;
  top_R: string;
  stir_end: string;
  stir_mid: string;
  /** mm */
  end_zone: number;
  /** kN·m at left support, mid-span, right support */
  Mu: { L?: HogSag; M?: HogSag; R?: HogSag; [k: string]: HogSag | undefined };
  /** kN */
  Vu: { end: number; mid: number; analysis: number; sway: number };
  /** kN·m */
  Tu: number;
  torsion: boolean;
  /** mm² required */
  req: { top_L: number; top_R: number; top_M: number; bot: number; min: number };
  /** mm² provided */
  prov: { bot: number; top_L: number; top_R: number; top_cont: number };
  /**
   * Steel required / provided (max over positions). Sits near 0.95–1.0 for any
   * economical design, so it is shown but not used for colouring.
   */
  util: number;
  /**
   * Section utilisation = max(Mu / Mu,lim, τv / 0.9 τc,max). Above 1.0 means the
   * section is doubly reinforced or near the shear limit, not that it fails.
   * Added after the first results@1 files; absent in older ones.
   */
  section_util?: number | null;
  status: MemberStatus;
  checks: Check[];
  /** T or L section in sagging (IS 456 cl 23.1.2); absent for a rectangle. Phase F. */
  flange?: BeamFlange;
  /** live-load patterns of the beam's line (IS 456 cl 22.4.1); absent when the line needed none. Phase F. */
  pattern?: BeamPattern;
}

export interface BeamFlange {
  kind: 'T' | 'L';
  /** mm: effective flange width, slab thickness, web width, distance between points of zero moment */
  bf: number;
  Df: number;
  bw: number;
  l0: number;
  /** slab sides acting on the beam (2 = T, 1 = L) */
  sides: number;
  /** mm² tension steel at midspan with the flange, and as a web rectangle */
  ast_flanged: number;
  ast_rect: number;
  /** kN·m limiting moment, web rectangle and flanged */
  mu_lim: [number, number];
  /** mm4 gross inertia of the web rectangle and of the T section, and their ratio (the analysis uses the web) */
  I_web: number;
  I_flanged: number;
  stiffness_ratio: number;
  /** IS 456 Fig 6 modification factor on span/d */
  kf: number;
}

export interface BeamPattern {
  line: string;
  /** this beam's span and the spans in the line */
  span: number;
  of: number;
  /** imposed / dead load, worst span */
  ratio: number;
  patterns: string[];
  /** kN·m maxima with all spans loaded and with the patterns */
  sag: [number, number];
  hog: [number, number];
}

export interface Beam extends Typed {
  id: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  group: 'plinth' | 'floor' | (string & {});
  /** e.g. "H-D", "V-3", "PH-A" */
  line: string;
  on_wall: boolean;
  note: string;
  levels: BeamLevel[];
  shape?: { kind: 'rect'; b: number; D: number } | { kind: string; [k: string]: unknown };
  classification?: {
    continuity: 'continuous' | 'single span' | 'simply supported' | 'cantilever';
    role: 'floor' | 'plinth' | 'spandrel' | 'tie' | (string & {});
    /** phase F2: why the beam has that role */
    role_why?: string | null;
    /** end conditions at (x1, y1) and (x2, y2): rigid | pinned | free */
    ends?: ('rigid' | 'pinned' | 'free')[];
  };
  geometry3d?: Geometry3D;
}

export interface Slab extends Typed {
  id: string;
  level: string;
  kind: 'slab' | 'cantilever' | (string & {});
  /** absent on cantilevers */
  label?: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  /** mm */
  lx: number;
  ly: number;
  /** mm */
  D: number;
  /** IS 456 Table 26 case text, or "cantilever" */
  case: string;
  /** cantilevers only: supported edge N|S|E|W */
  edge?: string | null;
  /** keys differ by kind: x_mid/x_sup/y_mid/y_sup (two-way) or top_main/dist (cantilever) */
  steel: Record<string, string>;
  /** kN·m per m, keys as `steel` (or `support`) */
  Mu: Record<string, number>;
  /** kN/m² factored */
  wu: number;
  /** two-way slabs only */
  continuity?: Partial<Record<'N' | 'S' | 'E' | 'W', boolean>>;
  occupancy?: string;
  status: MemberStatus;
  checks: Check[];
  classification?: { spanning: string };
  geometry3d?: Geometry3D;
  /** phase F2: mm the slab is dropped below the floor, when the user set a depth (0 = flush) */
  sunk?: number;
  /** phase F2: edges where this slab meets a slab at another level; mm is this slab's drop minus the neighbour's */
  steps?: Partial<Record<'N' | 'S' | 'E' | 'W', { mm: number; panels: string[] }>>;
  /** phase F2: one-way panels side by side, designed as a continuous strip */
  continuous?: SlabStrip;
  /** phase G4: a flat slab or plate, designed by the direct design method (IS 456 cl 31) */
  flat?: FlatSlab;
  /** phase G5: a ribbed (one-way joist) or waffle slab, IS 456 cl 30 */
  rib?: RibInfo;
}

/** Bars per rib at one section (phase G5): areas in mm². */
export interface RibBars {
  n: number;
  dia: number;
  area: number;
  req: number;
  nominal?: boolean;
}

/** One direction of ribs (phase G5): moments and shear are per rib, N·mm and N; span, d and bf in mm. */
export interface RibDir {
  span: number;
  support: string;
  bf: number;
  d: number;
  Mu_mid: number;
  Mu_sup: number;
  V: number;
  bottom: RibBars | null;
  top: RibBars | null;
  /** solid band over a support where the ribs alone cannot carry the hogging moment */
  band: { length: number; bars: string | null; dia?: number; spacing?: number; area_per_m: number; from_face: number } | null;
  links: { dia: number; legs: number; spacing: number; zone: number } | null;
}

export interface RibInfo {
  kind: 'oneway' | 'waffle';
  bw: number;
  s: number;
  df: number;
  /** unit weight of permanent filler blocks, kN/m³ (0 = removable forms) */
  block: number;
  D: number;
  /** waffle on columns: side of the square solid head, mm */
  head?: number;
  weight: { slab: number; solid: number; equiv_depth: number };
  /** beam-supported panels: the ribs in the short span direction (x) and, for a waffle, the long (y) */
  dirs?: Partial<Record<'x' | 'y', RibDir>>;
  topping: { ok?: boolean; bars?: string | null; dia?: number; spacing?: number; area?: number; d?: number; Mu?: number };
}

/** Bars for one strip at one section (phase G4): per metre of strip, M in kN·m/m, d in mm, areas in mm²/m. */
export interface FlatBar {
  M: number;
  d: number;
  req: number;
  min: number;
  dia: number;
  s: number;
  area: number;
  spec: string;
  ok: boolean;
  /** negative moment sections: the thickness there, mm (the drop panel's, when there is one) */
  D?: number;
}

/** One direction of a flat panel: the design strip's span and moments, and the bars of the column and middle strips. */
export interface FlatAxis {
  /** mm */
  l1: number;
  l2: number;
  ln: number;
  w_cs: number;
  w_ms: number;
  /** kN·m: the static moment, the design negative moments at the two ends and the positive moment */
  M0: number;
  neg: number[];
  pos: number;
  /** each end: an interior or an exterior support */
  ends: ('int' | 'ext' | string)[];
  alpha_c: number[];
  /** cl 31.4.6: multiplier of the positive moments for pattern loading */
  beta: number;
  cs: { pos: FlatBar; neg: FlatBar[] };
  ms: { pos: FlatBar; neg: FlatBar[] };
}

export interface FlatSlab {
  type: 'plate' | 'slab' | string;
  /** mm projection below the soffit, mm column head size, mm thickness at the drop */
  drop: number;
  head: number;
  D_drop: number;
  x: FlatAxis;
  y: FlatAxis;
  /** reasons the layout is outside the direct design method (cl 31.4.1); empty when inside */
  limits: string[];
  /** the columns whose punching shear this panel's slab takes */
  punch: string[];
  defl: { actual: number; allowed: number; axis: string; ok: boolean };
}

/** Punching shear at a column under a flat slab (IS 456 cl 31.6), phase G4. Stresses in N/mm², forces kN, moments kN·m, lengths mm. */
export interface Punching {
  id: string;
  level: string;
  x: number;
  y: number;
  position: 'interior' | 'edge' | 'corner' | string;
  /** the load combination that governed */
  combo: string;
  support: [number, number];
  d: number;
  b0: number;
  V: number;
  tau: number;
  ks_tc: number;
  tau_max: number;
  tc: number;
  tau_v: number;
  tau_m: number;
  /** the share of the unbalanced moment carried by flexure, per direction */
  alpha: [number, number];
  /** the moment about the centroid of the critical section, per direction */
  M_c: [number, number];
  drop: number;
  /** x0, y0, x1, y1 in m */
  drop_rect?: [number, number, number, number] | null;
  links: { Asv: number; lines: number; reach: number; b0: number; carry: number; fyv: number } | null;
  edge_check: { d: number; b0: number; tau: number; ks_tc: number; V: number; ok: boolean; eta?: number } | null;
  ok: boolean;
  ratio: number;
  continuity?: boolean;
}

export interface SlabStrip {
  /** panel ids in span order, and this panel's place in them */
  chain: string[];
  index: number;
  /** mm, per span */
  spans: number[];
  /** kN·m per m, factored: sagging per span, hogging per support (the two ends are 0) */
  sag: number[];
  hog: number[];
  /** kN per m at the two ends of each span */
  shear: [number, number][];
  /** cl 22.4.1: live-load patterns were run, the arrangements tried, and which one governed each figure */
  patterns: boolean;
  cases: string[];
  governing: { sag: string[]; hog: string[] };
}

/** A raft (phases G1, G2): detail.raft of a fdn.raft.flat footing, by the rigid method or as a plate on springs. */
export interface RaftStrip {
  /** The coordinate of the column line the strip runs along (m), its width (m) and the columns on it. For the flexible
   * method the width is the column strip (half the band) and `band` is the band between the mid-lines. */
  line: number;
  width: number;
  columns: string[];
  /** Largest sagging (bottom tension) and hogging (top tension) moment of the strip, kN·m. */
  Mpos: number;
  Mneg: number;
  band?: [number, number];
  [extra: string]: unknown;
}

/** The plate-on-springs model of a flexible raft (phase G2). */
export interface RaftPlate {
  /** nodes along X and Y, and the element size (m) */
  nodes: [number, number];
  element: [number, number];
  nu: number;
  /** the column strip as a fraction of the band */
  strip_fraction: number;
  /** factored cases in which part of the raft lifted off the soil */
  lifted_cases: number;
  /** mm: the depth the rigid method found, for comparison */
  rigid_D: number;
}

export interface RaftDetail {
  method: 'rigid' | 'flexible' | (string & {});
  plate?: RaftPlate;
  /** m: how far the raft edge stands out from the outer column faces */
  projection: number;
  /** mm: effective depth in each direction */
  d: { x: number; y: number };
  strips: { x: RaftStrip[]; y: RaftStrip[] };
  /** mm² per metre width and the governing moments per metre, kN·m/m, for each direction */
  steel: Record<'x' | 'y', { bottom: number; top: number; Mbot: number; Mtop: number }>;
  /** [diameter mm, spacing mm] of the bars on each face */
  bars: Record<'x' | 'y', { bottom: [number, number]; top: [number, number] }>;
  settlement: { average: number; max: number; limit: number; tilt: number; limit_tilt: number; ks: number; ks_plate: number; assumed: boolean };
  rigidity: { spacing: number; limit: number; lambda: number; rigid: boolean };
}

/** One layer of the pile soil profile (design basis pile_layers). */
export interface PileLayer {
  /** thickness, m */
  t: number;
  kind: 'granular' | 'cohesive' | (string & {});
  /** undrained shear strength cu, kPa (cohesive) */
  c?: number;
  /** friction angle, degrees (granular) */
  phi?: number;
  /** effective unit weight, kN/m³ */
  gamma: number;
  /** SPT N, when given (IS 2911 Annex B-4 and Table 3) */
  N?: number;
  /** Annex C: horizontal subgrade modulus overrides, kN/m³ */
  nh?: number;
  k1?: number;
  K?: number;
  silt?: boolean;
  dry?: boolean;
}

/** One pile of a pile cap: plan position, diameter (mm) and the service reaction under DL+LL (the larger and smaller over the signs of the moments). */
export interface PileRow {
  x: number;
  y: number;
  D: number;
  R_service?: number;
  R_min?: number;
}

/** The piles of a fdn.pile.cap footing (phase G3): detail.piles. Loads in kN, lengths in m, diameters in mm. */
export interface PileDetail {
  type: string;
  n: number;
  D: number;
  L: number;
  spacing: number;
  head: 'fixed' | 'free' | (string & {});
  layout: PileRow[];
  /** "static formula" (IS 2911 Annex B on the soil profile) or "load test" */
  method: string;
  capacity: { Qb: number; Qs: number; Qu: number; Qsafe: number; Tsafe: number; W?: number; tip_ok?: boolean; tip_why?: string; tip_basis?: string; fos?: number; tested?: boolean };
  /** the worst pile load over the combinations, and its utilisation against the safe load (raised 25 % for wind and earthquake) */
  loads: { R_max: number; R_min: number; case: string; util: number };
  lateral: { head: string; ok: boolean; why: string; H_allow?: number; zf?: number; stiffness?: number; factor?: string; behaviour?: string; y_per_kN?: number } | null;
  shaft: { n: number; dia: number; asc: number; p: number; util: number; links: { dia: number; pitch: number } };
  concrete: number;
  length: number;
  fck: number;
}

/** The cap of a fdn.pile.cap footing (phase G3): detail.cap. d in mm, steel areas in mm², forces in kN and kN·m. */
export interface PileCapDetail {
  d: { x: number; y: number };
  lower: 'x' | 'y';
  steel: Record<'x' | 'y', { d: number; b: number; Mu: number; T: number; a_bend: number; a_tie: number; a_min: number; ast: number; governs: string }>;
  bars: Record<'x' | 'y', { dia: number; n: number; spacing: number }>;
  shear: Record<'x' | 'y', { V: number; tau: number; tau_c: number; pt: number }>;
  punch: { tau: number; tau_c: number; Vp: number; b0: number };
  pile_punch: { tau: number; tau_c: number; R: number; b0: number };
  top: { dia: number; spacing: number };
}

/** The soil side of a strip footing, a beam on Winkler springs (phase G2): detail.soil of a fdn.strip.column footing. */
export interface StripSoil {
  /** kN/m³ at the strip's width, and the plate value it came from (assumed when derived from the SBC) */
  ks: number;
  ks_plate: number;
  assumed: boolean;
  /** mm, DL+LL: the largest and smallest settlement under the columns, and the largest difference per metre between neighbours */
  settlement_max: number;
  settlement_min: number;
  differential: number;
  lam: number;
  /** m: the largest column spacing */
  spacing: number;
}

export interface Footing extends Typed {
  id: string;
  column: string;
  x: number;
  y: number;
  /** m */
  Bx: number;
  By: number;
  /** mm */
  D: number;
  bars_x: string;
  bars_y: string;
  /** kN */
  P_service: number;
  Pu: number;
  /** kN/m², factored net upward pressure */
  qu: number;
  combined_with: string[];
  status: MemberStatus;
  checks: Check[];
  shape?: { kind: 'pad'; Bx: number; By: number; D: number } | { kind: string; [k: string]: unknown };
  classification?: { flagged_for: string | null };
  geometry3d?: Geometry3D;
  /** Every column the footing carries. Absent in results written before phase D: then it is [column]. */
  columns?: string[];
  /** Closed plan polygons of the soil-bearing pieces, m: one for a pad, a combined or a trapezoidal footing, two for a strap footing. */
  outlines?: [number, number][][];
  /** A strap footing's beam: centre-line ends (m), width b (m) and depth D (mm). */
  strap?: { x1: number; y1: number; x2: number; y2: number; b: number; D: number } | null;
  /** Soil pressure under DL+LL, kN/m²; uniform when the resultant sits on the centroid. */
  pressure?: { q_max: number; q_min: number; uniform?: boolean; combo?: string };
  /** Strap footing: R1, R2 (kN), e and l (m). Combined footing: the load each column delivers. */
  reactions?: Record<string, unknown>;
  /** Design detail by type: combined and strap footings carry their bars here, a raft carries `raft`. */
  detail?: { raft?: RaftDetail; piles?: PileDetail; cap?: PileCapDetail; method?: string; soil?: StripSoil; length?: number; B0?: number; proj?: number; [extra: string]: unknown };
}

export interface ScwbJoint {
  /** "Level:ColumnId" */
  joint: string;
  dir: 'X' | 'Y' | (string & {});
  Mc: number;
  Mb: number;
  ratio: number;
  ok: boolean;
}

export interface ModalMode {
  mode: number;
  /** s */
  T: number;
  /** mass participation fractions (0..1) */
  mx: number;
  my: number;
  mrz: number;
  sum_x: number;
  sum_y: number;
  dominant: string;
}

export interface SeismicDirection {
  Ta: number;
  Sa_g: number;
  Ah: number;
  VB_static: number;
  VB_min: number;
  VB_rsa: number;
  VB_design: number;
  /** scale applied to the RSA result */
  scale: number;
  /** lateral force per level (same order as seismic.levels), kN */
  Q: number[];
  storey_shear: { level: string; V: number }[];
}

export interface SeismicLevel {
  level: string;
  /** height above base, m */
  h: number;
  /** seismic weight, kN */
  W: number;
  /** centre of mass [x, y], m */
  cm: [number, number];
}

export interface Seismic {
  W: number;
  h: number;
  zone: string;
  Z: number;
  I: number;
  R: number;
  soil: number;
  dynamic_required: boolean;
  X: SeismicDirection;
  Y: SeismicDirection;
  levels: SeismicLevel[];
  [extra: string]: unknown;
}

export interface DriftRow {
  storey: string;
  /** m */
  h: number;
  /** storey drift, m */
  drift_X: number;
  drift_Y: number;
  /** drift / h */
  ratio_X: number;
  ratio_Y: number;
  /** max / average drift (torsional irregularity indicator) */
  torsion_X: number;
  torsion_Y: number;
  ok: boolean;
}

export interface WindRow {
  level: string;
  h: number;
  /** design wind pressure, kN/m² */
  pd_x: number;
  pd_y: number;
  /** kN */
  Fx: number;
  Fy: number;
}

export interface Wind {
  rows: WindRow[];
  Vx: number;
  Vy: number;
  basis: string;
}

export interface Analysis {
  gravity_check: Record<string, { applied: number; reactions: number }>;
  modal: ModalMode[];
  seismic: Seismic;
  drift: DriftRow[];
  wind: Wind | null;
  open_storey: { storey: string; top: string; wall_ratio: number } | null;
}

export interface Model3DElement {
  n1: number;
  n2: number;
  kind: 'column' | 'beam' | (string & {});
  /** "Level:MemberId", e.g. "Foundation:C1" (bottom level for columns) or "Plinth:PB1" */
  tag: string;
}

export interface Model3DMode {
  mode: number;
  T: number;
  /** [dx, dy, dz] per node, normalised so the largest component is 1 */
  disp: [number, number, number][];
}

export interface Model3D {
  /** [x, y, z] in m, z up */
  nodes: [number, number, number][];
  elements: Model3DElement[];
  modes: Model3DMode[];
}

export interface Summary {
  counts: {
    columns: number;
    beam_spans: number;
    beam_designs: number;
    column_designs: number;
    slab_designs: number;
    footings: number;
    lintels?: number;
    levels: number;
  };
  fails: { beams: number; columns: number; slabs: number; footings: number; lintels?: number };
  all_pass: boolean;
  T1: number;
  W: number;
  VB_X: number;
  VB_Y: number;
  max_drift_ratio: number;
  iterations: number;
  converged: boolean;
  seconds: number;
}

export interface HistoryEntry {
  iteration: number;
  /** e.g. "B1@First -> 280x400", "C9 -> 400x450" */
  changes: string[];
  fails: Record<string, number>;
  T1: number;
  W: number;
}

export interface Note {
  severity: 'error' | 'warning' | 'info' | 'limit' | (string & {});
  code: string;
  message: string;
  /** member id or empty; sometimes absent */
  where?: string;
}

/** Design loads per panel and level (kN/m², t in m). */
export interface PanelLoad {
  level: string;
  panel: string;
  kind: string;
  occupancy: string;
  rooms: string[];
  dead: number;
  live: number;
  mode: string;
  t: number;
}

export interface ColumnTypeStorey {
  level: string;
  storey: string;
  from: number;
  to: number;
  size: string;
  main: string;
  p: number;
  ties: string;
  util: number;
  status: MemberStatus;
}

export interface Schedules {
  columns?: { type: string; columns: string[]; b: number; d: number; storeys: ColumnTypeStorey[] }[];
  beams?: Record<string, unknown>[];
  slabs?: Record<string, unknown>[];
  footings?: {
    type: string;
    footings: string[];
    columns: string[];
    size: string;
    Bx: number;
    By: number;
    D: number;
    bars_x: string;
    bars_y: string;
    status: MemberStatus;
  }[];
}

export interface QuantityRow {
  no: number;
  section: string;
  item: string;
  unit: string;
  qty: number;
  note: string;
}

export interface Quantities {
  rows: QuantityRow[];
  conventions?: string[];
  concrete_m3: number;
  steel_kg: number;
  kg_per_m3: number;
  slab_area_m2?: number;
  steel_kg_per_m2?: number;
  concrete_m3_per_m2?: number;
  /** bar diameter (mm, as string key) -> kg */
  steel_by_dia: Record<string, number>;
  /** member type -> diameter -> kg */
  steel_by_type: Record<string, Record<string, number>>;
}

export interface BbsSummary {
  rows: number;
  total_kg: number;
  by_dia: Record<string, number>;
  by_type: Record<string, Record<string, number>>;
}

export interface Results {
  schema: string;
  engine_version: string;
  generated: string;
  status: string;
  project: Project;
  drawings: Record<string, Drawing>;
  grids: Grids;
  panels: Panel[];
  columns: Column[];
  beams: Beam[];
  slabs: Slab[];
  footings: Footing[];
  scwb?: ScwbJoint[];
  /** phase F2 */
  joint_shear?: JointShear[];
  lintels?: Lintel[];
  /** phase G4: punching shear at the columns of flat slabs */
  punching?: Punching[];
  analysis: Analysis;
  model3d: Model3D;
  summary: Summary;
  history: HistoryEntry[];
  notes: Note[];
  limitations: string[];
  /* optional, added after the first results@1 files */
  panel_loads?: PanelLoad[];
  schedules?: Schedules;
  quantities?: Quantities;
  bbs_summary?: BbsSummary;
  /* results@2 */
  types?: TypesSummary;
}

/* ------------------------------------------------------------------ */
/* Viewer-side types                                                   */
/* ------------------------------------------------------------------ */

export type MemberKind = 'column' | 'beam' | 'slab' | 'footing';

/**
 * A selected member. `level` is the plan level the user picked it from
 * (columns: storey whose bottom level is `level`; beams/slabs: that level).
 */
export interface Selection {
  kind: MemberKind;
  id: string;
  level?: string;
}
