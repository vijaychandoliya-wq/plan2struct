import { usePalette } from '../theme/ThemeContext';
import type { ReactNode } from 'react';
import type { DesignBasis, Results } from '../types';
import { DRIFT_LIMIT, fmt, fmtInt, pct } from '../lib';
import { Card, KV, PassFail } from '../components/common';
import { HBarChart } from '../components/HBarChart';


function basisRows(b: DesignBasis): [ReactNode, ReactNode][] {
  const u = (v: unknown, unit = '') => (v === undefined || v === null ? '–' : `${String(v)}${unit ? ` ${unit}` : ''}`);
  return [
    ['Concrete fck (beam / column / slab / footing)', `M${b.fck_beam} / M${b.fck_column} / M${b.fck_slab} / M${b.fck_footing}`],
    ['Steel fy', u(b.fy, 'N/mm²')],
    ['Exposure', u(b.exposure)],
    ['Clear cover (slab / beam / column / footing)', `${b.cover_slab} / ${b.cover_beam} / ${b.cover_column} / ${b.cover_footing} mm`],
    ['Seismic zone, soil type', `${u(b.zone)}, type ${u(b.soil)}`],
    ['Importance I, response reduction R', `${u(b.importance)}, ${u(b.response_reduction)}`],
    ['Frame type (for Ta)', u(b.frame_type)],
    ['Basic wind speed, terrain, Cf', `${u(b.basic_wind_speed, 'm/s')}, category ${u(b.terrain)}, ${u(b.force_coefficient)}`],
    ['Net SBC (seismic increase)', `${u(b.sbc, 'kN/m²')} (+${fmt((b.sbc_seismic_increase ?? 0) * 100, 0)} %)`],
    ['Soil: subgrade modulus ks, kind, base model', `${b.ks ? `${u(b.ks, 'kN/m³')} (plate)` : 'derived from the SBC (assumed)'}, ${u(b.soil_kind ?? 'granular')}, ${b.soil_springs ? 'springs under the columns' : 'fixed bases'}`],
    ['Piles: soil layers, tested safe load', `${b.pile_layers?.length ? `${b.pile_layers.length} layer${b.pile_layers.length === 1 ? '' : 's'}, ${fmt(b.pile_layers.reduce((s, l) => s + l.t, 0), 1)} m` : 'none given'}, ${b.pile_capacity ? u(b.pile_capacity, 'kN') : 'static formula'}`],
    ['Foundation depth, min footing thickness', `${u(b.foundation_depth, 'm')}, ${u(b.footing_thickness_min, 'm')}`],
    ['Floor finish / terrace finish / sunk fill / stair', `${b.floor_finish} / ${b.terrace_finish} / ${b.sunk_fill} / ${b.stair_dead} kN/m²`],
    ['Wall material', u(b.wall_material)],
    ['Open-storey factor', u(b.open_storey_factor)],
    ['Max span, min column', `${u(b.max_span, 'm')}, ${Array.isArray(b.min_column) ? b.min_column.map((v) => fmtInt(v * 1000)).join(' × ') + ' mm' : '–'}`],
  ];
}

export function AnalysisView({ data }: { data: Results }) {
  const p = usePalette();
  const a = data.analysis;
  const sz = a?.seismic;
  const modal = a?.modal ?? [];
  const lastModal = modal[modal.length - 1];
  const drift = a?.drift ?? [];
  const wind = a?.wind;
  const gc = a?.gravity_check ?? {};
  const scwb = data.scwb ?? [];
  const scwbFail = scwb.filter((j) => !j.ok);
  const scwbMin = scwb.reduce<(typeof scwb)[number] | null>((m, j) => (!m || j.ratio < m.ratio ? j : m), null);
  const joints = data.joint_shear ?? [];
  const jointFail = joints.filter((j) => !j.ok);
  const jointMax = joints.reduce<(typeof joints)[number] | null>((m, j) => (!m || j.ratio > m.ratio ? j : m), null);

  const sLevels = sz?.levels ?? [];
  const shearRows = sLevels.map((l, i) => ({
    level: l.level,
    h: l.h,
    W: l.W,
    cm: l.cm,
    QX: sz?.X?.Q?.[i] ?? null,
    QY: sz?.Y?.Q?.[i] ?? null,
    VX: sz?.X?.storey_shear?.find((s) => s.level === l.level)?.V ?? null,
    VY: sz?.Y?.storey_shear?.find((s) => s.level === l.level)?.V ?? null,
  }));

  const driftOk = (r: (typeof drift)[number]) => Math.max(r.ratio_X, r.ratio_Y) <= DRIFT_LIMIT + 1e-12;

  return (
    <div className="analysis">
      <div className="grid-2">
        <Card title="Design basis">
          <KV rows={basisRows(data.project.basis)} />
        </Card>

        <Card title="Seismic parameters (IS 1893)">
          {sz ? (
            <>
              <KV
                rows={[
                  ['Zone / Z', `${sz.zone} / ${fmt(sz.Z, 2)}`],
                  ['I, R', `${fmt(sz.I, 1)}, ${fmt(sz.R, 1)}`],
                  ['Soil type', String(sz.soil)],
                  ['Seismic weight W', `${fmt(sz.W, 0)} kN`],
                  ['Height h', `${fmt(sz.h, 2)} m`],
                  ['Dynamic analysis required', sz.dynamic_required ? 'yes' : 'no'],
                ]}
              />
              <table className="data dense mt">
                <thead>
                  <tr><th></th><th className="num">X</th><th className="num">Y</th><th>unit</th></tr>
                </thead>
                <tbody>
                  {([
                    ['Ta (empirical)', 'Ta', 3, 's'],
                    ['Sa/g', 'Sa_g', 3, ''],
                    ['Ah', 'Ah', 4, ''],
                    ['VB static (Ah·W)', 'VB_static', 1, 'kN'],
                    ['VB minimum', 'VB_min', 1, 'kN'],
                    ['VB response spectrum', 'VB_rsa', 1, 'kN'],
                    ['RSA scale factor', 'scale', 3, ''],
                    ['VB design', 'VB_design', 1, 'kN'],
                  ] as const).map(([label, key, dp, unit]) => (
                    <tr key={key} className={key === 'VB_design' ? 'strong' : ''}>
                      <td>{label}</td>
                      <td className="num">{fmt(sz.X?.[key] as number, dp)}</td>
                      <td className="num">{fmt(sz.Y?.[key] as number, dp)}</td>
                      <td className="muted">{unit}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : (
            <p className="muted">No seismic results exported.</p>
          )}
        </Card>
      </div>

      <Card
        title="Modal analysis"
        actions={
          lastModal && (
            <span className="muted small">
              cumulative mass X {pct(lastModal.sum_x)} · Y {pct(lastModal.sum_y)} after {modal.length} modes{' '}
              <PassFail ok={lastModal.sum_x >= 0.9 && lastModal.sum_y >= 0.9} okText="≥ 90 %" failText="< 90 %" />
            </span>
          )
        }
      >
        <div className="table-wrap">
          <table className="data dense">
            <thead>
              <tr>
                <th className="num">Mode</th>
                <th className="num">T (s)</th>
                <th className="num">f (Hz)</th>
                <th className="num">Mass X</th>
                <th className="num">Mass Y</th>
                <th className="num">Mass RZ</th>
                <th className="num">Σ X</th>
                <th className="num">Σ Y</th>
                <th>Dominant</th>
              </tr>
            </thead>
            <tbody>
              {modal.map((m) => (
                <tr key={m.mode}>
                  <td className="num">{m.mode}</td>
                  <td className="num">{fmt(m.T, 4)}</td>
                  <td className="num">{fmt(1 / m.T, 3)}</td>
                  <td className="num">{pct(m.mx)}</td>
                  <td className="num">{pct(m.my)}</td>
                  <td className="num">{pct(m.mrz)}</td>
                  <td className="num">{pct(m.sum_x)}</td>
                  <td className="num">{pct(m.sum_y)}</td>
                  <td>{m.dominant}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">IS 1893 cl 7.7.5.2: enough modes to capture at least 90 % of the seismic mass in each direction.</p>
      </Card>

      <div className="grid-tc">
        <Card title="Storey forces and shears">
          <div className="table-wrap">
            <table className="data dense">
              <thead>
                <tr>
                  <th>Level</th>
                  <th className="num" title="height above base, m">h (m)</th>
                  <th className="num" title="seismic weight, kN">W (kN)</th>
                  <th className="num" title="centre of mass, m">CM (x, y)</th>
                  <th className="num" title="equivalent static lateral force, kN">Q X</th>
                  <th className="num" title="equivalent static lateral force, kN">Q Y</th>
                  <th className="num" title="design storey shear (RSA scaled to VB design), kN">V X</th>
                  <th className="num" title="design storey shear (RSA scaled to VB design), kN">V Y</th>
                </tr>
              </thead>
              <tbody>
                {[...shearRows].reverse().map((r) => (
                  <tr key={r.level}>
                    <td>{r.level}</td>
                    <td className="num">{fmt(r.h, 1)}</td>
                    <td className="num">{fmt(r.W, 0)}</td>
                    <td className="num">{r.cm ? `${fmt(r.cm[0], 2)}, ${fmt(r.cm[1], 2)}` : '–'}</td>
                    <td className="num">{fmt(r.QX, 1)}</td>
                    <td className="num">{fmt(r.QY, 1)}</td>
                    <td className="num">{fmt(r.VX, 1)}</td>
                    <td className="num">{fmt(r.VY, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">
            kN. Q = equivalent static lateral force at the level (sums to VB static). V = design storey shear from the response
            spectrum, scaled to VB design, listed against the level at the top of the storey, as exported.
          </p>
        </Card>
        <Card title="Design storey shear">
          <HBarChart
            title="Storey shear per level, X and Y"
            series={[{ name: 'V X', color: p.chartA }, { name: 'V Y', color: p.chartB }]}
            rows={[...shearRows].reverse().map((r) => ({ label: r.level, values: [r.VX, r.VY] }))}
            format={(v) => fmt(v, 0)}
            unit="kN"
          />
        </Card>
      </div>

      <div className="grid-tc">
        <Card
          title="Storey drift (IS 1893 cl 7.11.1)"
          actions={<span className="muted small">limit {DRIFT_LIMIT} × h</span>}
        >
          <div className="table-wrap">
            <table className="data dense">
              <thead>
                <tr>
                  <th>Storey</th>
                  <th className="num">h (m)</th>
                  <th className="num" title="storey drift, mm">Δ X (mm)</th>
                  <th className="num">Δ/h X</th>
                  <th className="num" title="max / average drift">tors. X</th>
                  <th className="num" title="storey drift, mm">Δ Y (mm)</th>
                  <th className="num">Δ/h Y</th>
                  <th className="num" title="max / average drift">tors. Y</th>
                  <th className="num">limit</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {[...drift].reverse().map((r) => (
                  <tr key={r.storey}>
                    <td>{r.storey}</td>
                    <td className="num">{fmt(r.h, 2)}</td>
                    <td className="num">{fmt(r.drift_X * 1000, 1)}</td>
                    <td className="num">{fmt(r.ratio_X, 4)}</td>
                    <td className="num">{fmt(r.torsion_X, 3)}</td>
                    <td className="num">{fmt(r.drift_Y * 1000, 1)}</td>
                    <td className="num">{fmt(r.ratio_Y, 4)}</td>
                    <td className="num">{fmt(r.torsion_Y, 3)}</td>
                    <td className="num">{DRIFT_LIMIT}</td>
                    <td><PassFail ok={driftOk(r) && r.ok !== false} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">
            Status: Δ/h ≤ {DRIFT_LIMIT} in both directions and the exported <code>ok</code> flag. Torsion columns are max/average
            drift (IS 1893 Table 5 torsional irregularity above 1.2 / 1.4).
          </p>
        </Card>
        <Card title="Drift ratio">
          <HBarChart
            title="Storey drift ratio, X and Y, with the 0.004 limit"
            series={[{ name: 'Δ/h X', color: p.chartA }, { name: 'Δ/h Y', color: p.chartB }]}
            rows={[...drift].reverse().map((r) => ({ label: r.storey, values: [r.ratio_X, r.ratio_Y] }))}
            limit={{ value: DRIFT_LIMIT, label: `limit ${DRIFT_LIMIT}` }}
            format={(v) => fmt(v, 4)}
          />
        </Card>
      </div>

      <div className="grid-2">
        <Card title="Wind (IS 875-3)" actions={wind && <span className="muted small">{wind.basis}</span>}>
          {wind ? (
            <div className="table-wrap">
              <table className="data dense">
                <thead>
                  <tr>
                    <th>Level</th>
                    <th className="num">h (m)</th>
                    <th className="num" title="design wind pressure">pd X (kN/m²)</th>
                    <th className="num" title="design wind pressure">pd Y (kN/m²)</th>
                    <th className="num">Fx (kN)</th>
                    <th className="num">Fy (kN)</th>
                  </tr>
                </thead>
                <tbody>
                  {[...wind.rows].reverse().map((r) => (
                    <tr key={r.level}>
                      <td>{r.level}</td>
                      <td className="num">{fmt(r.h, 1)}</td>
                      <td className="num">{fmt(r.pd_x, 3)}</td>
                      <td className="num">{fmt(r.pd_y, 3)}</td>
                      <td className="num">{fmt(r.Fx, 1)}</td>
                      <td className="num">{fmt(r.Fy, 1)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="strong">
                    <td colSpan={4}>Base shear</td>
                    <td className="num">{fmt(wind.Vx, 1)}</td>
                    <td className="num">{fmt(wind.Vy, 1)}</td>
                  </tr>
                  {sz && (
                    <tr className="muted">
                      <td colSpan={4}>Seismic design base shear, for comparison</td>
                      <td className="num">{fmt(sz.X?.VB_design, 1)}</td>
                      <td className="num">{fmt(sz.Y?.VB_design, 1)}</td>
                    </tr>
                  )}
                </tfoot>
              </table>
            </div>
          ) : (
            <p className="muted">No wind results exported.</p>
          )}
        </Card>

        <div className="stack">
          <Card title="Gravity check (applied vs reactions)">
            <table className="data dense">
              <thead>
                <tr>
                  <th>Case</th>
                  <th className="num">Applied (kN)</th>
                  <th className="num">Reactions (kN)</th>
                  <th className="num">Difference</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(gc).map(([k, v]) => {
                  const diff = v.applied ? (v.reactions - v.applied) / v.applied : 0;
                  return (
                    <tr key={k}>
                      <td>{k}</td>
                      <td className="num">{fmt(v.applied, 1)}</td>
                      <td className="num">{fmt(v.reactions, 1)}</td>
                      <td className="num">{fmt(diff * 100, 3)} %</td>
                      <td><PassFail ok={Math.abs(diff) <= 0.001} okText="balanced" failText="out of balance" /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="muted small">Balanced when |difference| ≤ 0.1 % (viewer tolerance).</p>
          </Card>

          <Card title="Irregularity and joint checks">
            <KV
              rows={[
                [
                  'Open / stilt storey',
                  a?.open_storey
                    ? `${a.open_storey.storey} storey has ${pct(a.open_storey.wall_ratio, 0)} of the walls of ${a.open_storey.top} (IS 1893 cl 7.10)`
                    : 'none detected',
                ],
                [
                  'Strong column / weak beam',
                  scwb.length ? (
                    <span>
                      {scwb.length} joint checks, {scwbFail.length} failing
                      {scwbMin && <> · lowest ratio {fmt(scwbMin.ratio, 2)} at {scwbMin.joint} ({scwbMin.dir})</>}{' '}
                      <PassFail ok={scwbFail.length === 0} />
                    </span>
                  ) : (
                    'not exported'
                  ),
                ],
                ...(joints.length
                  ? ([[
                    'Beam-column joint shear',
                    <span>
                      {joints.length} joint checks, {jointFail.length} failing
                      {jointMax && <> · highest ratio {fmt(jointMax.ratio, 2)} at {jointMax.joint} (beams along {jointMax.dir})</>}{' '}
                      <PassFail ok={jointFail.length === 0} />
                    </span>,
                  ]] as [string, ReactNode][])
                  : []),
              ]}
            />
          </Card>
        </div>
      </div>
    </div>
  );
}
