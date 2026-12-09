//! `p2s-core`: command line for the Rust analysis kernel.
//!
//! ```text
//! p2s-core run <model.json> [-o results.json]      analyse every case, plus modes if the model has diaphragms
//! p2s-core verify [--report report.md]            run the closed-form verification suite
//! p2s-core bench <model.json> [--repeat N]         time assembly, factorisation, solves and modes
//! p2s-core gen-building <bx> <by> <storeys> -o f   write a regular test building
//! ```

use std::process::ExitCode;
use std::time::Instant;

use p2s_analysis::{Analysis, CaseResult, ModalResult};
use p2s_model::{Diaphragm, Element, LoadCase, MemberKind, Model, Section};
use p2s_units::G_ACC;
use serde::Serialize;

const USAGE: &str = "usage:
  p2s-core run <model.json> [-o results.json]
  p2s-core verify [--report report.md]
  p2s-core bench <model.json> [--repeat N]
  p2s-core gen-building <bays_x> <bays_y> <storeys> -o <model.json>";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.first().map(String::as_str) {
        Some("run") => cmd_run(&args[1..]),
        Some("verify") => cmd_verify(&args[1..]),
        Some("bench") => cmd_bench(&args[1..]),
        Some("gen-building") => cmd_gen(&args[1..]),
        _ => Err(USAGE.to_string()),
    };
    match result {
        Ok(code) => code,
        Err(msg) => {
            eprintln!("{msg}");
            ExitCode::from(2)
        }
    }
}

/// Value of `--flag value` or `-f value`.
fn option<'a>(args: &'a [String], names: &[&str]) -> Option<&'a str> {
    args.windows(2).find(|w| names.contains(&w[0].as_str())).map(|w| w[1].as_str())
}

fn positional(args: &[String]) -> Vec<&str> {
    let mut out = Vec::new();
    let mut skip = false;
    for a in args {
        if skip {
            skip = false;
        } else if a.starts_with('-') {
            skip = true;
        } else {
            out.push(a.as_str());
        }
    }
    out
}

fn load(path: &str) -> Result<Model, String> {
    Model::from_path(path).map_err(|e| format!("{path}: {e}"))
}

#[derive(Serialize)]
struct Timing {
    read_ms: f64,
    static_ms: f64,
    modal_ms: f64,
}

#[derive(Serialize)]
struct Results<'a> {
    schema: &'static str,
    engine: String,
    nodes: usize,
    elements: usize,
    reduced_dofs: usize,
    cases: &'a [CaseResult],
    modal: Option<&'a ModalResult>,
    timing: Timing,
}

fn ms(t: Instant) -> f64 {
    t.elapsed().as_secs_f64() * 1e3
}

fn has_mass(m: &Model) -> bool {
    !m.diaphragms.is_empty() && m.diaphragms.iter().all(|d| d.mass > 0.0 && d.inertia > 0.0)
}

fn cmd_run(args: &[String]) -> Result<ExitCode, String> {
    let path = *positional(args).first().ok_or(USAGE)?;
    let t0 = Instant::now();
    let model = load(path)?;
    let read_ms = ms(t0);
    let an = Analysis::new(&model).map_err(|e| e.to_string())?;
    let t1 = Instant::now();
    let cases = an.solve_all().map_err(|e| e.to_string())?;
    let static_ms = ms(t1);
    let t2 = Instant::now();
    let modal = if has_mass(&model) { Some(an.modal().map_err(|e| e.to_string())?) } else { None };
    let modal_ms = ms(t2);
    let out = Results {
        schema: "plan2struct/frame-results@1",
        engine: format!("p2s-core {}", env!("CARGO_PKG_VERSION")),
        nodes: model.nodes.len(),
        elements: model.elements.len(),
        reduced_dofs: an.dof_map().n_reduced,
        cases: &cases,
        modal: modal.as_ref(),
        timing: Timing { read_ms, static_ms, modal_ms },
    };
    let json = serde_json::to_string(&out).map_err(|e| e.to_string())?;
    match option(args, &["-o", "--out"]) {
        Some(p) => std::fs::write(p, json).map_err(|e| format!("{p}: {e}"))?,
        None => println!("{json}"),
    }
    eprintln!(
        "{} nodes, {} elements, {} DOFs, {} cases: static {:.1} ms, modal {:.1} ms",
        out.nodes,
        out.elements,
        out.reduced_dofs,
        cases.len(),
        static_ms,
        modal_ms
    );
    Ok(ExitCode::SUCCESS)
}

fn cmd_verify(args: &[String]) -> Result<ExitCode, String> {
    let outcomes = p2s_verify::run_all();
    let mut md = String::from("# Verification report\n\n");
    md.push_str(&format!(
        "Engine p2s-core {}. Pass mark: every check within {:.1} %.\n\n",
        env!("CARGO_PKG_VERSION"),
        p2s_verify::TOLERANCE * 100.0
    ));
    md.push_str(
        "| ID | Problem | Reference | Checks | Largest error | Result |\n|---|---|---|---|---|---|\n",
    );
    let mut all = true;
    for o in &outcomes {
        all &= o.passed;
        println!(
            "{:4} {:48} {:2} checks  max error {:9.2e}  {}",
            o.id,
            o.title,
            o.checks.len(),
            o.max_error,
            if o.passed { "pass" } else { "FAIL" }
        );
        md.push_str(&format!(
            "| {} | {} | {} | {} | {:.1e} | {} |\n",
            o.id,
            o.title,
            o.reference,
            o.checks.len(),
            o.max_error,
            if o.passed { "pass" } else { "**fail**" }
        ));
    }
    md.push_str("\n## Checks\n\n| ID | Quantity | Expected | Computed | Error |\n|---|---|---|---|---|\n");
    for o in &outcomes {
        for c in &o.checks {
            md.push_str(&format!(
                "| {} | {} | {:.6e} | {:.6e} | {:.1e} |\n",
                o.id,
                c.quantity,
                c.expected,
                c.computed,
                c.error()
            ));
        }
    }
    let passed = outcomes.iter().filter(|o| o.passed).count();
    println!("{passed} of {} problems pass", outcomes.len());
    if let Some(p) = option(args, &["--report"]) {
        std::fs::write(p, md).map_err(|e| format!("{p}: {e}"))?;
    }
    Ok(if all { ExitCode::SUCCESS } else { ExitCode::FAILURE })
}

fn cmd_bench(args: &[String]) -> Result<ExitCode, String> {
    let path = *positional(args).first().ok_or(USAGE)?;
    let repeat: usize =
        option(args, &["--repeat", "-n"]).map_or(Ok(3), str::parse).map_err(|e| format!("{e}"))?;
    let model = load(path)?;
    let an = Analysis::new(&model).map_err(|e| e.to_string())?;
    let mut best = [f64::MAX; 4];
    for _ in 0..repeat.max(1) {
        let t = Instant::now();
        let (trip, _) = an.assemble(false).map_err(|e| e.to_string())?;
        let assemble = ms(t);
        drop(trip);
        let t = Instant::now();
        let cases = an.solve_all().map_err(|e| e.to_string())?;
        let static_all = ms(t);
        let t = Instant::now();
        if has_mass(&model) {
            an.modal().map_err(|e| e.to_string())?;
        }
        let modal = ms(t);
        let total = static_all + modal;
        for (b, v) in best.iter_mut().zip([assemble, static_all, modal, total]) {
            *b = b.min(v);
        }
        std::hint::black_box(cases);
    }
    println!(
        "{{\"nodes\":{},\"elements\":{},\"dofs\":{},\"cases\":{},\"assemble_ms\":{:.3},\"static_ms\":{:.3},\"modal_ms\":{:.3},\"total_ms\":{:.3}}}",
        model.nodes.len(),
        model.elements.len(),
        an.dof_map().n_reduced,
        model.cases.len(),
        best[0],
        best[1],
        best[2],
        best[3]
    );
    Ok(ExitCode::SUCCESS)
}

/// A regular reinforced concrete frame: 5 m bays in X, 4 m in Y, 3 m storeys.
fn building(bx: usize, by: usize, storeys: usize) -> Model {
    let (sx, sy, h) = (5.0, 4.0, 3.0);
    let e = 5000.0 * 25f64.sqrt() * 1e3; // IS 456 cl 6.2.3.1, M25, kN/m2
    let g = e / 2.4;
    let col = Section::rect(0.4, 0.4);
    let beam = Section::rect(0.3, 0.5);
    let mut m = Model::new();
    let id = |i: usize, j: usize, k: usize| (k * (by + 1) + j) * (bx + 1) + i;
    for k in 0..=storeys {
        for j in 0..=by {
            for i in 0..=bx {
                let n = m.node(i as f64 * sx, j as f64 * sy, k as f64 * h);
                if k == 0 {
                    m.fix(n);
                }
            }
        }
    }
    let (lx, ly) = (bx as f64 * sx, by as f64 * sy);
    let mass = lx * ly * 12.0 / G_ACC;
    let mut dl = LoadCase::new("DL", false);
    let mut ll = LoadCase::new("LL", false);
    for k in 1..=storeys {
        for j in 0..=by {
            for i in 0..=bx {
                m.add(
                    Element::new(id(i, j, k - 1), id(i, j, k), e, g, col, MemberKind::Column)
                        .with_cracked(0.7),
                );
            }
        }
        for j in 0..=by {
            for i in 0..bx {
                let el = m.add(
                    Element::new(id(i, j, k), id(i + 1, j, k), e, g, beam, MemberKind::Beam)
                        .with_cracked(0.35),
                );
                dl.add_dist(el, 0.0, sx, -20.0, -20.0);
                ll.add_dist(el, 0.0, sx, -8.0, -8.0);
            }
        }
        for i in 0..=bx {
            for j in 0..by {
                let el = m.add(
                    Element::new(id(i, j, k), id(i, j + 1, k), e, g, beam, MemberKind::Beam)
                        .with_cracked(0.35),
                );
                dl.add_dist(el, 0.0, sy, -15.0, -15.0);
                ll.add_dist(el, 0.0, sy, -6.0, -6.0);
            }
        }
        m.diaphragms.push(Diaphragm {
            name: format!("L{k}"),
            z: k as f64 * h,
            nodes: (0..=by).flat_map(|j| (0..=bx).map(move |i| id(i, j, k))).collect(),
            master: [lx / 2.0, ly / 2.0],
            mass,
            inertia: mass * (lx * lx + ly * ly) / 12.0,
        });
    }
    // inverted-triangle lateral loads, 5 % of the seismic weight in total
    let wsum: f64 = (1..=storeys).map(|k| k as f64).sum();
    let vb = 0.05 * mass * G_ACC * storeys as f64;
    let mut ex = LoadCase::new("EQX", true);
    let mut ey = LoadCase::new("EQY", true);
    for k in 1..=storeys {
        let q = vb * k as f64 / wsum;
        ex.add_master(k - 1, [q, 0.0, 0.05 * ly * q]);
        ey.add_master(k - 1, [0.0, q, 0.05 * lx * q]);
    }
    m.cases.extend([dl, ll, ex, ey]);
    m
}

fn cmd_gen(args: &[String]) -> Result<ExitCode, String> {
    let pos = positional(args);
    if pos.len() < 3 {
        return Err(USAGE.to_string());
    }
    let n: Vec<usize> =
        pos[..3].iter().map(|s| s.parse::<usize>()).collect::<Result<_, _>>().map_err(|e| e.to_string())?;
    let out = option(args, &["-o", "--out"]).ok_or(USAGE)?;
    let m = building(n[0], n[1], n[2]);
    m.validate().map_err(|e| e.to_string())?;
    std::fs::write(out, m.to_json().map_err(|e| e.to_string())?).map_err(|e| format!("{out}: {e}"))?;
    eprintln!("{}: {} nodes, {} elements, {} storeys", out, m.nodes.len(), m.elements.len(), n[2]);
    Ok(ExitCode::SUCCESS)
}
