//! Linear algebra for the analysis kernel, wrapping faer.
//!
//! * [`LowerTriplets`] collects the lower triangle of a symmetric sparse matrix during
//!   assembly; duplicate entries are summed.
//! * [`SpdSolver`] is a sparse Cholesky factorisation with an AMD fill-reducing ordering,
//!   factorised once and reused for every load case.
//! * [`eigen_diag_mass`] solves K phi = w2 M phi for a dense K and a diagonal M, returning
//!   mass-normalised modes.

use faer::prelude::*;
use faer::sparse::linalg::solvers::Llt;
use faer::sparse::{SparseColMat, Triplet};
use faer::{Mat, Side};

#[derive(Debug, thiserror::Error)]
pub enum SolveError {
    #[error("the stiffness matrix is not positive definite: the structure is unstable or not supported")]
    NotPositiveDefinite,
    #[error("could not build the sparse matrix: {0}")]
    Build(String),
    #[error("the eigen solver did not converge")]
    Eigen,
    #[error("mass must be positive on every master DOF; DOF {dof} has {value}")]
    Mass { dof: usize, value: f64 },
}

/// Lower triangle (row >= column) of a symmetric matrix in triplet form.
#[derive(Clone, Debug, Default)]
pub struct LowerTriplets {
    n: usize,
    entries: Vec<Triplet<usize, usize, f64>>,
}

impl LowerTriplets {
    pub fn new(n: usize) -> Self {
        LowerTriplets { n, entries: Vec::new() }
    }

    pub fn with_capacity(n: usize, cap: usize) -> Self {
        LowerTriplets { n, entries: Vec::with_capacity(cap) }
    }

    pub fn dim(&self) -> usize {
        self.n
    }

    /// Adds `v` at (i, j). Entries above the diagonal are ignored: callers add both halves
    /// of a symmetric contribution, so keeping only the lower half counts each entry once.
    #[inline]
    pub fn add(&mut self, i: usize, j: usize, v: f64) {
        if i >= j && v != 0.0 {
            self.entries.push(Triplet::new(i, j, v));
        }
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    /// The diagonal, summed.
    pub fn diagonal(&self) -> Vec<f64> {
        let mut d = vec![0.0; self.n];
        for t in &self.entries {
            if t.row == t.col {
                d[t.row] += t.val;
            }
        }
        d
    }

    pub fn entries(&self) -> impl Iterator<Item = (usize, usize, f64)> + '_ {
        self.entries.iter().map(|t| (t.row, t.col, t.val))
    }
}

/// Sparse Cholesky factorisation of a symmetric positive definite matrix.
#[derive(Debug)]
pub struct SpdSolver {
    llt: Llt<usize, f64>,
    n: usize,
}

impl SpdSolver {
    pub fn factor(a: &LowerTriplets) -> Result<Self, SolveError> {
        let m = SparseColMat::<usize, f64>::try_new_from_triplets(a.n, a.n, &a.entries)
            .map_err(|e| SolveError::Build(format!("{e:?}")))?;
        let llt = m.sp_cholesky(Side::Lower).map_err(|_| SolveError::NotPositiveDefinite)?;
        Ok(SpdSolver { llt, n: a.n })
    }

    pub fn dim(&self) -> usize {
        self.n
    }

    /// Solves A x = b in place for one right-hand side.
    pub fn solve_in_place(&self, b: &mut [f64]) {
        assert_eq!(b.len(), self.n, "right-hand side has the wrong length");
        let mat = MatMut::from_column_major_slice_mut(b, self.n, 1);
        self.llt.solve_in_place(mat);
    }

    /// Solves A X = B in place for several right-hand sides (the columns of `b`).
    pub fn solve_mat_in_place(&self, b: &mut Mat<f64>) {
        assert_eq!(b.nrows(), self.n, "right-hand side has the wrong number of rows");
        self.llt.solve_in_place(b.as_mut());
    }
}

/// Eigen solution of K phi = w2 M phi with M diagonal and positive.
#[derive(Clone, Debug)]
pub struct Modes {
    /// Eigenvalues w2 (rad2/s2), ascending.
    pub w2: Vec<f64>,
    /// Mass-normalised mode shapes, one column per mode (phi' M phi = I).
    pub phi: Mat<f64>,
}

/// Generalised symmetric eigenproblem with a diagonal mass matrix. `k` is dense, row-major,
/// n x n. Each mode's sign is fixed so its largest component is positive.
pub fn eigen_diag_mass(k: &[f64], m: &[f64]) -> Result<Modes, SolveError> {
    let n = m.len();
    assert_eq!(k.len(), n * n, "stiffness must be n x n");
    if let Some((dof, &value)) = m.iter().enumerate().find(|(_, v)| v.is_nan() || **v <= 0.0) {
        return Err(SolveError::Mass { dof, value });
    }
    let s: Vec<f64> = m.iter().map(|v| 1.0 / v.sqrt()).collect();
    let a = Mat::<f64>::from_fn(n, n, |i, j| 0.5 * (k[i * n + j] + k[j * n + i]) * s[i] * s[j]);
    let evd = a.self_adjoint_eigen(Side::Lower).map_err(|_| SolveError::Eigen)?;
    let vals = evd.S().column_vector();
    let vecs = evd.U();
    let w2: Vec<f64> = (0..n).map(|i| vals[i]).collect();
    let mut phi = Mat::<f64>::from_fn(n, n, |i, j| vecs[(i, j)] * s[i]);
    for j in 0..n {
        let big = (0..n).max_by(|&a, &b| phi[(a, j)].abs().total_cmp(&phi[(b, j)].abs())).unwrap_or(0);
        if phi[(big, j)] < 0.0 {
            for i in 0..n {
                phi[(i, j)] = -phi[(i, j)];
            }
        }
    }
    Ok(Modes { w2, phi })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spd() -> LowerTriplets {
        // [[4, 1, 0], [1, 3, 1], [0, 1, 2]], with (0, 0) split in two to test summing
        let mut t = LowerTriplets::new(3);
        for (i, j, v) in [
            (0, 0, 3.0),
            (0, 0, 1.0),
            (1, 0, 1.0),
            (0, 1, 1.0),
            (1, 1, 3.0),
            (2, 1, 1.0),
            (1, 2, 1.0),
            (2, 2, 2.0),
        ] {
            t.add(i, j, v);
        }
        t
    }

    #[test]
    fn cholesky_solves_and_sums_duplicates() {
        let s = SpdSolver::factor(&spd()).unwrap();
        let mut b = vec![5.0, 5.0, 3.0]; // A [1, 1, 1]
        s.solve_in_place(&mut b);
        for v in b {
            assert!((v - 1.0).abs() < 1e-12);
        }
    }

    #[test]
    fn singular_matrix_is_reported() {
        let mut t = LowerTriplets::new(2);
        t.add(0, 0, 1.0);
        t.add(1, 0, 1.0);
        t.add(1, 1, 1.0);
        assert!(matches!(SpdSolver::factor(&t), Err(SolveError::NotPositiveDefinite)));
    }

    #[test]
    fn two_dof_shear_building() {
        // k1 = 2k, k2 = k, m1 = m2 = m: w2 = (k/m)(2 -+ sqrt(2))
        let (k, m) = (1000.0, 10.0);
        let kk = [3.0 * k, -k, -k, k];
        let modes = eigen_diag_mass(&kk, &[m, m]).unwrap();
        let r = k / m;
        assert!((modes.w2[0] - r * (2.0 - 2f64.sqrt())).abs() < 1e-9);
        assert!((modes.w2[1] - r * (2.0 + 2f64.sqrt())).abs() < 1e-9);
        for j in 0..2 {
            let gm: f64 = (0..2).map(|i| m * modes.phi[(i, j)].powi(2)).sum();
            assert!((gm - 1.0).abs() < 1e-12);
        }
    }

    #[test]
    fn zero_mass_is_rejected() {
        assert!(matches!(eigen_diag_mass(&[1.0], &[0.0]), Err(SolveError::Mass { .. })));
    }
}
