/**
 * Properties in the Frame workspace. With nothing selected: the structure at a glance and the check
 * model list. With members of one family selected: the type picker (grouped, with status badges;
 * an option the members cannot take is disabled with its reason), the type's parameters, each with
 * an Auto switch, and the member's geometry. Where selected members differ a field shows "varies";
 * setting it sets it for all of them.
 */
import { useState } from 'react';
import { NumField, Row } from '../draft/DraftProps';
import type { ColumnSpec, ProjectDoc, SlabSpec, StructureDoc } from '../draft/model';
import { CATALOG, FAMILY_LABEL, STATUS_TEXT, badge, groupsOf, paramsFor, typeInfo, type Family, type ParamInfo, type TypeInfo } from './catalog';
import type { FrameIssue } from './check';
import {
  KEY_FAMILY, MAP_KEYS, beamLength, eraseMembers, memberType, moveMembers, parts, rotateColumns,
  selCount, setLocked, setParam, setShape, setType, splitFooting, type FrameSel,
} from './structure';

interface Props {
  doc: ProjectDoc;
  sel: FrameSel;
  setSel: (s: FrameSel) => void;
  issues: FrameIssue[];
  onIssue: (i: FrameIssue) => void;
  edit: (label: string, fn: (s: StructureDoc) => StructureDoc, select?: FrameSel) => boolean;
  run: (line: string) => void;
  onClose: () => void;
}

type Member = { type?: string; params?: Record<string, number | string>; locked?: boolean; kind?: string };
const VARIES = '__varies__';

/** One value if all agree, else VARIES. */
function common<T>(vals: T[]): T | typeof VARIES {
  return vals.every((v) => v === vals[0]) ? vals[0] : VARIES;
}

/** Why members cannot take this type, or null if they can. */
export function blockReason(t: TypeInfo, family: Family, members: Member[], st: StructureDoc | null): string | null {
  if (family === 'column' && t.shapes.length) {
    const bad = members.some((m) => !t.shapes.includes((m as ColumnSpec).shape ?? 'rect'));
    if (bad) return t.shapes.includes('circle') ? 'needs a circular column: set Shape to circle first' : `takes ${t.shapes.join(' or ')} columns only`;
  }
  if (family === 'footing') {
    const n = members.map((m) => ((m as unknown as { columns: string[] }).columns ?? []).length);
    const nCols = Object.keys(parts(st).columns).length;
    if (t.rules.includes('one_column') && n.some((k) => k !== 1)) return 'stands under one column: Split the footing first';
    if (t.rules.includes('two_or_more_columns') && n.some((k) => k < 2)) return 'needs two or more columns: select them and Combine footings';
    if (t.rules.includes('two_columns') && n.some((k) => k !== 2)) return 'joins exactly two columns: select two and Combine footings';
    if (t.rules.includes('all_columns') && n.some((k) => k !== nCols)) return 'takes every column: select all columns and Combine footings';
  }
  return null;
}

function TypePicker({ doc, family, ids, members, st, edit }: {
  doc: ProjectDoc; family: Family; ids: string[]; members: Member[]; st: StructureDoc | null; edit: Props['edit'];
}) {
  const own = common(members.map((m) => m.type ?? 'default'));
  const resolved = members.map((m) => memberType(doc, family, m as never));
  const def = memberType(doc, family, { kind: members[0]?.kind } as never);
  const shown = common(resolved.map((r) => r.key));
  const info = shown !== VARIES ? typeInfo(shown) : null;
  const onPick = (v: string) => {
    if (v === VARIES) return;
    edit('Set type', (s) => setType(s, family, ids, v, v === 'default' ? null : typeInfo(v) ?? null));
  };
  return (
    <>
      <Row k="Type">
        <select className="fp-type" value={own === VARIES ? VARIES : own} onChange={(e) => onPick(e.target.value)} aria-label={`Type of the selected ${family}s`}>
          {own === VARIES && <option value={VARIES} disabled>varies</option>}
          <option value="default">Project default ({def.info.label})</option>
          {groupsOf(family).map((g) => (
            <optgroup key={g.group} label={g.group}>
              {g.types.map((t) => {
                const why = blockReason(t, family, members, st);
                return (
                  <option key={t.key} value={t.key} disabled={!!why} title={why ?? t.summary}>
                    {t.label} — {badge(t)}{why ? ` (${why})` : ''}
                  </option>
                );
              })}
            </optgroup>
          ))}
        </select>
      </Row>
      {info && (
        <div className={`fp-typecard fp-${info.status}`}>
          <span className={`fp-status fp-status-${info.status}`}>{STATUS_TEXT[info.status]}{info.phase && info.status !== 'designed' ? ` · phase ${info.phase}` : ''}</span>
          <span className="fp-source">{resolved.every((r) => r.source === resolved[0].source) ? { user: 'set here', default: 'project default', auto: 'chosen by the engine' }[resolved[0].source] : 'mixed sources'}</span>
          <p>{info.summary}</p>
          {info.status !== 'designed' && <p className="fp-warn">Drawn and its loads carried; the engine does not design it yet{info.phase ? ` (phase ${info.phase})` : ''}.</p>}
          {info.codes.length > 0 && <p className="muted">{info.codes.join('; ')}</p>}
        </div>
      )}
    </>
  );
}

/** One parameter: Auto switch, value and unit, with help and clause on hover. */
function ParamRow({ p, family, ids, members, start, initial, edit }: {
  p: ParamInfo; family: Family; ids: string[]; members: Member[]; start?: (m: Member) => number; initial: number; edit: Props['edit'];
}) {
  const vals = members.map((m) => m.params?.[p.name]);
  const fixed = vals.map((v) => v !== undefined && v !== 'auto');
  const allFixed = fixed.every(Boolean), noneFixed = !fixed.some(Boolean);
  const v = common(vals.map((x, i) => (x !== undefined && x !== 'auto' ? x : start ? start(members[i]) : 'auto')));
  const set = (val: number | string) => edit(`Set ${p.name}`, (s) => setParam(s, family, ids, p.name, val));
  const tip = [p.help, p.clause].filter(Boolean).join(' — ');
  const later = p.status !== 'designed' ? `used from phase ${p.phase}` : '';
  return (
    <div className="kv-row fp-param" title={tip || undefined}>
      <dt>
        {p.label}
        {p.clause && <span className="fp-clause">{p.clause}</span>}
      </dt>
      <dd>
        {p.choices.length ? (
          <select value={allFixed && v !== VARIES ? String(v) : noneFixed ? 'auto' : VARIES} onChange={(e) => set(e.target.value)} aria-label={p.label}>
            {!allFixed && !noneFixed && <option value={VARIES} disabled>varies</option>}
            {!p.choices.includes('auto') && <option value="auto">auto</option>}
            {p.choices.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        ) : (
          <>
            <label className="fp-auto" title="Auto: the engine sizes it. Off: the value is fixed and the design never changes it.">
              <input
                type="checkbox"
                checked={noneFixed}
                ref={(el) => { if (el) el.indeterminate = !allFixed && !noneFixed; }}
                onChange={(e) => {
                  if (e.target.checked) set('auto');
                  else set(typeof v === 'number' ? v : initial);
                }}
              />
              Auto
            </label>
            {v === VARIES ? (
              <span className="fp-varies">varies</span>
            ) : typeof v === 'number' ? (
              <NumField
                value={v}
                unit={p.unit === '-' ? '' : p.unit}
                step={p.unit === 'mm' ? 25 : 0.025}
                min={p.min ?? undefined}
                max={p.max ?? undefined}
                label={p.label}
                onCommit={(x) => set(p.unit === 'm' && x > 20 ? x / 1000 : x)}
              />
            ) : (
              <span className="fp-varies">sized by the engine</span>
            )}
          </>
        )}
        {later && <span className="fp-later">{later}</span>}
      </dd>
    </div>
  );
}

function Params({ doc, family, ids, members, edit }: { doc: ProjectDoc; family: Family; ids: string[]; members: Member[]; edit: Props['edit'] }) {
  const keys = new Set(members.map((m) => memberType(doc, family, m as never).key));
  if (keys.size !== 1) return <p className="muted">The selected members have different types: give them one type to edit its parameters.</p>;
  const info = typeInfo([...keys][0])!;
  const list = paramsFor(family, info);
  if (!list.length) return <p className="muted">{info.label} has no parameters to set.</p>;
  // sizes the member carries itself: the design starts from them when auto
  const start = (name: string) => (family === 'column' && (name === 'b' || name === 'd')) || (family === 'beam' && (name === 'b' || name === 'D'))
    ? (m: Member) => (m as unknown as Record<string, number>)[name] : undefined;
  // the value a parameter takes when Auto is switched off: what is drawn, or a usual size
  const cols = parts(doc.structure).columns;
  const initial = (p: ParamInfo): number => {
    if (typeof p.default === 'number') return p.default;
    const m = members[0] as unknown as { columns?: string[] };
    const c = m.columns?.map((id) => cols[id]).find(Boolean);
    if (family === 'footing' && (p.name === 'Bx' || p.name === 'By') && c) return Math.round(Math.max(1.2, (p.name === 'Bx' ? c.b : c.d) + 0.9) * 10) / 10;
    const usual: Record<string, number> = { D: 450, t: 125, Bx: 1.5, By: 1.5 };
    return usual[p.name] ?? p.min ?? 1;
  };
  return (
    <dl className="kv">
      {list.map((p) => <ParamRow key={p.name} p={p} family={family} ids={ids} members={members} start={start(p.name)} initial={initial(p)} edit={edit} />)}
    </dl>
  );
}

function Summary({ doc, issues, onIssue, run }: Pick<Props, 'doc' | 'issues' | 'onIssue' | 'run'>) {
  const st = doc.structure;
  const [all, setAll] = useState(false);
  if (!st) {
    return (
      <>
        <h4>No structure yet</h4>
        <p className="muted">Frame the plan to get columns, beams, slab panels and footings from the walls, then edit them and pick their types.</p>
        <div className="fp-actions">
          <button type="button" className="btn" onClick={() => run('AUTOFRAME')}>Frame the plan</button>
          <button type="button" className="btn btn-ghost" onClick={() => run('DEFAULTS')}>Defaults…</button>
        </div>
      </>
    );
  }
  const p = parts(st);
  const errors = issues.filter((i) => i.severity === 'error').length;
  const locked = MAP_KEYS.reduce((n, k) => n + Object.values(p[k] as Record<string, Member>).filter((m) => m.locked).length, 0);
  const list = all ? issues : issues.slice(0, 12);
  return (
    <>
      <h4>Structure</h4>
      <dl className="kv">
        {MAP_KEYS.map((k) => <Row key={k} k={FAMILY_LABEL[KEY_FAMILY[k]] + 's'}>{Object.keys(p[k]).length}</Row>)}
        <Row k="Locked">{locked} <span className="muted">kept by Regenerate</span></Row>
        <Row k="Defaults">
          <button type="button" className="link-btn" onClick={() => run('DEFAULTS')}>
            {(['column', 'beam', 'slab', 'footing'] as Family[]).map((f) => {
              const k = doc.defaults?.[f] ?? CATALOG.defaults[f];
              return k === 'auto' ? `${f} auto` : typeInfo(k)?.label ?? k;
            }).join(' · ')}
          </button>
        </Row>
      </dl>
      <p className={`dp-ready ${errors ? 'fp-bad' : 'fp-good'}`}>
        {errors ? `✗ ${errors} problem${errors === 1 ? '' : 's'} to fix before designing` : issues.length ? `✓ Ready to design, ${issues.length} warning${issues.length === 1 ? '' : 's'}` : '✓ Ready to design'}
      </p>
      {issues.length > 0 && (
        <ul className="dp-issues">
          {list.map((i, k) => (
            <li key={k}>
              <button type="button" className={i.severity === 'error' ? 'dp-block' : 'dp-warn'} onClick={() => onIssue(i)}>
                {i.severity === 'error' ? '✗' : '!'} {i.message}
              </button>
            </li>
          ))}
        </ul>
      )}
      {issues.length > 12 && <button type="button" className="link-btn" onClick={() => setAll(!all)}>{all ? 'Fewer' : `All ${issues.length}`}</button>}
      <div className="fp-actions">
        <button type="button" className="btn" onClick={() => run('DESIGN')} disabled={errors > 0} title={errors ? 'Fix the problems first' : 'Save, then design on the server (DESIGN)'}>Design</button>
        <button type="button" className="btn btn-ghost" onClick={() => run('REGEN')} title="Frame again, keeping locked members (REGEN)">Regenerate</button>
      </div>
    </>
  );
}

export function FrameProps({ doc, sel, setSel, issues, onIssue, edit, run, onClose }: Props) {
  const st = doc.structure ?? null;
  const p = parts(st);
  const n = selCount(sel);
  const fams = MAP_KEYS.filter((k) => sel[k]?.length);
  let body;
  if (!n) body = <Summary doc={doc} issues={issues} onIssue={onIssue} run={run} />;
  else if (fams.length > 1) {
    body = (
      <>
        <h4>{n} selected</h4>
        <dl className="kv">
          {fams.map((k) => (
            <Row key={k} k={`${FAMILY_LABEL[KEY_FAMILY[k]]}s`}>
              {sel[k]!.length} <button type="button" className="link-btn" onClick={() => setSel({ [k]: sel[k] } as FrameSel)}>only these</button>
            </Row>
          ))}
        </dl>
        <p className="muted">Types and parameters are set one family at a time: keep only the columns, beams, slabs or footings.</p>
        <LockRow sel={sel} members={fams.flatMap((k) => sel[k]!.map((id) => (p[k] as Record<string, Member>)[id]))} edit={edit} />
        <div className="fp-actions">
          {(sel.columns?.length ?? 0) > 1 && <button type="button" className="btn btn-ghost" onClick={() => run('FOOTING COMBINE')}>Combine footings</button>}
          <button type="button" className="btn btn-ghost" onClick={() => edit('Erase', (s) => eraseMembers(s, sel), {})}>Erase</button>
        </div>
      </>
    );
  } else {
    const k = fams[0];
    const family = KEY_FAMILY[k];
    const ids = sel[k]!;
    const members = ids.map((id) => (p[k] as Record<string, Member>)[id]).filter(Boolean);
    const one = ids.length === 1 ? ids[0] : null;
    body = (
      <>
        <h4>{one ? `${FAMILY_LABEL[family]} ${one}` : `${ids.length} ${family}s`}</h4>
        <dl className="kv">
          <TypePicker doc={doc} family={family} ids={ids} members={members} st={st} edit={edit} />
        </dl>
        <Geometry doc={doc} family={family} ids={ids} edit={edit} run={run} />
        <h5 className="fp-h">Parameters</h5>
        <Params doc={doc} family={family} ids={ids} members={members} edit={edit} />
        <LockRow sel={sel} members={members} edit={edit} />
        <div className="fp-actions">
          {family === 'column' && <button type="button" className="btn btn-ghost" onClick={() => edit('Rotate columns', (s) => rotateColumns(s, ids))} title="A quarter turn: b and d swap (ROTATE)">Rotate 90°</button>}
          {family === 'column' && ids.length > 1 && <button type="button" className="btn btn-ghost" onClick={() => run('FOOTING COMBINE')} title="One footing under these columns (FOOTING COMBINE)">Combine footings</button>}
          {family === 'footing' && members.some((m) => ((m as unknown as { columns: string[] }).columns?.length ?? 0) > 1) && (
            <button type="button" className="btn btn-ghost" onClick={() => edit('Split footing', (s) => ids.reduce((acc, f) => splitFooting(acc, f), s), {})}>Split footing</button>
          )}
          <button type="button" className="btn btn-ghost" onClick={() => edit('Erase', (s) => eraseMembers(s, sel), {})}>Erase</button>
        </div>
        {one && <MemberIssues id={one} issues={issues} onIssue={onIssue} />}
      </>
    );
  }
  return (
    <aside className="palette palette-right inspector draft-props frame-props" aria-label="Properties">
      <header className="palette-head">
        <span className="palette-title">Properties</span>
        <button type="button" className="palette-x" onClick={onClose} aria-label="Close the properties palette" title="Close">×</button>
      </header>
      <div className="inspector-body">{body}</div>
    </aside>
  );
}

function LockRow({ sel, members, edit }: { sel: FrameSel; members: Member[]; edit: Props['edit'] }) {
  const on = members.filter((m) => m.locked).length;
  return (
    <label className="fp-lock" title="A locked member is kept as it is when the structure is regenerated. Editing a member locks it.">
      <input
        type="checkbox"
        checked={on === members.length && on > 0}
        ref={(el) => { if (el) el.indeterminate = on > 0 && on < members.length; }}
        onChange={(e) => edit(e.target.checked ? 'Lock' : 'Unlock', (s) => setLocked(s, sel, e.target.checked))}
      />
      Locked {members.length > 1 && on > 0 && on < members.length ? `(${on} of ${members.length})` : ''}
      <span className="muted"> — Regenerate keeps it</span>
    </label>
  );
}

function MemberIssues({ id, issues, onIssue }: { id: string; issues: FrameIssue[]; onIssue: (i: FrameIssue) => void }) {
  const mine = issues.filter((i) => MAP_KEYS.some((k) => i.sel[k]?.includes(id)));
  if (!mine.length) return null;
  return (
    <ul className="dp-issues fp-issues">
      {mine.map((i, k) => (
        <li key={k}><button type="button" className={i.severity === 'error' ? 'dp-block' : 'dp-warn'} onClick={() => onIssue(i)}>{i.severity === 'error' ? '✗' : '!'} {i.message}</button></li>
      ))}
    </ul>
  );
}

function Geometry({ doc, family, ids, edit, run }: { doc: ProjectDoc; family: Family; ids: string[]; edit: Props['edit']; run: (l: string) => void }) {
  const p = parts(doc.structure);
  const one = ids.length === 1 ? ids[0] : null;
  if (family === 'column') {
    const cols = ids.map((id) => p.columns[id]);
    const shape = common(cols.map((c) => c.shape ?? 'rect'));
    const c = one ? p.columns[one] : null;
    return (
      <dl className="kv">
        {c && (
          <Row k="Position">
            <NumField value={c.x} label="X" unit="X" onCommit={(x) => edit('Move column', (s) => moveMembers(s, { columns: [one!] }, [x - c.x, 0]))} />
            <NumField value={c.y} label="Y" unit="Y" onCommit={(y) => edit('Move column', (s) => moveMembers(s, { columns: [one!] }, [0, y - c.y]))} />
          </Row>
        )}
        <Row k="Shape">
          <select value={shape} onChange={(e) => edit('Column shape', (s) => setShape(s, ids, e.target.value as 'rect' | 'circle'))} aria-label="Column shape">
            {shape === VARIES && <option value={VARIES} disabled>varies</option>}
            <option value="rect">Rectangle</option>
            <option value="circle">Circle (analysed; designed from phase E)</option>
            <option value="L" disabled>L-shape (phase E)</option>
            <option value="T" disabled>T-shape (phase E)</option>
            <option value="steel" disabled>Rolled steel (phase I)</option>
          </select>
        </Row>
        {c?.note && <Row k="Why">{c.note}</Row>}
      </dl>
    );
  }
  if (family === 'beam') {
    const bs = ids.map((id) => p.beams[id]);
    const group = common(bs.map((b) => b.group ?? 'floor'));
    const b = one ? p.beams[one] : null;
    return (
      <dl className="kv">
        {b && <Row k="From – to">{b.x1.toFixed(2)}, {b.y1.toFixed(2)} → {b.x2.toFixed(2)}, {b.y2.toFixed(2)}</Row>}
        {b && <Row k="Span">{beamLength(b).toFixed(3)} m</Row>}
        <Row k="Level">
          <select
            value={group}
            onChange={(e) => {
              const g = e.target.value as 'floor' | 'plinth';
              edit('Beam level', (s) => ({ ...s, beams: Object.fromEntries(Object.entries(s.beams ?? {}).map(([k, x]) => [k, ids.includes(k) ? { ...x, group: g, locked: true } : x])) }));
            }}
            aria-label="Beam level"
          >
            {group === VARIES && <option value={VARIES} disabled>varies</option>}
            <option value="floor">Every floor and the roof</option>
            <option value="plinth">Plinth only</option>
          </select>
        </Row>
        <Row k="Ends">
          <button type="button" className="link-btn" onClick={() => run(`ENDS ${ids.join(' ')} pinned`)}>pinned</button>{' · '}
          <button type="button" className="link-btn" onClick={() => run(`ENDS ${ids.join(' ')} auto`)}>rigid</button>
        </Row>
      </dl>
    );
  }
  if (family === 'slab') {
    const ss = ids.map((id) => p.slabs[id]) as SlabSpec[];
    const kind = common(ss.map((x) => x.kind ?? 'slab'));
    const sl = one ? p.slabs[one] : null;
    return (
      <dl className="kv">
        {sl && <Row k="Size">{(sl.x1 - sl.x0).toFixed(2)} × {(sl.y1 - sl.y0).toFixed(2)} m</Row>}
        {sl?.label && <Row k="Room">{sl.label}</Row>}
        <Row k="Kind">
          <select
            value={kind}
            onChange={(e) => {
              const v = e.target.value as SlabSpec['kind'];
              edit('Panel kind', (s) => ({
                ...s,
                source: s.source === 'auto' ? 'auto+edits' : s.source,
                slabs: Object.fromEntries(Object.entries(s.slabs ?? {}).map(([k, x]) => [k, ids.includes(k) ? { ...x, kind: v, edge: v === 'cantilever' ? x.edge ?? 'S' : x.edge, locked: true } : x])),
              }));
            }}
            aria-label="Panel kind"
          >
            {kind === VARIES && <option value={VARIES} disabled>varies</option>}
            <option value="slab">Slab</option>
            <option value="cantilever">Cantilever (balcony)</option>
            <option value="stair">Stair well</option>
            <option value="lift">Lift well</option>
          </select>
        </Row>
        {sl?.kind === 'cantilever' && (
          <Row k="Projects from">
            <select
              value={sl.edge ?? 'S'}
              onChange={(e) => edit('Cantilever edge', (s) => ({ ...s, slabs: { ...s.slabs, [one!]: { ...sl, edge: e.target.value as 'N', locked: true } } }))}
              aria-label="The building side it projects from"
            >
              <option value="S">the south side</option>
              <option value="N">the north side</option>
              <option value="W">the west side</option>
              <option value="E">the east side</option>
            </select>
          </Row>
        )}
      </dl>
    );
  }
  const fs = ids.map((id) => p.footings[id]);
  return (
    <dl className="kv">
      <Row k="Columns">{[...new Set(fs.flatMap((f) => f.columns))].join(', ')}</Row>
    </dl>
  );
}

