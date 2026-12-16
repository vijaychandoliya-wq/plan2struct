import { useMemo, useState, type ReactNode } from 'react';
import type { Beam, BeamLevel, Column, ColumnStorey, Footing, Lintel, Punching, Results, Selection, Slab } from '../types';
import { columnSize, fmt, fmtInt, footingColumns, reviewState, size, type ReviewState } from '../lib';
import { DataTable, type Col } from '../components/DataTable';
import { Segmented, StatusTag } from '../components/common';
import { QuantitiesView } from './QuantitiesView';

export type SchedKind = 'columns' | 'beams' | 'slabs' | 'footings' | 'lintels' | 'punching' | 'quantities';
type StatusFilter = 'all' | 'fail' | 'warn' | 'ok';

interface Props {
  data: Results;
  selection: Selection | null;
  onSelect: (s: Selection) => void;
  kind: SchedKind;
  setKind: (k: SchedKind) => void;
}

interface ColRow { c: Column; s: ColumnStorey; st: ReviewState }
interface BeamRow { b: Beam; l: BeamLevel; st: ReviewState }
interface SlabRow { s: Slab; st: ReviewState }
interface FootRow { f: Footing; st: ReviewState }

const stateRank: Record<ReviewState, number> = { fail: 0, warn: 1, ok: 2 };

function matches(q: string, ...fields: (string | number | null | undefined)[]): boolean {
  if (!q) return true;
  const hay = fields.map((f) => (f === null || f === undefined ? '' : String(f))).join(' ').toLowerCase();
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((t) => hay.includes(t));
}

/** Ratio cell. `over` styles values above 1.0 (fail for columns, amber advisory for beam section util). */
function utilCell(u: number | null | undefined, over: 'fail' | 'warn' = 'fail') {
  if (u === null || u === undefined) return '–';
  return <span className={u > 1 ? `util over-${over}` : 'util'}>{fmt(u, 3)}</span>;
}

export function SchedulesView({ data, selection, onSelect, kind, setKind }: Props) {
  const [q, setQ] = useState('');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [level, setLevel] = useState<string>('');

  const levelNames = data.project.levels.map((l) => l.name);
  const passStatus = (st: ReviewState) => status === 'all' || st === status;
  const passLevel = (l: string | undefined) => !level || l === level;

  const colRows = useMemo<ColRow[]>(
    () => data.columns.flatMap((c) => c.storeys.map((s) => ({ c, s, st: reviewState(s.status, s.checks) }))),
    [data],
  );
  const beamRows = useMemo<BeamRow[]>(
    () => data.beams.flatMap((b) => b.levels.map((l) => ({ b, l, st: reviewState(l.status, l.checks) }))),
    [data],
  );
  const slabRows = useMemo<SlabRow[]>(() => data.slabs.map((s) => ({ s, st: reviewState(s.status, s.checks) })), [data]);
  const footRows = useMemo<FootRow[]>(() => data.footings.map((f) => ({ f, st: reviewState(f.status, f.checks) })), [data]);

  const lintelRows = useMemo<{ l: Lintel; st: ReviewState }[]>(
    () => (data.lintels ?? []).map((l) => ({ l, st: reviewState(l.status, l.checks) })),
    [data],
  );

  /** A flat slab's punching shear: shear reinforcement is advisory (it is designed), over 1.5 τc is a failure. */
  const punchRows = useMemo<{ p: Punching; st: ReviewState }[]>(
    () => (data.punching ?? []).map((p) => ({ p, st: !p.ok ? 'fail' : p.links ? 'warn' : 'ok' })),
    [data],
  );

  const counts = {
    punching: punchRows.length,
    lintels: lintelRows.length,
    columns: colRows.length,
    beams: beamRows.length,
    slabs: slabRows.length,
    footings: footRows.length,
  };

  const colCols: Col<ColRow>[] = [
    { key: 'id', label: 'Column', render: (r) => <b>{r.c.id}</b>, sort: (r) => r.c.id },
    { key: 'storey', label: 'Storey', render: (r) => r.s.storey, sort: (r) => r.s.z0 },
    { key: 'xy', label: 'x, y (m)', num: true, render: (r) => `${fmt(r.c.x, 2)}, ${fmt(r.c.y, 2)}` },
    { key: 'size', label: 'b × d (mm)', num: true, title: 'b along X, d along Y', render: (r) => columnSize(r.c, r.s.b, r.s.d), sort: (r) => r.s.b * r.s.d },
    { key: 'main', label: 'Main bars', render: (r) => r.s.main, sort: (r) => r.s.asc },
    { key: 'asc', label: 'Asc (mm²)', num: true, render: (r) => fmtInt(r.s.asc), sort: (r) => r.s.asc },
    { key: 'p', label: 'p (%)', num: true, render: (r) => fmt(r.s.p, 2), sort: (r) => r.s.p },
    { key: 'ties', label: 'Ties', render: (r) => <span className="wrap">{r.s.ties}</span> },
    { key: 'P', label: 'Pu (kN)', num: true, render: (r) => fmt(r.s.governing?.P, 0), sort: (r) => r.s.governing?.P },
    { key: 'Mx', label: 'Mux (kN·m)', num: true, render: (r) => fmt(r.s.governing?.Mx, 0), sort: (r) => r.s.governing?.Mx },
    { key: 'My', label: 'Muy (kN·m)', num: true, render: (r) => fmt(r.s.governing?.My, 0), sort: (r) => r.s.governing?.My },
    { key: 'combo', label: 'Governing combination', render: (r) => <span className="mono small">{r.s.governing?.combo ?? '–'}</span>, sort: (r) => r.s.governing?.combo },
    { key: 'util', label: 'Util', num: true, title: 'biaxial interaction ratio', render: (r) => utilCell(r.s.util), sort: (r) => r.s.util },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.s.status} checks={r.s.checks} />, sort: (r) => stateRank[r.st] },
  ];

  const beamCols: Col<BeamRow>[] = [
    { key: 'id', label: 'Beam', render: (r) => <b>{r.b.id}</b>, sort: (r) => r.b.id },
    { key: 'level', label: 'Level', render: (r) => r.l.level, sort: (r) => r.l.z },
    { key: 'line', label: 'Line', render: (r) => r.b.line, sort: (r) => r.b.line },
    { key: 'L', label: 'L (mm)', num: true, title: 'centre-to-centre', render: (r) => fmtInt(r.l.L), sort: (r) => r.l.L },
    { key: 'size', label: 'b × D (mm)', num: true, render: (r) => size(r.l.b, r.l.D), sort: (r) => r.l.b * r.l.D },
    { key: 'bottom', label: 'Bottom', render: (r) => r.l.bottom },
    { key: 'top', label: 'Top cont.', render: (r) => r.l.top_cont },
    { key: 'topL', label: 'Top L', render: (r) => r.l.top_L },
    { key: 'topR', label: 'Top R', render: (r) => r.l.top_R },
    { key: 'stir', label: 'Stirrups end / mid', render: (r) => <span className="wrap">{r.l.stir_end} / {r.l.stir_mid}</span> },
    {
      key: 'Mu', label: 'Mu hog max (kN·m)', num: true,
      render: (r) => fmt(Math.max(r.l.Mu?.L?.hog ?? 0, r.l.Mu?.R?.hog ?? 0), 1),
      sort: (r) => Math.max(r.l.Mu?.L?.hog ?? 0, r.l.Mu?.R?.hog ?? 0),
    },
    { key: 'Vu', label: 'Vu end (kN)', num: true, render: (r) => fmt(r.l.Vu?.end, 1), sort: (r) => r.l.Vu?.end },
    { key: 'sutil', label: 'Section util', num: true, title: 'max(Mu/Mu,lim, τv/0.9τc,max); > 1.00 = doubly reinforced / near shear limit, not a failure', render: (r) => utilCell(r.l.section_util, 'warn'), sort: (r) => r.l.section_util },
    { key: 'util', label: 'Steel req/prov', num: true, title: 'exported util: steel required / provided', render: (r) => utilCell(r.l.util), sort: (r) => r.l.util },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.l.status} checks={r.l.checks} />, sort: (r) => stateRank[r.st] },
  ];

  const slabCols: Col<SlabRow>[] = [
    { key: 'id', label: 'Slab', render: (r) => <b>{r.s.id}</b>, sort: (r) => r.s.id },
    { key: 'level', label: 'Level', render: (r) => r.s.level, sort: (r) => levelNames.indexOf(r.s.level) },
    { key: 'label', label: 'Room', render: (r) => r.s.label ?? '–', sort: (r) => r.s.label },
    { key: 'kind', label: 'Kind', render: (r) => r.s.kind, sort: (r) => r.s.kind },
    { key: 'span', label: 'lx × ly (mm)', num: true, render: (r) => size(r.s.lx, r.s.ly), sort: (r) => r.s.lx },
    { key: 'D', label: 'D (mm)', num: true, render: (r) => fmtInt(r.s.D), sort: (r) => r.s.D },
    { key: 'case', label: 'Case', render: (r) => <span className="wrap small">{r.s.case}</span>, sort: (r) => r.s.case },
    {
      key: 'steel', label: 'Steel',
      render: (r) => (
        <span className="wrap small">
          {Object.entries(r.s.steel ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ')}
        </span>
      ),
    },
    { key: 'wu', label: 'wu (kN/m²)', num: true, render: (r) => fmt(r.s.wu, 2), sort: (r) => r.s.wu },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.s.status} checks={r.s.checks} />, sort: (r) => stateRank[r.st] },
  ];

  const footCols: Col<FootRow>[] = [
    { key: 'id', label: 'Footing', render: (r) => <b>{r.f.id}</b>, sort: (r) => r.f.id },
    { key: 'col', label: 'Columns', render: (r) => footingColumns(r.f).join(', '), sort: (r) => r.f.column },
    { key: 'type', label: 'Type', render: (r) => r.f.type_label ?? '–', sort: (r) => r.f.type ?? '' },
    { key: 'xy', label: 'x, y (m)', num: true, render: (r) => `${fmt(r.f.x, 2)}, ${fmt(r.f.y, 2)}` },
    { key: 'B', label: 'Bx × By (m)', num: true, render: (r) => `${fmt(r.f.Bx, 2)} × ${fmt(r.f.By, 2)}`, sort: (r) => r.f.Bx * r.f.By },
    { key: 'D', label: 'D (mm)', num: true, render: (r) => fmtInt(r.f.D), sort: (r) => r.f.D },
    { key: 'bx', label: 'Bars X', render: (r) => r.f.bars_x },
    { key: 'by', label: 'Bars Y', render: (r) => r.f.bars_y },
    { key: 'Ps', label: 'P service (kN)', num: true, render: (r) => fmt(r.f.P_service, 0), sort: (r) => r.f.P_service },
    { key: 'Pu', label: 'Pu (kN)', num: true, render: (r) => fmt(r.f.Pu, 0), sort: (r) => r.f.Pu },
    { key: 'qu', label: 'qu (kN/m²)', num: true, render: (r) => fmt(r.f.qu, 0), sort: (r) => r.f.qu },
    { key: 'comb', label: 'Combined with', render: (r) => (r.f.combined_with?.length ? r.f.combined_with.join(', ') : '–') },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.f.status} checks={r.f.checks} />, sort: (r) => stateRank[r.st] },
  ];

  const lintelCols: Col<{ l: Lintel; st: ReviewState }>[] = [
    { key: 'id', label: 'Lintel', render: (r) => <b>{r.l.id}</b>, sort: (r) => Number(r.l.id.slice(1)) },
    { key: 'plan', label: 'Wall on', title: 'the plan sheet the wall is drawn on', render: (r) => r.l.plan, sort: (r) => r.l.plan },
    { key: 'levels', label: 'Levels', render: (r) => <span className="wrap small">{r.l.levels.join(', ')}</span> },
    { key: 'kind', label: 'Opening', render: (r) => r.l.kind, sort: (r) => r.l.kind },
    { key: 'span', label: 'Clear span (mm)', num: true, render: (r) => fmtInt(r.l.span), sort: (r) => r.l.span },
    { key: 'size', label: 'b × D (mm)', num: true, render: (r) => size(r.l.b, r.l.D), sort: (r) => r.l.b * r.l.D },
    { key: 'bottom', label: 'Bottom', render: (r) => r.l.text.bottom },
    { key: 'top', label: 'Top', render: (r) => r.l.text.top },
    { key: 'stir', label: 'Stirrups', render: (r) => r.l.text.stirrups },
    { key: 'bear', label: 'Bearing (mm)', num: true, render: (r) => fmtInt(r.l.bearing), sort: (r) => r.l.bearing },
    { key: 'Mu', label: 'Mu (kN·m)', num: true, render: (r) => fmt(r.l.Mu, 2), sort: (r) => r.l.Mu },
    { key: 'Vu', label: 'Vu (kN)', num: true, render: (r) => fmt(r.l.Vu, 1), sort: (r) => r.l.Vu },
    { key: 'util', label: 'Steel req/prov', num: true, render: (r) => utilCell(r.l.util), sort: (r) => r.l.util },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.l.status} checks={r.l.checks} />, sort: (r) => stateRank[r.st] },
  ];

  const punchCols: Col<{ p: Punching; st: ReviewState }>[] = [
    { key: 'id', label: 'Column', render: (r) => <b>{r.p.id}</b>, sort: (r) => r.p.id },
    { key: 'level', label: 'Level', render: (r) => r.p.level, sort: (r) => levelNames.indexOf(r.p.level) },
    { key: 'pos', label: 'Position', render: (r) => r.p.position, sort: (r) => r.p.position },
    { key: 'sup', label: 'Support (mm)', num: true, title: 'the column, or the column head when there is one', render: (r) => size(r.p.support[0], r.p.support[1]) },
    { key: 'drop', label: 'Drop (mm)', num: true, render: (r) => (r.p.drop ? fmtInt(r.p.drop) : '–'), sort: (r) => r.p.drop },
    { key: 'd', label: 'd (mm)', num: true, render: (r) => fmtInt(r.p.d), sort: (r) => r.p.d },
    { key: 'b0', label: 'b0 (mm)', num: true, title: 'the critical perimeter at d/2', render: (r) => fmtInt(r.p.b0), sort: (r) => r.p.b0 },
    { key: 'V', label: 'V (kN)', num: true, render: (r) => fmtInt(r.p.V), sort: (r) => r.p.V },
    { key: 'Mc', label: 'M transferred (kN·m)', num: true, title: 'about the centroid of the section, per direction', render: (r) => `${fmt(r.p.M_c[0], 0)} / ${fmt(r.p.M_c[1], 0)}` },
    { key: 'tau', label: 'τ (N/mm²)', num: true, render: (r) => fmt(r.p.tau, 2), sort: (r) => r.p.tau },
    { key: 'allowed', label: 'ks·τc', num: true, title: 'cl 31.6.3.1; shear reinforcement is designed between this and 1.5 τc', render: (r) => fmt(r.p.ks_tc, 2), sort: (r) => r.p.ks_tc },
    { key: 'links', label: 'Shear reinforcement', render: (r) => (r.p.links ? `${fmtInt(r.p.links.Asv)} mm² on ${r.p.links.lines} perimeter${r.p.links.lines === 1 ? '' : 's'}` : '–') },
    { key: 'combo', label: 'Governing combination', render: (r) => <span className="mono small">{r.p.combo}</span> },
    { key: 'status', label: 'Status', render: (r) => <StatusTag status={r.p.ok ? 'ok' : 'fail'} checks={[]} />, sort: (r) => stateRank[r.st] },
  ];

  const sel = selection;
  const showLevel = kind !== 'footings' && kind !== 'quantities' && kind !== 'lintels';

  let table: ReactNode;
  let shown = 0;
  if (kind === 'columns') {
    const rows = colRows.filter((r) => passStatus(r.st) && passLevel(r.s.level) && matches(q, r.c.id, r.s.storey, r.s.main, r.s.ties, r.s.governing?.combo, r.c.reason));
    shown = rows.length;
    table = (
      <DataTable
        rows={rows}
        cols={colCols}
        rowKey={(r) => `${r.c.id}:${r.s.level}`}
        onRowClick={(r) => onSelect({ kind: 'column', id: r.c.id, level: r.s.level })}
        isSelected={(r) => sel?.kind === 'column' && sel.id === r.c.id && (!sel.level || sel.level === r.s.level)}
        rowClass={(r) => `row-${r.st}`}
        dense
      />
    );
  } else if (kind === 'beams') {
    const rows = beamRows.filter((r) => passStatus(r.st) && passLevel(r.l.level) && matches(q, r.b.id, r.l.level, r.b.line, r.b.group, r.b.note, r.l.bottom, r.l.top_cont));
    shown = rows.length;
    table = (
      <DataTable
        rows={rows}
        cols={beamCols}
        rowKey={(r) => `${r.b.id}:${r.l.level}`}
        onRowClick={(r) => onSelect({ kind: 'beam', id: r.b.id, level: r.l.level })}
        isSelected={(r) => sel?.kind === 'beam' && sel.id === r.b.id && (!sel.level || sel.level === r.l.level)}
        rowClass={(r) => `row-${r.st}`}
        dense
      />
    );
  } else if (kind === 'slabs') {
    const rows = slabRows.filter((r) => passStatus(r.st) && passLevel(r.s.level) && matches(q, r.s.id, r.s.level, r.s.label, r.s.kind, r.s.case));
    shown = rows.length;
    table = (
      <DataTable
        rows={rows}
        cols={slabCols}
        rowKey={(r) => `${r.s.level}:${r.s.id}`}
        onRowClick={(r) => onSelect({ kind: 'slab', id: r.s.id, level: r.s.level })}
        isSelected={(r) => sel?.kind === 'slab' && sel.id === r.s.id && sel.level === r.s.level}
        rowClass={(r) => `row-${r.st}`}
        dense
      />
    );
  } else if (kind === 'quantities') {
    table = null;
  } else if (kind === 'punching') {
    const rows = punchRows.filter((r) => passStatus(r.st) && passLevel(r.p.level) && matches(q, r.p.id, r.p.level, r.p.position, r.p.combo));
    shown = rows.length;
    table = <DataTable rows={rows} cols={punchCols} rowKey={(r) => `${r.p.level}:${r.p.id}`} rowClass={(r) => `row-${r.st}`} dense />;
  } else if (kind === 'lintels') {
    const rows = lintelRows.filter((r) => passStatus(r.st) && (!level || r.l.levels.includes(level)) && matches(q, r.l.id, r.l.plan, r.l.kind, r.l.levels.join(' '), r.l.text.bottom));
    shown = rows.length;
    table = <DataTable rows={rows} cols={lintelCols} rowKey={(r) => r.l.id} rowClass={(r) => `row-${r.st}`} dense />;
  } else {
    const rows = footRows.filter((r) => passStatus(r.st) && matches(q, r.f.id, footingColumns(r.f).join(' '), r.f.type_label, r.f.bars_x, r.f.bars_y));
    shown = rows.length;
    table = (
      <DataTable
        rows={rows}
        cols={footCols}
        rowKey={(r) => r.f.id}
        onRowClick={(r) => onSelect({ kind: 'footing', id: r.f.id })}
        isSelected={(r) => sel?.kind === 'footing' && sel.id === r.f.id}
        rowClass={(r) => `row-${r.st}`}
        dense
      />
    );
  }

  return (
    <div className="schedules">
      <div className="toolbar">
        <Segmented
          label="Schedule"
          value={kind}
          onChange={setKind}
          options={[
            { value: 'columns', label: `Columns (${counts.columns})` },
            { value: 'beams', label: `Beams (${counts.beams})` },
            { value: 'slabs', label: `Slabs (${counts.slabs})` },
            { value: 'footings', label: `Footings (${counts.footings})` },
            ...(counts.lintels ? [{ value: 'lintels' as const, label: `Lintels (${counts.lintels})` }] : []),
            ...(counts.punching ? [{ value: 'punching' as const, label: `Punching (${counts.punching})` }] : []),
            ...(data.quantities ? [{ value: 'quantities' as const, label: 'Quantities' }] : []),
          ]}
        />
        <div className="toolbar-group" hidden={kind === 'quantities'}>
          <input
            type="search"
            className="search"
            placeholder="Filter: id, level, bars, combination…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            aria-label="Filter rows"
          />
          {(showLevel || kind === 'lintels') && (
            <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level filter">
              <option value="">All levels</option>
              {levelNames.map((l) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>
          )}
          <Segmented
            label="Status filter"
            value={status}
            onChange={setStatus}
            options={[
              { value: 'all', label: 'All' },
              { value: 'fail', label: '✗ Fail' },
              { value: 'warn', label: '! Advisory' },
              { value: 'ok', label: '✓ OK' },
            ]}
          />
          <span className="muted small">{shown} rows</span>
        </div>
      </div>
      {kind === 'quantities' ? (
        <div className="pane-scroll">
          <QuantitiesView data={data} />
        </div>
      ) : (
        <div className="schedule-table">{table}</div>
      )}
    </div>
  );
}
