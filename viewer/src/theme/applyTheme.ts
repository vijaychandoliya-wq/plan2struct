import { fontFamily, fontWeight, typography, type TextStyle } from './typography';
import { radius } from './radius';
import { shadows, type ShadowStyle } from './shadows';
import { spacing } from './spacing';
import { palettes, type ThemeMode } from './palette';

const kebab = (s: string) => s.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase();

/** Every token as a CSS custom property for the given mode. */
export function themeVariables(mode: ThemeMode): Record<string, string> {
  const v: Record<string, string> = {};
  for (const [k, value] of Object.entries(palettes[mode])) v[`--c-${kebab(k)}`] = value;
  for (const [k, value] of Object.entries(spacing)) v[`--space-${k}`] = `${value}px`;
  for (const [k, value] of Object.entries(radius)) v[`--radius-${k}`] = `${value}px`;
  for (const [k, value] of Object.entries(fontWeight)) v[`--weight-${k}`] = value;
  for (const [k, t] of Object.entries(typography) as [string, TextStyle][]) {
    const n = kebab(k);
    v[`--type-${n}-size`] = `${t.fontSize}px`;
    v[`--type-${n}-weight`] = t.fontWeight;
    if (t.letterSpacing !== undefined) v[`--type-${n}-tracking`] = `${t.letterSpacing}px`;
    if (t.lineHeight !== undefined) v[`--type-${n}-lh`] = `${t.lineHeight}px`;
  }
  for (const [k, s] of Object.entries(shadows) as [string, Partial<ShadowStyle>][]) {
    v[`--shadow-${k}`] =
      s.shadowOffset && s.shadowRadius !== undefined && s.shadowOpacity !== undefined
        ? `${s.shadowOffset.width}px ${s.shadowOffset.height}px ${s.shadowRadius}px rgba(0, 0, 0, ${s.shadowOpacity})`
        : 'none';
  }
  v['--font-sans'] = fontFamily.sans;
  v['--font-mono'] = fontFamily.mono;
  return v;
}

/** Writes the tokens for one mode onto the document root and records the mode. */
export function applyTheme(mode: ThemeMode, root: HTMLElement = document.documentElement): void {
  for (const [name, value] of Object.entries(themeVariables(mode))) root.style.setProperty(name, value);
  root.dataset.theme = mode;
  root.style.colorScheme = mode;
}
