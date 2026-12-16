//! The analysis model, version 0.
//!
//! It holds everything the Python engine's `frame3d.Frame` holds, plus per-DOF restraints and
//! member end releases. It reads and writes the `plan2struct/frame@1` JSON schema, so the
//! Python and Rust engines can run the same input.
//!
//! Units: kN, m, t. Each node has six DOFs in the order ux, uy, uz, rx, ry, rz.

use std::path::Path;

use p2s_geom::Vec3;
use serde::{Deserialize, Serialize};

/// Schema identifier written into every model file.
pub const SCHEMA: &str = "plan2struct/frame@1";

/// Cross-section properties about the member's local axes (m2, m4).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct Section {
    #[serde(rename = "A")]
    pub a: f64,
    /// Second moment of area about local y.
    #[serde(rename = "Iy")]
    pub iy: f64,
    /// Second moment of area about local z.
    #[serde(rename = "Iz")]
    pub iz: f64,
    /// Torsion constant.
    #[serde(rename = "J")]
    pub j: f64,
}

impl Section {
    /// Solid rectangle with width `b` along local y and depth `d` along local z.
    /// Same torsion constant as the Python engine's `rect_section`.
    pub fn rect(b: f64, d: f64) -> Section {
        let (long, short) = (b.max(d), b.min(d));
        let r = short / long;
        let beta = 1.0 / 3.0 - 0.21 * r * (1.0 - r.powi(4) / 12.0);
        Section {
            a: b * d,
            iy: b * d.powi(3) / 12.0,
            iz: d * b.powi(3) / 12.0,
            j: beta * long * short.powi(3),
        }
    }
}

/// What a member is, for reporting and design.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum MemberKind {
    #[default]
    Beam,
    Column,
    Brace,
}

/// Local DOFs released at each end of a member, in the order ux, uy, uz, rx, ry, rz.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Releases {
    #[serde(default)]
    pub start: [bool; 6],
    #[serde(default)]
    pub end: [bool; 6],
}

impl Releases {
    /// Moment releases (ry and rz) at both ends: a pin-ended member.
    pub fn pinned() -> Releases {
        let m = [false, false, false, false, true, true];
        Releases { start: m, end: m }
    }

    /// The 12 element DOFs, true where released.
    pub fn mask(&self) -> [bool; 12] {
        let mut out = [false; 12];
        out[..6].copy_from_slice(&self.start);
        out[6..].copy_from_slice(&self.end);
        out
    }

    pub fn any(&self) -> bool {
        self.start.iter().chain(self.end.iter()).any(|&r| r)
    }
}

fn one() -> f64 {
    1.0
}

/// A two-node Euler-Bernoulli frame member.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Element {
    pub n1: usize,
    pub n2: usize,
    /// Young's modulus, kN/m2.
    #[serde(rename = "E")]
    pub e: f64,
    /// Shear modulus, kN/m2.
    #[serde(rename = "G")]
    pub g: f64,
    #[serde(flatten)]
    pub section: Section,
    #[serde(default)]
    pub kind: MemberKind,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub tag: String,
    /// Multiplier on Iy and Iz in lateral (cracked-section) load cases.
    #[serde(default = "one")]
    pub cracked: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub releases: Option<Releases>,
}

impl Element {
    pub fn new(n1: usize, n2: usize, e: f64, g: f64, section: Section, kind: MemberKind) -> Element {
        Element { n1, n2, e, g, section, kind, tag: String::new(), cracked: 1.0, releases: None }
    }

    pub fn with_releases(mut self, releases: Releases) -> Element {
        self.releases = Some(releases);
        self
    }

    pub fn with_cracked(mut self, factor: f64) -> Element {
        self.cracked = factor;
        self
    }
}

/// Supports at one node: true where the DOF is held.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Restraint {
    pub node: usize,
    pub dofs: [bool; 6],
}

/// An elastic support at one node (a Winkler soil spring, a pile head): force = -k u on each DOF,
/// with k in kN/m for translations and kN.m/rad for rotations. A zero entry is no spring.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct Spring {
    pub node: usize,
    pub k: [f64; 6],
}

/// A rigid floor diaphragm. The in-plane DOFs (ux, uy, rz) of its nodes follow a master
/// point: u = um - (y - ym) rz, v = vm + (x - xm) rz.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Diaphragm {
    pub name: String,
    pub z: f64,
    pub nodes: Vec<usize>,
    /// (x, y) of the master point, normally the centre of mass.
    pub master: [f64; 2],
    /// Translational mass, t.
    #[serde(default)]
    pub mass: f64,
    /// Rotational inertia about the master, t m2.
    #[serde(default)]
    pub inertia: f64,
}

/// A trapezoidal piece of member load from `a` to `b` (m from node 1), intensity `qa` to `qb`.
/// In `LoadCase::dist` it acts along local z (kN/m); in `LoadCase::torque` about local x
/// (kN m/m).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct MemberLoad {
    pub elem: usize,
    pub a: f64,
    pub b: f64,
    pub qa: f64,
    pub qb: f64,
}

/// Global nodal load (Fx, Fy, Fz, Mx, My, Mz).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct NodalLoad {
    pub node: usize,
    pub f: [f64; 6],
}

/// Load on a diaphragm master point (Fx, Fy, Mz).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct MasterLoad {
    pub diaphragm: usize,
    pub f: [f64; 3],
}

/// A load case. `lateral` cases use cracked-section stiffness (`Element::cracked`).
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct LoadCase {
    pub name: String,
    #[serde(default)]
    pub lateral: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub nodal: Vec<NodalLoad>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub dist: Vec<MemberLoad>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub torque: Vec<MemberLoad>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub master: Vec<MasterLoad>,
}

impl LoadCase {
    pub fn new(name: impl Into<String>, lateral: bool) -> LoadCase {
        LoadCase { name: name.into(), lateral, ..Default::default() }
    }

    pub fn add_nodal(&mut self, node: usize, f: [f64; 6]) -> &mut Self {
        self.nodal.push(NodalLoad { node, f });
        self
    }

    /// Adds a distributed load along local z. Empty pieces are skipped, as in Python.
    pub fn add_dist(&mut self, elem: usize, a: f64, b: f64, qa: f64, qb: f64) -> &mut Self {
        if b - a > 1e-9 && (qa.abs() > 1e-12 || qb.abs() > 1e-12) {
            self.dist.push(MemberLoad { elem, a, b, qa, qb });
        }
        self
    }

    /// Adds a distributed torque about local x.
    pub fn add_torque(&mut self, elem: usize, a: f64, b: f64, ta: f64, tb: f64) -> &mut Self {
        if b - a > 1e-9 && (ta.abs() > 1e-12 || tb.abs() > 1e-12) {
            self.torque.push(MemberLoad { elem, a, b, qa: ta, qb: tb });
        }
        self
    }

    pub fn add_master(&mut self, diaphragm: usize, f: [f64; 3]) -> &mut Self {
        self.master.push(MasterLoad { diaphragm, f });
        self
    }
}

fn schema() -> String {
    SCHEMA.to_string()
}

/// The whole analysis model.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Model {
    #[serde(default = "schema")]
    pub schema: String,
    pub nodes: Vec<[f64; 3]>,
    /// Nodes held in all six DOFs (the Python engine's `Frame.fixed`).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub fixed: Vec<usize>,
    /// Partial supports.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub restraints: Vec<Restraint>,
    /// Elastic supports, added to the stiffness diagonal. A DOF may be both restrained and sprung:
    /// the restraint wins.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub springs: Vec<Spring>,
    pub elements: Vec<Element>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub diaphragms: Vec<Diaphragm>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub cases: Vec<LoadCase>,
}

impl Default for Model {
    fn default() -> Self {
        Model {
            schema: schema(),
            nodes: Vec::new(),
            fixed: Vec::new(),
            restraints: Vec::new(),
            springs: Vec::new(),
            elements: Vec::new(),
            diaphragms: Vec::new(),
            cases: Vec::new(),
        }
    }
}

/// Problems found by [`Model::validate`] or while reading a file.
#[derive(Debug, thiserror::Error)]
pub enum ModelError {
    #[error("unsupported schema \"{0}\"; expected \"{SCHEMA}\"")]
    Schema(String),
    #[error("element {elem}: node {node} does not exist")]
    ElementNode { elem: usize, node: usize },
    #[error("element {elem} has zero length")]
    ZeroLength { elem: usize },
    #[error("element {elem}: {what} must be positive, got {value}")]
    NonPositive { elem: usize, what: &'static str, value: f64 },
    #[error("support on node {node}: the node does not exist")]
    SupportNode { node: usize },
    #[error("spring on node {node}: the node does not exist")]
    SpringNode { node: usize },
    #[error("spring on node {node}: stiffness {value} in {dof} is not a finite number of at least 0")]
    SpringValue { node: usize, dof: &'static str, value: f64 },
    #[error("diaphragm {name}: node {node} does not exist")]
    DiaphragmNode { name: String, node: usize },
    #[error("node {node} belongs to two diaphragms, {first} and {second}")]
    TwoDiaphragms { node: usize, first: String, second: String },
    #[error(
        "node {node} is in diaphragm {name} but held in ux, uy or rz only; hold all six DOFs or take it out of the diaphragm"
    )]
    RestrainedSlave { node: usize, name: String },
    #[error("load case {case}: node {node} does not exist")]
    CaseNode { case: String, node: usize },
    #[error("load case {case}: element {elem} does not exist")]
    CaseElement { case: String, elem: usize },
    #[error("load case {case}: diaphragm {diaphragm} does not exist")]
    CaseDiaphragm { case: String, diaphragm: usize },
    #[error("load case {case}: load on element {elem} runs from {a} m to {b} m, outside 0 to {length} m")]
    LoadOutside { case: String, elem: usize, a: f64, b: f64, length: f64 },
    #[error("two load cases are named {0}")]
    DuplicateCase(String),
    #[error("{0}")]
    Json(#[from] serde_json::Error),
    #[error("{0}")]
    Io(#[from] std::io::Error),
}

impl Model {
    pub fn new() -> Model {
        Model::default()
    }

    /// Adds a node and returns its index.
    pub fn node(&mut self, x: f64, y: f64, z: f64) -> usize {
        self.nodes.push([x, y, z]);
        self.nodes.len() - 1
    }

    /// Holds a node in all six DOFs.
    pub fn fix(&mut self, node: usize) {
        if !self.fixed.contains(&node) {
            self.fixed.push(node);
        }
    }

    /// Holds a node in the given DOFs.
    pub fn restrain(&mut self, node: usize, dofs: [bool; 6]) {
        self.restraints.push(Restraint { node, dofs });
    }

    /// Puts an elastic support under a node (stiffnesses per DOF; zero means none).
    pub fn spring(&mut self, node: usize, k: [f64; 6]) {
        self.springs.push(Spring { node, k });
    }

    /// Adds a member and returns its index.
    pub fn add(&mut self, el: Element) -> usize {
        self.elements.push(el);
        self.elements.len() - 1
    }

    pub fn position(&self, node: usize) -> Vec3 {
        Vec3::from_array(self.nodes[node])
    }

    pub fn length(&self, elem: usize) -> f64 {
        let el = &self.elements[elem];
        (self.position(el.n2) - self.position(el.n1)).norm()
    }

    /// Held DOFs per node, combining `fixed` and `restraints`.
    pub fn restraint_mask(&self) -> Vec<[bool; 6]> {
        let mut mask = vec![[false; 6]; self.nodes.len()];
        for &n in &self.fixed {
            if let Some(m) = mask.get_mut(n) {
                *m = [true; 6];
            }
        }
        for r in &self.restraints {
            if let Some(m) = mask.get_mut(r.node) {
                for k in 0..6 {
                    m[k] |= r.dofs[k];
                }
            }
        }
        mask
    }

    /// Spring stiffness per node and DOF, summed over the springs of a node. A DOF that is held has none.
    pub fn spring_stiffness(&self) -> Vec<[f64; 6]> {
        let held = self.restraint_mask();
        let mut k = vec![[0.0; 6]; self.nodes.len()];
        for sp in &self.springs {
            if let Some(row) = k.get_mut(sp.node) {
                for d in 0..6 {
                    if !held[sp.node][d] {
                        row[d] += sp.k[d];
                    }
                }
            }
        }
        k
    }

    /// DOFs that carry a support force: the held ones and the sprung ones.
    pub fn reacting_mask(&self) -> Vec<[bool; 6]> {
        let mut mask = self.restraint_mask();
        for (n, row) in self.spring_stiffness().iter().enumerate() {
            for d in 0..6 {
                mask[n][d] |= row[d] > 0.0;
            }
        }
        mask
    }

    pub fn case(&self, name: &str) -> Option<&LoadCase> {
        self.cases.iter().find(|c| c.name == name)
    }

    /// Checks references, sizes and load positions. Analysis assumes a valid model.
    pub fn validate(&self) -> Result<(), ModelError> {
        if self.schema != SCHEMA {
            return Err(ModelError::Schema(self.schema.clone()));
        }
        let nn = self.nodes.len();
        for (i, el) in self.elements.iter().enumerate() {
            for n in [el.n1, el.n2] {
                if n >= nn {
                    return Err(ModelError::ElementNode { elem: i, node: n });
                }
            }
            if self.length(i) <= 1e-9 {
                return Err(ModelError::ZeroLength { elem: i });
            }
            let s = &el.section;
            for (what, value) in [
                ("E", el.e),
                ("G", el.g),
                ("A", s.a),
                ("Iy", s.iy),
                ("Iz", s.iz),
                ("J", s.j),
                ("cracked", el.cracked),
            ] {
                if value.is_nan() || value <= 0.0 {
                    return Err(ModelError::NonPositive { elem: i, what, value });
                }
            }
        }
        for &n in self.fixed.iter().chain(self.restraints.iter().map(|r| &r.node)) {
            if n >= nn {
                return Err(ModelError::SupportNode { node: n });
            }
        }
        for sp in &self.springs {
            if sp.node >= nn {
                return Err(ModelError::SpringNode { node: sp.node });
            }
            for d in 0..6 {
                if !sp.k[d].is_finite() || sp.k[d] < 0.0 {
                    return Err(ModelError::SpringValue {
                        node: sp.node,
                        dof: ["ux", "uy", "uz", "rx", "ry", "rz"][d],
                        value: sp.k[d],
                    });
                }
            }
        }
        let mask = self.restraint_mask();
        let mut owner: Vec<Option<usize>> = vec![None; nn];
        for (k, d) in self.diaphragms.iter().enumerate() {
            for &n in &d.nodes {
                if n >= nn {
                    return Err(ModelError::DiaphragmNode { name: d.name.clone(), node: n });
                }
                if let Some(first) = owner[n] {
                    if first != k {
                        return Err(ModelError::TwoDiaphragms {
                            node: n,
                            first: self.diaphragms[first].name.clone(),
                            second: d.name.clone(),
                        });
                    }
                }
                owner[n] = Some(k);
                let m = mask[n];
                let fully_held = m.iter().all(|&h| h);
                if !fully_held && (m[0] || m[1] || m[5]) {
                    return Err(ModelError::RestrainedSlave { node: n, name: d.name.clone() });
                }
            }
        }
        let mut names = std::collections::HashSet::new();
        for c in &self.cases {
            if !names.insert(c.name.as_str()) {
                return Err(ModelError::DuplicateCase(c.name.clone()));
            }
            self.validate_case(c)?;
        }
        Ok(())
    }

    /// Checks that a load case refers to existing nodes, members and diaphragms, and that
    /// every member load lies on its member.
    pub fn validate_case(&self, c: &LoadCase) -> Result<(), ModelError> {
        for l in &c.nodal {
            if l.node >= self.nodes.len() {
                return Err(ModelError::CaseNode { case: c.name.clone(), node: l.node });
            }
        }
        for l in c.dist.iter().chain(c.torque.iter()) {
            if l.elem >= self.elements.len() {
                return Err(ModelError::CaseElement { case: c.name.clone(), elem: l.elem });
            }
            let length = self.length(l.elem);
            let tol = 1e-6 * length.max(1.0);
            if l.a < -tol || l.b > length + tol || l.b < l.a {
                return Err(ModelError::LoadOutside {
                    case: c.name.clone(),
                    elem: l.elem,
                    a: l.a,
                    b: l.b,
                    length,
                });
            }
        }
        for l in &c.master {
            if l.diaphragm >= self.diaphragms.len() {
                return Err(ModelError::CaseDiaphragm { case: c.name.clone(), diaphragm: l.diaphragm });
            }
        }
        Ok(())
    }

    pub fn from_json_str(s: &str) -> Result<Model, ModelError> {
        let m: Model = serde_json::from_str(s)?;
        m.validate()?;
        Ok(m)
    }

    pub fn from_path(path: impl AsRef<Path>) -> Result<Model, ModelError> {
        Model::from_json_str(&std::fs::read_to_string(path)?)
    }

    pub fn to_json(&self) -> Result<String, ModelError> {
        Ok(serde_json::to_string(self)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cantilever() -> Model {
        let mut m = Model::new();
        let a = m.node(0.0, 0.0, 0.0);
        let b = m.node(0.0, 0.0, 3.0);
        m.fix(a);
        m.add(Element::new(a, b, 25e6, 25e6 / 2.4, Section::rect(0.3, 0.5), MemberKind::Column));
        let mut c = LoadCase::new("P", false);
        c.add_nodal(b, [10.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
        m.cases.push(c);
        m
    }

    #[test]
    fn rect_section_matches_python() {
        let s = Section::rect(0.3, 0.5);
        assert!((s.a - 0.15).abs() < 1e-15);
        assert!((s.iy - 0.3 * 0.125 / 12.0).abs() < 1e-15);
        assert!((s.iz - 0.5 * 0.027 / 12.0).abs() < 1e-15);
        // beta = 1/3 - 0.21 (0.6)(1 - 0.6^4 / 12) for a 0.5 x 0.3 rectangle
        let beta = 1.0 / 3.0 - 0.21 * 0.6 * (1.0 - 0.6f64.powi(4) / 12.0);
        assert!((s.j - beta * 0.5 * 0.027).abs() < 1e-15);
    }

    #[test]
    fn json_round_trip() {
        let m = cantilever();
        let back = Model::from_json_str(&m.to_json().unwrap()).unwrap();
        assert_eq!(m, back);
    }

    #[test]
    fn reads_python_style_element_fields() {
        let src = r#"{"schema":"plan2struct/frame@1","nodes":[[0,0,0],[4,0,0]],"fixed":[0],
            "elements":[{"n1":0,"n2":1,"E":2e8,"G":8e7,"A":0.01,"Iy":1e-4,"Iz":2e-4,"J":1e-5,"kind":"beam","cracked":0.35}]}"#;
        let m = Model::from_json_str(src).unwrap();
        assert_eq!(m.elements[0].section.iz, 2e-4);
        assert_eq!(m.elements[0].cracked, 0.35);
    }

    #[test]
    fn rejects_bad_references_and_loads() {
        let mut m = cantilever();
        m.cases[0].add_dist(0, 0.0, 4.0, -1.0, -1.0);
        assert!(matches!(m.validate(), Err(ModelError::LoadOutside { .. })));
        let mut m = cantilever();
        m.elements[0].n2 = 9;
        assert!(matches!(m.validate(), Err(ModelError::ElementNode { .. })));
        let mut m = cantilever();
        m.elements[0].section.a = 0.0;
        assert!(matches!(m.validate(), Err(ModelError::NonPositive { what: "A", .. })));
    }

    #[test]
    fn partially_held_diaphragm_node_is_rejected() {
        let mut m = cantilever();
        m.restrain(1, [true, false, false, false, false, false]);
        m.diaphragms.push(Diaphragm {
            name: "L1".into(),
            z: 3.0,
            nodes: vec![1],
            master: [0.0, 0.0],
            mass: 1.0,
            inertia: 1.0,
        });
        assert!(matches!(m.validate(), Err(ModelError::RestrainedSlave { .. })));
    }
}
