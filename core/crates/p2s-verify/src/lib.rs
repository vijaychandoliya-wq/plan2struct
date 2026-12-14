//! Closed-form verification problems for the analysis kernel.
//!
//! Each problem builds a model, analyses it and compares results with a textbook formula.
//! The suite runs in CI (`cargo test`) and from the command line (`p2s-core verify`), which
//! writes the report used for gate reviews. A problem passes when every check is within
//! [`TOLERANCE`].
//!
//! References: Roark's Formulas for Stress and Strain (8th ed.), tables 8.1 and 10.1;
//! Chopra, Dynamics of Structures (5th ed.), chapter 10.

use p2s_analysis::{Analysis, CaseResult};
use p2s_geom::{Vec3, member_axes};
use p2s_model::{Diaphragm, Element, LoadCase, MemberKind, Model, Releases, Section};
use serde::Serialize;

/// Pass mark for every check: 0.1 percent.
pub const TOLERANCE: f64 = 1e-3;

const E: f64 = 25e6;
const G: f64 = E / 2.4;
const PIN: [bool; 6] = [true, true, true, true, false, false];
const ROLLER: [bool; 6] = [false, true, true, false, false, false];

/// One compared quantity.
#[derive(Clone, Debug, Serialize)]
pub struct Check {
    pub quantity: String,
    pub expected: f64,
    pub computed: f64,
    /// Magnitude the error is measured against (|expected| unless expected is zero).
    pub scale: f64,
}

impl Check {
    pub fn new(quantity: &str, expected: f64, computed: f64) -> Check {
        Check { quantity: quantity.into(), expected, computed, scale: expected.abs() }
    }

    /// A quantity that should vanish, measured against a typical magnitude.
    pub fn zero(quantity: &str, computed: f64, scale: f64) -> Check {
        Check { quantity: quantity.into(), expected: 0.0, computed, scale: scale.abs() }
    }

    pub fn error(&self) -> f64 {
        (self.computed - self.expected).abs() / self.scale.max(f64::MIN_POSITIVE)
    }

    pub fn passed(&self) -> bool {
        self.error() <= TOLERANCE
    }
}

/// A verification problem.
#[derive(Clone, Copy, Debug)]
pub struct Problem {
    pub id: &'static str,
    pub title: &'static str,
    pub reference: &'static str,
    pub run: fn() -> Vec<Check>,
}

/// The outcome of one problem.
#[derive(Clone, Debug, Serialize)]
pub struct Outcome {
    pub id: &'static str,
    pub title: &'static str,
    pub reference: &'static str,
    pub checks: Vec<Check>,
    pub passed: bool,
    pub max_error: f64,
}

pub fn run(p: &Problem) -> Outcome {
    let checks = (p.run)();
    let max_error = checks.iter().map(Check::error).fold(0.0, f64::max);
    let passed = !checks.is_empty() && checks.iter().all(Check::passed);
    Outcome { id: p.id, title: p.title, reference: p.reference, checks, passed, max_error }
}

pub fn run_all() -> Vec<Outcome> {
    problems().iter().map(run).collect()
}

// ------------------------------------------------------------------ helpers

fn sec() -> Section {
    Section::rect(0.3, 0.5)
}

/// Straight member along global X from 0 to `l`, split into `n` elements.
fn beam_x(l: f64, n: usize, s: Section) -> (Model, Vec<usize>, Vec<usize>) {
    let mut m = Model::new();
    let nodes: Vec<usize> = (0..=n).map(|i| m.node(l * i as f64 / n as f64, 0.0, 0.0)).collect();
    let elems =
        nodes.windows(2).map(|w| m.add(Element::new(w[0], w[1], E, G, s, MemberKind::Beam))).collect();
    (m, nodes, elems)
}

fn solve(m: &Model) -> CaseResult {
    Analysis::new(m).expect("valid model").solve_all().expect("solvable model").remove(0)
}

fn udl(elems: &[usize], m: &Model, w: f64) -> LoadCase {
    let mut c = LoadCase::new("W", false);
    for &e in elems {
        c.add_dist(e, 0.0, m.length(e), w, w);
    }
    c
}

fn square(s: f64) -> Section {
    Section::rect(s, s)
}

/// Rigid member properties for idealised floors.
fn rigid() -> Section {
    Section { a: 1e3, iy: 1e3, iz: 1e3, j: 1e3 }
}

/// Four columns at (+-3, +-2), `storeys` storeys of 3 m, fixed bases. With `beams`, every
/// floor has rigid edge beams. Every floor is a rigid diaphragm with its master at (0, 0).
fn box_building(
    storeys: usize,
    beams: bool,
    col: Section,
    mass: f64,
    inertia: f64,
) -> (Model, Vec<Vec<usize>>) {
    let mut m = Model::new();
    let plan = [(-3.0, -2.0), (3.0, -2.0), (3.0, 2.0), (-3.0, 2.0)];
    let mut floors: Vec<Vec<usize>> = Vec::new();
    for s in 0..=storeys {
        let z = 3.0 * s as f64;
        let ns: Vec<usize> = plan.iter().map(|&(x, y)| m.node(x, y, z)).collect();
        if s == 0 {
            ns.iter().for_each(|&n| m.fix(n));
        } else {
            for i in 0..4 {
                m.add(Element::new(floors[s - 1][i], ns[i], E, G, col, MemberKind::Column));
            }
            if beams {
                for i in 0..4 {
                    m.add(Element::new(ns[i], ns[(i + 1) % 4], E, G, rigid(), MemberKind::Beam));
                }
            }
            m.diaphragms.push(Diaphragm {
                name: format!("L{s}"),
                z,
                nodes: ns.clone(),
                master: [0.0, 0.0],
                mass,
                inertia,
            });
        }
        floors.push(ns);
    }
    (m, floors)
}

fn sorted(mut v: Vec<f64>) -> Vec<f64> {
    v.sort_by(f64::total_cmp);
    v
}

// ------------------------------------------------------------------ problems

pub fn problems() -> Vec<Problem> {
    vec![
        Problem {
            id: "V01",
            title: "Cantilever, tip load, strong axis",
            reference: "Roark 8.1 case 1a",
            run: v01,
        },
        Problem {
            id: "V02",
            title: "Cantilever, tip load, weak axis",
            reference: "Roark 8.1 case 1a",
            run: v02,
        },
        Problem { id: "V03", title: "Cantilever, tip moment", reference: "Roark 8.1 case 3a", run: v03 },
        Problem { id: "V04", title: "Cantilever, axial tip load", reference: "PL / EA", run: v04 },
        Problem { id: "V05", title: "Cantilever, tip torque", reference: "TL / GJ", run: v05 },
        Problem { id: "V06", title: "Cantilever, uniform load", reference: "Roark 8.1 case 2a", run: v06 },
        Problem { id: "V07", title: "Cantilever, triangular load", reference: "Roark 8.1 case 2a", run: v07 },
        Problem {
            id: "V08",
            title: "Simply supported beam, uniform load",
            reference: "Roark 8.1 case 2e",
            run: v08,
        },
        Problem {
            id: "V09",
            title: "Simply supported beam, central point load",
            reference: "Roark 8.1 case 1e",
            run: v09,
        },
        Problem {
            id: "V10",
            title: "Fixed-ended beam, uniform load",
            reference: "Roark 8.1 case 2d",
            run: v10,
        },
        Problem {
            id: "V11",
            title: "Fixed-ended beam, off-centre point load",
            reference: "Roark 8.1 case 1d",
            run: v11,
        },
        Problem {
            id: "V12",
            title: "Propped cantilever, uniform load",
            reference: "Roark 8.1 case 2c",
            run: v12,
        },
        Problem {
            id: "V13",
            title: "Simply supported beam, partial uniform load",
            reference: "statics",
            run: v13,
        },
        Problem {
            id: "V14",
            title: "Pin-ended member by end releases",
            reference: "Roark 8.1 case 2e",
            run: v14,
        },
        Problem {
            id: "V15",
            title: "Two-span continuous beam, uniform load",
            reference: "three-moment equation",
            run: v15,
        },
        Problem { id: "V16", title: "Portal frame sway, rigid beam", reference: "2 x 12EI/h3", run: v16 },
        Problem {
            id: "V17",
            title: "Rigid diaphragm, translation and torsion",
            reference: "storey stiffness sums",
            run: v17,
        },
        Problem {
            id: "V18",
            title: "One-storey frequencies, rigid diaphragm",
            reference: "Chopra 10",
            run: v18,
        },
        Problem {
            id: "V19",
            title: "Two-storey shear building frequencies",
            reference: "Chopra 10.2",
            run: v19,
        },
        Problem {
            id: "V20",
            title: "Inclined cantilever, local axes",
            reference: "Roark 8.1 case 1a",
            run: v20,
        },
        Problem {
            id: "V21",
            title: "Cantilever, uniform distributed torque",
            reference: "tL2 / 2GJ",
            run: v21,
        },
        Problem {
            id: "V22",
            title: "3D frame equilibrium, all six components",
            reference: "statics",
            run: v22,
        },
        Problem {
            id: "V23",
            title: "Column on a vertical spring, axial load",
            reference: "u = P / k",
            run: v23,
        },
        Problem {
            id: "V24",
            title: "Cantilever on a rotational spring, tip load",
            reference: "Roark 8.1 case 1a + theta = M / k",
            run: v24,
        },
        Problem {
            id: "V25",
            title: "Free beam on uniform springs, uniform load",
            reference: "w / k, no bending",
            run: v25,
        },
    ]
}

fn cantilever(l: f64, load: [f64; 6]) -> (CaseResult, Section) {
    let s = sec();
    let (mut m, n, _) = beam_x(l, 1, s);
    m.fix(n[0]);
    let mut c = LoadCase::new("P", false);
    c.add_nodal(n[1], load);
    m.cases.push(c);
    (solve(&m), s)
}

fn v01() -> Vec<Check> {
    let (l, p) = (4.0, 10.0);
    let (r, s) = cantilever(l, [0.0, 0.0, -p, 0.0, 0.0, 0.0]);
    vec![
        Check::new("tip uz", -p * l.powi(3) / (3.0 * E * s.iy), r.displacements[1][2]),
        Check::new("tip ry", p * l * l / (2.0 * E * s.iy), r.displacements[1][4]),
        Check::new("root reaction Fz", p, r.reactions[&0][2]),
    ]
}

fn v02() -> Vec<Check> {
    let (l, p) = (4.0, 10.0);
    let (r, s) = cantilever(l, [0.0, p, 0.0, 0.0, 0.0, 0.0]);
    vec![
        Check::new("tip uy", p * l.powi(3) / (3.0 * E * s.iz), r.displacements[1][1]),
        Check::new("tip rz", p * l * l / (2.0 * E * s.iz), r.displacements[1][5]),
    ]
}

fn v03() -> Vec<Check> {
    let (l, mm) = (4.0, 5.0);
    let (r, s) = cantilever(l, [0.0, 0.0, 0.0, 0.0, mm, 0.0]);
    vec![
        Check::new("tip ry", mm * l / (E * s.iy), r.displacements[1][4]),
        Check::new("tip uz", -mm * l * l / (2.0 * E * s.iy), r.displacements[1][2]),
    ]
}

fn v04() -> Vec<Check> {
    let (l, p) = (4.0, 100.0);
    let (r, s) = cantilever(l, [p, 0.0, 0.0, 0.0, 0.0, 0.0]);
    vec![Check::new("tip ux", p * l / (E * s.a), r.displacements[1][0])]
}

fn v05() -> Vec<Check> {
    let (l, t) = (4.0, 2.0);
    let (r, s) = cantilever(l, [0.0, 0.0, 0.0, t, 0.0, 0.0]);
    vec![Check::new("tip rx", t * l / (G * s.j), r.displacements[1][3])]
}

fn v06() -> Vec<Check> {
    let (l, w) = (4.0, 10.0);
    let s = sec();
    let (mut m, n, e) = beam_x(l, 1, s);
    m.fix(n[0]);
    m.cases.push(udl(&e, &m, -w));
    let r = solve(&m);
    vec![
        Check::new("tip uz", -w * l.powi(4) / (8.0 * E * s.iy), r.displacements[1][2]),
        Check::new("root reaction Fz", w * l, r.reactions[&0][2]),
        Check::new("root reaction |My|", w * l * l / 2.0, r.reactions[&0][4].abs()),
    ]
}

fn v07() -> Vec<Check> {
    let (l, w0) = (4.0, 10.0);
    let s = sec();
    let (mut m, n, e) = beam_x(l, 1, s);
    m.fix(n[0]);
    let mut c = LoadCase::new("T", false);
    c.add_dist(e[0], 0.0, l, 0.0, -w0);
    m.cases.push(c);
    let r = solve(&m);
    vec![
        Check::new("tip uz", -11.0 * w0 * l.powi(4) / (120.0 * E * s.iy), r.displacements[1][2]),
        Check::new("root reaction Fz", w0 * l / 2.0, r.reactions[&0][2]),
    ]
}

fn simply_supported(l: f64, n: usize) -> (Model, Vec<usize>, Vec<usize>) {
    let (mut m, nodes, e) = beam_x(l, n, sec());
    m.restrain(nodes[0], PIN);
    m.restrain(nodes[n], ROLLER);
    (m, nodes, e)
}

fn v08() -> Vec<Check> {
    let (l, w) = (6.0, 10.0);
    let iy = sec().iy;
    let (mut m, n, e) = simply_supported(l, 2);
    m.cases.push(udl(&e, &m, -w));
    let r = solve(&m);
    vec![
        Check::new("mid-span uz", -5.0 * w * l.powi(4) / (384.0 * E * iy), r.displacements[n[1]][2]),
        Check::new("end ry", w * l.powi(3) / (24.0 * E * iy), r.displacements[n[0]][4]),
        Check::new("left reaction Fz", w * l / 2.0, r.reactions[&n[0]][2]),
        Check::new("right reaction Fz", w * l / 2.0, r.reactions[&n[2]][2]),
    ]
}

fn v09() -> Vec<Check> {
    let (l, p) = (6.0, 20.0);
    let iy = sec().iy;
    let (mut m, n, _) = simply_supported(l, 2);
    let mut c = LoadCase::new("P", false);
    c.add_nodal(n[1], [0.0, 0.0, -p, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let r = solve(&m);
    vec![Check::new("mid-span uz", -p * l.powi(3) / (48.0 * E * iy), r.displacements[n[1]][2])]
}

fn v10() -> Vec<Check> {
    let (l, w) = (6.0, 20.0);
    let iy = sec().iy;
    let (mut m, n, e) = beam_x(l, 2, sec());
    m.fix(n[0]);
    m.fix(n[2]);
    m.cases.push(udl(&e, &m, -w));
    let an = Analysis::new(&m).unwrap();
    let r = an.solve_all().unwrap().remove(0);
    let st = an.stations(&m.cases[0], &r, e[0], &[0.0, l / 2.0]);
    vec![
        Check::new("support My (hogging)", -w * l * l / 12.0, st.my[0]),
        Check::new("mid-span My (sagging)", w * l * l / 24.0, st.my[1]),
        Check::new("mid-span uz", -w * l.powi(4) / (384.0 * E * iy), r.displacements[n[1]][2]),
    ]
}

fn v11() -> Vec<Check> {
    let (a, b, p) = (2.0, 4.0, 30.0);
    let l = a + b;
    let mut m = Model::new();
    let n: Vec<usize> = [0.0, a, l].iter().map(|&x| m.node(x, 0.0, 0.0)).collect();
    m.add(Element::new(n[0], n[1], E, G, sec(), MemberKind::Beam));
    m.add(Element::new(n[1], n[2], E, G, sec(), MemberKind::Beam));
    m.fix(n[0]);
    m.fix(n[2]);
    let mut c = LoadCase::new("P", false);
    c.add_nodal(n[1], [0.0, 0.0, -p, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let r = solve(&m);
    vec![
        Check::new("left |My|", p * a * b * b / (l * l), r.reactions[&n[0]][4].abs()),
        Check::new("right |My|", p * a * a * b / (l * l), r.reactions[&n[2]][4].abs()),
        Check::new("left reaction Fz", p * b * b * (3.0 * a + b) / l.powi(3), r.reactions[&n[0]][2]),
    ]
}

fn v12() -> Vec<Check> {
    let (l, w) = (6.0, 10.0);
    let (mut m, n, e) = beam_x(l, 1, sec());
    m.fix(n[0]);
    m.restrain(n[1], ROLLER);
    m.cases.push(udl(&e, &m, -w));
    let r = solve(&m);
    vec![
        Check::new("prop reaction Fz", 3.0 * w * l / 8.0, r.reactions[&n[1]][2]),
        Check::new("fixed-end reaction Fz", 5.0 * w * l / 8.0, r.reactions[&n[0]][2]),
        Check::new("fixed-end |My|", w * l * l / 8.0, r.reactions[&n[0]][4].abs()),
    ]
}

fn v13() -> Vec<Check> {
    let (l, a, b, w) = (6.0, 1.0, 3.0, 12.0);
    let (mut m, n, e) = simply_supported(l, 1);
    let mut c = LoadCase::new("W", false);
    c.add_dist(e[0], a, b, -w, -w);
    m.cases.push(c);
    let an = Analysis::new(&m).unwrap();
    let r = an.solve_all().unwrap().remove(0);
    let total = w * (b - a);
    let right = total * (a + b) / 2.0 / l;
    let left = total - right;
    let x = l / 2.0;
    let st = an.stations(&m.cases[0], &r, e[0], &[x]);
    vec![
        Check::new("left reaction Fz", left, r.reactions[&n[0]][2]),
        Check::new("right reaction Fz", right, r.reactions[&n[1]][2]),
        Check::new("mid-span My", left * x - total * (x - (a + b) / 2.0), st.my[0]),
    ]
}

fn v14() -> Vec<Check> {
    let (l, w) = (6.0, 10.0);
    let mut m = Model::new();
    let a = m.node(0.0, 0.0, 0.0);
    let b = m.node(l, 0.0, 0.0);
    m.fix(a);
    m.fix(b);
    let e = m.add(Element::new(a, b, E, G, sec(), MemberKind::Beam).with_releases(Releases::pinned()));
    m.cases.push(udl(&[e], &m, -w));
    let an = Analysis::new(&m).unwrap();
    let r = an.solve_all().unwrap().remove(0);
    let st = an.stations(&m.cases[0], &r, e, &[0.0, l / 2.0, l]);
    let mid = w * l * l / 8.0;
    vec![
        Check::new("mid-span My", mid, st.my[1]),
        Check::zero("My at released start", st.my[0], mid),
        Check::zero("My at released end", st.my[2], mid),
        Check::new("end reaction Fz", w * l / 2.0, r.reactions[&a][2]),
    ]
}

fn v15() -> Vec<Check> {
    let (l, w) = (5.0, 10.0);
    let (mut m, n, e) = beam_x(2.0 * l, 2, sec());
    m.restrain(n[0], PIN);
    m.restrain(n[1], ROLLER);
    m.restrain(n[2], ROLLER);
    m.cases.push(udl(&e, &m, -w));
    let an = Analysis::new(&m).unwrap();
    let r = an.solve_all().unwrap().remove(0);
    let st = an.stations(&m.cases[0], &r, e[0], &[l]);
    vec![
        Check::new("middle reaction Fz", 10.0 * w * l / 8.0, r.reactions[&n[1]][2]),
        Check::new("end reaction Fz", 3.0 * w * l / 8.0, r.reactions[&n[0]][2]),
        Check::new("middle support My", -w * l * l / 8.0, st.my[0]),
    ]
}

fn v16() -> Vec<Check> {
    let (h, span, p) = (3.0, 6.0, 50.0);
    let c = Section { a: 1e3, ..square(0.4) };
    let mut m = Model::new();
    let b1 = m.node(0.0, 0.0, 0.0);
    let b2 = m.node(span, 0.0, 0.0);
    let t1 = m.node(0.0, 0.0, h);
    let t2 = m.node(span, 0.0, h);
    m.fix(b1);
    m.fix(b2);
    m.add(Element::new(b1, t1, E, G, c, MemberKind::Column));
    m.add(Element::new(b2, t2, E, G, c, MemberKind::Column));
    m.add(Element::new(t1, t2, E, G, rigid(), MemberKind::Beam));
    let mut lc = LoadCase::new("H", false);
    lc.add_nodal(t1, [p, 0.0, 0.0, 0.0, 0.0, 0.0]);
    m.cases.push(lc);
    let r = solve(&m);
    let sway = p * h.powi(3) / (24.0 * E * c.iz);
    vec![
        Check::new("left top ux", sway, r.displacements[t1][0]),
        Check::new("right top ux", sway, r.displacements[t2][0]),
        Check::new("base shear, each column", p / 2.0, -r.reactions[&b1][0]),
    ]
}

/// Lateral and torsional stiffness of one storey of `box_building`.
fn storey_stiffness(c: &Section, k_col: f64) -> (f64, f64) {
    let r2: f64 =
        [(-3.0f64, -2.0f64), (3.0, -2.0), (3.0, 2.0), (-3.0, 2.0)].iter().map(|(x, y)| x * x + y * y).sum();
    (4.0 * k_col, k_col * r2 + 4.0 * G * c.j / 3.0)
}

fn v17() -> Vec<Check> {
    let c = square(0.4);
    let (mut m, floors) = box_building(1, false, c, 20.0, 1.0);
    let mut fx = LoadCase::new("FX", false);
    fx.add_master(0, [100.0, 0.0, 0.0]);
    let mut mz = LoadCase::new("MZ", false);
    mz.add_master(0, [0.0, 0.0, 50.0]);
    m.cases.extend([fx, mz]);
    let res = Analysis::new(&m).unwrap().solve_all().unwrap();
    let (k, kt) = storey_stiffness(&c, 3.0 * E * c.iz / 27.0);
    let theta = 50.0 / kt;
    vec![
        Check::new("translation ux", 100.0 / k, res[0].masters[0][0]),
        Check::new("rotation rz", theta, res[1].masters[0][2]),
        Check::new("corner (3, 2) uy from rotation", 3.0 * theta, res[1].displacements[floors[1][2]][1]),
    ]
}

fn v18() -> Vec<Check> {
    let c = square(0.4);
    let (mass, inertia) = (20.0, 20.0 * (36.0 + 16.0) / 12.0);
    let (m, _) = box_building(1, false, c, mass, inertia);
    let modal = Analysis::new(&m).unwrap().modal().unwrap();
    let (k, kt) = storey_stiffness(&c, 3.0 * E * c.iz / 27.0);
    let expected = sorted(vec![(k / mass).sqrt(), (k / mass).sqrt(), (kt / inertia).sqrt()]);
    let computed = sorted(modal.omega.clone());
    expected
        .iter()
        .zip(&computed)
        .enumerate()
        .map(|(i, (e, c))| Check::new(&format!("omega {}", i + 1), *e, *c))
        .collect()
}

fn v19() -> Vec<Check> {
    let c = Section { a: 1e3, ..square(0.4) };
    let (mass, inertia) = (20.0, 20.0 * (36.0 + 16.0) / 12.0);
    let (m, _) = box_building(2, true, c, mass, inertia);
    let modal = Analysis::new(&m).unwrap().modal().unwrap();
    let (k, kt) = storey_stiffness(&c, 12.0 * E * c.iz / 27.0);
    // equal storeys: w2 = (k/m)(3 -+ sqrt 5)/2
    let pair = |k: f64, m: f64| {
        [((3.0 - 5f64.sqrt()) / 2.0 * k / m).sqrt(), ((3.0 + 5f64.sqrt()) / 2.0 * k / m).sqrt()]
    };
    let [t1, t2] = pair(k, mass);
    let [r1, r2] = pair(kt, inertia);
    let expected = sorted(vec![t1, t1, t2, t2, r1, r2]);
    let computed = sorted(modal.omega.clone());
    expected
        .iter()
        .zip(&computed)
        .enumerate()
        .map(|(i, (e, c))| Check::new(&format!("omega {}", i + 1), *e, *c))
        .collect()
}

fn v20() -> Vec<Check> {
    let s = sec();
    let mut m = Model::new();
    let a = m.node(0.0, 0.0, 0.0);
    let b = m.node(3.0, 0.0, 4.0);
    m.fix(a);
    m.add(Element::new(a, b, E, G, s, MemberKind::Brace));
    let l: f64 = 5.0;
    let x = Vec3::new(0.6, 0.0, 0.8);
    let n = Vec3::new(-0.8, 0.0, 0.6);
    let (p, q) = (10.0, 100.0);
    let f = n * p + x * q;
    let mut c = LoadCase::new("F", false);
    c.add_nodal(b, [f.x, f.y, f.z, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let r = solve(&m);
    let u = Vec3::new(r.displacements[b][0], r.displacements[b][1], r.displacements[b][2]);
    vec![
        Check::new("deflection normal to member", p * l.powi(3) / (3.0 * E * s.iy), u.dot(n)),
        Check::new("extension along member", q * l / (E * s.a), u.dot(x)),
    ]
}

fn v21() -> Vec<Check> {
    let (l, t) = (4.0, 3.0);
    let s = sec();
    let (mut m, n, e) = beam_x(l, 1, s);
    m.fix(n[0]);
    let mut c = LoadCase::new("T", false);
    c.add_torque(e[0], 0.0, l, t, t);
    m.cases.push(c);
    let r = solve(&m);
    vec![
        Check::new("tip rx", t * l * l / (2.0 * G * s.j), r.displacements[1][3]),
        Check::new("root reaction |Mx|", t * l, r.reactions[&0][3].abs()),
    ]
}

fn v22() -> Vec<Check> {
    let (mut m, _) = box_building(2, true, square(0.4), 20.0, 1.0);
    m.diaphragms.clear();
    for el in m.elements.iter_mut().filter(|e| e.kind == MemberKind::Beam) {
        el.section = square(0.3);
    }
    let mut c = LoadCase::new("MIX", false);
    let beams: Vec<usize> =
        (0..m.elements.len()).filter(|&e| m.elements[e].kind == MemberKind::Beam).collect();
    for (i, &e) in beams.iter().enumerate() {
        let l = m.length(e);
        c.add_dist(e, 0.1 * l, 0.9 * l, -10.0 - i as f64, -4.0);
        c.add_torque(e, 0.0, l, 1.5, -0.5);
    }
    c.add_nodal(5, [12.0, -7.0, -30.0, 4.0, -2.0, 9.0]);
    c.add_nodal(10, [-5.0, 15.0, 0.0, 0.0, 6.0, -3.0]);
    m.cases.push(c);
    let r = solve(&m);
    let case = &m.cases[0];
    // applied resultant force and moment about the origin
    let (mut f, mut mo) = (Vec3::default(), Vec3::default());
    for l in &case.nodal {
        let p = m.position(l.node);
        let fv = Vec3::new(l.f[0], l.f[1], l.f[2]);
        f = f + fv;
        mo = mo + p.cross(fv) + Vec3::new(l.f[3], l.f[4], l.f[5]);
    }
    for l in &case.dist {
        let el = &m.elements[l.elem];
        let [ax, _, az] = member_axes(m.position(el.n1), m.position(el.n2)).unwrap();
        let total = (l.b - l.a) * (l.qa + l.qb) / 2.0;
        let xbar = l.a + (l.b - l.a) * (l.qa + 2.0 * l.qb) / (3.0 * (l.qa + l.qb));
        let fv = az * total;
        f = f + fv;
        mo = mo + (m.position(el.n1) + ax * xbar).cross(fv);
    }
    for l in &case.torque {
        let el = &m.elements[l.elem];
        let [ax, _, _] = member_axes(m.position(el.n1), m.position(el.n2)).unwrap();
        mo = mo + ax * ((l.b - l.a) * (l.qa + l.qb) / 2.0);
    }
    let (mut rf, mut rm) = (Vec3::default(), Vec3::default());
    for (&n, v) in &r.reactions {
        let fv = Vec3::new(v[0], v[1], v[2]);
        rf = rf + fv;
        rm = rm + m.position(n).cross(fv) + Vec3::new(v[3], v[4], v[5]);
    }
    let fs = f.norm();
    let ms = mo.norm();
    vec![
        Check::zero("sum Fx", rf.x + f.x, fs),
        Check::zero("sum Fy", rf.y + f.y, fs),
        Check::zero("sum Fz", rf.z + f.z, fs),
        Check::zero("sum Mx", rm.x + mo.x, ms),
        Check::zero("sum My", rm.y + mo.y, ms),
        Check::zero("sum Mz", rm.z + mo.z, ms),
    ]
}

/// A vertical column of length `l`, free at the foot and head, with a spring at its foot.
fn column_on_spring(l: f64, k: [f64; 6]) -> (Model, usize, usize, Section) {
    let s = sec();
    let mut m = Model::new();
    let (a, b) = (m.node(0.0, 0.0, 0.0), m.node(0.0, 0.0, l));
    m.add(Element::new(a, b, E, G, s, MemberKind::Column));
    m.spring(a, k);
    // the foot may only settle and rotate where it has a spring: hold the rest
    let mut held = [true; 6];
    for d in 0..6 {
        held[d] = k[d] == 0.0;
    }
    m.restrain(a, held);
    (m, a, b, s)
}

fn v23() -> Vec<Check> {
    let (l, p, k) = (3.0, 200.0, 8.0e4);
    let (mut m, a, b, s) = column_on_spring(l, [0.0, 0.0, k, 0.0, 0.0, 0.0]);
    let mut c = LoadCase::new("P", false);
    c.add_nodal(b, [0.0, 0.0, -p, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let r = solve(&m);
    vec![
        Check::new("foot settlement", -p / k, r.displacements[a][2]),
        Check::new("head settlement", -p / k - p * l / (E * s.a), r.displacements[b][2]),
        Check::new("spring force (reaction Fz)", p, r.reactions[&a][2]),
    ]
}

fn v24() -> Vec<Check> {
    let (l, h, kr) = (3.0, 15.0, 6.0e4);
    // lateral load along X bends the column about its local axis that maps to global Y
    let (mut m, a, b, s) = column_on_spring(l, [0.0, 0.0, 0.0, 0.0, kr, 0.0]);
    let mut c = LoadCase::new("H", false);
    c.add_nodal(b, [h, 0.0, 0.0, 0.0, 0.0, 0.0]);
    m.cases.push(c);
    let r = solve(&m);
    let theta = h * l / kr;
    // a load along global X bends a column about the section axis Iz (the width is along X)
    let drift = h * l.powi(3) / (3.0 * E * s.iz) + theta * l;
    vec![
        Check::new("foot rotation magnitude", theta, r.displacements[a][4].abs()),
        Check::new("tip drift = flexure + rigid rotation", drift, r.displacements[b][0].abs()),
        Check::new("spring moment (reaction My)", h * l, r.reactions[&a][4].abs()),
    ]
}

fn v25() -> Vec<Check> {
    let (l, n, w, kl) = (6.0, 12usize, 20.0, 5.0e3); // kl: spring per metre of beam, kN/m per m
    let (mut m, nodes, elems) = beam_x(l, n, sec());
    let h = l / n as f64;
    for (i, &nd) in nodes.iter().enumerate() {
        let trib = if i == 0 || i == n { h / 2.0 } else { h };
        m.spring(nd, [0.0, 0.0, kl * trib, 0.0, 0.0, 0.0]);
    }
    // keep the beam from sliding, twisting or tilting out of plane
    m.restrain(nodes[0], [true, true, false, true, false, true]);
    // the load is lumped to the nodes, like the springs, so the settlement is exactly uniform
    let mut c = LoadCase::new("W", false);
    for (i, &nd) in nodes.iter().enumerate() {
        let trib = if i == 0 || i == n { h / 2.0 } else { h };
        c.add_nodal(nd, [0.0, 0.0, -w * trib, 0.0, 0.0, 0.0]);
    }
    let _ = &elems;
    m.cases.push(c);
    let r = solve(&m);
    let mid = r.displacements[nodes[n / 2]][2];
    let end = r.displacements[nodes[0]][2];
    let moment_mid = r.end_forces[elems[n / 2]][4].abs();
    vec![
        Check::new("mid settlement", -w / kl, mid),
        Check::new("end settlement", -w / kl, end),
        Check::zero("beam moment", moment_mid, w * l * l / 8.0),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_problem_passes() {
        let mut failed = Vec::new();
        for o in run_all() {
            for c in &o.checks {
                if !c.passed() {
                    failed.push(format!(
                        "{} {}: expected {:.6e}, got {:.6e} ({:.3e})",
                        o.id,
                        c.quantity,
                        c.expected,
                        c.computed,
                        c.error()
                    ));
                }
            }
        }
        assert!(failed.is_empty(), "\n{}", failed.join("\n"));
    }
}
