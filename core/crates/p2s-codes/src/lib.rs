//! Indian Standard design code functions.
//!
//! Each module ports one module of the Python engine (`engine/p2s/codes`) and returns the
//! same numbers: the arithmetic follows the Python expressions operation by operation, and
//! [`interp`] and [`sum`] reproduce `numpy.interp` and numpy's pairwise summation. On
//! Apple silicon the results are bit-identical to the Python functions; numpy builds for
//! other platforms can round a sum differently in the last bit. `engine/tests/
//! test_solver_backends.py` checks bit-identity on ARM, agreement to rounding elsewhere, and
//! identical designs from the whole pipeline on both engines.

pub mod is456;

/// `numpy.interp` for one value: linear interpolation in ascending `xp`, held at the end
/// values outside the table.
pub fn interp(x: f64, xp: &[f64], fp: &[f64]) -> f64 {
    let n = xp.len();
    assert!(n > 0 && n == fp.len(), "interp needs equal, non-empty tables");
    if x.is_nan() {
        return x;
    }
    if n == 1 || x < xp[0] {
        return fp[0];
    }
    if x > xp[n - 1] {
        return fp[n - 1];
    }
    let j = xp.partition_point(|&v| v <= x) - 1;
    if j == n - 1 || xp[j] == x {
        return fp[j];
    }
    let slope = (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]);
    let r = mul_add(slope, x - xp[j], fp[j]);
    if !r.is_nan() {
        return r;
    }
    let r = mul_add(slope, x - xp[j + 1], fp[j + 1]);
    if r.is_nan() && fp[j] == fp[j + 1] { fp[j] } else { r }
}

/// `a * x + y` rounded as numpy's compiled `interp` rounds it: C compilers contract it to
/// one fused multiply-add on AArch64, where FMA is always available, and numpy's baseline
/// x86-64 builds have no FMA instruction to contract to.
#[inline]
fn mul_add(a: f64, x: f64, y: f64) -> f64 {
    if cfg!(target_arch = "aarch64") { a.mul_add(x, y) } else { a * x + y }
}

/// The sum numpy's `ndarray.sum()` gives for a contiguous float64 array (pairwise
/// summation with 8 accumulators in blocks of up to 128).
pub fn sum(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for &v in a {
            res += v;
        }
        res
    } else if n <= 128 {
        let mut r: [f64; 8] = a[..8].try_into().unwrap();
        let mut i = 8;
        while i < n - n % 8 {
            for k in 0..8 {
                r[k] += a[i + k];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            res += a[i];
            i += 1;
        }
        res
    } else {
        let mut n2 = n / 2;
        n2 -= n2 % 8;
        sum(&a[..n2]) + sum(&a[n2..])
    }
}

/// `numpy.linspace(start, stop, num)`.
pub fn linspace(start: f64, stop: f64, num: usize) -> Vec<f64> {
    if num == 1 {
        return vec![start];
    }
    let step = (stop - start) / (num - 1) as f64;
    let mut y: Vec<f64> = (0..num).map(|i| i as f64 * step + start).collect();
    if let Some(last) = y.last_mut() {
        *last = stop;
    }
    y
}

/// `numpy.geomspace(start, stop, num)` for positive start and stop.
pub fn geomspace(start: f64, stop: f64, num: usize) -> Vec<f64> {
    let mut y: Vec<f64> =
        linspace(start.log10(), stop.log10(), num).into_iter().map(|e| 10f64.powf(e)).collect();
    if num > 0 {
        y[0] = start;
    }
    if num > 1 {
        y[num - 1] = stop;
    }
    y
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interp_matches_numpy_rules() {
        let (xp, fp) = ([0.2, 0.8], [1.0, 2.0]);
        assert_eq!(interp(0.1, &xp, &fp), 1.0);
        assert_eq!(interp(0.9, &xp, &fp), 2.0);
        assert_eq!(interp(0.8, &xp, &fp), 2.0);
        assert!((interp(0.5, &xp, &fp) - 1.5).abs() < 1e-15);
    }

    #[test]
    fn pairwise_sum_is_exact_on_integers() {
        for n in [0usize, 3, 8, 9, 60, 128, 129, 1000] {
            let a: Vec<f64> = (0..n).map(|i| i as f64).collect();
            assert_eq!(sum(&a), (n * n.saturating_sub(1) / 2) as f64);
        }
    }

    #[test]
    fn spaces_hit_their_ends() {
        let l = linspace(0.04, 1.0, 40);
        assert_eq!((l[0], l[39], l.len()), (0.04, 1.0, 40));
        let g = geomspace(1.02, 30.0, 30);
        assert_eq!((g[0], g[29]), (1.02, 30.0));
        assert!(g.windows(2).all(|w| w[1] > w[0]));
    }
}
