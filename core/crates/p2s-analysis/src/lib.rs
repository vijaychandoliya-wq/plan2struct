//! Linear static and modal analysis of 3D frames with rigid floor diaphragms.
//!
//! The method is the Python engine's (`frame3d.Frame`): reduced DOFs are the diaphragm
//! masters (ux, uy, rz per diaphragm) first, then every free node DOF in node order. Each
//! full DOF is a combination of at most two reduced DOFs, so the stiffness is assembled
//! straight into the reduced space with no constraint matrix product.

use std::collections::BTreeMap;

use faer::Mat;
use p2s_fem::{self as fem, Mat12, Piece, Release, ReleaseError, Rot, Stations, Vec12};
use p2s_geom::member_axes;
use p2s_model::{LoadCase, Model, ModelError};
use p2s_solve::{LowerTriplets, SolveError, SpdSolver, eigen_diag_mass};
use serde::Serialize;

#[derive(Debug, thiserror::Error)]
pub enum AnalysisError {
    #[error(transparent)]
    Model(#[from] ModelError),
    #[error("element {elem}: {source}")]
    Release { elem: usize, source: ReleaseError },
    #[error("nothing resists {0}: add a support or a member, or remove an end release")]
    NoStiffness(String),
    #[error(transparent)]
    Solve(#[from] SolveError),
    #[error("modal analysis needs at least one diaphragm with mass")]
    NoDiaphragm,
    #[error("no load case is named {0}")]
    UnknownCase(String),
}

/// What a reduced DOF is, for messages.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReducedDof {
    /// Diaphragm master: component 0 = ux, 1 = uy, 2 = rz.
    Master {
        diaphragm: usize,
        component: usize,
    },
    Node {
        node: usize,
        dof: usize,
    },
}

const DOF_NAMES: [&str; 6] = ["ux", "uy", "uz", "rx", "ry", "rz"];

/// Up to two (reduced index, coefficient) pairs that make up one full DOF.
type Links = [Option<(usize, f64)>; 2];

/// Map from full node DOFs to reduced DOFs.
#[derive(Clone, Debug)]
pub struct DofMap {
    pub n_master: usize,
    pub n_reduced: usize,
    /// Per full DOF (6 per node): up to two (reduced index, coefficient) pairs.
    links: Vec<Links>,
    reduced: Vec<ReducedDof>,
}

impl DofMap {
    fn new(model: &Model, held: &[[bool; 6]]) -> DofMap {
        let mut slave: Vec<Option<usize>> = vec![None; model.nodes.len()];
        for (k, d) in model.diaphragms.iter().enumerate() {
            for &n in &d.nodes {
                slave[n] = Some(k);
            }
        }
        let n_master = 3 * model.diaphragms.len();
        let mut reduced: Vec<ReducedDof> =
            (0..n_master).map(|i| ReducedDof::Master { diaphragm: i / 3, component: i % 3 }).collect();
        let mut links = vec![[None, None]; 6 * model.nodes.len()];
        for (n, &[x, y, _]) in model.nodes.iter().enumerate() {
            if held[n].iter().all(|&h| h) {
                continue;
            }
            for dof in 0..6 {
                let r = 6 * n + dof;
                if held[n][dof] {
                    continue;
                }
                match (slave[n], dof) {
                    (Some(k), 0 | 1 | 5) => {
                        let [xm, ym] = model.diaphragms[k].master;
                        links[r] = match dof {
                            0 => [Some((3 * k, 1.0)), Some((3 * k + 2, -(y - ym)))],
                            1 => [Some((3 * k + 1, 1.0)), Some((3 * k + 2, x - xm))],
                            _ => [Some((3 * k + 2, 1.0)), None],
                        };
                    }
                    _ => {
                        links[r] = [Some((reduced.len(), 1.0)), None];
                        reduced.push(ReducedDof::Node { node: n, dof });
                    }
                }
            }
        }
        DofMap { n_master, n_reduced: reduced.len(), links, reduced }
    }

    /// Reduced DOFs that full DOF `r` depends on.
    #[inline]
    pub fn links(&self, r: usize) -> impl Iterator<Item = (usize, f64)> + '_ {
        self.links[r].iter().flatten().copied()
    }

    pub fn describe(&self, i: usize, model: &Model) -> String {
        match self.reduced[i] {
            ReducedDof::Master { diaphragm, component } => {
                format!("diaphragm {} ({})", model.diaphragms[diaphragm].name, ["ux", "uy", "rz"][component])
            }
            ReducedDof::Node { node, dof } => format!("node {node} ({})", DOF_NAMES[dof]),
        }
    }

    /// Full nodal displacements from reduced ones.
    pub fn expand(&self, q: &[f64], n_nodes: usize) -> Vec<[f64; 6]> {
        (0..n_nodes)
            .map(|n| std::array::from_fn(|d| self.links(6 * n + d).map(|(i, c)| c * q[i]).sum()))
            .collect()
    }
}

/// Local stiffness of one element for one stiffness set, with releases condensed out.
#[derive(Clone, Debug)]
pub struct ElementStiffness {
    pub k: Mat12,
    release: Option<Release>,
}

/// Results of one static load case.
#[derive(Clone, Debug, Serialize)]
pub struct CaseResult {
    pub name: String,
    pub lateral: bool,
    /// Global displacements per node (ux, uy, uz, rx, ry, rz).
    pub displacements: Vec<[f64; 6]>,
    /// Local end forces per element (forces the nodes exert on the element).
    pub end_forces: Vec<Vec12>,
    /// Global reactions at supported nodes; components at free DOFs are zero.
    pub reactions: BTreeMap<usize, [f64; 6]>,
    /// Diaphragm master displacements (ux, uy, rz).
    pub masters: Vec<[f64; 3]>,
}

/// Modal analysis of the diaphragm masters with every massless DOF condensed out.
#[derive(Clone, Debug, Serialize)]
pub struct ModalResult {
    pub omega: Vec<f64>,
    pub period: Vec<f64>,
    /// Mass-normalised mode shapes over the master DOFs, one vector per mode.
    pub shapes: Vec<Vec<f64>>,
    /// Master masses (t for ux, uy; t m2 for rz).
    pub mass: Vec<f64>,
    /// Participation factors (X, Y, RZ) per mode.
    pub gamma: Vec<[f64; 3]>,
    /// Effective mass ratios (X, Y, RZ) per mode.
    pub mass_ratio: Vec<[f64; 3]>,
    #[serde(skip)]
    condensation: Mat<f64>,
}

impl ModalResult {
    /// The static condensation operator X = Kss^-1 Ksm (massless DOFs by master DOFs), row
    /// by row, with its shape. Massless reduced DOFs follow the masters in reduced order.
    pub fn condensation(&self) -> (usize, usize, Vec<f64>) {
        let x = &self.condensation;
        let (r, c) = (x.nrows(), x.ncols());
        (r, c, (0..r).flat_map(|i| (0..c).map(move |j| x[(i, j)])).collect())
    }
}

#[derive(Clone, Debug, Default)]
struct MemberLoads {
    dist: Vec<Piece>,
    torque: Vec<Piece>,
}

fn member_loads(case: &LoadCase) -> BTreeMap<usize, MemberLoads> {
    let mut out: BTreeMap<usize, MemberLoads> = BTreeMap::new();
    for l in &case.dist {
        out.entry(l.elem).or_default().dist.push(Piece { a: l.a, b: l.b, qa: l.qa, qb: l.qb });
    }
    for l in &case.torque {
        out.entry(l.elem).or_default().torque.push(Piece { a: l.a, b: l.b, qa: l.qa, qb: l.qb });
    }
    out
}

/// A validated model ready for analysis.
#[derive(Debug)]
pub struct Analysis<'m> {
    model: &'m Model,
    /// Held or sprung DOFs: those that carry a support force.
    reacting: Vec<[bool; 6]>,
    spring: Vec<[f64; 6]>,
    map: DofMap,
    rot: Vec<Rot>,
    len: Vec<f64>,
}

impl<'m> Analysis<'m> {
    pub fn new(model: &'m Model) -> Result<Self, AnalysisError> {
        model.validate()?;
        let held = model.restraint_mask();
        let reacting = model.reacting_mask();
        let spring = model.spring_stiffness();
        let map = DofMap::new(model, &held);
        let mut rot = Vec::with_capacity(model.elements.len());
        let mut len = Vec::with_capacity(model.elements.len());
        for (e, el) in model.elements.iter().enumerate() {
            let (p1, p2) = (model.position(el.n1), model.position(el.n2));
            let axes = member_axes(p1, p2).ok_or(AnalysisError::Model(ModelError::ZeroLength { elem: e }))?;
            rot.push(fem::rotation(&axes));
            len.push((p2 - p1).norm());
        }
        Ok(Analysis { model, reacting, spring, map, rot, len })
    }

    pub fn model(&self) -> &Model {
        self.model
    }

    pub fn dof_map(&self) -> &DofMap {
        &self.map
    }

    /// Local stiffness of element `e`; `lateral` applies the cracked-section factor.
    pub fn element_stiffness(&self, e: usize, lateral: bool) -> Result<ElementStiffness, AnalysisError> {
        let el = &self.model.elements[e];
        let f = if lateral { el.cracked } else { 1.0 };
        let s = &el.section;
        let k = fem::k_local(&fem::FrameProps {
            e: el.e,
            g: el.g,
            a: s.a,
            iy: s.iy * f,
            iz: s.iz * f,
            j: s.j,
            l: self.len[e],
        });
        match el.releases.filter(|r| r.any()) {
            None => Ok(ElementStiffness { k, release: None }),
            Some(r) => {
                let (kc, rel) = Release::condense(&k, &r.mask())
                    .map_err(|source| AnalysisError::Release { elem: e, source })?;
                Ok(ElementStiffness { k: kc, release: Some(rel) })
            }
        }
    }

    fn element_dofs(&self, e: usize) -> [usize; 12] {
        let el = &self.model.elements[e];
        std::array::from_fn(|i| if i < 6 { 6 * el.n1 + i } else { 6 * el.n2 + i - 6 })
    }

    /// Assembles the reduced stiffness (lower triangle) for one stiffness set.
    pub fn assemble(&self, lateral: bool) -> Result<(LowerTriplets, Vec<ElementStiffness>), AnalysisError> {
        let ne = self.model.elements.len();
        let mut t = LowerTriplets::with_capacity(self.map.n_reduced, 90 * ne);
        let mut elems = Vec::with_capacity(ne);
        for e in 0..ne {
            let es = self.element_stiffness(e, lateral)?;
            let kg = fem::k_global(&self.rot[e], &es.k);
            let dofs = self.element_dofs(e);
            for a in 0..12 {
                for (ra, ca) in self.map.links(dofs[a]) {
                    for b in 0..12 {
                        let v = kg[a][b];
                        if v == 0.0 {
                            continue;
                        }
                        for (rb, cb) in self.map.links(dofs[b]) {
                            t.add(ra, rb, ca * cb * v);
                        }
                    }
                }
            }
            elems.push(es);
        }
        for (n, row) in self.spring.iter().enumerate() {
            for d in 0..6 {
                let k = row[d];
                if k == 0.0 {
                    continue;
                }
                for (ra, ca) in self.map.links(6 * n + d) {
                    for (rb, cb) in self.map.links(6 * n + d) {
                        t.add(ra, rb, ca * cb * k);
                    }
                }
            }
        }
        let diag = t.diagonal();
        let top = diag.iter().fold(0.0f64, |m, v| m.max(v.abs()));
        if let Some(i) = diag.iter().position(|&d| d <= 1e-12 * top) {
            return Err(AnalysisError::NoStiffness(self.map.describe(i, self.model)));
        }
        Ok((t, elems))
    }

    /// Assembles and factorises one stiffness set.
    pub fn factor(&self, lateral: bool) -> Result<Factored<'_, 'm>, AnalysisError> {
        let (t, elems) = self.assemble(lateral)?;
        // a model with every DOF held has nothing to solve
        let solver = if t.dim() == 0 { None } else { Some(SpdSolver::factor(&t)?) };
        Ok(Factored { an: self, lateral, elems, solver })
    }

    /// Solves the given cases, factorising once per stiffness set.
    pub fn solve(&self, cases: &[&LoadCase]) -> Result<Vec<CaseResult>, AnalysisError> {
        let mut out: Vec<Option<CaseResult>> = vec![None; cases.len()];
        for lateral in [false, true] {
            let idx: Vec<usize> = (0..cases.len()).filter(|&i| cases[i].lateral == lateral).collect();
            if idx.is_empty() {
                continue;
            }
            let f = self.factor(lateral)?;
            for i in idx {
                out[i] = Some(f.solve(cases[i]));
            }
        }
        Ok(out.into_iter().flatten().collect())
    }

    /// Solves every case in the model.
    pub fn solve_all(&self) -> Result<Vec<CaseResult>, AnalysisError> {
        let cases: Vec<&LoadCase> = self.model.cases.iter().collect();
        self.solve(&cases)
    }

    /// Solves one case by name.
    pub fn solve_case(&self, name: &str) -> Result<CaseResult, AnalysisError> {
        let case = self.model.case(name).ok_or_else(|| AnalysisError::UnknownCase(name.to_string()))?;
        Ok(self.solve(&[case])?.remove(0))
    }

    /// Internal forces at stations `xs` (m from node 1) of element `e`.
    pub fn stations(&self, case: &LoadCase, res: &CaseResult, e: usize, xs: &[f64]) -> Stations {
        let loads = member_loads(case).remove(&e).unwrap_or_default();
        fem::stations(&res.end_forces[e], xs, &loads.dist, &loads.torque)
    }

    /// Modes of the diaphragm masters, with static condensation of every massless DOF,
    /// using the cracked (lateral) stiffness set.
    pub fn modal(&self) -> Result<ModalResult, AnalysisError> {
        let nd = self.model.diaphragms.len();
        if nd == 0 {
            return Err(AnalysisError::NoDiaphragm);
        }
        let (t, _) = self.assemble(true)?;
        let nm = self.map.n_master;
        let ns = self.map.n_reduced - nm;
        let mut kmm = vec![0.0; nm * nm];
        let mut kss = LowerTriplets::new(ns);
        let mut ksm = Vec::new();
        for (r, c, v) in t.entries() {
            if r < nm {
                kmm[r * nm + c] += v;
                if r != c {
                    kmm[c * nm + r] += v;
                }
            } else if c < nm {
                ksm.push((r - nm, c, v));
            } else {
                kss.add(r - nm, c - nm, v);
            }
        }
        let mut x = Mat::<f64>::zeros(ns, nm);
        if ns > 0 && nm > 0 {
            for &(s, m, v) in &ksm {
                x[(s, m)] += v;
            }
            SpdSolver::factor(&kss)?.solve_mat_in_place(&mut x);
        }
        let mut kc = kmm;
        for &(s, m, v) in &ksm {
            for j in 0..nm {
                kc[m * nm + j] -= v * x[(s, j)];
            }
        }
        let mut mass = vec![0.0; nm];
        for (k, d) in self.model.diaphragms.iter().enumerate() {
            mass[3 * k] = d.mass;
            mass[3 * k + 1] = d.mass;
            mass[3 * k + 2] = d.inertia;
        }
        let modes = eigen_diag_mass(&kc, &mass)?;
        let nmode = modes.w2.len();
        let omega: Vec<f64> = modes.w2.iter().map(|w| w.max(1e-12).sqrt()).collect();
        let shapes: Vec<Vec<f64>> =
            (0..nmode).map(|j| (0..nm).map(|i| modes.phi[(i, j)]).collect()).collect();
        let totals: [f64; 3] = std::array::from_fn(|c| (0..nd).map(|k| mass[3 * k + c]).sum());
        let gamma: Vec<[f64; 3]> = shapes
            .iter()
            .map(|phi| std::array::from_fn(|c| (0..nd).map(|k| mass[3 * k + c] * phi[3 * k + c]).sum()))
            .collect();
        let mass_ratio = gamma.iter().map(|g| std::array::from_fn(|c| g[c] * g[c] / totals[c])).collect();
        Ok(ModalResult {
            period: omega.iter().map(|w| 2.0 * std::f64::consts::PI / w).collect(),
            omega,
            shapes,
            mass,
            gamma,
            mass_ratio,
            condensation: x,
        })
    }

    /// Full nodal displacements from master displacements (massless DOFs condensed).
    pub fn expand(&self, modal: &ModalResult, q_master: &[f64]) -> Vec<[f64; 6]> {
        let nm = self.map.n_master;
        let x = &modal.condensation;
        let mut q = Vec::with_capacity(self.map.n_reduced);
        q.extend_from_slice(q_master);
        for s in 0..self.map.n_reduced - nm {
            q.push(-(0..nm).map(|j| x[(s, j)] * q_master[j]).sum::<f64>());
        }
        self.map.expand(&q, self.model.nodes.len())
    }
}

/// One factorised stiffness set, reused for every case that uses it.
#[derive(Debug)]
pub struct Factored<'a, 'm> {
    an: &'a Analysis<'m>,
    lateral: bool,
    elems: Vec<ElementStiffness>,
    solver: Option<SpdSolver>,
}

impl Factored<'_, '_> {
    pub fn solve(&self, case: &LoadCase) -> CaseResult {
        let an = self.an;
        let model = an.model;
        let nn = model.nodes.len();
        let eq = equivalents(&an.len, &self.elems, Some(case));
        let mut full = vec![0.0; 6 * nn];
        for l in &case.nodal {
            for d in 0..6 {
                full[6 * l.node + d] += l.f[d];
            }
        }
        for (&e, f) in &eq {
            let g = fem::to_global(&an.rot[e], f);
            for (i, &dof) in an.element_dofs(e).iter().enumerate() {
                full[dof] += g[i];
            }
        }
        let mut q = vec![0.0; an.map.n_reduced];
        for (r, &v) in full.iter().enumerate() {
            if v != 0.0 {
                for (i, c) in an.map.links(r) {
                    q[i] += c * v;
                }
            }
        }
        for l in &case.master {
            for c in 0..3 {
                q[3 * l.diaphragm + c] += l.f[c];
            }
        }
        if let Some(s) = &self.solver {
            s.solve_in_place(&mut q);
        }
        let displacements = an.map.expand(&q, nn);
        let end_forces = end_forces_of(model, &an.rot, &self.elems, &displacements, &eq);
        let reactions = reactions_of(model, &an.rot, &an.reacting, &end_forces, Some(case));
        let masters = (0..model.diaphragms.len()).map(|k| [q[3 * k], q[3 * k + 1], q[3 * k + 2]]).collect();
        CaseResult {
            name: case.name.clone(),
            lateral: self.lateral,
            displacements,
            end_forces,
            reactions,
            masters,
        }
    }
}

/// Local equivalent loads, condensed for end releases, of every loaded element.
fn equivalents(len: &[f64], elems: &[ElementStiffness], case: Option<&LoadCase>) -> BTreeMap<usize, Vec12> {
    let Some(case) = case else { return BTreeMap::new() };
    member_loads(case)
        .into_iter()
        .map(|(e, ml)| {
            let f = fem::equivalent_loads(len[e], &ml.dist, &ml.torque);
            let f = match &elems[e].release {
                Some(r) => r.condense_load(&f),
                None => f,
            };
            (e, f)
        })
        .collect()
}

fn end_forces_of(
    model: &Model,
    rot: &[Rot],
    elems: &[ElementStiffness],
    u: &[[f64; 6]],
    eq: &BTreeMap<usize, Vec12>,
) -> Vec<Vec12> {
    let zero = [0.0; 12];
    model
        .elements
        .iter()
        .enumerate()
        .map(|(e, el)| {
            let ug: Vec12 = std::array::from_fn(|i| if i < 6 { u[el.n1][i] } else { u[el.n2][i - 6] });
            let ul = fem::to_local(&rot[e], &ug);
            fem::end_forces(&elems[e].k, &ul, eq.get(&e).unwrap_or(&zero))
        })
        .collect()
}

fn reactions_of(
    model: &Model,
    rot: &[Rot],
    held: &[[bool; 6]],            // the DOFs that carry a support force: held or sprung
    end_forces: &[Vec12],
    case: Option<&LoadCase>,
) -> BTreeMap<usize, [f64; 6]> {
    let mut reactions: BTreeMap<usize, [f64; 6]> = BTreeMap::new();
    for (n, h) in held.iter().enumerate() {
        if h.iter().any(|&x| x) {
            reactions.insert(n, [0.0; 6]);
        }
    }
    for (e, el) in model.elements.iter().enumerate() {
        if !(reactions.contains_key(&el.n1) || reactions.contains_key(&el.n2)) {
            continue;
        }
        let g = fem::to_global(&rot[e], &end_forces[e]);
        for (n, off) in [(el.n1, 0), (el.n2, 6)] {
            if let Some(r) = reactions.get_mut(&n) {
                for d in 0..6 {
                    r[d] += g[off + d];
                }
            }
        }
    }
    if let Some(case) = case {
        for l in &case.nodal {
            if let Some(r) = reactions.get_mut(&l.node) {
                for d in 0..6 {
                    r[d] -= l.f[d];
                }
            }
        }
    }
    for (n, r) in reactions.iter_mut() {
        for d in 0..6 {
            if !held[*n][d] {
                r[d] = 0.0;
            }
        }
    }
    reactions
}

/// Member force recovery from known displacements.
///
/// The static solver recovers forces for every case it solves. Callers that build
/// displacements another way, such as combining modes for a response spectrum, use this
/// instead. Element stiffness for both sets is computed once.
#[derive(Clone, Debug)]
pub struct Recovery {
    rot: Vec<Rot>,
    len: Vec<f64>,
    reacting: Vec<[bool; 6]>,
    /// Gross and cracked stiffness sets.
    sets: [Vec<ElementStiffness>; 2],
}

impl Recovery {
    pub fn new(model: &Model) -> Result<Recovery, AnalysisError> {
        let an = Analysis::new(model)?;
        let set = |lateral| -> Result<Vec<ElementStiffness>, AnalysisError> {
            (0..model.elements.len()).map(|e| an.element_stiffness(e, lateral)).collect()
        };
        let sets = [set(false)?, set(true)?];
        Ok(Recovery { rot: an.rot, len: an.len, reacting: an.reacting, sets })
    }

    fn elems(&self, lateral: bool) -> &[ElementStiffness] {
        &self.sets[usize::from(lateral)]
    }

    /// Local end forces of every element (forces the nodes exert on the element). With a
    /// load case, its member loads are taken off, as `frame3d.Frame.end_forces` does.
    pub fn end_forces(
        &self,
        model: &Model,
        u: &[[f64; 6]],
        lateral: bool,
        case: Option<&LoadCase>,
    ) -> Vec<Vec12> {
        let elems = self.elems(lateral);
        let eq = equivalents(&self.len, elems, case);
        end_forces_of(model, &self.rot, elems, u, &eq)
    }

    /// Global reactions at supported nodes from the end forces, less the case's nodal loads
    /// at those nodes. Components at free DOFs are zero.
    pub fn reactions(
        &self,
        model: &Model,
        end_forces: &[Vec12],
        case: Option<&LoadCase>,
    ) -> BTreeMap<usize, [f64; 6]> {
        reactions_of(model, &self.rot, &self.reacting, end_forces, case)
    }

    /// Internal forces at stations `xs` (m from node 1) of element `e`.
    pub fn stations(&self, case: Option<&LoadCase>, end_forces: &Vec12, e: usize, xs: &[f64]) -> Stations {
        let loads = case.and_then(|c| member_loads(c).remove(&e)).unwrap_or_default();
        fem::stations(end_forces, xs, &loads.dist, &loads.torque)
    }
}
