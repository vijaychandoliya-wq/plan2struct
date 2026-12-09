//! Unit conventions for the suite.
//!
//! Analysis runs in kN, m, t (tonne) and s. Section design runs in N and mm, as IS 456 and
//! IS 800 are written. Every value crossing that boundary goes through a function here, so a
//! conversion is never written inline.

/// Acceleration due to gravity, m/s2. Matches `G_ACC` in the Python engine.
pub const G_ACC: f64 = 9.81;

/// kN to N.
pub const fn kn_to_n(f: f64) -> f64 {
    f * 1e3
}

/// m to mm.
pub const fn m_to_mm(l: f64) -> f64 {
    l * 1e3
}

/// kN m to N mm.
pub const fn knm_to_nmm(m: f64) -> f64 {
    m * 1e6
}

/// kN/m2 to N/mm2 (MPa).
pub const fn kpa_to_mpa(s: f64) -> f64 {
    s * 1e-3
}

/// N/mm2 (MPa) to kN/m2.
pub const fn mpa_to_kpa(s: f64) -> f64 {
    s * 1e3
}

/// Seismic weight in kN to mass in tonnes (kN / g).
pub fn weight_to_mass(w_kn: f64) -> f64 {
    w_kn / G_ACC
}

/// Natural period in s from circular frequency in rad/s.
pub fn period(omega: f64) -> f64 {
    2.0 * std::f64::consts::PI / omega
}

/// Display unit sets offered to users. Internal values never change; only formatting does.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UnitSet {
    /// kN, m (analysis default).
    KnM,
    /// N, mm (section design).
    NMm,
}

impl UnitSet {
    /// Factor that turns an internal force (kN) into this unit set.
    pub const fn force(self) -> f64 {
        match self {
            UnitSet::KnM => 1.0,
            UnitSet::NMm => 1e3,
        }
    }

    /// Factor that turns an internal length (m) into this unit set.
    pub const fn length(self) -> f64 {
        match self {
            UnitSet::KnM => 1.0,
            UnitSet::NMm => 1e3,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn conversions_round_trip() {
        assert_eq!(knm_to_nmm(1.0), kn_to_n(1.0) * m_to_mm(1.0));
        assert_eq!(mpa_to_kpa(kpa_to_mpa(25e6)), 25e6);
        assert!((period(2.0 * std::f64::consts::PI) - 1.0).abs() < 1e-15);
        assert_eq!(UnitSet::NMm.force() * UnitSet::NMm.length(), knm_to_nmm(1.0));
    }
}
