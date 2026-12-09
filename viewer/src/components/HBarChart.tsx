interface Series {
  name: string;
  color: string;
}

interface Row {
  label: string;
  values: (number | null)[];
}

interface Props {
  series: Series[];
  rows: Row[];
  /** draw a dashed limit line at this value */
  limit?: { value: number; label: string };
  format: (v: number) => string;
  unit?: string;
  title: string;
  /** viewBox width; smaller values render larger text in narrow cards */
  width?: number;
}

function niceStep(max: number, ticks = 4): number {
  const raw = max / ticks;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const n = raw / p;
  const k = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
  return k * p;
}

/** Small horizontal grouped bar chart (one group per storey), with an optional limit line. */
export function HBarChart({ series, rows, limit, format, unit, title, width = 560 }: Props) {
  const W = width;
  const left = Math.min(118, Math.round(width * 0.22));
  const right = 56;
  const top = 26;
  const barH = 9;
  const gap = 2;
  const groupH = series.length * (barH + gap) + 10;
  const H = top + rows.length * groupH + 26;
  const plotW = W - left - right;

  const vals = rows.flatMap((r) => r.values.filter((v): v is number => v !== null && Number.isFinite(v)));
  let max = Math.max(0, ...vals, limit ? limit.value : 0);
  if (max <= 0) max = 1;
  const step = niceStep(max * 1.05);
  const axisMax = Math.ceil((max * 1.05) / step) * step;
  const x = (v: number) => left + (v / axisMax) * plotW;
  const ticks: number[] = [];
  for (let t = 0; t <= axisMax + step * 1e-6; t += step) ticks.push(t);

  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} className="chart-svg">
        {/* legend */}
        <g transform={`translate(${left}, 10)`} display={series.length > 1 ? undefined : 'none'}>
          {series.map((s, i) => (
            <g key={s.name} transform={`translate(${i * 90}, 0)`}>
              <rect width={10} height={10} y={-6} fill={s.color} rx={2} />
              <text x={15} y={3} className="chart-legend">{s.name}</text>
            </g>
          ))}
        </g>
        {/* grid */}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={top - 4} y2={H - 22} className="chart-grid" />
            <text x={x(t)} y={H - 8} textAnchor="middle" className="chart-tick">{format(t)}</text>
          </g>
        ))}
        {rows.map((r, ri) => {
          const y0 = top + ri * groupH + 4;
          return (
            <g key={r.label}>
              <text x={left - 8} y={y0 + (series.length * (barH + gap)) / 2} dy="0.35em" textAnchor="end" className="chart-label">
                {r.label}
              </text>
              {r.values.map((v, si) => {
                if (v === null || !Number.isFinite(v)) return null;
                const y = y0 + si * (barH + gap);
                const over = limit ? v > limit.value : false;
                return (
                  <g key={si}>
                    <rect x={left} y={y} width={Math.max(0.5, x(v) - left)} height={barH} fill={series[si].color} rx={1.5}>
                      <title>{`${r.label} · ${series[si].name}: ${format(v)}${unit ? ` ${unit}` : ''}`}</title>
                    </rect>
                    <text x={x(v) + 4} y={y + barH / 2} dy="0.35em" className={`chart-value ${over ? 'over' : ''}`}>
                      {format(v)}{over ? ' ✗' : ''}
                    </text>
                  </g>
                );
              })}
            </g>
          );
        })}
        {limit && (
          <g>
            <line x1={x(limit.value)} x2={x(limit.value)} y1={top - 6} y2={H - 22} className="chart-limit" />
            <text x={x(limit.value) - 4} y={top - 8} textAnchor="end" className="chart-limit-label">{limit.label}</text>
          </g>
        )}
        <line x1={left} x2={left} y1={top - 4} y2={H - 22} className="chart-axis" />
        {unit && <text x={W - 4} y={H - 8} textAnchor="end" className="chart-unit">{unit}</text>}
      </svg>
    </figure>
  );
}
