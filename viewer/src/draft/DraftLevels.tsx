/** Left palette in the Draw workspace: the project's name, its levels (height, kind, which sheet
 *  stands on each) and its sheets. Every change is one undoable step. */
import { useEffect, useState, type KeyboardEvent } from 'react';
import { fmt } from '../lib';
import { addSheet, addStorey, removeLevel, removeSheet, renameSheet, setLevel, sortLevels } from './levels';
import type { LevelSpec } from './model';
import type { DraftStore } from './store';

interface Props {
  store: DraftStore;
  setSheet: (name: string) => void;
  onClose: () => void;
}

function Inline({ value, onCommit, label, width = 90 }: { value: string; onCommit: (v: string) => void; label: string; width?: number }) {
  const [t, setT] = useState(value);
  useEffect(() => setT(value), [value]);
  const commit = () => { if (t.trim() && t !== value) onCommit(t); else setT(value); };
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); commit(); (e.target as HTMLInputElement).blur(); }
    if (e.key === 'Escape') { setT(value); (e.target as HTMLInputElement).blur(); }
  };
  return <input className="dl-in" style={{ width }} value={t} aria-label={label} onChange={(e) => setT(e.target.value)} onBlur={commit} onKeyDown={key} />;
}

const KINDS: LevelSpec['kind'][] = ['plinth', 'floor', 'roof'];

export function DraftLevels({ store, setSheet, onClose }: Props) {
  const doc = store.doc;
  const levels = sortLevels(doc.levels).reverse();
  const sheets = Object.keys(doc.sheets);
  const [newSheet, setNewSheet] = useState('');
  const edit = store.editDoc;

  return (
    <aside className="palette palette-left draft-levels" aria-label="Project, levels and sheets">
      <header className="palette-head">
        <span className="palette-title">Project</span>
        <button type="button" className="palette-x" onClick={onClose} aria-label="Close the project palette" title="Close">×</button>
      </header>
      <div className="palette-body">
        <div className="dl-name">
          <label>
            <span>Name</span>
            <Inline label="Project name" value={doc.name} width={170} onCommit={(v) => edit('Rename project', (d) => ({ ...d, name: v.trim() }))} />
          </label>
        </div>

        <details className="pal-sec" open>
          <summary>Levels <span className="pal-count">{levels.length}</span></summary>
          <table className="dl-table">
            <thead>
              <tr><th>Level</th><th>z (m)</th><th>Kind</th><th>Walls from</th><th aria-label="Remove" /></tr>
            </thead>
            <tbody>
              {levels.map((l) => (
                <tr key={l.name}>
                  <td><Inline label={`Name of level ${l.name}`} value={l.name} width={74} onCommit={(v) => edit('Rename level', (d) => setLevel(d, l.name, { name: v }))} /></td>
                  <td>
                    <Inline
                      label={`Height of level ${l.name}`}
                      value={fmt(l.z, 2)}
                      width={46}
                      onCommit={(v) => {
                        const z = Number(v);
                        if (!Number.isFinite(z)) return;
                        edit('Level height', (d) => setLevel(d, l.name, { z }));
                      }}
                    />
                  </td>
                  <td>
                    <select value={l.kind} aria-label={`Kind of level ${l.name}`} onChange={(e) => edit('Level kind', (d) => setLevel(d, l.name, { kind: e.target.value as LevelSpec['kind'] }))}>
                      {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
                    </select>
                  </td>
                  <td>
                    <select value={l.sheet ?? ''} aria-label={`Sheet whose walls stand on ${l.name}`} onChange={(e) => edit('Level sheet', (d) => setLevel(d, l.name, { sheet: e.target.value || null }))}>
                      <option value="">none</option>
                      {sheets.map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </td>
                  <td>
                    {l.kind !== 'plinth' && (
                      <button type="button" className="dl-x" onClick={() => edit(`Remove level ${l.name}`, (d) => removeLevel(d, l.name))} aria-label={`Remove level ${l.name}`} title="Remove this level">×</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="dl-actions">
            <button type="button" className="btn btn-small" onClick={() => edit('Add storey', (d) => addStorey(d))} title="Add a 3 m storey under the roof (LEVEL+)">+ Storey</button>
          </div>
          <p className="dl-help">Walls on a sheet stand on every level that names it and rise to the level above.</p>
        </details>

        <details className="pal-sec" open>
          <summary>Sheets <span className="pal-count">{sheets.length}</span></summary>
          <ul className="dl-sheets">
            {sheets.map((s) => {
              const on = doc.levels.filter((l) => l.sheet === s).map((l) => l.name);
              const structure = (doc.structure_sheet ?? sheets[0]) === s;
              return (
                <li key={s} className={s === store.sheetName ? 'on' : ''}>
                  <button type="button" className="dl-open" onClick={() => setSheet(s)} title={`Draw on ${s}`}>
                    <span className="dl-mark" aria-hidden="true">{s === store.sheetName ? '▸' : ''}</span>
                    <span className="dl-sheet">{s}</span>
                  </button>
                  <span className="dl-on">{on.length ? on.join(', ') : 'unused'}</span>
                  <label className="dl-struct" title="Columns are set out from this sheet's walls">
                    <input type="radio" name="structure-sheet" checked={structure} onChange={() => edit('Structure sheet', (d) => ({ ...d, structure_sheet: s }))} />
                    <span>columns</span>
                  </label>
                  <span className="dl-sheet-btns">
                    <button
                      type="button"
                      className="dl-x"
                      title="Rename"
                      aria-label={`Rename sheet ${s}`}
                      onClick={() => {
                        const to = window.prompt(`Rename sheet ${s} to`, s);
                        if (to && to !== s) edit('Rename sheet', (d) => renameSheet(d, s, to));
                      }}
                    >✎</button>
                    <button type="button" className="dl-x" title="Remove" aria-label={`Remove sheet ${s}`} onClick={() => edit(`Remove sheet ${s}`, (d) => removeSheet(d, s))}>×</button>
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="dl-actions">
            <input
              className="dl-in"
              style={{ width: 110 }}
              value={newSheet}
              placeholder="new sheet name"
              aria-label="New sheet name"
              onChange={(e) => setNewSheet(e.target.value)}
              onKeyDown={(e) => e.stopPropagation()}
            />
            <button
              type="button"
              className="btn btn-small"
              disabled={!newSheet.trim()}
              onClick={() => { if (edit('Add sheet', (d) => addSheet(d, newSheet))) { setSheet(newSheet.trim()); setNewSheet(''); } }}
            >Blank</button>
            <button
              type="button"
              className="btn btn-small"
              disabled={!newSheet.trim()}
              title={`Start from a copy of ${store.sheetName}`}
              onClick={() => { if (edit('Copy sheet', (d) => addSheet(d, newSheet, store.sheetName))) { setSheet(newSheet.trim()); setNewSheet(''); } }}
            >Copy</button>
          </div>
        </details>
      </div>
    </aside>
  );
}
