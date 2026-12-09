//! IS 456:2000 limit-state section functions, ported from `engine/p2s/codes/is456.py` and
//! the column check of `engine/p2s/design/columns.py`.
//!
//! Units: N, mm, N/mm^2. Each function names the clause it implements; table values are
//! the ones in the Python module and carry the same VERIFY status there.

use crate::{geomspace, interp, linspace, sum};

/// Modulus of elasticity of steel, cl 5.6.3.
pub const ES: f64 = 200_000.0;
/// Partial safety factor for concrete, cl 36.4.2.
pub const GAMMA_C: f64 = 1.5;
/// Design strength of concrete in the stress block as a fraction of fck (0.67 / 1.5), cl 38.1(c).
pub const FCD_FACTOR: f64 = 0.67 / GAMMA_C;

/// Utilisation reported when a section cannot carry the axial load at all.
pub const OVERLOAD: f64 = 9.99;

/// Design stress in reinforcement at `strain`, Fig 23 for HYSD bars (fy > 250) or
/// elastic-plastic for mild steel. Tension and compression are symmetric.
pub fn steel_stress(strain: f64, fy: f64) -> f64 {
    let eps = strain.abs();
    let sign = if strain > 0.0 {
        1.0
    } else if strain < 0.0 {
        -1.0
    } else {
        0.0
    };
    let fyd = 0.87 * fy;
    if fy <= 250.0 {
        return sign * (eps * ES).min(fyd);
    }
    const FRAC: [f64; 6] = [0.80, 0.85, 0.90, 0.95, 0.975, 1.0];
    const INEL: [f64; 6] = [0.0, 0.0001, 0.0003, 0.0007, 0.0010, 0.0020];
    let s_pts = FRAC.map(|f| f * fyd);
    let e_pts: [f64; 6] = std::array::from_fn(|i| s_pts[i] / ES + INEL[i]);
    let stress = if eps <= e_pts[0] { eps * ES } else { interp(eps, &e_pts, &s_pts) };
    sign * stress
}

/// Parabolic-rectangular design stress in concrete, cl 38.1 and Fig 21. Compression positive.
pub fn concrete_stress(strain: f64, fck: f64) -> f64 {
    let e = strain.max(0.0);
    let r = (e / 0.002).min(1.0);
    FCD_FACTOR * fck * (2.0 * r - r * r)
}

/// Moment of resistance of a rectangular section with tension steel `ast` at depth `d` and
/// compression steel `asc` at `dc` from the compression face, by strain compatibility
/// (cl 38.1 assumptions, Annex G-1.2). The neutral axis is found by bisection on force
/// equilibrium.
pub fn moment_capacity(ast: f64, asc: f64, fck: f64, fy: f64, b: f64, d: f64, dc: f64) -> f64 {
    if ast <= 0.0 {
        return 0.0;
    }
    let fcc = FCD_FACTOR * fck;
    let forces = |xu: f64| {
        let est = 0.0035 * (d - xu) / xu;
        let esc = 0.0035 * (xu - dc) / xu;
        let fst = steel_stress(est.abs(), fy) * if est >= 0.0 { 1.0 } else { -1.0 };
        let fsc = steel_stress(esc.abs(), fy) * if esc >= 0.0 { 1.0 } else { -1.0 };
        let c = 0.36 * fck * b * xu + asc * if esc > 0.0 { fsc - fcc } else { fsc };
        (c - ast * fst, fsc, esc)
    };
    let (mut lo, mut hi) = (1e-3 * d, d);
    for _ in 0..60 {
        let mid = 0.5 * (lo + hi);
        if forces(mid).0 > 0.0 {
            hi = mid;
        } else {
            lo = mid;
        }
    }
    let xu = 0.5 * (lo + hi);
    let (_, fsc, esc) = forces(xu);
    let mut m = 0.36 * fck * b * xu * (d - 0.42 * xu);
    if asc > 0.0 {
        m += asc * (if esc > 0.0 { fsc - fcc } else { fsc }) * (d - dc);
    }
    m
}

/// Axial load capacity with no moment, cl 39.6: Puz = 0.45 fck Ac + 0.75 fy Asc.
pub fn puz(fck: f64, fy: f64, ag: f64, asc: f64) -> f64 {
    0.45 * fck * (ag - asc) + 0.75 * fy * asc
}

/// Biaxial bending exponent, cl 39.6: 1.0 at Pu/Puz <= 0.2, 2.0 at >= 0.8, linear between.
pub fn alpha_n(pu: f64, puz: f64) -> f64 {
    interp(pu / puz, &[0.2, 0.8], &[1.0, 2.0])
}

/// A P-M interaction curve for bending about one axis: axial loads `p` (N, compression
/// positive) in descending order and the matching moment capacities `m` (N.mm) about the
/// section centroid.
#[derive(Clone, Debug, PartialEq)]
pub struct Curve {
    pub p: Vec<f64>,
    pub m: Vec<f64>,
}

impl Curve {
    /// Uniaxial moment capacity at axial load `pu`: zero above the largest axial load on
    /// the curve, the last moment below the smallest.
    pub fn moment_at(&self, pu: f64) -> f64 {
        let n = self.p.len();
        if pu > self.p[0] {
            return 0.0;
        }
        if pu < self.p[n - 1] {
            return self.m[n - 1];
        }
        let p: Vec<f64> = self.p.iter().rev().copied().collect();
        let m: Vec<f64> = self.m.iter().rev().copied().collect();
        interp(pu, &p, &m)
    }
}

/// P-M interaction for bending about one axis by strain compatibility (cl 38.1, 39.1).
///
/// `width` is the section dimension parallel to the neutral axis and `depth` the one in the
/// bending direction. `bar_y` are bar distances from the compression face and `bar_a`
/// their areas. Concrete is integrated in `n_strips` strips; the neutral axis runs through
/// 40 depths inside the section and 30 outside it (where the strain pivots at 3D/7 from
/// the more compressed face, cl 39.1(a)).
pub fn interaction_curve(
    fck: f64,
    fy: f64,
    width: f64,
    depth: f64,
    bar_y: &[f64],
    bar_a: &[f64],
    n_strips: usize,
) -> Curve {
    assert_eq!(bar_y.len(), bar_a.len(), "one area per bar");
    let ns = n_strips as f64;
    let ys: Vec<f64> = (0..n_strips).map(|i| (i as f64 + 0.5) * depth / ns).collect();
    let da = width * depth / ns;
    let xus: Vec<f64> = linspace(0.04, 1.0, 40)
        .into_iter()
        .map(|v| v * depth)
        .chain(geomspace(1.02, 30.0, 30).into_iter().map(|g| depth * g))
        .collect();
    let mut pm: Vec<(f64, f64)> = Vec::with_capacity(xus.len());
    let (mut fc, mut fcm) = (vec![0.0; n_strips], vec![0.0; n_strips]);
    let (mut fsa, mut fsm) = (vec![0.0; bar_y.len()], vec![0.0; bar_y.len()]);
    for &xu in &xus {
        let strain = |y: f64| {
            if xu <= depth {
                0.0035 * (xu - y) / xu
            } else {
                let a = xu - 3.0 * depth / 7.0;
                0.002 * (xu - y) / a
            }
        };
        for (i, &y) in ys.iter().enumerate() {
            fc[i] = concrete_stress(strain(y), fck);
            fcm[i] = fc[i] * da * (depth / 2.0 - y);
        }
        for (k, (&y, &a)) in bar_y.iter().zip(bar_a).enumerate() {
            let es = strain(y);
            let fs = steel_stress(es, fy) - concrete_stress(es, fck); // displaced concrete removed
            fsa[k] = fs * a;
            fsm[k] = fs * a * (depth / 2.0 - y);
        }
        pm.push((sum(&fc) * da + sum(&fsa), sum(&fcm) + sum(&fsm)));
    }
    pm.sort_by(|a, b| b.0.total_cmp(&a.0));
    Curve { p: pm.iter().map(|x| x.0).collect(), m: pm.iter().map(|x| x.1).collect() }
}

/// Biaxial check at one point, cl 39.6: (Mux/Mux1)^an + (Muy/Muy1)^an. Returns
/// [`OVERLOAD`] when the axial load reaches Puz or a uniaxial capacity is zero.
pub fn biaxial_utilisation(pu: f64, mux: f64, muy: f64, puz: f64, cx: &Curve, cy: &Curve) -> f64 {
    if pu >= puz {
        return OVERLOAD;
    }
    let m1x = cx.moment_at(pu);
    let m1y = cy.moment_at(pu);
    if m1x <= 0.0 || m1y <= 0.0 {
        return OVERLOAD;
    }
    let an = alpha_n(pu.max(0.0), puz);
    (mux / m1x).powf(an) + (muy / m1y).powf(an)
}

/// The governing biaxial utilisation of a column over its design points (Pu, Mux, Muy).
///
/// Each point is checked twice, with the minimum eccentricity moment (cl 25.4) applied
/// about each axis in turn, and the larger counts. Returns the largest utilisation and the
/// index of the first point that reaches it, or (0, None) if every utilisation is zero.
pub fn column_utilisation(
    points: &[[f64; 3]],
    ex_min: f64,
    ey_min: f64,
    puz: f64,
    cx: &Curve,
    cy: &Curve,
) -> (f64, Option<usize>) {
    let (mut worst, mut gov) = (0.0, None);
    for (i, &[pu, mux, muy]) in points.iter().enumerate() {
        let mx_min = pu.abs() * ex_min;
        let my_min = pu.abs() * ey_min;
        let u1 = biaxial_utilisation(pu, if mx_min > mux { mx_min } else { mux }, muy, puz, cx, cy);
        let u2 = biaxial_utilisation(pu, mux, if my_min > muy { my_min } else { muy }, puz, cx, cy);
        let u = if u2 > u1 { u2 } else { u1 };
        if u > worst {
            worst = u;
            gov = Some(i);
        }
    }
    (worst, gov)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rel(a: f64, b: f64) -> f64 {
        (a - b).abs() / b.abs()
    }

    #[test]
    fn steel_stress_follows_fig_23() {
        let fyd = 0.87 * 500.0;
        assert_eq!(steel_stress(0.001, 500.0), 200.0); // elastic below 0.8 fyd
        assert_eq!(steel_stress(0.01, 500.0), fyd); // yield plateau
        assert_eq!(steel_stress(-0.01, 500.0), -fyd);
        assert_eq!(steel_stress(0.002, 250.0), 0.87 * 250.0); // mild steel caps at fyd
        let at = 0.95 * fyd / ES + 0.0007;
        assert!(rel(steel_stress(at, 500.0), 0.95 * fyd) < 1e-14);
    }

    #[test]
    fn singly_reinforced_capacity_matches_annex_g() {
        // Annex G-1.1(b) for an under-reinforced section: 0.87 fy Ast (d - 0.42 xu).
        let (ast, fck, fy, b, d) = (800.0, 25.0, 500.0, 250.0, 450.0);
        let xu = 0.87 * fy * ast / (0.36 * fck * b);
        let closed = 0.87 * fy * ast * (d - 0.42 * xu);
        assert!(rel(moment_capacity(ast, 0.0, fck, fy, b, d, 50.0), closed) < 1e-6);
        assert_eq!(moment_capacity(0.0, 500.0, fck, fy, b, d, 50.0), 0.0);
    }

    #[test]
    fn interaction_curve_ends() {
        // 400 x 400 column, 8 bars of 20 mm (4 per face), fck 25, fy 500.
        let a = std::f64::consts::PI * 100.0;
        let ys = [60.0, 60.0, 60.0, 200.0, 200.0, 340.0, 340.0, 340.0];
        let c = interaction_curve(25.0, 500.0, 400.0, 400.0, &ys, &[a; 8], 60);
        assert_eq!(c.p.len(), 70);
        assert!(c.p.windows(2).all(|w| w[0] >= w[1]), "P descends");
        // At the largest P the whole section is near 0.002 strain: about 0.447 fck Ac plus
        // the steel at that strain.
        let squash = FCD_FACTOR * 25.0 * (400.0 * 400.0 - 8.0 * a) + 8.0 * a * steel_stress(0.002, 500.0);
        assert!(rel(c.p[0], squash) < 0.02);
        assert_eq!(c.moment_at(c.p[0] * 1.01), 0.0);
        let m_mid = c.moment_at(0.3 * c.p[0]);
        assert!(m_mid > c.moment_at(0.0) && m_mid > 0.0, "balanced region carries more moment");
    }

    #[test]
    fn column_check_picks_the_worst_point() {
        let a = std::f64::consts::PI * 100.0;
        let ys = [60.0, 60.0, 60.0, 200.0, 200.0, 340.0, 340.0, 340.0];
        let c = interaction_curve(25.0, 500.0, 400.0, 400.0, &ys, &[a; 8], 60);
        let pz = puz(25.0, 500.0, 160_000.0, 8.0 * a);
        let pts = [[1.0e6, 50.0e6, 20.0e6], [1.5e6, 120.0e6, 60.0e6], [0.5e6, 10.0e6, 5.0e6]];
        let (u, gov) = column_utilisation(&pts, 20.0, 20.0, pz, &c, &c);
        assert_eq!(gov, Some(1));
        assert!(u > 0.0 && u < 2.0);
        assert_eq!(column_utilisation(&[[pz, 0.0, 0.0]], 20.0, 20.0, pz, &c, &c), (OVERLOAD, Some(0)));
    }
}
