import { useTheme } from '../theme/ThemeContext';
import type { ThemePreference } from '../theme/palette';

const OPTIONS: { value: ThemePreference; label: string }[] = [
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
  { value: 'system', label: 'System' },
];

/** Light / Dark / System. "System" follows the OS setting and updates when it changes. */
export function ThemeSwitch() {
  const { preference, setPreference } = useTheme();
  return (
    <div className="segmented" role="group" aria-label="Colour theme">
      {OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={preference === o.value}
          className={preference === o.value ? 'on' : ''}
          onClick={() => setPreference(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
