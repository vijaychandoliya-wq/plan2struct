//! Python bindings for the analysis kernel: `import p2s_core`.
//!
//! The boundary is the `plan2struct/frame@1` JSON schema, the same file format `p2s-core`
//! reads, so one validated code path serves the CLI and Python. Large arrays come back as
//! little-endian float64 `bytes`; read them with `numpy.frombuffer(b, "<f8")`.
//!
//! `p2s_core.is456` holds the IS 456 section kernels the engine's design code calls in its
//! inner loops (beam moment capacity, column interaction curves and biaxial checks).
//!
//! `Recovery` keeps a parsed model and its element stiffness between calls, for callers that
//! recover member forces from many displacement vectors (the engine's `analysis.run`).
//!
//! Errors map to Python exceptions:
//! * a zero-length member raises `ZeroDivisionError`, as the Python solver does;
//! * any other invalid model raises `p2s_core.ModelError` (a `ValueError`);
//! * an unstable or unsupported structure raises `p2s_core.UnstableError` (a `RuntimeError`).

use p2s_analysis::{Analysis, AnalysisError, Recovery};
use p2s_codes::is456;
use p2s_model::{LoadCase, Model};
use p2s_solve::SolveError;
use pyo3::create_exception;
use pyo3::exceptions::{PyRuntimeError, PyValueError, PyZeroDivisionError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

create_exception!(p2s_core, ModelError, PyValueError, "The analysis model is invalid.");
create_exception!(p2s_core, UnstableError, PyRuntimeError, "The structure is unstable or not supported.");

fn model_err(e: p2s_model::ModelError) -> PyErr {
    match e {
        p2s_model::ModelError::ZeroLength { elem } => {
            PyZeroDivisionError::new_err(format!("element {elem} has zero length"))
        }
        other => ModelError::new_err(other.to_string()),
    }
}

fn analysis_err(e: AnalysisError) -> PyErr {
    match e {
        AnalysisError::Model(m) => model_err(m),
        AnalysisError::Release { .. }
        | AnalysisError::NoStiffness(_)
        | AnalysisError::Solve(SolveError::NotPositiveDefinite) => UnstableError::new_err(e.to_string()),
        AnalysisError::NoDiaphragm | AnalysisError::Solve(SolveError::Mass { .. }) => {
            ModelError::new_err(e.to_string())
        }
        other => PyRuntimeError::new_err(other.to_string()),
    }
}

fn f64_bytes<'py>(py: Python<'py>, v: &[f64]) -> PyResult<Bound<'py, PyBytes>> {
    PyBytes::new_with(py, v.len() * 8, |buf| {
        for (chunk, x) in buf.chunks_exact_mut(8).zip(v) {
            chunk.copy_from_slice(&x.to_le_bytes());
        }
        Ok(())
    })
}

/// Solves every load case in a frame@1 model.
///
/// Returns a list of (case name, displacements) in case order. Displacements are the full
/// nodal vector (ux, uy, uz, rx, ry, rz per node) as float64 bytes. Cases are grouped by
/// their `lateral` flag and each stiffness set is factorised once.
#[pyfunction]
fn solve<'py>(py: Python<'py>, model_json: &str) -> PyResult<Vec<(String, Bound<'py, PyBytes>)>> {
    let model = py.detach(|| Model::from_json_str(model_json)).map_err(model_err)?;
    let results = py.detach(|| Analysis::new(&model).and_then(|an| an.solve_all())).map_err(analysis_err)?;
    results
        .into_iter()
        .map(|r| {
            let flat: Vec<f64> = r.displacements.iter().flatten().copied().collect();
            Ok((r.name, f64_bytes(py, &flat)?))
        })
        .collect()
}

/// Modal analysis of the diaphragm masters, cracked stiffness, massless DOFs condensed.
///
/// Returns a dict with float64 bytes `omega` (n), `phi` (n_master x n, row-major, mass
/// normalised, one column per mode), `mass` (n_master) and `condensation` (n_slave x
/// n_master, row-major, X = Kss^-1 Ksm), plus the integer shapes `n_master` and `n_slave`.
#[pyfunction]
fn modal<'py>(py: Python<'py>, model_json: &str) -> PyResult<Bound<'py, pyo3::types::PyDict>> {
    let model = py.detach(|| Model::from_json_str(model_json)).map_err(model_err)?;
    let res = py.detach(|| Analysis::new(&model).and_then(|an| an.modal())).map_err(analysis_err)?;
    let nm = res.mass.len();
    let nmode = res.omega.len();
    let phi: Vec<f64> = (0..nm).flat_map(|i| res.shapes.iter().map(move |s| s[i])).collect();
    let (ns, _, cond) = res.condensation();
    debug_assert_eq!(phi.len(), nm * nmode);
    let d = pyo3::types::PyDict::new(py);
    d.set_item("omega", f64_bytes(py, &res.omega)?)?;
    d.set_item("phi", f64_bytes(py, &phi)?)?;
    d.set_item("mass", f64_bytes(py, &res.mass)?)?;
    d.set_item("condensation", f64_bytes(py, &cond)?)?;
    d.set_item("n_master", nm)?;
    d.set_item("n_slave", ns)?;
    Ok(d)
}

fn bad_input(msg: String) -> PyErr {
    PyValueError::new_err(msg)
}

/// Member forces, reactions and drifts from displacement vectors, written into one flat
/// float64 vector at fixed offsets (the layout of `p2s.analysis.run`).
///
/// Built once per model: the model is parsed and validated, and both stiffness sets
/// (gross and cracked) are formed. Each `vector` call then does only the recovery.
///
/// Items, each with its offset into the output:
/// * `beams`: (element, offset, stations) writes My (sagging +), Vz and T at the stations,
///   3 x len(stations) values;
/// * `columns`: (element, offset) writes the 12 local end forces;
/// * `reactions`: (node, offset) writes the 6 global reactions of a supported node;
/// * `drift`: (element, offset) writes (ux, uy) at node 2 less (ux, uy) at node 1.
#[pyclass(name = "Recovery", module = "p2s_core", frozen)]
#[derive(Debug)]
struct PyRecovery {
    model: Model,
    rec: Recovery,
    beams: Vec<(usize, usize, Vec<f64>)>,
    columns: Vec<(usize, usize)>,
    reactions: Vec<(usize, usize)>,
    drift: Vec<(usize, usize)>,
    size: usize,
}

#[pymethods]
impl PyRecovery {
    #[new]
    #[pyo3(signature = (model_json, *, beams, columns, reactions, drift, size))]
    fn new(
        py: Python<'_>,
        model_json: &str,
        beams: Vec<(usize, usize, Vec<f64>)>,
        columns: Vec<(usize, usize)>,
        reactions: Vec<(usize, usize)>,
        drift: Vec<(usize, usize)>,
        size: usize,
    ) -> PyResult<Self> {
        let model = py.detach(|| Model::from_json_str(model_json)).map_err(model_err)?;
        let rec = py.detach(|| Recovery::new(&model)).map_err(analysis_err)?;
        let (ne, nn) = (model.elements.len(), model.nodes.len());
        let fits = |what: &str, at: usize, len: usize| {
            if at + len > size {
                Err(bad_input(format!("{what} at offset {at} needs {len} values; the vector has {size}")))
            } else {
                Ok(())
            }
        };
        let elem = |e: usize| if e < ne { Ok(()) } else { Err(bad_input(format!("no element {e}"))) };
        for (e, at, xs) in &beams {
            elem(*e)?;
            fits("beam", *at, 3 * xs.len())?;
        }
        for &(e, at) in &columns {
            elem(e)?;
            fits("column", at, 12)?;
        }
        for &(e, at) in &drift {
            elem(e)?;
            fits("drift", at, 2)?;
        }
        let held = model.restraint_mask();
        for &(n, at) in &reactions {
            if n >= nn || !held[n].iter().any(|&h| h) {
                return Err(bad_input(format!("node {n} is not a support")));
            }
            fits("reaction", at, 6)?;
        }
        Ok(PyRecovery { model, rec, beams, columns, reactions, drift, size })
    }

    /// The flat result vector for full nodal displacements `u` (float64 bytes, 6 per node).
    /// With `case_json` (one frame@1 load case) its member loads are taken off the end
    /// forces and its nodal loads off the reactions; without it, forces are k u alone.
    #[pyo3(signature = (u, case_json, lateral))]
    fn vector<'py>(
        &self,
        py: Python<'py>,
        u: &[u8],
        case_json: Option<&str>,
        lateral: bool,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let nn = self.model.nodes.len();
        if u.len() != 48 * nn {
            return Err(bad_input(format!(
                "u has {} bytes; expected {} (6 float64 per node)",
                u.len(),
                48 * nn
            )));
        }
        let case = match case_json {
            Some(text) => {
                let c: LoadCase =
                    serde_json::from_str(text).map_err(|e| ModelError::new_err(format!("load case: {e}")))?;
                self.model.validate_case(&c).map_err(model_err)?;
                Some(c)
            }
            None => None,
        };
        let out = py.detach(|| {
            let disp: Vec<[f64; 6]> = u
                .chunks_exact(48)
                .map(|node| {
                    std::array::from_fn(|d| f64::from_le_bytes(node[8 * d..8 * d + 8].try_into().unwrap()))
                })
                .collect();
            let case = case.as_ref();
            let f = self.rec.end_forces(&self.model, &disp, lateral, case);
            let mut out = vec![0.0; self.size];
            for (e, at, xs) in &self.beams {
                let st = self.rec.stations(case, &f[*e], *e, xs);
                let k = xs.len();
                out[*at..at + k].copy_from_slice(&st.my);
                out[at + k..at + 2 * k].copy_from_slice(&st.vz);
                out[at + 2 * k..at + 3 * k].copy_from_slice(&st.t);
            }
            for &(e, at) in &self.columns {
                out[at..at + 12].copy_from_slice(&f[e]);
            }
            if !self.reactions.is_empty() {
                let r = self.rec.reactions(&self.model, &f, case);
                for &(n, at) in &self.reactions {
                    out[at..at + 6].copy_from_slice(&r[&n]);
                }
            }
            for &(e, at) in &self.drift {
                let el = &self.model.elements[e];
                out[at] = disp[el.n2][0] - disp[el.n1][0];
                out[at + 1] = disp[el.n2][1] - disp[el.n1][1];
            }
            out
        });
        f64_bytes(py, &out)
    }

    /// Length of the result vector.
    #[getter]
    fn size(&self) -> usize {
        self.size
    }
}

/// Float64 values from little-endian bytes.
fn f64s(what: &str, b: &[u8]) -> PyResult<Vec<f64>> {
    if b.len() % 8 != 0 {
        return Err(bad_input(format!("{what}: {} bytes is not a whole number of float64", b.len())));
    }
    Ok(b.chunks_exact(8).map(|c| f64::from_le_bytes(c.try_into().unwrap())).collect())
}

fn curve(what: &str, p: &[u8], m: &[u8]) -> PyResult<is456::Curve> {
    let (p, m) = (f64s(what, p)?, f64s(what, m)?);
    if p.is_empty() || p.len() != m.len() {
        return Err(bad_input(format!("{what}: P and M need the same, non-zero length")));
    }
    Ok(is456::Curve { p, m })
}

/// IS 456 section kernels (N, mm, N/mm^2). They return the same numbers as the Python
/// functions in `p2s.codes.is456` and `p2s.design.columns` (bit for bit on Apple silicon,
/// to the last bit or so elsewhere).
mod py_is456 {
    use super::*;

    /// Moment of resistance by strain compatibility; `p2s.codes.is456.moment_capacity`.
    #[pyfunction]
    pub fn moment_capacity(ast: f64, asc: f64, fck: f64, fy: f64, b: f64, d: f64, dc: f64) -> f64 {
        is456::moment_capacity(ast, asc, fck, fy, b, d, dc)
    }

    /// P-M interaction curve; `p2s.codes.is456.interaction_curve`. Returns (P, M) as
    /// float64 bytes, P descending.
    #[pyfunction]
    #[pyo3(signature = (fck, fy, width, depth, bar_y, bar_a, n_strips = 60))]
    pub fn interaction_curve<'py>(
        py: Python<'py>,
        fck: f64,
        fy: f64,
        width: f64,
        depth: f64,
        bar_y: Vec<f64>,
        bar_a: Vec<f64>,
        n_strips: usize,
    ) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
        if bar_y.len() != bar_a.len() || n_strips == 0 || !(depth > 0.0 && width > 0.0) {
            return Err(bad_input(
                "interaction_curve: one area per bar, n_strips > 0, positive sizes".into(),
            ));
        }
        let c = py.detach(|| is456::interaction_curve(fck, fy, width, depth, &bar_y, &bar_a, n_strips));
        Ok((f64_bytes(py, &c.p)?, f64_bytes(py, &c.m)?))
    }

    /// The governing biaxial utilisation of a column (cl 39.6 with the cl 25.4 minimum
    /// eccentricity about each axis in turn). `points` are (Pu, Mux, Muy) rows as float64
    /// bytes; the curves are (P, M) bytes from `interaction_curve`. Returns (utilisation,
    /// index of the governing point or None).
    #[pyfunction]
    pub fn column_utilisation(
        points: &[u8],
        ex_min: f64,
        ey_min: f64,
        puz: f64,
        cx_p: &[u8],
        cx_m: &[u8],
        cy_p: &[u8],
        cy_m: &[u8],
    ) -> PyResult<(f64, Option<usize>)> {
        let flat = f64s("points", points)?;
        if flat.len() % 3 != 0 {
            return Err(bad_input("points: rows of (Pu, Mux, Muy) expected".into()));
        }
        let pts: Vec<[f64; 3]> = flat.chunks_exact(3).map(|r| [r[0], r[1], r[2]]).collect();
        let (cx, cy) = (curve("cx", cx_p, cx_m)?, curve("cy", cy_p, cy_m)?);
        Ok(is456::column_utilisation(&pts, ex_min, ey_min, puz, &cx, &cy))
    }

    /// The smallest uniaxial moment capacity over the axial loads `ps` (float64 bytes).
    #[pyfunction]
    pub fn min_moment_at(ps: &[u8], p: &[u8], m: &[u8]) -> PyResult<f64> {
        let c = curve("curve", p, m)?;
        let ps = f64s("ps", ps)?;
        if ps.is_empty() {
            return Err(bad_input("ps is empty".into()));
        }
        Ok(ps.iter().map(|&x| c.moment_at(x)).fold(f64::INFINITY, |a, b| if b < a { b } else { a }))
    }
}

/// Runs the closed-form verification suite. Returns (id, title, passed, largest error)
/// per problem.
#[pyfunction]
fn verify(py: Python<'_>) -> Vec<(String, String, bool, f64)> {
    py.detach(p2s_verify::run_all)
        .into_iter()
        .map(|o| (o.id.to_string(), o.title.to_string(), o.passed, o.max_error))
        .collect()
}

#[pymodule]
fn p2s_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add("SCHEMA", p2s_model::SCHEMA)?;
    m.add("ModelError", m.py().get_type::<ModelError>())?;
    m.add("UnstableError", m.py().get_type::<UnstableError>())?;
    m.add_function(wrap_pyfunction!(solve, m)?)?;
    m.add_function(wrap_pyfunction!(modal, m)?)?;
    m.add_function(wrap_pyfunction!(verify, m)?)?;
    m.add_class::<PyRecovery>()?;
    let codes = PyModule::new(m.py(), "is456")?;
    codes.add(
        "__doc__",
        "IS 456 section kernels (N, mm, N/mm^2); the same numbers as p2s.codes.is456 to rounding.",
    )?;
    codes.add_function(wrap_pyfunction!(py_is456::moment_capacity, &codes)?)?;
    codes.add_function(wrap_pyfunction!(py_is456::interaction_curve, &codes)?)?;
    codes.add_function(wrap_pyfunction!(py_is456::column_utilisation, &codes)?)?;
    codes.add_function(wrap_pyfunction!(py_is456::min_moment_at, &codes)?)?;
    m.add_submodule(&codes)?;
    Ok(())
}
