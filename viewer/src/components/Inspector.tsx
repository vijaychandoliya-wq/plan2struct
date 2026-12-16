import type { ReactNode } from 'react';
import type { Beam, Column, Footing, Results, Selection, Slab, Typed, TypeSource } from '../types';
import {
  beamState,
  columnState,
  fmt,
  fmtInt,
  columnSize,
  footingColumns,
  isCircular,
  reviewState,
  size,
  slabKey,
  type Index,
} from '../lib';
import { ChecksList, KV, StateTag, StatusTag } from './common';
import { Icon } from '../cad/icons';

interface Props {
  data: Results;
  idx: Index;
  selection: Selection | null;
  onSelect: (s: Selection) => void;
  onLocate: (s: Selection) => void;
  onClose: () => void;
}

export function Inspector({ data, idx, selection, onSelect, onLocate, onClose }: Props) {
  let body: ReactNode = (
    <div className="inspector-empty">
      <p>Select a member on the plan, in 3D or in a schedule to see its full design here, or type <code>FIND C4</code> in the command line.</p>
      <p className="muted small">Columns show every storey; beams every level; slabs and footings their checks.</p>
    </div>
  );
  let title = 'Inspector';

  if (selection) {
    switch (selection.kind) {
      case 'column': {
        const c = idx.columnById.get(selection.id);
        if (c) { title = `Column ${c.id}`; body = <ColumnPanel c={c} level={selection.level} idx={idx} onSelect={onSelect} />; }
        break;
      }
      case 'beam': {
        const b = idx.beamById.get(selection.id);
        if (b) { title = `Beam ${b.id}`; body = <BeamPanel b={b} level={selection.level} onSelect={onSelect} />; }
        break;
      }
      case 'slab': {
        const s = selection.level ? idx.slabByKey.get(slabKey(selection.level, selection.id)) : data.slabs.find((x) => x.id === selection.id);
        if (s) { title = `Slab ${s.id} @ ${s.level}`; body = <SlabPanel s={s} data={data} onSelect={onSelect} />; }
        break;
      }
      case 'footing': {
        const f = idx.footingById.get(selection.id);
        if (f) { title = `Footing ${f.id}`; body = <FootingPanel f={f} onSelect={onSelect} />; }
        break;
      }
    }
  }

  return (
    <aside className="inspector palette palette-right" aria-label="Properties">
      <header className="palette-head">
        <span className="palette-title">Properties</span>
        <button type="button" className="palette-x" onClick={onClose} aria-label="Close the properties palette" title="Close">
          <Icon name="close" size={12} />
        </button>
      </header>
      <div className="insp-select">
        <h2 className={selection ? '' : 'none'}>{selection ? title : 'No selection'}</h2>
        {selection && (
          <button type="button" className="btn btn-small" onClick={() => onLocate(selection)} title="Show this member on the plan">
            Locate
          </button>
        )}
      </div>
      <div className="inspector-body" key={selection ? `${selection.kind}|${selection.id}` : 'none'}>{body}</div>
    </aside>
  );
}

/* ------------------------------------------------------------------ */

const SOURCE_TEXT: Record<TypeSource, string> = {
  auto: 'chosen by the engine',
  default: 'project default',
  user: 'set on this member',
};

/** The member type rows (results@2). Empty for results@1 files, which carry no types. */
function typeRows(m: Typed): [ReactNode, ReactNode][] {
  if (!m.type) return [];
  const source = m.type_source ? SOURCE_TEXT[m.type_source] ?? m.type_source : null;
  return [
    ['Type', <span title={m.type}>{m.type_label ?? m.type}{source && <span className="muted small"> · {source}</span>}</span>],
    ...(m.type_reason && m.type_source !== 'default' ? ([['Why this type', m.type_reason]] as [ReactNode, ReactNode][]) : []),
  ];
}

function ColumnPanel({ c, level, idx, onSelect }: { c: Column; level?: string; idx: Index; onSelect: (s: Selection) => void }) {
  const footing = idx.footingByColumn.get(c.id);
  const st = columnState(c);
  return (
    <>
      <div className="insp-summary">
        <StateTag state={st} text={st === 'ok' ? 'All storeys OK' : st === 'warn' ? 'OK · advisories' : 'Has failures'} />
        <KV
          rows={[
            ...typeRows(c),
            ['Position', `x ${fmt(c.x, 3)}, y ${fmt(c.y, 3)} m`],
            ['Section (plan)', isCircular(c) ? `circular, diameter ${fmtInt(c.b * 1000)} mm` : `${fmtInt(c.b * 1000)} × ${fmtInt(c.d * 1000)} mm (b along X, d along Y)`],
            ['Placed because', c.reason || '–'],
            ...(c.classification
              ? ([['Slender storeys', c.classification.slender_storeys.length ? c.classification.slender_storeys.join(', ') : 'none (short column)']] as [ReactNode, ReactNode][])
              : []),
            ['Footing', footing ? <button type="button" className="link" onClick={() => onSelect({ kind: 'footing', id: footing.id })}>{footing.id}</button> : '–'],
          ]}
        />
      </div>

      <h4>Per storey</h4>
      <div className="table-wrap">
        <table className="data dense">
          <thead>
            <tr>
              <th>Storey</th>
              <th className="num">b × d</th>
              <th>Main</th>
              <th className="num" title="biaxial interaction ratio">Util</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {[...c.storeys].reverse().map((s) => (
              <tr
                key={s.level}
                className={`clickable-row ${s.level === level ? 'selected' : ''}`}
                onClick={() => onSelect({ kind: 'column', id: c.id, level: s.level })}
              >
                <td className="storey-cell">{s.storey.replace(' to ', ' → ')}</td>
                <td className="num">{columnSize(c, s.b, s.d)}</td>
                <td>{s.main}</td>
                <td className={`num ${s.util > 1 ? 'txt-fail' : ''}`}>{fmt(s.util, 3)}</td>
                <td><StatusTag status={s.status} checks={s.checks} compact /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {[...c.storeys].reverse().map((s) => (
        <details key={s.level} className="storey-detail" open={s.level === level || (!level && reviewState(s.status, s.checks) !== 'ok')}>
          <summary>
            <span className="summary-title">{s.storey}</span>
            <span className="muted small">z {fmt(s.z0, 2)} → {fmt(s.z1, 2)} m</span>
            <StatusTag status={s.status} checks={s.checks} />
          </summary>
          <KV
            rows={[
              ['Section', isCircular(c) ? `circular, Ø${fmtInt(s.b)} mm` : `${size(s.b, s.d)} mm`],
              ['Main steel', `${s.main} · Asc ${fmtInt(s.asc)} mm² · p ${fmt(s.p, 2)} %`],
              ['Ties', s.ties],
              ...(s.tie_detail
                ? ([[
                  s.tie_detail.kind === 'helix' ? 'Helix' : s.tie_detail.kind === 'hoop' ? 'Circular hoops' : 'Tie detail',
                  s.tie_detail.kind === 'helix'
                    ? `Ø${s.tie_detail.dia} at ${s.tie_detail.s_lo} mm pitch over the full height · core Ø${fmtInt(s.tie_detail.Dk ?? 0)} to the outside of the helix · ${s.tie_detail.bonus ? '1.05 × strength (cl 39.4)' : 'no strength factor'}`
                    : s.tie_detail.kind === 'hoop'
                      ? `Ø${s.tie_detail.dia} @ ${s.tie_detail.s_lo} over lo ${fmtInt(s.tie_detail.lo)}, @ ${s.tie_detail.s_out} elsewhere · core Ø${fmtInt(s.tie_detail.Dk ?? 0)} · Ash ${fmt(s.tie_detail.Ash, 1)} mm²`
                      : `Ø${s.tie_detail.dia} @ ${s.tie_detail.s_lo} over lo ${fmtInt(s.tie_detail.lo)}, @ ${s.tie_detail.s_out} elsewhere · legs ${s.tie_detail.legs_long} × ${s.tie_detail.legs_short} · h ${fmt(s.tie_detail.h, 0)} · Ash ${fmt(s.tie_detail.Ash, 1)} mm²`,
                ]] as [string, string][])
                : []),
              ...(s.loading && s.loading.class !== 'none'
                ? ([[
                  'Loading class',
                  s.loading.ex == null || s.loading.ey == null
                    ? s.loading.class
                    : `${s.loading.class} · eccentricity ${fmt(s.loading.ex, 0)} mm along X, ${fmt(s.loading.ey, 0)} mm along Y (axial when both are under 0.05 of the size)`,
                ]] as [string, string][])
                : []),
              ['Governing combination', <span className="mono">{s.governing?.combo ?? '–'}{s.governing?.end ? ` (${s.governing.end})` : ''}</span>],
              ['Pu, Mux, Muy', `${fmt(s.governing?.P, 1)} kN, ${fmt(s.governing?.Mx, 1)} kN·m, ${fmt(s.governing?.My, 1)} kN·m`],
              ['Vu', `${fmt(s.Vu, 1)} kN`],
              ...(s.joint_shear?.length
                ? ([[
                  `Joint at ${s.joint_shear[0].level}`,
                  <span>
                    {s.joint_shear.map((j) => (
                      <span key={j.dir} className={j.ok ? '' : 'txt-fail'} style={{ display: 'block' }}>
                        beams along {j.dir}: {fmt(j.Vj, 0)} kN {j.ok ? '≤' : '>'} {fmt(j.Vc, 0)} kN ({fmt(j.coef, 1)}√fck × {fmtInt(j.bj)} × {fmtInt(j.wj)} mm, {j.faces} {j.faces === 1 ? 'face' : 'faces'} confined) · {fmt(j.ratio, 2)}
                      </span>
                    ))}
                  </span>,
                ]] as [string, ReactNode][])
                : []),
              ['Utilisation', <span className={s.util > 1 ? 'txt-fail' : ''}>{fmt(s.util, 3)} ({isCircular(c) ? 'resultant moment against the circle\'s capacity' : 'biaxial interaction'})</span>],
            ]}
          />
          <ChecksList checks={s.checks} />
        </details>
      ))}
    </>
  );
}

/* ------------------------------------------------------------------ */

function BeamPanel({ b, level, onSelect }: { b: Beam; level?: string; onSelect: (s: Selection) => void }) {
  const st = beamState(b);
  const L = Math.hypot(b.x2 - b.x1, b.y2 - b.y1);
  return (
    <>
      <div className="insp-summary">
        <StateTag state={st} text={st === 'ok' ? 'All levels OK' : st === 'warn' ? 'OK · advisories' : 'Has failures'} />
        <KV
          rows={[
            ...typeRows(b),
            ['Line', `${b.line} (${b.group})`],
            ...(b.classification ? ([['Continuity', b.classification.continuity]] as [ReactNode, ReactNode][]) : []),
            ...(b.classification?.role
              ? ([['Role', <span>{b.classification.role}{b.classification.role_why && <span className="muted small"> · {b.classification.role_why}</span>}</span>]] as [ReactNode, ReactNode][])
              : []),
            ...(b.classification?.ends && b.classification.ends.some((e) => e !== 'rigid')
              ? ([['Ends', `start ${b.classification.ends[0]} · far ${b.classification.ends[1]}`]] as [ReactNode, ReactNode][])
              : []),
            ['From → to', `(${fmt(b.x1, 2)}, ${fmt(b.y1, 2)}) → (${fmt(b.x2, 2)}, ${fmt(b.y2, 2)}) m`],
            ['Length', `${fmt(L, 3)} m c/c`],
            ['Carries a wall', b.on_wall ? 'yes' : 'no'],
            ...(b.note ? ([['Note', b.note]] as [string, string][]) : []),
          ]}
        />
      </div>

      <h4>Per level <span className="h4-note">section util · steel req/prov</span></h4>
      <div className="table-wrap">
        <table className="data dense">
          <thead>
            <tr>
              <th>Level</th>
              <th className="num">b × D</th>
              <th>Bottom</th>
              <th className="num" title="section util = max(Mu/Mu,lim, τv/0.9τc,max)">Section</th>
              <th className="num" title="steel required / provided (exported util)">Steel r/p</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {[...b.levels].reverse().map((l) => (
              <tr
                key={l.level}
                className={`clickable-row ${l.level === level ? 'selected' : ''}`}
                onClick={() => onSelect({ kind: 'beam', id: b.id, level: l.level })}
              >
                <td>{l.level}</td>
                <td className="num">{size(l.b, l.D)}</td>
                <td>{l.bottom}</td>
                <td className={`num ${(l.section_util ?? 0) > 1 ? 'txt-warn' : ''}`}>{fmt(l.section_util, 3)}</td>
                <td className="num">{fmt(l.util, 3)}</td>
                <td><StatusTag status={l.status} checks={l.checks} compact /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {[...b.levels].reverse().map((l) => {
        return (
          <details key={l.level} className="storey-detail" open={l.level === level || (!level && b.levels.length === 1)}>
            <summary>
              <span className="summary-title">{l.level}</span>
              <span className="muted small">z {fmt(l.z, 2)} m · {size(l.b, l.D)}</span>
              <StatusTag status={l.status} checks={l.checks} />
            </summary>
            <KV
              rows={[
                ['Span', `L ${fmtInt(l.L)} mm c/c · clear ${fmtInt(l.Lc)} mm`],
                ['Bottom', l.bottom],
                ['Top continuous', l.top_cont],
                ['Top extra L / R', `${l.top_L} / ${l.top_R}`],
                ['Stirrups', `${l.stir_end} over ${fmtInt(l.end_zone)} mm at ends, ${l.stir_mid} mid`],
                ['Torsion', `Tu ${fmt(l.Tu, 2)} kN·m${l.torsion ? ' · designed for torsion' : ' · below threshold'}`],
                [
                  'Section util',
                  <span className={(l.section_util ?? 0) > 1 ? 'txt-warn' : ''}>
                    {fmt(l.section_util, 3)}
                    {(l.section_util ?? 0) > 1 ? ' · doubly reinforced / near shear limit' : ''}
                  </span>,
                ],
                ['Steel req/prov', fmt(l.util, 3)],
                ...(l.flange
                  ? ([
                      [
                        'Flange',
                        `${l.flange.kind}-beam in sagging: ${fmtInt(l.flange.bf)} × ${fmtInt(l.flange.Df)} mm (l0 ${fmtInt(l.flange.l0)} mm); ` +
                          `midspan tension steel ${fmtInt(l.flange.ast_flanged)} mm² against ${fmtInt(l.flange.ast_rect)} mm² as a rectangle`,
                      ],
                      [
                        'Stiffness',
                        `gross I ×${fmt(l.flange.stiffness_ratio, 2)} with the flange; the frame is analysed with the web section`,
                      ],
                    ] as [ReactNode, ReactNode][])
                  : []),
                ...(l.pattern
                  ? ([
                      [
                        'Live-load patterns',
                        `span ${l.pattern.span} of ${l.pattern.of} on ${l.pattern.line}; imposed ${fmt(l.pattern.ratio, 2)} × dead. Sagging ${fmt(l.pattern.sag[1], 0)} kN·m ` +
                          `(${fmt(l.pattern.sag[0], 0)} on all spans), hogging ${fmt(l.pattern.hog[1], 0)} kN·m (${fmt(l.pattern.hog[0], 0)})`,
                      ],
                    ] as [ReactNode, ReactNode][])
                  : []),
              ]}
            />
            <table className="data dense mt">
              <thead>
                <tr>
                  <th>Mu (kN·m)</th>
                  <th className="num">Left</th>
                  <th className="num">Mid</th>
                  <th className="num">Right</th>
                </tr>
              </thead>
              <tbody>
                <tr><td>hogging</td><td className="num">{fmt(l.Mu?.L?.hog, 1)}</td><td className="num">{fmt(l.Mu?.M?.hog, 1)}</td><td className="num">{fmt(l.Mu?.R?.hog, 1)}</td></tr>
                <tr><td>sagging</td><td className="num">{fmt(l.Mu?.L?.sag, 1)}</td><td className="num">{fmt(l.Mu?.M?.sag, 1)}</td><td className="num">{fmt(l.Mu?.R?.sag, 1)}</td></tr>
              </tbody>
            </table>
            <table className="data dense mt">
              <thead>
                <tr><th>Vu (kN)</th><th className="num">end</th><th className="num">mid</th><th className="num">analysis</th><th className="num">sway</th></tr>
              </thead>
              <tbody>
                <tr><td></td><td className="num">{fmt(l.Vu?.end, 1)}</td><td className="num">{fmt(l.Vu?.mid, 1)}</td><td className="num">{fmt(l.Vu?.analysis, 1)}</td><td className="num">{fmt(l.Vu?.sway, 1)}</td></tr>
              </tbody>
            </table>
            <table className="data dense mt">
              <thead>
                <tr><th>Steel (mm²)</th><th className="num">required</th><th className="num">provided</th><th className="num">req/prov</th></tr>
              </thead>
              <tbody>
                {([
                  ['top, left support', l.req?.top_L, l.prov?.top_L || l.prov?.top_cont],
                  ['top, right support', l.req?.top_R, l.prov?.top_R || l.prov?.top_cont],
                  ['top, mid-span', Math.max(l.req?.top_M ?? 0, l.req?.min ?? 0), l.prov?.top_cont],
                  ['bottom', l.req?.bot, l.prov?.bot],
                ] as [string, number | undefined, number | undefined][]).map(([k, r, p]) => (
                  <tr key={k}>
                    <td>{k}</td>
                    <td className="num">{fmtInt(r)}</td>
                    <td className="num">{fmtInt(p)}</td>
                    <td className={`num ${r !== undefined && p && r / p > 1 ? 'txt-fail' : ''}`}>{r !== undefined && p ? fmt(r / p, 3) : '–'}</td>
                  </tr>
                ))}
                <tr className="muted"><td>minimum</td><td className="num">{fmtInt(l.req?.min)}</td><td></td><td></td></tr>
              </tbody>
            </table>
            <p className="muted small">
              Section util = max(Mu/Mu,lim, τv/0.9τc,max): above 1.00 the section needs compression steel or is close to the shear
              limit; it does not fail. Steel req/prov is the exported <code>util</code>. Pass/fail comes from status and the checks below.
            </p>
            <ChecksList checks={l.checks} />
          </details>
        );
      })}
    </>
  );
}

/* ------------------------------------------------------------------ */

function SlabPanel({ s, data, onSelect }: { s: Slab; data: Results; onSelect: (sel: Selection) => void }) {
  const same = data.slabs.filter((x) => x.id === s.id);
  const edges = s.continuity
    ? (['N', 'S', 'E', 'W'] as const).map((k) => `${k} ${s.continuity?.[k] ? 'continuous' : 'discontinuous'}`).join(' · ')
    : null;
  return (
    <>
      <div className="insp-summary">
        <StatusTag status={s.status} checks={s.checks} />
        <KV
          rows={[
            ...typeRows(s),
            ['Room / kind', `${s.label ?? '–'} · ${s.kind}${s.occupancy ? ` (${s.occupancy})` : ''}`],
            ['Extent', `(${fmt(s.x0, 2)}, ${fmt(s.y0, 2)}) – (${fmt(s.x1, 2)}, ${fmt(s.y1, 2)}) m`],
            ['lx × ly', `${size(s.lx, s.ly)} mm`],
            ['Thickness D', `${fmtInt(s.D)} mm`],
            ['Case', s.case],
            ...(s.sunk !== undefined
              ? ([['Level', s.sunk > 0 ? `dropped ${fmtInt(s.sunk)} mm below the floor` : 'flush with the floor']] as [string, string][])
              : []),
            ...(s.steps
              ? (Object.entries(s.steps).map(([side, st]) => [
                `Step, edge ${side}`,
                `${fmtInt(Math.abs(st.mm))} mm ${st.mm > 0 ? 'below' : 'above'} ${st.panels.join(', ')}: discontinuous`,
              ]) as [string, string][])
              : []),
            ...(s.continuous
              ? ([[
                'Continuous strip',
                `${s.continuous.chain.join(' + ')}, span ${s.continuous.index + 1} of ${s.continuous.chain.length} (${s.continuous.spans.map((l) => fmtInt(l)).join(', ')} mm) · ${
                  s.continuous.patterns ? `live-load patterns, ${s.continuous.cases.length - 1} arrangements` : 'live load on all spans'
                } · governing: ${s.continuous.governing.sag[s.continuous.index]}`,
              ]] as [string, string][])
              : []),
            ...(edges ? ([['Edges', edges]] as [string, string][]) : []),
            ...(s.edge ? ([['Supported edge', s.edge]] as [string, string][]) : []),
            ...(s.flat
              ? ([[
                'Flat slab',
                `${s.flat.type === 'plate' ? 'plate' : s.flat.drop > 0 ? `drop panels ${fmtInt(s.flat.drop)} mm below the soffit (${fmtInt(s.flat.D_drop)} mm thick there)` : 'no drop panels'}${
                  s.flat.head > 0 ? `, column heads ${fmtInt(s.flat.head)} mm` : ''
                } · span/d ${fmt(s.flat.defl.actual, 1)} (limit ${fmt(s.flat.defl.allowed, 1)}, along ${s.flat.defl.axis.toUpperCase()})`,
              ]] as [string, string][])
              : []),
            ...(s.rib
              ? ([[
                s.rib.kind === 'waffle' ? 'Waffle' : 'Ribbed',
                `${fmtInt(s.rib.bw)} mm ribs @ ${fmtInt(s.rib.s)}${s.rib.kind === 'waffle' ? ' both ways' : ''}, ${fmtInt(s.rib.D - s.rib.df)} mm below a ${fmtInt(s.rib.df)} mm topping · ${
                  fmt(s.rib.weight.slab, 2)} kN/m² against ${fmt(s.rib.weight.solid, 2)} for a solid slab of the same depth${
                  s.rib.head ? ` · solid heads ${fmtInt(s.rib.head)} mm square` : ''}${s.rib.block > 0 ? ` · permanent blocks ${fmt(s.rib.block, 1)} kN/m³` : ''}`,
              ]] as [string, string][])
              : []),
            ['wu (factored)', `${fmt(s.wu, 2)} kN/m²`],
          ]}
        />
      </div>
      {s.rib?.dirs && <RibDetail s={s} />}
      {s.flat && <FlatSlabDetail s={s} data={data} />}
      <h4>{s.flat ? 'Column strip steel and moments' : 'Steel and moments'}</h4>
      <table className="data dense">
        <thead>
          <tr><th>Position</th><th>Steel</th><th className="num">Mu (kN·m/m)</th></tr>
        </thead>
        <tbody>
          {[...new Set([...Object.keys(s.steel ?? {}), ...Object.keys(s.Mu ?? {})])].map((k) => (
            <tr key={k}>
              <td className="mono">{k}</td>
              <td>{s.steel?.[k] ?? '–'}</td>
              <td className="num">{fmt(s.Mu?.[k], 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Checks</h4>
      <ChecksList checks={s.checks} />
      {same.length > 1 && (
        <>
          <h4>{s.id} on other levels</h4>
          <table className="data dense">
            <thead><tr><th>Level</th><th className="num">D</th><th>Steel</th><th>Status</th></tr></thead>
            <tbody>
              {same.map((x) => (
                <tr key={x.level} className={`clickable-row ${x.level === s.level ? 'selected' : ''}`} onClick={() => onSelect({ kind: 'slab', id: x.id, level: x.level })}>
                  <td>{x.level}</td>
                  <td className="num">{fmtInt(x.D)}</td>
                  <td className="small">{Object.values(x.steel ?? {}).join(' · ')}</td>
                  <td><StatusTag status={x.status} checks={x.checks} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ */

/** The ribs of a ribbed or waffle panel on beams (IS 456 cl 30): bars per rib, solid band, links, per direction of ribs. */
function RibDetail({ s }: { s: Slab }) {
  const r = s.rib!;
  const bars = (b: { n: number; dia: number; area: number; req: number } | null | undefined) =>
    b ? `${b.n}-${b.dia} (${fmtInt(b.area)} of ${fmtInt(b.req)} mm²)` : '–';
  return (
    <>
      <h4>Ribs (per rib)</h4>
      <table className="data dense">
        <thead>
          <tr>
            <th>Along</th><th className="num">Span (mm)</th><th>Support</th><th className="num">bf (mm)</th><th className="num">d (mm)</th>
            <th className="num">+M (kN·m)</th><th className="num">−M (kN·m)</th><th className="num">V (kN)</th>
            <th>Bottom</th><th>Top at supports</th><th>Links</th>
          </tr>
        </thead>
        <tbody>
          {(['x', 'y'] as const).flatMap((k) => {
            const d = r.dirs?.[k];
            if (!d) return [];
            return [
              <tr key={k}>
                <td className="mono">{k === 'x' ? (r.kind === 'waffle' ? 'short span' : 'ribs') : 'long span'}</td>
                <td className="num">{fmtInt(d.span)}</td>
                <td>{d.support}</td>
                <td className="num">{fmtInt(d.bf)}</td>
                <td className="num">{fmtInt(d.d)}</td>
                <td className="num">{fmt(d.Mu_mid / 1e6, 1)}</td>
                <td className="num">{fmt(d.Mu_sup / 1e6, 1)}</td>
                <td className="num">{fmt(d.V / 1e3, 1)}</td>
                <td>{bars(d.bottom)}</td>
                <td>
                  {d.top
                    ? `${bars(d.top)}${d.top.nominal ? ' nominal' : ''}`
                    : d.band
                      ? `solid band ${fmtInt(d.band.length)} mm, ${d.band.bars ?? '–'}`
                      : '–'}
                </td>
                <td>{d.links ? `${d.links.dia} mm @ ${fmtInt(d.links.spacing)} for ${fmtInt(d.links.zone)} mm` : 'none'}</td>
              </tr>,
            ];
          })}
        </tbody>
      </table>
      {r.topping?.bars && (
        <p className="small">Topping mesh {r.topping.bars} mm both ways ({fmtInt(r.topping.area ?? 0)} mm²/m).</p>
      )}
    </>
  );
}

/** A flat slab's strips (the direct design method, IS 456 cl 31.4, 31.5.5) and the punching shear at its columns (cl 31.6). */
function FlatSlabDetail({ s, data }: { s: Slab; data: Results }) {
  const f = s.flat!;
  const punches = (data.punching ?? []).filter((p) => p.level === s.level && f.punch.includes(p.id));
  const bar = (b: { spec: string; ok: boolean; M: number }) => `${b.spec} (${fmt(Math.abs(b.M), 1)})`;
  return (
    <>
      <h4>Strips (direct design method)</h4>
      <table className="data dense">
        <thead>
          <tr>
            <th>Dir</th><th className="num">Span (mm)</th><th className="num">ln (mm)</th><th className="num">M0 (kN·m)</th>
            <th>Ends</th><th className="num">αc</th><th className="num">−M (kN·m)</th><th className="num">+M (kN·m)</th>
          </tr>
        </thead>
        <tbody>
          {(['x', 'y'] as const).map((k) => (
            <tr key={k}>
              <td className="mono">{k.toUpperCase()}</td>
              <td className="num">{fmtInt(f[k].l1)}</td>
              <td className="num">{fmtInt(f[k].ln)}</td>
              <td className="num">{fmt(f[k].M0, 1)}</td>
              <td>{f[k].ends.map((e) => (e === 'ext' ? 'exterior' : 'interior')).join(' / ')}</td>
              <td className="num">{f[k].alpha_c.map((a) => fmt(a, 2)).join(' / ')}</td>
              <td className="num">{f[k].neg.map((m) => fmt(m, 1)).join(' / ')}</td>
              <td className="num">{fmt(f[k].pos, 1)}{f[k].beta > 1.0001 ? ` (×${fmt(f[k].beta, 2)})` : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Column strip and middle strip bars (kN·m/m)</h4>
      <table className="data dense">
        <thead>
          <tr><th>Dir</th><th>Strip</th><th className="num">Width (mm)</th><th>Bottom</th><th>Top, start</th><th>Top, end</th></tr>
        </thead>
        <tbody>
          {(['x', 'y'] as const).flatMap((k) =>
            (['cs', 'ms'] as const).map((st) => (
              <tr key={`${k}${st}`}>
                <td className="mono">{k.toUpperCase()}</td>
                <td>{st === 'cs' ? 'column' : 'middle'}</td>
                <td className="num">{fmtInt(st === 'cs' ? f[k].w_cs : f[k].w_ms)}</td>
                <td>{bar(f[k][st].pos)}</td>
                <td>{bar(f[k][st].neg[0])}</td>
                <td>{bar(f[k][st].neg[1])}</td>
              </tr>
            )),
          )}
        </tbody>
      </table>
      {punches.length > 0 && (
        <>
          <h4>Punching shear (cl 31.6)</h4>
          <table className="data dense">
            <thead>
              <tr>
                <th>Column</th><th>Position</th><th className="num">V (kN)</th><th className="num">d (mm)</th>
                <th className="num">τ</th><th className="num">ks·τc</th><th>Shear reinforcement</th>
              </tr>
            </thead>
            <tbody>
              {punches.map((p) => (
                <tr key={p.id} className={p.ok ? '' : 'fail'} title={`${p.combo}: M transferred ${fmt(p.M_c[0], 0)} / ${fmt(p.M_c[1], 0)} kN·m on b0 = ${fmtInt(p.b0)} mm`}>
                  <td className="mono">{p.id}</td>
                  <td>{p.position}</td>
                  <td className="num">{fmtInt(p.V)}</td>
                  <td className="num">{fmtInt(p.d)}</td>
                  <td className="num">{fmt(p.tau, 2)}</td>
                  <td className="num">{fmt(p.ks_tc, 2)}</td>
                  <td>{p.links ? `${fmtInt(p.links.Asv)} mm² on ${p.links.lines} perimeter${p.links.lines === 1 ? '' : 's'}` : p.ok ? 'none' : 'over 1.5 τc: thicken'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

/** Strap footings state the two soil reactions the design rests on: R1 = P1·l/(l − e) and R2 = P1 + P2 − R1. */
function footingReactionRows(f: Footing): [ReactNode, ReactNode][] {
  const r = f.reactions as { R1?: number; R2?: number; e?: number; l?: number } | undefined;
  if (!f.strap || !r || r.R1 === undefined) return [];
  return [
    ['Reactions R1, R2', `${fmt(r.R1, 1)} kN under the edge column, ${fmt(r.R2, 1)} kN under the inner one`],
    ...(r.e !== undefined && r.l !== undefined
      ? ([['Eccentricity e, spacing l', `${fmt(r.e, 3)} m, ${fmt(r.l, 2)} m`]] as [ReactNode, ReactNode][])
      : []),
  ];
}

/** A raft states the method, the soil data it used, the settlement against the IS 1904 limit and its steel per direction. */
function raftRows(f: Footing): [ReactNode, ReactNode][] {
  const r = f.detail?.raft;
  if (!r) return [];
  const bars = (b: [number, number] | undefined) => (b ? `${b[0]} @ ${fmtInt(b[1])}` : '–');
  const s = r.settlement;
  const flexible = r.method === 'flexible';
  return [
    ['Method', flexible
      ? `Flexible (IS 2950 cl 5.2): a plate on compression-only Winkler springs, Wood-Armer moments over the column strips; projection ${fmt(r.projection, 2)} m`
      : `Rigid (conventional, IS 2950): linear soil pressure, strips between the column lines as free beams; projection ${fmt(r.projection, 2)} m`],
    ...(flexible && r.plate
      ? ([['Plate model', `${r.plate.nodes[0] - 1} × ${r.plate.nodes[1] - 1} elements of ${fmt(r.plate.element[0], 2)} × ${fmt(r.plate.element[1], 2)} m, ν ${fmt(r.plate.nu, 1)}; the rigid method gave ${fmtInt(r.plate.rigid_D)} mm${r.plate.lifted_cases ? `; the soil lifted in ${r.plate.lifted_cases} factored case${r.plate.lifted_cases === 1 ? '' : 's'}` : ''}`]] as [ReactNode, ReactNode][])
      : []),
    ['Effective depth d (X, Y)', `${fmtInt(r.d.x)}, ${fmtInt(r.d.y)} mm`],
    ['Steel along X', `bottom ${bars(r.bars.x?.bottom)}, top ${bars(r.bars.x?.top)} (M ${fmt(r.steel.x.Mbot, 0)} / ${fmt(r.steel.x.Mtop, 0)} kN·m per m)`],
    ['Steel along Y', `bottom ${bars(r.bars.y?.bottom)}, top ${bars(r.bars.y?.top)} (M ${fmt(r.steel.y.Mbot, 0)} / ${fmt(r.steel.y.Mtop, 0)} kN·m per m)`],
    ['Settlement', `${fmt(s.average, 1)} mm average, ${fmt(s.max, 1)} mm largest (limit ${fmt(s.limit, 0)} mm, IS 1904)${s.assumed ? ' · soil data assumed' : ''}`],
    ['Subgrade modulus ks', `${fmtInt(s.ks)} kN/m³ at this width (plate value ${fmtInt(s.ks_plate)}${s.assumed ? ', derived from the SBC' : ''})`],
    ['Rigidity', `${r.rigidity.rigid ? 'rigid' : 'flexible'}: largest column spacing ${fmt(r.rigidity.spacing, 2)} m against 1.75/λ = ${fmt(r.rigidity.limit, 2)} m`],
  ];
}

/** A strip footing is a beam on Winkler springs: it states the soil it assumed and the settlement that beam gives. */
function stripRows(f: Footing): [ReactNode, ReactNode][] {
  const s = f.detail?.soil;
  if (!s || f.detail?.method !== 'springs') return [];
  return [
    ['Method', 'Beam on compression-only Winkler springs (IS 2950): the soil pressure peaks under the columns; forces change with the strip depth'],
    ['Strip width, length', `${fmt(f.detail?.B0 ?? f.By, 2)} m, ${fmt(f.detail?.length ?? f.Bx, 2)} m`],
    ['Subgrade modulus ks', `${fmtInt(s.ks)} kN/m³ at this width (plate value ${fmtInt(s.ks_plate)}${s.assumed ? ', derived from the SBC · soil data assumed' : ''})`],
    ['Settlement', `${fmt(s.settlement_min, 1)} to ${fmt(s.settlement_max, 1)} mm under the columns; ${fmt(s.differential * 1000, 2)} mm per m between neighbours`],
    ['Relative stiffness', `λ ${fmt(s.lam, 3)} /m; largest column spacing ${fmt(s.spacing, 2)} m against 1.75/λ = ${fmt(s.lam > 0 ? 1.75 / s.lam : 0, 2)} m`],
  ];
}

/** A pile cap: the piles (number, size, length, spacing), their safe load and worst load, the lateral check, the shaft steel and the cap's steel and shear. */
function pileRows(f: Footing): [ReactNode, ReactNode][] {
  const p = f.detail?.piles, c = f.detail?.cap;
  if (!p || !c) return [];
  const cap = p.capacity;
  const bars = (a: 'x' | 'y') => `${c.bars[a].n} - ${c.bars[a].dia} mm (${fmtInt(c.bars[a].spacing)} c/c)`;
  const lat = p.lateral;
  return [
    ['Piles', `${p.n} bored cast in-situ, ${fmtInt(p.D)} mm × ${fmt(p.L, 1)} m, ${fmt(p.spacing, 2)} m apart (${p.head}-head)`],
    ['Safe load of a pile', p.method === 'load test'
      ? `${fmt(cap.Qsafe, 0)} kN (load test)`
      : `${fmt(cap.Qsafe, 0)} kN = Qu ${fmt(cap.Qu, 0)} / ${fmt(cap.fos ?? 2.5, 1)} (tip ${fmt(cap.Qb, 0)}, shaft ${fmt(cap.Qs, 0)} kN); pull-out ${fmt(cap.Tsafe, 0)} kN`],
    ['Worst pile load', `${fmt(p.loads.R_max, 0)} kN (${p.loads.case}) = ${fmt(p.loads.util * 100, 0)} % of the safe load; smallest ${fmt(p.loads.R_min, 0)} kN`],
    ...(lat ? ([['Lateral (IS 2911 Annex C)', lat.ok
      ? `${fmt(lat.H_allow ?? 0, 0)} kN a pile for 5 mm at the head; depth to fixity ${fmt(lat.zf ?? 0, 1)} m, ${lat.behaviour ?? ''} pile`
      : lat.why]] as [ReactNode, ReactNode][]) : []),
    ['Pile shaft', `${p.shaft.n} - ${p.shaft.dia} mm (${fmt(p.shaft.p * 100, 2)} %), ${p.shaft.links.dia} mm links at ${p.shaft.links.pitch} mm, M${p.fck}`],
    ['Cap steel, bottom', `along X ${bars('x')}; along Y ${bars('y')}; ${c.top.dia} mm at ${c.top.spacing} mm on top`],
    ['Cap governs by', `X: ${c.steel.x.governs}, Y: ${c.steel.y.governs}`],
    ['Cap shear and punching', `shear ${fmt(Math.max(c.shear.x.tau, c.shear.y.tau), 2)}, punching ${fmt(c.punch.tau, 2)} at the column and ${fmt(c.pile_punch.tau, 2)} at the worst pile, N/mm²`],
    ['Pile concrete, length', `${fmt(p.concrete, 2)} m³, ${fmt(p.length, 1)} m in all`],
  ];
}

function FootingPanel({ f, onSelect }: { f: Footing; onSelect: (s: Selection) => void }) {
  return (
    <>
      <div className="insp-summary">
        <StatusTag status={f.status} checks={f.checks} />
        <KV
          rows={[
            ...typeRows(f),
            [footingColumns(f).length > 1 ? 'Columns' : 'Column', (
              <span>
                {footingColumns(f).map((cid, i) => (
                  <span key={cid}>{i > 0 && ', '}<button type="button" className="link" onClick={() => onSelect({ kind: 'column', id: cid })}>{cid}</button></span>
                ))}
              </span>
            )],
            ['Centre', `x ${fmt(f.x, 3)}, y ${fmt(f.y, 3)} m`],
            [f.outlines && f.outlines.length > 1 ? 'Overall Bx × By' : 'Plan size Bx × By', `${fmt(f.Bx, 2)} × ${fmt(f.By, 2)} m`],
            ['Depth D', `${fmtInt(f.D)} mm`],
            ...(f.strap
              ? ([['Strap beam', `${fmtInt(f.strap.b * 1000)} × ${fmtInt(f.strap.D)} mm, ${fmt(Math.hypot(f.strap.x2 - f.strap.x1, f.strap.y2 - f.strap.y1), 2)} m between the columns`]] as [ReactNode, ReactNode][])
              : []),
            ...footingReactionRows(f),
            ...raftRows(f),
            ...stripRows(f),
            ...pileRows(f),
            ...(f.pressure
              ? ([['Soil pressure (DL+LL)', f.pressure.uniform
                  ? `${fmt(f.pressure.q_max, 1)} kN/m², uniform`
                  : `${fmt(f.pressure.q_min, 1)} to ${fmt(f.pressure.q_max, 1)} kN/m²`]] as [ReactNode, ReactNode][])
              : []),
            ['Bars along X', f.bars_x],
            ['Bars along Y', f.bars_y],
            ['P service', `${fmt(f.P_service, 1)} kN`],
            ['Pu', `${fmt(f.Pu, 1)} kN`],
            ...(f.detail?.piles ? [] : ([['qu (net factored)', `${fmt(f.qu, 1)} kN/m²`]] as [ReactNode, ReactNode][])),
            ['Combined with', f.combined_with?.length ? f.combined_with.join(', ') : '–'],
          ]}
        />
      </div>
      <h4>Checks</h4>
      <ChecksList checks={f.checks} />
    </>
  );
}
