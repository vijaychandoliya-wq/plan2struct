import { colors } from './colors';

/**
 * Typography tokens from CLAUDE.md ("Typography Tokens"). Sizes and weights are
 * never written inline in components; use these via the --type-<name>-* and
 * --weight-* custom properties that applyTheme() sets.
 */

export const fontWeight = {
  regular: '400',
  semibold: '600',
  bold: '700',
  extrabold: '800',
  black: '900',
} as const;

export const fontFamily = {
  sans: "'Inter', 'SF Pro Text', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif",
  mono: "'SF Mono', 'JetBrains Mono', Menlo, Consolas, 'Liberation Mono', monospace",
} as const;

export interface TextStyle {
  fontSize: number;
  fontWeight: string;
  letterSpacing?: number;
  lineHeight?: number;
  textTransform?: 'uppercase';
  color?: string;
}

export const typography = {
  display: { fontSize: 32, fontWeight: fontWeight.black, letterSpacing: -0.5 },
  headingXL: { fontSize: 24, fontWeight: fontWeight.extrabold, letterSpacing: -0.3 },
  headingLG: { fontSize: 20, fontWeight: fontWeight.bold },
  headingMD: { fontSize: 18, fontWeight: fontWeight.bold },
  bodyLG: { fontSize: 16, fontWeight: fontWeight.semibold },
  bodyMD: { fontSize: 15, fontWeight: fontWeight.regular },
  bodySM: { fontSize: 14, fontWeight: fontWeight.regular },
  label: { fontSize: 12, fontWeight: fontWeight.bold, letterSpacing: 0.5, textTransform: 'uppercase' },
  caption: { fontSize: 11, fontWeight: fontWeight.regular, color: colors.neutral400 },
  overline: { fontSize: 10, fontWeight: fontWeight.bold, letterSpacing: 1.5, textTransform: 'uppercase' },
  numeralXL: { fontSize: 42, fontWeight: fontWeight.black, lineHeight: 42 },
  numeralLG: { fontSize: 32, fontWeight: fontWeight.extrabold, lineHeight: 32 },
} satisfies Record<string, TextStyle>;
