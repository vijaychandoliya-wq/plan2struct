import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useState, type CSSProperties, type ReactNode } from 'react';
import { palettes, type Palette, type ThemeMode, type ThemePreference } from './palette';
import { applyTheme, themeVariables } from './applyTheme';

/** Shared with the home page: both are served from the same origin, so one choice covers both. */
export const THEME_STORAGE_KEY = 'plan2struct-theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function readPreference(): ThemePreference {
  try {
    const v = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (v === 'light' || v === 'dark' || v === 'system') return v;
  } catch {
    /* storage blocked: follow the system */
  }
  return 'system';
}

function systemMode(): ThemeMode {
  return window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light';
}

interface ThemeState {
  preference: ThemePreference;
  mode: ThemeMode;
  palette: Palette;
  setPreference: (p: ThemePreference) => void;
}

const ThemeContext = createContext<ThemeState | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(readPreference);
  const [system, setSystem] = useState<ThemeMode>(systemMode);

  useEffect(() => {
    const mq = window.matchMedia(DARK_QUERY);
    const onChange = () => setSystem(mq.matches ? 'dark' : 'light');
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const mode: ThemeMode = preference === 'system' ? system : preference;

  // Before paint, so the first frame already has the right colours.
  useLayoutEffect(() => {
    applyTheme(mode);
  }, [mode]);

  const setPreference = useCallback((p: ThemePreference) => {
    setPreferenceState(p);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, p);
    } catch {
      /* storage blocked: the choice lasts for this page only */
    }
  }, []);

  const value = useMemo<ThemeState>(
    () => ({ preference, mode, palette: palettes[mode], setPreference }),
    [preference, mode, setPreference],
  );
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeState {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error('useTheme must be used inside ThemeProvider');
  return ctx;
}

/** Palette for colours that JavaScript paints (SVG plan, three.js, charts). */
export function usePalette(): Palette {
  return useTheme().palette;
}

/**
 * A region drawn in another mode than the app, such as the CAD model space, which stays dark
 * in the light theme. Children read that mode's palette from usePalette(), and its CSS custom
 * properties are set on the wrapping element, so overlays inside the region match it too.
 */
export function PaletteScope({ mode, className, children }: { mode: ThemeMode; className?: string; children: ReactNode }) {
  const outer = useTheme();
  const value = useMemo<ThemeState>(() => ({ ...outer, palette: palettes[mode] }), [outer, mode]);
  const style = useMemo(
    () => (mode === outer.mode ? undefined : ({ ...themeVariables(mode), colorScheme: mode } as CSSProperties)),
    [mode, outer.mode],
  );
  return (
    <ThemeContext.Provider value={value}>
      <div className={className} style={style} data-theme={mode}>
        {children}
      </div>
    </ThemeContext.Provider>
  );
}
