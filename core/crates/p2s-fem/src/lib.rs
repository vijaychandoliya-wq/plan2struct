//! Two-node Euler-Bernoulli frame element, a line-by-line port of the Python engine's
//! `frame3d.py`, plus end releases by static condensation.
//!
//! Element DOFs are (ux, uy, uz, rx, ry, rz) at node 1, then the same at node 2, in local
//! axes. End forces are the forces the nodes exert on the element.

use p2s_geom::Vec3;

pub type Vec12 = [f64; 12];
pub type Mat12 = [[f64; 12]; 12];
pub type Rot = [[f64; 3]; 3];

/// Three-point Gauss rule on [-1, 1]: exact for the cubic Hermite times linear load products.
pub const GAUSS_POINTS: [f64; 3] = [-0.774_596_669_241_483_4, 0.0, 0.774_596_669_241_483_4];
pub const GAUSS_WEIGHTS: [f64; 3] = [5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0];

/// Member properties in consistent units (kN, m).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct FrameProps {
    pub e: f64,
    pub g: f64,
    pub a: f64,
    pub iy: f64,
    pub iz: f64,
    pub j: f64,
    pub l: f64,
}

/// A trapezoidal load piece from `a` to `b` (m from node 1), intensity `qa` to `qb`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Piece {
    pub a: f64,
    pub b: f64,
    pub qa: f64,
    pub qb: f64,
}

impl Piece {
    fn at(&self, s: f64) -> f64 {
        self.qa + (self.qb - self.qa) * (s - self.a) / (self.b - self.a)
    }

    /// Gauss points and weights over [a, hi].
    fn gauss(&self, hi: f64) -> [(f64, f64); 3] {
        let mid = (self.a + hi) / 2.0;
        let half = (hi - self.a) / 2.0;
        std::array::from_fn(|i| (mid + half * GAUSS_POINTS[i], half * GAUSS_WEIGHTS[i]))
    }
}

/// Local stiffness matrix.
pub fn k_local(p: &FrameProps) -> Mat12 {
    let FrameProps { e, g, a, iy, iz, j, l } = *p;
    let mut k = [[0.0; 12]; 12];
    let mut set = |i: usize, jj: usize, v: f64| {
        k[i][jj] = v;
        k[jj][i] = v;
    };
    set(0, 0, e * a / l);
    set(6, 6, e * a / l);
    set(0, 6, -e * a / l);
    set(3, 3, g * j / l);
    set(9, 9, g * j / l);
    set(3, 9, -g * j / l);
    let (a1, b1, c1, d1) =
        (12.0 * e * iz / l.powi(3), 6.0 * e * iz / l.powi(2), 4.0 * e * iz / l, 2.0 * e * iz / l);
    for (i, jj, v) in [
        (1, 1, a1),
        (1, 5, b1),
        (1, 7, -a1),
        (1, 11, b1),
        (5, 5, c1),
        (5, 7, -b1),
        (5, 11, d1),
        (7, 7, a1),
        (7, 11, -b1),
        (11, 11, c1),
    ] {
        set(i, jj, v);
    }
    let (a2, b2, c2, d2) =
        (12.0 * e * iy / l.powi(3), 6.0 * e * iy / l.powi(2), 4.0 * e * iy / l, 2.0 * e * iy / l);
    for (i, jj, v) in [
        (2, 2, a2),
        (2, 4, -b2),
        (2, 8, -a2),
        (2, 10, -b2),
        (4, 4, c2),
        (4, 8, b2),
        (4, 10, d2),
        (8, 8, a2),
        (8, 10, b2),
        (10, 10, c2),
    ] {
        set(i, jj, v);
    }
    k
}

/// Rotation matrix whose rows are the local axes.
pub fn rotation(axes: &[Vec3; 3]) -> Rot {
    axes.map(|v| v.to_array())
}

/// Global 12-vector to local: l = T g.
pub fn to_local(r: &Rot, g: &Vec12) -> Vec12 {
    let mut out = [0.0; 12];
    for blk in 0..4 {
        for i in 0..3 {
            out[3 * blk + i] = (0..3).map(|j| r[i][j] * g[3 * blk + j]).sum();
        }
    }
    out
}

/// Local 12-vector to global: g = T' l.
pub fn to_global(r: &Rot, l: &Vec12) -> Vec12 {
    let mut out = [0.0; 12];
    for blk in 0..4 {
        for j in 0..3 {
            out[3 * blk + j] = (0..3).map(|i| r[i][j] * l[3 * blk + i]).sum();
        }
    }
    out
}

/// Global stiffness T' k T, block by block.
pub fn k_global(r: &Rot, k: &Mat12) -> Mat12 {
    let mut out = [[0.0; 12]; 12];
    for bi in 0..4 {
        for bj in 0..4 {
            // tmp = k_IJ R
            let mut tmp = [[0.0; 3]; 3];
            for i in 0..3 {
                for j in 0..3 {
                    tmp[i][j] = (0..3).map(|m| k[3 * bi + i][3 * bj + m] * r[m][j]).sum();
                }
            }
            for i in 0..3 {
                for j in 0..3 {
                    out[3 * bi + i][3 * bj + j] = (0..3).map(|m| r[m][i] * tmp[m][j]).sum();
                }
            }
        }
    }
    out
}

/// Equivalent nodal loads (local) of distributed loads along local z and distributed torques
/// about local x. Hermite shape functions with three-point Gauss integration, exact for
/// linear pieces.
pub fn equivalent_loads(l: f64, dist: &[Piece], torque: &[Piece]) -> Vec12 {
    let mut f = [0.0; 12];
    for p in dist {
        for (s, w) in p.gauss(p.b) {
            let q = p.at(s);
            let xi = s / l;
            let n1 = 1.0 - 3.0 * xi * xi + 2.0 * xi.powi(3);
            let n2 = l * (xi - 2.0 * xi * xi + xi.powi(3));
            let n3 = 3.0 * xi * xi - 2.0 * xi.powi(3);
            let n4 = l * (-xi * xi + xi.powi(3));
            f[2] += w * q * n1;
            f[4] -= w * q * n2;
            f[8] += w * q * n3;
            f[10] -= w * q * n4;
        }
    }
    for p in torque {
        for (s, w) in p.gauss(p.b) {
            let t = p.at(s);
            f[3] += w * t * (1.0 - s / l);
            f[9] += w * t * s / l;
        }
    }
    f
}

/// End releases make the member a mechanism.
#[derive(Debug, thiserror::Error)]
#[error("the end releases leave the member unstable (released DOFs {0:?})")]
pub struct ReleaseError(pub Vec<usize>);

/// Static condensation of released end DOFs.
#[derive(Clone, Debug, PartialEq)]
pub struct Release {
    idx: Vec<usize>,
    /// K[:, r] inv(K_rr), one 12-vector per released DOF.
    g: Vec<Vec12>,
}

impl Release {
    /// Condenses `k` for the released DOFs in `mask`. Returns the condensed stiffness, with
    /// zero rows and columns at the released DOFs, and the operator for member loads.
    pub fn condense(k: &Mat12, mask: &[bool; 12]) -> Result<(Mat12, Release), ReleaseError> {
        let idx: Vec<usize> = (0..12).filter(|&i| mask[i]).collect();
        let nr = idx.len();
        let mut krr: Vec<Vec<f64>> = idx.iter().map(|&i| idx.iter().map(|&j| k[i][j]).collect()).collect();
        let scale = (0..12).map(|i| k[i][i].abs()).fold(0.0, f64::max);
        let inv = invert(&mut krr, 1e-12 * scale).ok_or_else(|| ReleaseError(idx.clone()))?;
        let g: Vec<Vec12> = (0..nr)
            .map(|m| std::array::from_fn(|p| (0..nr).map(|j| k[p][idx[j]] * inv[j][m]).sum()))
            .collect();
        let mut kc = *k;
        for p in 0..12 {
            for q in 0..12 {
                kc[p][q] -= (0..nr).map(|m| g[m][p] * k[idx[m]][q]).sum::<f64>();
            }
        }
        for &r in &idx {
            for q in 0..12 {
                kc[r][q] = 0.0;
                kc[q][r] = 0.0;
            }
        }
        // restore exact symmetry lost to rounding
        for p in 0..12 {
            for q in 0..p {
                let v = 0.5 * (kc[p][q] + kc[q][p]);
                kc[p][q] = v;
                kc[q][p] = v;
            }
        }
        Ok((kc, Release { idx, g }))
    }

    /// Condensed member loads: f - K[:, r] inv(K_rr) f_r, zero at the released DOFs.
    pub fn condense_load(&self, f: &Vec12) -> Vec12 {
        let mut out = *f;
        for (m, &r) in self.idx.iter().enumerate() {
            for p in 0..12 {
                out[p] -= self.g[m][p] * f[r];
            }
        }
        for &r in &self.idx {
            out[r] = 0.0;
        }
        out
    }
}

/// Gauss-Jordan inverse with partial pivoting; `None` if a pivot falls below `tol`.
fn invert(a: &mut [Vec<f64>], tol: f64) -> Option<Vec<Vec<f64>>> {
    let n = a.len();
    let mut inv: Vec<Vec<f64>> =
        (0..n).map(|i| (0..n).map(|j| f64::from(u8::from(i == j))).collect()).collect();
    for c in 0..n {
        let p = (c..n).max_by(|&x, &y| a[x][c].abs().total_cmp(&a[y][c].abs()))?;
        if a[p][c].abs() <= tol {
            return None;
        }
        a.swap(c, p);
        inv.swap(c, p);
        let d = a[c][c];
        for j in 0..n {
            a[c][j] /= d;
            inv[c][j] /= d;
        }
        for r in 0..n {
            if r != c {
                let f = a[r][c];
                if f != 0.0 {
                    for j in 0..n {
                        a[r][j] -= f * a[c][j];
                        inv[r][j] -= f * inv[c][j];
                    }
                }
            }
        }
    }
    Some(inv)
}

/// Local end forces: k u - f_eq.
pub fn end_forces(k: &Mat12, u_local: &Vec12, f_eq: &Vec12) -> Vec12 {
    std::array::from_fn(|i| (0..12).map(|j| k[i][j] * u_local[j]).sum::<f64>() - f_eq[i])
}

/// Internal forces at stations along a member.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Stations {
    pub x: Vec<f64>,
    /// Axial force, tension positive.
    pub n: Vec<f64>,
    pub vy: Vec<f64>,
    pub vz: Vec<f64>,
    pub t: Vec<f64>,
    /// Moment about local y; sagging positive for beams.
    pub my: Vec<f64>,
    pub mz: Vec<f64>,
}

/// Internal forces at `xs` from the end forces `f` and the member loads.
/// Same sign conventions as `frame3d.Frame.stations`.
pub fn stations(f: &Vec12, xs: &[f64], dist: &[Piece], torque: &[Piece]) -> Stations {
    let mut s = Stations {
        x: xs.to_vec(),
        n: vec![-f[0]; xs.len()],
        vy: vec![f[1]; xs.len()],
        vz: vec![f[2]; xs.len()],
        t: vec![-f[3]; xs.len()],
        my: xs.iter().map(|x| f[4] + x * f[2]).collect(),
        mz: xs.iter().map(|x| -(f[5] - x * f[1])).collect(),
    };
    for p in dist {
        for (i, &x) in xs.iter().enumerate() {
            if x <= p.a {
                continue;
            }
            for (sp, w) in p.gauss(p.b.min(x)) {
                let q = p.at(sp);
                s.vz[i] += w * q;
                s.my[i] += w * q * (x - sp);
            }
        }
    }
    for p in torque {
        for (i, &x) in xs.iter().enumerate() {
            if x <= p.a {
                continue;
            }
            for (sp, w) in p.gauss(p.b.min(x)) {
                s.t[i] -= w * p.at(sp);
            }
        }
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    use p2s_geom::member_axes;

    const P: FrameProps =
        FrameProps { e: 25e6, g: 25e6 / 2.4, a: 0.15, iy: 3.125e-3, iz: 1.125e-3, j: 2.8e-3, l: 4.0 };

    #[test]
    fn stiffness_is_symmetric_with_rigid_body_modes() {
        let k = k_local(&P);
        for i in 0..12 {
            for j in 0..12 {
                assert_eq!(k[i][j], k[j][i]);
            }
        }
        // a rigid translation in local z produces no force
        let mut u = [0.0; 12];
        u[2] = 1.0;
        u[8] = 1.0;
        let f = end_forces(&k, &u, &[0.0; 12]);
        assert!(f.iter().all(|v| v.abs() < 1e-6));
    }

    #[test]
    fn transform_round_trip() {
        let axes = member_axes(Vec3::new(0.0, 0.0, 0.0), Vec3::new(3.0, 4.0, 5.0)).unwrap();
        let r = rotation(&axes);
        let g: Vec12 = std::array::from_fn(|i| i as f64 - 5.5);
        let back = to_global(&r, &to_local(&r, &g));
        for i in 0..12 {
            assert!((back[i] - g[i]).abs() < 1e-12);
        }
    }

    #[test]
    fn udl_fixed_end_forces() {
        let w = -20.0;
        let f = equivalent_loads(P.l, &[Piece { a: 0.0, b: P.l, qa: w, qb: w }], &[]);
        assert!((f[2] - w * P.l / 2.0).abs() < 1e-12);
        assert!((f[4] + w * P.l * P.l / 12.0).abs() < 1e-12);
        assert!((f[10] - w * P.l * P.l / 12.0).abs() < 1e-12);
    }

    #[test]
    fn pinned_release_gives_simply_supported_end_forces() {
        let k = k_local(&P);
        let mut mask = [false; 12];
        mask[4] = true;
        mask[10] = true;
        let (kc, rel) = Release::condense(&k, &mask).unwrap();
        let w = -10.0;
        let f = rel.condense_load(&equivalent_loads(P.l, &[Piece { a: 0.0, b: P.l, qa: w, qb: w }], &[]));
        assert_eq!(f[4], 0.0);
        assert_eq!(f[10], 0.0);
        assert!((f[2] - w * P.l / 2.0).abs() < 1e-9);
        // a rigid rotation about the released ends needs no force
        let mut u = [0.0; 12];
        u[4] = 1e-3;
        let r = end_forces(&kc, &u, &[0.0; 12]);
        assert!(r.iter().all(|v| v.abs() < 1e-6));
    }

    #[test]
    fn axial_release_at_both_ends_is_a_mechanism() {
        let mut mask = [false; 12];
        mask[0] = true;
        mask[6] = true;
        assert!(Release::condense(&k_local(&P), &mask).is_err());
    }

    #[test]
    fn stations_of_a_simply_supported_udl() {
        let (l, w) = (6.0, -10.0);
        // node 1 pushes up on the member with the reaction -wL/2
        let mut f = [0.0; 12];
        f[2] = -w * l / 2.0;
        let s = stations(&f, &[0.0, 3.0, 6.0], &[Piece { a: 0.0, b: l, qa: w, qb: w }], &[]);
        assert!((s.my[1] - (-w) * l * l / 8.0).abs() < 1e-9);
        assert!(s.my[2].abs() < 1e-9);
        assert!(s.vz[1].abs() < 1e-9);
    }
}
