import { colors } from './colors';

/**
 * Semantic colour palettes. Every surface, text, status and plan or 3D colour in the viewer
 * is one of these keys, so a mode switch changes the whole product in one place.
 *
 * light: the C-Raksha design system (colors.ts, CLAUDE.md).
 * dark:  Ant Design's dark algorithm for the surface ladder, borders, primary and status
 *        sets (antd 6.7 theme.darkAlgorithm), with Vercel's Geist dark scales (geist-colors
 *        package) for the page black, grey text ramp, blue text, green/amber/red text and the
 *        utilisation greens. Values are hex only, because the plan code darkens them.
 */

export type ThemeMode = 'light' | 'dark';
export type ThemePreference = ThemeMode | 'system';

export interface Palette {
  // surfaces
  page: string; // app background
  subtle: string; // table headers, group rows, plan info strip
  surface: string; // cards, panels, inspector
  raised: string; // overlays and popovers
  hover: string; // row and control hover
  ring: string; // hairline around cards (dark mode separates cards with this, not shadow)
  // lines
  border: string; // dividers and table rules
  borderStrong: string; // input and outline-button borders
  // text
  text: string;
  textMuted: string;
  textSubtle: string;
  // accent
  accent: string; // primary fills, active tab, focus
  accentHover: string;
  accentSurface: string; // selected rows, pale fills
  accentText: string; // accent used as text or line on the page
  onAccent: string; // text on accent fills
  // app bar
  appbar: string;
  appbarText: string;
  appbarMuted: string;
  appbarChip: string;
  // status (always paired with text or an icon in the UI)
  valid: string;
  validSurface: string;
  validText: string;
  warn: string;
  warnSurface: string;
  warnText: string;
  error: string;
  errorSurface: string;
  errorText: string;
  onStatus: string; // glyph colour on a solid status fill
  // inverse (hover labels)
  inverse: string;
  inverseText: string;
  // utilisation scale, plan and 3D
  utilLow: string; // ratio <= 0.6
  utilMid: string; // 0.6 to 0.8
  utilHigh: string; // 0.8 to 1.0
  utilOver: string; // above 1.0, doubly reinforced / near shear limit
  utilNone: string; // no ratio (slabs, footings)
  // plan drawing
  planCanvas: string;
  planHalo: string; // outline behind plan labels
  planSelect: string; // outline of the selected member
  planHighlight: string; // grid-to-member highlight ring
  planWall: string;
  planWallEdge: string;
  planWindow: string;
  planHatch: string;
  planBeam: string;
  planLeader: string;
  planDash: string;
  planDashFaint: string;
  planDashStrong: string;
  planGrid: string;
  planBubble: string;
  planBubbleStroke: string;
  planColumnStroke: string;
  planFootingStroke: string;
  // CAD model space (plan and 3D canvases)
  model: string; // drawing background
  modelGrid: string; // minor drawing-grid lines
  modelGridMajor: string; // every fifth grid line
  crosshair: string; // cursor crosshair and pickbox
  snap: string; // object-snap marker and tip
  axisX: string; // coordinate-system icon, X
  axisY: string; // Y
  axisZ: string; // Z
  // 3D
  viewBg: string;
  slab: string;
  footing: string;
  emissive: string;
  frame: string; // frame line overlay
  ghost: string; // undeformed ghost lines
  edge: string; // member edge lines
  gridMajor: string;
  gridMinor: string;
  lightSky: string;
  lightGround: string;
  // charts
  chartA: string;
  chartB: string;
  chartQuantity: string;
}

const light: Palette = {
  page: colors.neutral50,
  subtle: colors.neutral50,
  surface: colors.white,
  raised: colors.white,
  hover: colors.neutral50,
  ring: 'transparent',
  border: colors.neutral200,
  borderStrong: colors.neutral400,
  text: colors.neutral900,
  textMuted: colors.neutral700,
  textSubtle: colors.neutral500,
  accent: colors.green800,
  accentHover: colors.green900,
  accentSurface: colors.green50,
  accentText: colors.green800,
  onAccent: colors.white,
  appbar: colors.green900,
  appbarText: colors.white,
  appbarMuted: colors.green200,
  appbarChip: colors.darkOverlay,
  valid: colors.validDefault,
  validSurface: colors.validSurface,
  validText: colors.validDefault,
  warn: colors.warnDefault,
  warnSurface: colors.warnSurface,
  warnText: colors.warnDark,
  error: colors.errorDefault,
  errorSurface: colors.errorSurface,
  errorText: colors.errorDark,
  onStatus: colors.white,
  inverse: colors.neutral900,
  inverseText: colors.white,
  utilLow: colors.green200,
  utilMid: colors.green500,
  utilHigh: colors.green900,
  utilOver: colors.warnDefault,
  utilNone: colors.neutral200,
  planCanvas: colors.white,
  planHalo: colors.white,
  planSelect: colors.neutral900,
  planHighlight: colors.green800,
  planWall: colors.neutral200,
  planWallEdge: colors.neutral200,
  planWindow: colors.neutral400,
  planHatch: colors.neutral400,
  planBeam: colors.neutral400,
  planLeader: colors.neutral400,
  planDash: colors.neutral400,
  planDashFaint: colors.neutral200,
  planDashStrong: colors.neutral500,
  planGrid: colors.neutral400,
  planBubble: colors.white,
  planBubbleStroke: colors.neutral700,
  planColumnStroke: colors.neutral700,
  planFootingStroke: colors.neutral900,
  model: colors.white,
  modelGrid: '#F0F2F5',
  modelGridMajor: '#DFE3E8',
  crosshair: colors.neutral900,
  snap: '#00838F',
  axisX: colors.errorDefault,
  axisY: colors.validDefault,
  axisZ: '#1565C0',
  viewBg: '#F3F5F8',
  slab: colors.neutral200,
  footing: colors.neutral400,
  emissive: colors.darkBg,
  frame: colors.green800,
  ghost: '#B4BCC7',
  edge: '#3A4350',
  gridMajor: '#C9D0D9',
  gridMinor: '#E1E5EA',
  lightSky: '#FFFFFF',
  lightGround: '#9AA3AE',
  chartA: colors.green800,
  chartB: colors.green300,
  chartQuantity: colors.green600,
};

const dark: Palette = {
  // Ant: colorBgLayout / colorBgBase. Geist: background-200.
  page: '#000000',
  // Geist background-100
  subtle: '#0a0a0a',
  // Ant: colorBgContainer
  surface: '#141414',
  // Ant: colorBgElevated
  raised: '#1f1f1f',
  // Geist gray-300
  hover: '#292929',
  // Ant: colorBorderSecondary
  ring: '#303030',
  border: '#303030',
  // Ant: colorBorder
  borderStrong: '#424242',
  // Geist gray-1000, gray-900, gray-800
  text: '#ededed',
  textMuted: '#a1a1a1',
  textSubtle: '#7d7d7d',
  // Ant: colorPrimary, colorPrimaryHover, colorPrimaryBg
  accent: '#1668dc',
  accentHover: '#3c89e8',
  accentSurface: '#15325b',
  // Geist blue-900 (legible on black; Ant's colorPrimaryText is too dark here)
  accentText: '#52a8ff',
  // Ant: colorTextLightSolid
  onAccent: '#ffffff',
  appbar: '#0a0a0a',
  appbarText: '#ededed',
  appbarMuted: '#a1a1a1',
  // Geist gray-100
  appbarChip: '#1a1a1a',
  // Ant: colorSuccess, colorSuccessBg. Text: Geist green-900.
  valid: '#49aa19',
  validSurface: '#162312',
  validText: '#62c073',
  // Ant: colorWarning, colorWarningBg. Text: Geist amber-700.
  warn: '#d89614',
  warnSurface: '#2b2111',
  warnText: '#ffb224',
  // Ant: colorError, colorErrorBg. Text: Geist red-900.
  error: '#dc4446',
  errorSurface: '#2c1618',
  errorText: '#ff6166',
  onStatus: '#000000',
  // Geist gray-1000 on black
  inverse: '#ededed',
  inverseText: '#000000',
  // Geist green-500, green-800, green-900; amber-700 for over
  utilLow: '#126426',
  utilMid: '#398e4a',
  utilHigh: '#62c073',
  utilOver: '#ffb224',
  // Geist gray-400
  utilNone: '#2e2e2e',
  // Model space is a cool dark grey (not page black) so the drawing reads as a sheet of its own.
  planCanvas: '#181b20',
  planHalo: '#181b20',
  planSelect: '#ededed',
  planHighlight: '#52a8ff',
  // Geist gray-300 (fill), gray-500 (edge), gray-600 (lines)
  planWall: '#292929',
  planWallEdge: '#454545',
  planWindow: '#878787',
  planHatch: '#878787',
  planBeam: '#878787',
  planLeader: '#878787',
  planDash: '#878787',
  planDashFaint: '#454545',
  planDashStrong: '#7d7d7d',
  planGrid: '#878787',
  planBubble: '#181b20',
  planBubbleStroke: '#a1a1a1',
  planColumnStroke: '#a1a1a1',
  planFootingStroke: '#ededed',
  model: '#181b20',
  modelGrid: '#21252b',
  modelGridMajor: '#2c3139',
  crosshair: '#d6dbe1',
  // teal: apart from the amber advisory and red failure markers
  snap: '#3ddbd9',
  // Geist red-900, green-900, blue-900
  axisX: '#ff6166',
  axisY: '#62c073',
  axisZ: '#52a8ff',
  viewBg: '#181b20',
  slab: '#2e2e2e',
  footing: '#454545',
  emissive: '#000000',
  frame: '#52a8ff',
  ghost: '#454545',
  edge: '#a1a1a1',
  gridMajor: '#454545',
  gridMinor: '#292929',
  lightSky: '#ffffff',
  lightGround: '#454545',
  // Geist blue-900, gray-800, green-700
  chartA: '#52a8ff',
  chartB: '#7d7d7d',
  chartQuantity: '#45a557',
};

export const palettes: Record<ThemeMode, Palette> = { light, dark };
