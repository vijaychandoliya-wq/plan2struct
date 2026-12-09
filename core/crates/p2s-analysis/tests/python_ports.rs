//! The Python engine's solver tests (engine/tests/test_frame3d.py), ported one for one.

use p2s_analysis::Analysis;
use p2s_model::{Diaphragm, Element, LoadCase, MemberKind, Model, Section};

const E: f64 = 25e6;
const G: f64 = E / 2.4;

fn rel(a: f64, b: f64) -> f64 {
    (a - b).abs() / b.abs().max(1e-300)
}

#[test]
fn cantilever_tip_load() {
    let mut m = Model::new();
    let a = m.node(0.0, 0.0, 0.0);
    let b = m.node(0.0, 0.0, 3.0);
    m.fix(a);
    let sec = Section::rect(0.3, 0.5);
    m.add(Element::new(a, b, E, G, sec, MemberKind::Column));
    let mut c = LoadCase::new("P", false);
    c.add_nodal(b, [10.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let u = Analysis::new(&m).unwrap().solve_case("P").unwrap().displacements;
    // column local y = global X, so bending under an X load is about local z
    assert!(rel(u[b][0], 10.0 * 27.0 / (3.0 * E * sec.iz)) < 1e-9);
}

#[test]
fn fixed_beam_udl_moments() {
    let mut m = Model::new();
    let a = m.node(0.0, 0.0, 3.0);
    let b = m.node(6.0, 0.0, 3.0);
    m.fix(a);
    m.fix(b);
    let mid = m.node(3.0, 0.0, 3.0);
    let s = Section::rect(0.3, 0.5);
    let e1 = m.add(Element::new(a, mid, E, G, s, MemberKind::Beam));
    let e2 = m.add(Element::new(mid, b, E, G, s, MemberKind::Beam));
    let mut c = LoadCase::new("W", false);
    c.add_dist(e1, 0.0, 3.0, -20.0, -20.0);
    c.add_dist(e2, 0.0, 3.0, -20.0, -20.0);
    m.cases.push(c);
    let an = Analysis::new(&m).unwrap();
    let r = an.solve_case("W").unwrap();
    let st = an.stations(&m.cases[0], &r, e1, &[0.0, 3.0]);
    let wl2 = 20.0 * 36.0;
    assert!(rel(st.my[0], -wl2 / 12.0) < 1e-6, "hogging at the support");
    assert!(rel(st.my[1], wl2 / 24.0) < 1e-6, "sagging at mid-span");
}

/// Node keyed by its coordinates in decimetres.
type Keyed = Vec<((i32, i32, i32), usize)>;

/// 2 x 1 bay, 2 storey frame with square members.
fn portal() -> (Model, Keyed) {
    let mut m = Model::new();
    let (xs, ys, zs) = ([0.0, 4.0, 8.0], [0.0, 5.0], [0.0, 3.0, 6.0]);
    let mut nid = Vec::new();
    let key = |x: f64, y: f64, z: f64| ((x * 10.0) as i32, (y * 10.0) as i32, (z * 10.0) as i32);
    for &z in &zs {
        for &y in &ys {
            for &x in &xs {
                let n = m.node(x, y, z);
                if z == 0.0 {
                    m.fix(n);
                }
                nid.push((key(x, y, z), n));
            }
        }
    }
    let find = |x: f64, y: f64, z: f64| nid.iter().find(|(k, _)| *k == key(x, y, z)).unwrap().1;
    let (col, beam) = (Section::rect(0.4, 0.4), Section::rect(0.35, 0.35));
    let mut c = LoadCase::new("L", false);
    for &z in &zs[1..] {
        for &y in &ys {
            for &x in &xs {
                m.add(Element::new(find(x, y, z - 3.0), find(x, y, z), E, G, col, MemberKind::Column));
            }
        }
    }
    for &z in &zs[1..] {
        for &y in &ys {
            for w in xs.windows(2) {
                let e = m.add(Element::new(find(w[0], y, z), find(w[1], y, z), E, G, beam, MemberKind::Beam));
                c.add_dist(e, 0.0, 4.0, -15.0, -15.0);
            }
        }
        for &x in &xs {
            let e = m.add(Element::new(find(x, 0.0, z), find(x, 5.0, z), E, G, beam, MemberKind::Beam));
            c.add_dist(e, 0.0, 5.0, -15.0, -15.0);
        }
        c.add_nodal(find(0.0, 0.0, z), [30.0 * z / 3.0, 10.0, 0.0, 0.0, 0.0, 0.0]);
    }
    m.cases.push(c);
    (m, nid)
}

#[test]
fn portal_is_in_equilibrium() {
    let (m, _) = portal();
    let r = Analysis::new(&m).unwrap().solve_case("L").unwrap();
    let mut sum = [0.0; 3];
    for v in r.reactions.values() {
        for i in 0..3 {
            sum[i] += v[i];
        }
    }
    let gravity: f64 = m.cases[0].dist.iter().map(|l| (l.b - l.a) * (l.qa + l.qb) / 2.0).sum();
    assert!((sum[0] + 30.0 + 60.0).abs() < 1e-8, "X reactions balance the lateral loads");
    assert!((sum[1] + 20.0).abs() < 1e-8);
    assert!((sum[2] + gravity).abs() < 1e-8, "Z reactions carry the gravity load");
}

#[test]
fn rigid_diaphragm_shares_translation_and_modal_runs() {
    let (mut m, nid) = portal();
    for (k, z) in [(0, 30), (1, 60)] {
        let nodes = nid.iter().filter(|(key, _)| key.2 == z).map(|(_, n)| *n).collect();
        m.diaphragms.push(Diaphragm {
            name: format!("L{k}"),
            z: f64::from(z) / 10.0,
            nodes,
            master: [4.0, 2.5],
            mass: 50.0,
            inertia: 50.0 * (64.0 + 25.0) / 12.0,
        });
    }
    let mut ex = LoadCase::new("EX", true);
    ex.add_master(1, [100.0, 0.0, 0.0]);
    m.cases.push(ex);
    let an = Analysis::new(&m).unwrap();
    let u = an.solve_case("EX").unwrap().displacements;
    let top: Vec<f64> = nid.iter().filter(|(k, _)| k.2 == 60).map(|(_, n)| u[*n][0]).collect();
    let (lo, hi) = top.iter().fold((f64::MAX, f64::MIN), |(a, b), &v| (a.min(v), b.max(v)));
    assert!(hi - lo < 1e-9 && top[0] > 0.0);
    let modal = an.modal().unwrap();
    assert!(modal.period[0] > modal.period[1] && modal.period[1] > 0.0);
    // mass participation sums to one in each direction over all modes
    for c in 0..3 {
        let s: f64 = modal.mass_ratio.iter().map(|r| r[c]).sum();
        assert!((s - 1.0).abs() < 1e-9, "component {c}: {s}");
    }
}
