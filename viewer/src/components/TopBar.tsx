import { usePalette } from '../theme/ThemeContext';
import { useMemo, useRef } from 'react';
import type { Results } from '../types';
import { DRIFT_LIMIT, fmt, reviewState, type ReviewState } from '../lib';

interface Props {
  data: Results | null;
  source: string;
}

/** "Open results.json" button with a hidden file input. */
export function OpenFileButton({ onOpenFile }: { onOpenFile: (f: File) => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={fileRef}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) onOpenFile(f);
          e.target.value = '';
        }}
      />
      <button type="button" className="btn btn-small" onClick={() => fileRef.current?.click()} title="Open a results.json (or drop one anywhere on the page)">
        Open results.json…
      </button>
    </>
  );
}

export const DRAFT_TEXT = 'DRAFT – for review and signature by a registered structural engineer';

interface Tally { n: number; fail: number; warn: number }

function tally(states: ReviewState[]): Tally {
  return { n: states.length, fail: states.filter((s) => s === 'fail').length, warn: states.filter((s) => s === 'warn').length };
}

function Chip({ label, t }: { label: string; t: Tally }) {
  const st: ReviewState = t.fail ? 'fail' : t.warn ? 'warn' : 'ok';
  return (
    <div className={`sum-chip sum-${st}`} title={`${t.n} designs · ${t.fail} failing · ${t.warn} with advisory checks`}>
      <span className="sum-label">{label}</span>
      <span className="sum-val">
        {t.fail ? <span className="txt-fail">✗ {t.fail} fail</span> : <span className="txt-ok">✓ {t.n - t.warn} pass</span>}
        {t.warn > 0 && <span className="txt-warn"> · ! {t.warn}</span>}
      </span>
    </div>
  );
}

export function TopBar({ data, source }: Props) {
  const p = usePalette();
  const t = useMemo(() => {
    if (!data) return null;
    return {
      columns: tally(data.columns.flatMap((c) => c.storeys.map((s) => reviewState(s.status, s.checks)))),
      beams: tally(data.beams.flatMap((b) => b.levels.map((l) => reviewState(l.status, l.checks)))),
      slabs: tally(data.slabs.map((s) => reviewState(s.status, s.checks))),
      footings: tally(data.footings.map((f) => reviewState(f.status, f.checks))),
    };
  }, [data]);

  const s = data?.summary;
  const anyFail = t ? t.columns.fail + t.beams.fail + t.slabs.fail + t.footings.fail : 0;
  const driftOk = s ? s.max_drift_ratio <= DRIFT_LIMIT : true;

  return (
    <header className="topbar">
      <div className="topbar-row">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 16 16" width="18" height="18"><rect x="1" y="1" width="14" height="14" rx="2.5" fill="currentColor" /><path d="M4 12V4h8M4 8h8M8 4v8" stroke={p.appbar} strokeWidth="1.4" fill="none" /></svg>
          </span>
          <div className="brand-text">
            <h1 title={data?.project.name}>{data?.project.name ?? 'plan2struct results viewer'}</h1>
            <div className="meta">
              {data ? (
                <>
                  <span>{data.schema}</span>
                  <span>engine {data.engine_version}</span>
                  <span>generated {data.generated?.replace('T', ' ')}</span>
                  <span className="src" title={source}>{source}</span>
                </>
              ) : (
                <span>{source || 'no results loaded'}</span>
              )}
            </div>
          </div>
        </div>

        {data && t && s && (
          <div className="summary">
            <div className={`sum-chip sum-overall sum-${anyFail ? 'fail' : 'ok'}`}>
              <span className="sum-label">Design</span>
              <span className="sum-val">{anyFail ? <span className="txt-fail">✗ {anyFail} failing</span> : <span className="txt-ok">✓ all pass</span>}</span>
            </div>
            <Chip label={`Columns · ${t.columns.n}`} t={t.columns} />
            <Chip label={`Beams · ${t.beams.n}`} t={t.beams} />
            <Chip label={`Slabs · ${t.slabs.n}`} t={t.slabs} />
            <Chip label={`Footings · ${t.footings.n}`} t={t.footings} />
            <div className="sum-chip">
              <span className="sum-label">T1</span>
              <span className="sum-val">{fmt(s.T1, 3)} s</span>
            </div>
            <div className="sum-chip">
              <span className="sum-label">Base shear X / Y</span>
              <span className="sum-val">{fmt(s.VB_X, 0)} / {fmt(s.VB_Y, 0)} kN</span>
            </div>
            <div className={`sum-chip sum-${driftOk ? 'ok' : 'fail'}`}>
              <span className="sum-label">Max drift</span>
              <span className="sum-val">
                {fmt(s.max_drift_ratio, 4)} <span className="muted">/ {DRIFT_LIMIT}</span> {driftOk ? <span className="txt-ok">✓</span> : <span className="txt-fail">✗</span>}
              </span>
            </div>
            <div className={`sum-chip sum-${s.converged ? 'ok' : 'warn'}`}>
              <span className="sum-label">Iterations</span>
              <span className="sum-val">{s.iterations} {s.converged ? <span className="txt-ok">✓ converged</span> : <span className="txt-warn">! not converged</span>}</span>
            </div>
          </div>
        )}

      </div>
      <div className="draft-banner" role="note">
        <span className="draft-icon" aria-hidden="true">⚠</span>
        <strong>{DRAFT_TEXT}</strong>
        {data?.status && !/^DRAFT/i.test(data.status) && <span className="draft-extra"> · engine status: {data.status}</span>}
      </div>
    </header>
  );
}
