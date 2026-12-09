/**
 * Colour tokens from the C-Raksha design system (CLAUDE.md, "Color Tokens").
 * Components never hardcode a hex value: import from here in TS, or use the
 * CSS custom property --color-<name> that applyTheme() sets from this object.
 */
export const colors = {
  // Primary green
  green900: '#1B5E20', // dark header, gradient start
  green800: '#2E7D32', // primary button, CTA
  green700: '#388E3C', // gradient mid
  green600: '#43A047',
  green500: '#4CAF50', // accent, progress fill
  green400: '#66BB6A', // avatar backgrounds
  green300: '#A5D6A7',
  green200: '#C8E6C9',
  green50: '#E8F5E9', // pale backgrounds, chips

  // Status: valid
  validDefault: '#2E7D32',
  validSurface: '#E8F5E9',

  // Status: expiring (warning)
  warnDefault: '#F57C00',
  warnDark: '#E65100',
  warnSurface: '#FFF3E0',

  // Status: expired (error)
  errorDefault: '#C62828',
  errorDark: '#B71C1C',
  errorSurface: '#FFEBEE',

  // Neutral
  neutral900: '#1A1A1A',
  neutral700: '#424242',
  neutral500: '#616161',
  neutral400: '#9E9E9E',
  neutral200: '#E0E0E0',
  neutral50: '#F5F5F5',
  white: '#FFFFFF',

  // Scanner / dark UI
  darkBg: '#0D0D0D',
  darkSurface: '#1C1C1C',
  darkElevated: '#2A2A2A',
  darkOverlay: 'rgba(255,255,255,0.12)',
} as const;

export type ColorToken = keyof typeof colors;
