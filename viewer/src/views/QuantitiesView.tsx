import { usePalette } from '../theme/ThemeContext';
import { Fragment } from 'react';
import type { Results } from '../types';
import { fmt } from '../lib';
import { Card, KV } from '../components/common';
import { HBarChart } from '../components/HBarChart';

/** Bill of quantities and steel summary from the optional `quantities` / `bbs_summary` keys. */
export function QuantitiesView({ data }: { data: Results }) {
  const p = usePalette();
  const q = data.quantities;
  const bbs = data.bbs_summary;
  if (!q) return <p className="muted">This results file has no <code>quantities</code> block.</p>;

  const dias = [...new Set([...Object.keys(q.steel_by_dia ?? {}), ...Object.values(q.steel_by_type ?? {}).flatMap((m) => Object.keys(m))])]
    .sort((a, b) => Number(a) - Number(b));
  const types = Object.keys(q.steel_by_type ?? {});

  // group BOQ rows by section, keeping first-appearance order of sections
  const sections: string[] = [];
  for (const r of q.rows ?? []) if (!sections.includes(r.section)) sections.push(r.section);

  const bbsDiff = bbs ? bbs.total_kg - q.steel_kg : null;

  return (
    <div className="analysis">
      <div className="grid-2">
        <Card title="Totals">
          <KV
            rows={[
              ['Concrete', `${fmt(q.concrete_m3, 2)} m³${q.concrete_m3_per_m2 !== undefined ? ` · ${fmt(q.concrete_m3_per_m2, 3)} m³/m² of slab` : ''}`],
              ['Reinforcement', `${fmt(q.steel_kg, 1)} kg${q.steel_kg_per_m2 !== undefined ? ` · ${fmt(q.steel_kg_per_m2, 1)} kg/m² of slab` : ''}`],
              ['Steel / concrete', `${fmt(q.kg_per_m3, 1)} kg/m³`],
              ...(q.slab_area_m2 !== undefined ? ([['Slab area', `${fmt(q.slab_area_m2, 1)} m²`]] as [string, string][]) : []),
              ...(bbs
                ? ([[
                  'Bar bending schedule',
                  `${bbs.rows.toLocaleString('en-IN')} rows · ${fmt(bbs.total_kg, 1)} kg${bbsDiff !== null && Math.abs(bbsDiff) > 0.5 ? ` (differs from BOQ by ${fmt(bbsDiff, 1)} kg)` : ' (matches BOQ)'}`,
                ]] as [string, string][])
                : []),
            ]}
          />
        </Card>
        <Card title="Steel by bar diameter">
          <HBarChart
            title="Reinforcement mass by bar diameter"
            series={[{ name: 'kg', color: p.chartQuantity }]}
            rows={dias.map((d) => ({ label: `${d} mm`, values: [q.steel_by_dia?.[d] ?? null] }))}
            format={(v) => fmt(v, 0)}
            unit="kg"
            width={380}
          />
        </Card>
      </div>

      <Card title="Steel by member type and diameter (kg)">
        <div className="table-wrap">
          <table className="data dense">
            <thead>
              <tr>
                <th>Member</th>
                {dias.map((d) => <th key={d} className="num">Ø{d}</th>)}
                <th className="num">Total</th>
              </tr>
            </thead>
            <tbody>
              {types.map((t) => {
                const row = q.steel_by_type[t] ?? {};
                const tot = Object.values(row).reduce((a, v) => a + v, 0);
                return (
                  <tr key={t}>
                    <td>{t}</td>
                    {dias.map((d) => <td key={d} className="num">{row[d] !== undefined ? fmt(row[d], 1) : '–'}</td>)}
                    <td className="num">{fmt(tot, 1)}</td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="strong">
                <td>Total</td>
                {dias.map((d) => <td key={d} className="num">{fmt(q.steel_by_dia?.[d], 1)}</td>)}
                <td className="num">{fmt(q.steel_kg, 1)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      </Card>

      <Card title="Bill of quantities">
        <div className="table-wrap">
          <table className="data dense">
            <thead>
              <tr>
                <th className="num">No.</th>
                <th>Item</th>
                <th className="num">Quantity</th>
                <th>Unit</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {sections.map((sec) => (
                <Fragment key={sec}>
                  <tr className="group-row">
                    <td colSpan={5}>{sec}</td>
                  </tr>
                  {q.rows.filter((r) => r.section === sec).map((r) => (
                    <tr key={r.no}>
                      <td className="num">{r.no}</td>
                      <td>{r.item}</td>
                      <td className="num">{fmt(r.qty, 2)}</td>
                      <td>{r.unit === 'm3' ? 'm³' : r.unit === 'm2' ? 'm²' : r.unit}</td>
                      <td className="muted small">{r.note || ''}</td>
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        {q.conventions && q.conventions.length > 0 && (
          <details className="mt">
            <summary className="small">Measurement conventions</summary>
            <ul className="conventions">
              {q.conventions.map((c, i) => <li key={i}>{c.replace(/^-\s*/, '')}</li>)}
            </ul>
          </details>
        )}
      </Card>
    </div>
  );
}
