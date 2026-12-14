# p2s core: Rust analysis kernel (suite Phase 0)

This is the start of the Rust core described in the suite plan ("IS-code structural suite in
Rust: solution architecture and roadmap"). Phase 0 replaces the Python engine's 3D frame
solver (`engine/p2s/analysis/frame3d.py`) with a Rust kernel that gives the same answers,
runs much faster, and is checked against textbook results on every build.

The Python engine is unchanged and still runs the product. The two engines meet at one JSON
file format, `plan2struct/frame@1`, so the same model can run through both.

## Layout

| Crate | What it holds |
|---|---|
| `p2s-units` | Unit conventions: kN and m in analysis, N and mm in design, and the conversions between them |
| `p2s-geom` | `Vec3` and member local axes (same convention as `frame3d.py`) |
| `p2s-model` | The analysis model and the `frame@1` JSON schema: nodes, supports, members, end releases, diaphragms, load cases, validation |
| `p2s-fem` | Frame element: stiffness, transformation, member loads (Gauss-Hermite), end releases by static condensation, internal forces at stations |
| `p2s-solve` | faer wrappers: sparse Cholesky with AMD ordering, and the generalised eigenproblem with a diagonal mass |
| `p2s-analysis` | Rigid diaphragm DOF map, assembly in reduced DOFs, linear static analysis, reactions, modal analysis with static condensation |
| `p2s-verify` | 25 closed-form verification problems |
| `p2s-cli` | The `p2s-core` binary: `run`, `verify`, `bench`, `gen-building` |
| `p2s-codes` | IS 456 section design: steel and concrete stress, beam moment capacity by strain compatibility, column P-M interaction curves and the biaxial check |
| `p2s-py` | The Python extension `p2s_core` (PyO3, built with maturin): `solve`, `modal`, `Recovery`, `is456`, `verify` |

`parity/` holds the Python side: the Python results runner
(`frame_json.py`; the JSON schema itself is `engine/p2s/analysis/frame_io.py`), the sample exporter, the engine comparison and the benchmark.
`reports/` holds the latest verification and benchmark reports.

## Using the Rust solver from the Python engine

`frame3d.Frame` has two solvers, `python` (NumPy and SciPy) and `rust` (the default when
the `p2s_core` extension is installed). On Rust, `solve()` and `modal()` run in the kernel, and so does
member force recovery in `analysis.run`: a `p2s_core.Recovery` is built once per analysis
(model parsed, element stiffness formed) and turns each displacement vector into the whole
result vector (beam stations, column end forces, reactions, drifts) in one call. The design
code also calls the IS 456 kernels in `p2s_core.is456` for its inner loops: beam moment
capacity (`design/beams.py`), and column interaction curves, biaxial checks and the
strong column / weak beam capacities (`design/columns.py`). The rest of the design code
stays in Python.

The IS 456 kernels follow the Python arithmetic operation by operation and reproduce
`numpy.interp` and numpy's pairwise summation. On Apple silicon (numpy 2.5) the results are
bit-identical to the Python functions; numpy's compiled `interp` there rounds its last step
as one fused multiply-add, and the port does the same. On x86-64 Linux (CI) the beam
capacities and the axial loads of the interaction curves are also bit-identical, but some
curve moments differ in the last bit or so, because numpy's build there sums them
differently. The tests check bit-identity on ARM and agreement to 1e-13 elsewhere, and check
that the whole pipeline gives the same designs on both solvers on every platform CI runs.

Pick one per run with the environment variable `P2S_SOLVER`, or per frame with
`Frame(solver="rust")`.

Build and install the extension into the project's virtual environment, from
`core/crates/p2s-py`:

```bash
VIRTUAL_ENV="$PWD/../../../.venv" ../../../.venv/bin/maturin develop --release
```

Then run the engine's tests (or the server) on Rust, from `engine/`:

```bash
P2S_SOLVER=rust ../.venv/bin/python -m pytest -q
```

The bridge passes the model as `frame@1` JSON (`p2s.analysis.frame_io`) and returns arrays
as float64 bytes, so there is one validated input path for the CLI and Python. Errors map to
Python exceptions: a zero-length member raises `ZeroDivisionError` as the Python solver does,
other invalid models raise `p2s_core.ModelError` (a `ValueError`), and unstable structures
raise `p2s_core.UnstableError` (a `RuntimeError`). The wheel uses the stable ABI, so one
build works on Python 3.9 and later.

## What the Rust kernel adds over `frame3d.py`

- Supports on individual DOFs (pins, rollers), not just fully fixed nodes.
- Member end releases (pins, torsion or shear releases), with a clear error when the
  releases make a mechanism.
- A named error for a DOF with no stiffness ("nothing resists node 12 (rz)") instead of a
  singular-matrix failure.
- Validation of every reference, size and load position before analysis.
- Local y of a nearly vertical member is made exactly orthogonal to local x. For exactly
  vertical members, the only kind the Python engine builds, the axes are identical.

## Commands

The toolchain is pinned in `rust-toolchain.toml` (stable, with clippy and rustfmt).

```bash
cargo test
```

```bash
cargo build --release
```

```bash
./target/release/p2s-core verify --report reports/verification.md
```

```bash
./target/release/p2s-core run parity/out/g4-from-dxf.json -o g4.results.json
```

```bash
./target/release/p2s-core gen-building 10 8 20 -o parity/out/b10x8x20.json
```

```bash
./target/release/p2s-core bench parity/out/b10x8x20.json --repeat 3
```

Parity and benchmark run from `parity/` with the project virtual environment:

```bash
cd parity && ../../.venv/bin/python export_sample.py ../../samples/g4-from-dxf out/g4-from-dxf.json
```

```bash
cd parity && ../../.venv/bin/python compare.py out/g4-from-dxf.json
```

```bash
cd parity && ../../.venv/bin/python bench.py --report ../reports/benchmark.md
```

`export_sample.py` builds the sample's analysis model exactly as the pipeline's first
iteration does, and records every load case the Python analysis solves (gravity, wind,
equivalent static seismic, accidental torsion) with its stiffness set.

## Results so far

**Verification.** 25 of 25 closed-form problems pass (`reports/verification.md`). Twenty-three are
exact to machine precision (1e-13 or better). The two that idealise a floor as a very stiff beam
(V16 portal sway and V19 two-storey shear building) are within 6e-6. The pass mark is 1e-3.
V23 to V25 are the elastic supports: a column on a vertical spring, a cantilever on a rotational
spring, and a free beam on uniform springs (`Model.springs`, a stiffness per DOF at a node; a
held DOF overrides its spring; phase G1).

**Parity with Python.** On the G+4 sample (180 nodes, 385 members, 5 diaphragms, 8 load
cases), displacements, end forces, reactions, periods and mass participation agree within
7e-13. A generated 20-storey building (5,540 members) agrees within 7e-12. The comparison
fails above 1e-8.

**Full pipeline on Rust.** The whole G+4 sample pipeline (4 sizing iterations) gives the
same beam, column, slab and footing designs, notes and sizing history on both solvers;
every result vector agrees within 7e-13. Best of three runs:

| | Python | Rust | Faster |
|---|---|---|---|
| Analysis (`analysis.run.analyse`, one iteration) | 0.87 s | 0.043 s | 20 times |
| Whole pipeline (4 iterations) | 8.5 s | 0.63 s | 13.5 times |

No single hotspot is left. The Rust calls take about a fifth of the pipeline; the rest is
Python bookkeeping spread over model building, envelopes, design loops and the JSON the
bridge sends. The joint lookup for strong column / weak beam (`JointBeams` in
`design/columns.py`) uses an index of beam ends instead of scanning every beam per joint,
with results identical to the scan (`tests/test_joint_beams.py`).

**Speed.** From 27 to 57 times faster than the Python engine for the same work
(`reports/benchmark.md`). A 30-storey, 17,850-member building takes 0.74 s against 26 s.

## Gate G0 status

| Criterion | Status |
|---|---|
| 20 closed-form problems within 0.1 % | Met: 25 problems, largest error 5.7e-6 |
| At least 5 times faster than SciPy | Met: 27 to 57 times |
| The Python engine's 86 tests pass on the Rust solver | Met: all 86, plus 13 new tests (99 in all), pass with `P2S_SOLVER=rust` |

## Not done yet in Phase 0

- A binary model handoff instead of JSON, and fewer Python passes over the model, if the
  remaining 0.6 s matters; there is no single large cost left.
- `p2s-store` v0 on SQLite, and a `p2s run` command for the full pipeline.
- CI: `.github/workflows/core.yml` is written but has not run, because the project is not in
  a Git repository yet.
- A subspace or Lanczos eigen solver. Modal analysis condenses to the diaphragm masters and
  solves a small dense problem, as the Python engine does. That is fine for diaphragm models
  but not for distributed-mass models.
- Rigid end zones, P-delta, shells: later phases.
