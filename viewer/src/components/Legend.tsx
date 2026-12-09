import { stateColor, utilBins, type ColorMode } from '../lib';
import { usePalette } from '../theme/ThemeContext';
import { Segmented } from './common';

interface Props {
  colorMode: ColorMode;
  setColorMode: (m: ColorMode) => void;
}

export function Legend({ colorMode, setColorMode }: Props) {
  const p = usePalette();
  const bins = utilBins(p);
  return (
    <div className="legend">
      <div className="legend-row">
        <span className="legend-title">Colour by</span>
        <Segmented
          label="Colour members by"
          value={colorMode}
          onChange={setColorMode}
          options={[
            { value: 'util', label: 'Utilisation' },
            { value: 'status', label: 'Status' },
          ]}
        />
      </div>

      {colorMode === 'util' ? (
        <>
          <ul className="swatches">
            {bins.map((b, i) => (
              <li key={b.label}>
                <span className="swatch" style={{ background: b.color }} />
                {b.label}
                {i === bins.length - 1 && <span className="muted">&nbsp;doubly reinforced / near shear limit</span>}
              </li>
            ))}
            <li>
              <span className="swatch" style={{ background: p.error }} />
              status ≠ ok (fails)
            </li>
            <li>
              <span className="swatch" style={{ background: p.utilNone }} />
              no ratio (slabs, footings)
            </li>
          </ul>
          <details className="legend-more">
            <summary>What the ratios mean</summary>
            <p className="legend-note">
              Columns: biaxial interaction ratio (IS 456 cl 39.6). Beams: section util = max(Mu/Mu,lim, τv/0.9τc,max); above 1.00 the
              section is doubly reinforced or close to the shear limit, it does not fail. Beam steel req/prov is shown in the
              inspector, not coloured. Red is used only for members whose status is not ok.
            </p>
          </details>
        </>
      ) : (
        <ul className="swatches">
          <li><span className="swatch" style={{ background: stateColor(p, 'ok') }} />pass</li>
          <li><span className="swatch" style={{ background: stateColor(p, 'warn') }} />pass, with advisories</li>
          <li><span className="swatch" style={{ background: stateColor(p, 'fail') }} />fails</li>
        </ul>
      )}

      <ul className="swatches markers">
        <li><span className="marker marker-fail" aria-hidden="true">✗</span>failing member (marked in every mode)</li>
        <li><span className="marker marker-warn" aria-hidden="true">!</span>advisory check (ok, review)</li>
      </ul>
    </div>
  );
}
