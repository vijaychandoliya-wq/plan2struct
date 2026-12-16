import { useEffect, useRef, useState } from 'react';
import type { Results } from '../types';
import { Icon } from './icons';
import { DRAFT_TEXT } from './summary';

interface Props {
  data: Results | null;
  source: string;
  openFile: () => void;
  runHelp: () => void;
  workspace: 'draft' | 'frame' | 'results';
  setWorkspace: (w: 'draft' | 'frame' | 'results') => void;
  /** the project being drawn, in the Draw and Frame workspaces */
  draftName: string;
  dirty: boolean;
  undo?: () => void;
  redo?: () => void;
}

function fileName(src: string): string {
  const s = src.split('?')[0];
  return s.slice(s.lastIndexOf('/') + 1) || src;
}

/** Top strip: application menu, quick-access buttons, the drawing's title and the DRAFT notice. */
export function TitleBar({ data, source, openFile, runHelp, workspace, setWorkspace, draftName, dirty, undo, redo }: Props) {
  const draft = workspace !== 'results';
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('mousedown', away);
    window.addEventListener('keydown', esc);
    return () => {
      window.removeEventListener('mousedown', away);
      window.removeEventListener('keydown', esc);
    };
  }, [open]);

  const extra = data?.status && !/^DRAFT/i.test(data.status) ? ` · engine status: ${data.status}` : '';

  return (
    <header className="titlebar">
      <div className="app-menu" ref={menuRef}>
        <button
          type="button"
          className={`app-btn ${open ? 'on' : ''}`}
          onClick={() => setOpen((o) => !o)}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="Application menu"
          title="Application menu"
        >
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <rect x="1" y="1" width="14" height="14" rx="2.5" fill="currentColor" />
            <path d="M4 12V4h8M4 8h8M8 4v8" className="app-btn-mark" strokeWidth="1.4" fill="none" />
          </svg>
          <span className="app-name">Stambh3D</span>
          <Icon name="chevronDown" size={12} />
        </button>
        {open && (
          <div className="app-dropdown" role="menu">
            <button type="button" role="menuitem" onClick={() => { setOpen(false); openFile(); }}>
              <Icon name="open" size={16} /> Open results.json or project.json…
            </button>
            <button type="button" role="menuitem" onClick={() => { setOpen(false); runHelp(); }}>
              <Icon name="command" size={16} /> Command reference
            </button>
            {data && (
              <dl className="app-info">
                <dt>Project</dt><dd>{data.project.name}</dd>
                <dt>Schema</dt><dd>{data.schema}</dd>
                <dt>Engine</dt><dd>{data.engine_version}</dd>
                <dt>Generated</dt><dd>{data.generated?.replace('T', ' ')}</dd>
                <dt>Source</dt><dd className="app-src">{source}</dd>
              </dl>
            )}
          </div>
        )}
      </div>
      <div className="qat" role="toolbar" aria-label="Quick access">
        <button type="button" className="qat-btn" onClick={openFile} aria-label="Open a file" title="Open results.json or project.json (OPEN)">
          <Icon name="open" size={15} />
        </button>
        {draft && (
          <>
            <button type="button" className="qat-btn" onClick={undo} disabled={!undo} aria-label="Undo" title="Undo (Ctrl+Z)">
              <Icon name="undo" size={15} />
            </button>
            <button type="button" className="qat-btn" onClick={redo} disabled={!redo} aria-label="Redo" title="Redo (Ctrl+Y)">
              <Icon name="redo" size={15} />
            </button>
          </>
        )}
        <button type="button" className="qat-btn" onClick={runHelp} aria-label="Command reference" title="Command reference (HELP)">
          <Icon name="info" size={15} />
        </button>
      </div>
      <div className="ws-switch" role="radiogroup" aria-label="Workspace">
        <button type="button" role="radio" aria-checked={workspace === 'draft'} className={workspace === 'draft' ? 'on' : ''} onClick={() => setWorkspace('draft')} title="Draw or edit the plan (DRAW)">
          <Icon name="pencil" size={14} /> Draw
        </button>
        <button type="button" role="radio" aria-checked={workspace === 'frame'} className={workspace === 'frame' ? 'on' : ''} onClick={() => setWorkspace('frame')} title="Frame the plan, edit members and pick their types (FRAME)">
          <Icon name="column" size={14} /> Frame
        </button>
        <button type="button" role="radio" aria-checked={workspace === 'results'} className={workspace === 'results' ? 'on' : ''} onClick={() => setWorkspace('results')} title="Review the design results (RESULTS)">
          <Icon name="structure" size={14} /> Results
        </button>
      </div>
      {draft ? (
        <div className="title-text" title={draftName}>
          <span className="title-project">{draftName}</span>
          <span className="title-file"> — project.json{dirty ? ' ●' : ''}</span>
        </div>
      ) : (
        <div className="title-text" title={data ? `${data.project.name} — ${source}` : source}>
          <span className="title-project">{data?.project.name ?? 'Stambh3D'}</span>
          {source && <span className="title-file"> — {fileName(source)}</span>}
        </div>
      )}
      <div className="draft-chip" role="note" title={`${DRAFT_TEXT}${extra}`}>
        <span aria-hidden="true">⚠</span>
        <strong className="draft-long">{DRAFT_TEXT}</strong>
        <strong className="draft-short">DRAFT</strong>
        {extra && <span className="draft-extra">{extra}</span>}
      </div>
    </header>
  );
}
