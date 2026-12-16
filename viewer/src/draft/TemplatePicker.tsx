/** "New project" dialog: pick a starting point. */
import { useEffect } from 'react';
import { Icon } from '../cad/icons';
import { TEMPLATES, type TemplateKey } from './templates';

export function TemplatePicker({ onPick, onClose }: { onPick: (k: TemplateKey) => void; onClose: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
    window.addEventListener('keydown', esc, true);
    return () => window.removeEventListener('keydown', esc, true);
  }, [onClose]);
  return (
    <div className="tp-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="tp-box" role="dialog" aria-modal="true" aria-labelledby="tp-title">
        <header className="tp-head">
          <h2 id="tp-title">New project</h2>
          <button type="button" className="palette-x" onClick={onClose} aria-label="Close">×</button>
        </header>
        <p className="tp-note">Start from a template, then change it. UNDO brings back the project you had open.</p>
        <ul className="tp-list">
          {TEMPLATES.map((t) => (
            <li key={t.key}>
              <button type="button" onClick={() => onPick(t.key)} autoFocus={t.key === 'blank'}>
                <Icon name={t.key === 'blank' ? 'newDoc' : t.key === 'g4' ? 'building' : 'roomRect'} size={22} />
                <span className="tp-label">{t.label}</span>
                <span className="tp-help">{t.help}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
