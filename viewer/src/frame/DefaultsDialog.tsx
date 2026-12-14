/** The project's default type per member family. A member on "Project default" takes this type;
 *  Auto lets the engine choose and say why. Defaults take designed types only. */
import { useEffect } from 'react';
import type { ProjectDoc } from '../draft/model';
import { CATALOG, FAMILY_LABEL, groupsOf, type Family } from './catalog';

interface Props {
  doc: ProjectDoc;
  setDefault: (family: Family, key: string) => void;
  onClose: () => void;
}

const FAMILIES: Family[] = ['footing', 'column', 'beam', 'slab'];
const AUTO_TEXT: Record<Family, string> = {
  footing: 'isolated pads, or combined where pads would overlap',
  column: 'tied rectangular RC columns',
  beam: 'RC beams',
  slab: 'one-way or two-way from the panel shape',
};

export function DefaultsDialog({ doc, setDefault, onClose }: Props) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
    window.addEventListener('keydown', esc, true);
    return () => window.removeEventListener('keydown', esc, true);
  }, [onClose]);

  return (
    <div className="tp-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="tp-box fd-box" role="dialog" aria-modal="true" aria-labelledby="fd-title">
        <header className="tp-head">
          <h2 id="fd-title">Project defaults</h2>
          <button type="button" className="palette-x" onClick={onClose} aria-label="Close">×</button>
        </header>
        <p className="tp-note">Members set to “Project default” take these types. A type set on a member wins over its default. Only types the engine designs can be defaults.</p>
        <dl className="fd-list">
          {FAMILIES.map((f) => {
            const cur = doc.defaults?.[f] ?? CATALOG.defaults[f];
            return (
              <div key={f} className="fd-row">
                <dt><label htmlFor={`fd-${f}`}>{FAMILY_LABEL[f]}s</label></dt>
                <dd>
                  <select id={`fd-${f}`} value={cur} onChange={(e) => setDefault(f, e.target.value)}>
                    <option value="auto">Auto: {AUTO_TEXT[f]}</option>
                    {groupsOf(f).map((g) => {
                      const ok = g.types.filter((t) => t.status === 'designed' && !t.rules.includes('two_or_more_columns') && !t.rules.includes('two_columns') && !t.rules.includes('all_columns') && !t.rules.includes('pile_data') && !t.shapes.every((s) => s === 'circle'));
                      return ok.length ? (
                        <optgroup key={g.group} label={g.group}>
                          {ok.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
                        </optgroup>
                      ) : null;
                    })}
                  </select>
                  {cur !== 'auto' && <span className="muted fd-sum">{CATALOG.types.find((t) => t.key === cur)?.summary}</span>}
                </dd>
              </div>
            );
          })}
        </dl>
        <p className="tp-note muted">Combined, strap, raft and pile footings join several columns, and helical columns need a circular section: give those to members in Properties, not as a default.</p>
        <div className="fd-actions">
          <button type="button" className="btn" onClick={onClose}>Done</button>
        </div>
      </div>
    </div>
  );
}
