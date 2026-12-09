//! `Recovery` reproduces the solver's own end forces, reactions and stations.

use p2s_analysis::{Analysis, Recovery};
use p2s_model::{Element, LoadCase, MemberKind, Model, Releases, Section};

fn frame() -> Model {
    let (e, g) = (25e6, 25e6 / 2.4);
    let mut m = Model::new();
    let b1 = m.node(0.0, 0.0, 0.0);
    let b2 = m.node(6.0, 0.0, 0.0);
    let t1 = m.node(0.0, 0.0, 3.0);
    let t2 = m.node(6.0, 0.0, 3.0);
    let t3 = m.node(6.0, 4.0, 3.0);
    m.fix(b1);
    m.fix(b2);
    m.restrain(t3, [true, true, true, false, false, false]); // a pin
    let col = Section::rect(0.4, 0.4);
    m.add(Element::new(b1, t1, e, g, col, MemberKind::Column).with_cracked(0.7));
    m.add(Element::new(b2, t2, e, g, col, MemberKind::Column).with_cracked(0.7));
    let beam = Section::rect(0.3, 0.5);
    let x = m.add(Element::new(t1, t2, e, g, beam, MemberKind::Beam).with_cracked(0.35));
    let hinge = [false, false, false, false, true, true];
    let y = m.add(
        Element::new(t2, t3, e, g, beam, MemberKind::Beam)
            .with_releases(Releases { start: hinge, end: [false; 6] }),
    );
    let mut c = LoadCase::new("MIX", true);
    c.add_dist(x, 0.5, 5.0, -20.0, -12.0).add_dist(y, 0.0, 4.0, -9.0, -9.0).add_torque(x, 0.0, 6.0, 1.0, 2.0);
    c.add_nodal(t1, [15.0, -4.0, 0.0, 0.0, 3.0, 0.0]).add_nodal(b1, [0.0, 0.0, -7.0, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    m
}

#[test]
fn recovery_matches_the_solver() {
    let m = frame();
    let an = Analysis::new(&m).unwrap();
    let res = an.solve_all().unwrap().remove(0);
    let rec = Recovery::new(&m).unwrap();
    let case = Some(&m.cases[0]);
    let f = rec.end_forces(&m, &res.displacements, true, case);
    for (a, b) in f.iter().zip(&res.end_forces) {
        for i in 0..12 {
            assert!((a[i] - b[i]).abs() <= 1e-12 * (1.0 + b[i].abs()));
        }
    }
    assert_eq!(rec.reactions(&m, &f, case), res.reactions);
    let xs = [0.0, 1.0, 2.5, 6.0];
    assert_eq!(rec.stations(case, &f[2], 2, &xs), an.stations(&m.cases[0], &res, 2, &xs));
    // without a case, end forces are k u alone
    let bare = rec.end_forces(&m, &res.displacements, true, None);
    assert!((bare[2][2] - f[2][2]).abs() > 1.0, "member loads are taken off only with a case");
}
