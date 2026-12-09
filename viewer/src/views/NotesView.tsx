import { useMemo } from 'react';
import type { Check, Note, Results, Selection } from '../types';
import { SEVERITY_ORDER, fmt, isAdvisory, isFailure, severityRank, slabKey, type Index } from '../lib';
import { Card } from '../components/common';

interface Props {
  data: Results;
  idx: Index;
  onSelect: (s: Selection) => void;
}

const SEV_LABEL: Record<string, string> = {
  error: 'Errors',
  warning: 'Warnings',
  limit: 'Scope limits',
  info: 'Information',
};
const SEV_ICON: Record<string, string> = { error: '✗', warning: '!', limit: '◇', info: 'i' };

/** Resolve a note's `where` (or a "Level:Id" tag) to a member. */
function resolve(where: string | undefined, idx: Index): Selection | null {
  if (!where) return null;
  const w = where.trim();
  if (idx.columnById.has(w)) return { kind: 'column', id: w };
  if (idx.beamById.has(w)) return { kind: 'beam', id: w };
  if (idx.footingById.has(w)) return { kind: 'footing', id: w };
  const m = /^([^:]+):(.+)$/.exec(w);
  if (m) {
    const [, lvl, id] = m;
    if (idx.slabByKey.has(slabKey(lvl, id))) return { kind: 'slab', id, level: lvl };
    if (idx.beamById.has(id)) return { kind: 'beam', id, level: lvl };
    if (idx.columnById.has(id)) return { kind: 'column', id, level: lvl };
  }
  return null;
}

interface Flag {
  text: string;
  members: { label: string; sel: Selection }[];
}

/** Group non-passing checks by text across every member. */
function collectFlags(data: Results, pick: (c: Check) => boolean): Flag[] {
  const map = new Map<string, Flag>();
  const add = (c: Check, label: string, sel: Selection) => {
    if (!pick(c)) return;
    const f = map.get(c.text) ?? { text: c.text, members: [] };
    f.members.push({ label, sel });
    map.set(c.text, f);
  };
  for (const c of data.columns) for (const s of c.storeys) for (const ch of s.checks ?? []) add(ch, `${c.id} ${s.level}`, { kind: 'column', id: c.id, level: s.level });
  for (const b of data.beams) for (const l of b.levels) for (const ch of l.checks ?? []) add(ch, `${b.id} ${l.level}`, { kind: 'beam', id: b.id, level: l.level });
  for (const s of data.slabs) for (const ch of s.checks ?? []) add(ch, `${s.id} ${s.level}`, { kind: 'slab', id: s.id, level: s.level });
  for (const f of data.footings) for (const ch of f.checks ?? []) add(ch, f.id, { kind: 'footing', id: f.id });
  return [...map.values()].sort((a, b) => b.members.length - a.members.length);
}

function FlagList({ flags, onSelect, kind }: { flags: Flag[]; onSelect: (s: Selection) => void; kind: 'fail' | 'warn' }) {
  if (!flags.length) return <p className="muted small">None.</p>;
  return (
    <ul className="flag-list">
      {flags.map((f) => (
        <li key={f.text}>
          <div className={`flag-text check-${kind}`}>
            <span className="check-icon" aria-hidden="true">{kind === 'fail' ? '✗' : '!'}</span>
            <span>{f.text}</span>
            <span className="count">{f.members.length}</span>
          </div>
          <div className="chips">
            {f.members.map((m) => (
              <button key={m.label} type="button" className="chip" onClick={() => onSelect(m.sel)}>
                {m.label}
              </button>
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function NotesView({ data, idx, onSelect }: Props) {
  const groups = useMemo(() => {
    const m = new Map<string, Note[]>();
    for (const n of data.notes ?? []) {
      const k = n.severity || 'info';
      m.set(k, [...(m.get(k) ?? []), n]);
    }
    const keys = new Set([...SEVERITY_ORDER.filter((s) => s !== 'limit' || m.has(s)), ...m.keys()]);
    return [...keys].sort((a, b) => severityRank(a) - severityRank(b)).map((k) => ({ sev: k, notes: m.get(k) ?? [] }));
  }, [data]);

  const fails = useMemo(() => collectFlags(data, isFailure), [data]);
  const advisories = useMemo(() => collectFlags(data, isAdvisory), [data]);

  return (
    <div className="notes">
      <div className="grid-2">
        <div className="stack">
          {groups.map(({ sev, notes }) => (
            <Card key={sev} title={<span className={`sev sev-${sev}`}><span className="sev-icon" aria-hidden="true">{SEV_ICON[sev] ?? '·'}</span>{SEV_LABEL[sev] ?? sev} <span className="count">{notes.length}</span></span>}>
              {notes.length === 0 ? (
                <p className="muted small">None.</p>
              ) : (
                <ul className="note-list">
                  {notes.map((n, i) => {
                    const target = resolve(n.where, idx);
                    return (
                      <li key={i}>
                        <code className="note-code">{n.code}</code>
                        <span className="note-msg">{n.message}</span>
                        {n.where && (
                          target ? (
                            <button type="button" className="chip" onClick={() => onSelect(target)}>{n.where}</button>
                          ) : (
                            <span className="muted small">{n.where}</span>
                          )
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>
          ))}
        </div>

        <div className="stack">
          <Card title={<>Failing checks <span className="count">{fails.reduce((a, f) => a + f.members.length, 0)}</span></>}>
            <FlagList flags={fails} onSelect={onSelect} kind="fail" />
          </Card>
          <Card title={<>Advisory checks <span className="count">{advisories.reduce((a, f) => a + f.members.length, 0)}</span></>}>
            <p className="muted small">Checks exported with <code>ok: false, warn: true</code>: they do not fail the member but need the engineer’s judgement.</p>
            <FlagList flags={advisories} onSelect={onSelect} kind="warn" />
          </Card>
          <Card title="Limitations of this analysis">
            <ol className="limitations">
              {(data.limitations ?? []).map((l, i) => <li key={i}>{l}</li>)}
            </ol>
          </Card>
        </div>
      </div>

      <Card title="Design iterations">
        <div className="table-wrap">
          <table className="data dense">
            <thead>
              <tr>
                <th className="num">#</th>
                <th className="num">T1 (s)</th>
                <th className="num">W (kN)</th>
                <th className="num">Beam fails</th>
                <th className="num">Column fails</th>
                <th className="num">Slab fails</th>
                <th>Resizes made after this pass</th>
              </tr>
            </thead>
            <tbody>
              {(data.history ?? []).map((h) => (
                <tr key={h.iteration}>
                  <td className="num">{h.iteration}</td>
                  <td className="num">{fmt(h.T1, 4)}</td>
                  <td className="num">{fmt(h.W, 0)}</td>
                  <td className="num">{h.fails?.beams ?? '–'}</td>
                  <td className="num">{h.fails?.columns ?? '–'}</td>
                  <td className="num">{h.fails?.slabs ?? '–'}</td>
                  <td>
                    {h.changes.length === 0 ? (
                      <span className="txt-ok">✓ none (converged)</span>
                    ) : (
                      <details>
                        <summary>{h.changes.length} change{h.changes.length === 1 ? '' : 's'}</summary>
                        <div className="changes">{h.changes.map((c, i) => <code key={i}>{c}</code>)}</div>
                      </details>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">
          {data.summary?.converged ? 'Converged' : 'Not converged'} after {data.summary?.iterations ?? data.history?.length ?? '–'} iterations in {fmt(data.summary?.seconds, 1)} s.
        </p>
      </Card>
    </div>
  );
}
