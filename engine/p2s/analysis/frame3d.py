"""Linear-elastic 3D frame solver with rigid floor diaphragms.

Units: kN, m. Each node has 6 DOFs (ux uy uz rx ry rz). Elements are 2-node Euler-Bernoulli
frame members. Local axes: x along the member; for horizontal members local z = global Z
(up); for vertical members local y = global X and local z = global Y.

Rigid diaphragms tie the in-plane DOFs (ux, uy, rz) of every node on a floor to a master
point (normally the centre of mass): u_s = u_m - (y_s - y_m) rz_m, v_s = v_m + (x_s - x_m) rz_m.

Distributed member loads are trapezoidal pieces (a, b, qa, qb) along local z (vertical for
beams) and distributed torques along local x. Equivalent nodal loads use 3-point Gauss
integration with Hermite shape functions, exact for linear load pieces.

Two solvers give the same results (within 1e-12, checked in tests/test_solver_backends.py):
"python" (NumPy and SciPy) and "rust" (the p2s_core extension built from core/crates/p2s-py).
New frames use rust when the extension is installed and python otherwise; the environment
variable P2S_SOLVER (python | rust | auto) overrides that, and Frame(solver=...) overrides both. Only solve() and modal() change here; every other method
stays in Python and works on the returned displacements. When the frame's solver is "rust",
analysis.run also recovers member forces in Rust (p2s_core.Recovery), and design.beams and
design.columns use the IS 456 kernels in p2s_core.is456 (the same numbers to rounding).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np
import scipy.linalg as sla
import scipy.sparse as sp
import scipy.sparse.linalg as spla

_GP = np.array([-np.sqrt(0.6), 0.0, np.sqrt(0.6)])
_GW = np.array([5 / 9, 8 / 9, 5 / 9])


@dataclass
class Section:
    A: float
    Iy: float      # about local y
    Iz: float      # about local z
    J: float


@dataclass(frozen=True)
class Releases:
    """Local DOFs released at each end of a member (ux, uy, uz, rx, ry, rz), as in the Rust model.

    Released DOFs are condensed out of the member stiffness and its member loads, so the member
    carries no force there. `pinned()` frees the two bending rotations (ry, rz); `free()` frees
    all six, which detaches the end."""
    start: tuple = (False,) * 6
    end: tuple = (False,) * 6

    @staticmethod
    def pinned_end() -> tuple:
        return (False, False, False, False, True, True)

    @classmethod
    def of(cls, a: str = "auto", b: str = "auto") -> "Releases | None":
        """Releases for a beam's two end conditions (auto | pinned | free); None when both are rigid."""
        part = {"auto": (False,) * 6, "pinned": cls.pinned_end(), "free": (True,) * 6}
        r = cls(part[a], part[b])
        return r if r.any() else None

    def mask(self) -> list[bool]:
        return list(self.start) + list(self.end)

    def any(self) -> bool:
        return any(self.start) or any(self.end)


@dataclass
class Element:
    n1: int
    n2: int
    E: float
    G: float
    sec: Section
    kind: str = "beam"           # beam | column
    tag: str = ""                # member id for reporting
    cracked: float = 1.0         # multiplier on Iy, Iz for the lateral stiffness set
    releases: Releases | None = None


@dataclass
class Diaphragm:
    name: str
    z: float
    nodes: list[int]
    master: tuple[float, float]  # (x, y) of the master point
    mass: float = 0.0            # t (kN/g)
    inertia: float = 0.0         # t m2 about the master


@dataclass
class LoadCase:
    name: str
    nodal: dict[int, np.ndarray] = field(default_factory=dict)          # node -> 6-vector (global)
    dist: dict[int, list[tuple]] = field(default_factory=dict)           # elem -> [(a, b, qa, qb)] local z
    torque: dict[int, list[tuple]] = field(default_factory=dict)         # elem -> [(a, b, ta, tb)] local x
    master: dict[int, np.ndarray] = field(default_factory=dict)          # diaphragm -> (Fx, Fy, Mz)

    def add_nodal(self, n: int, f):
        self.nodal[n] = self.nodal.get(n, np.zeros(6)) + np.asarray(f, float)

    def add_dist(self, e: int, a: float, b: float, qa: float, qb: float):
        if b - a > 1e-9 and (abs(qa) > 1e-12 or abs(qb) > 1e-12):
            self.dist.setdefault(e, []).append((a, b, qa, qb))

    def add_torque(self, e: int, a: float, b: float, ta: float, tb: float):
        if b - a > 1e-9 and (abs(ta) > 1e-12 or abs(tb) > 1e-12):
            self.torque.setdefault(e, []).append((a, b, ta, tb))


SOLVERS = ("python", "rust")


def default_solver() -> str:
    """The solver named by P2S_SOLVER; unset or "auto" means rust if p2s_core is installed, else python."""
    name = os.environ.get("P2S_SOLVER", "auto").strip().lower() or "auto"
    if name == "auto":
        return "rust" if rust_available() else "python"
    if name not in SOLVERS:
        raise ValueError(f"P2S_SOLVER={name!r}: expected auto or one of {', '.join(SOLVERS)}")
    return name


def rust_available() -> bool:
    try:
        import p2s_core  # noqa: F401
    except ImportError:
        return False
    return True


def rust_core():
    """The p2s_core extension, with a build hint if it is missing."""
    try:
        import p2s_core
    except ImportError as exc:
        raise ImportError("the rust solver needs the p2s_core extension; build it with "
                          "`maturin develop --release` in core/crates/p2s-py") from exc
    return p2s_core


def rect_section(b: float, d: float) -> Section:
    """b along local y, d along local z."""
    a_, c_ = max(b, d), min(b, d)
    beta = 1 / 3 - 0.21 * (c_ / a_) * (1 - (c_ / a_) ** 4 / 12)
    return Section(b * d, b * d ** 3 / 12, d * b ** 3 / 12, beta * a_ * c_ ** 3)


def circle_section(D: float) -> Section:
    """Solid circle of diameter D: J is the polar moment."""
    i = math.pi * D ** 4 / 64
    return Section(math.pi * D * D / 4, i, i, 2 * i)


class Frame:
    def __init__(self, solver: str | None = None):
        self.solver = solver or default_solver()
        if self.solver not in SOLVERS:
            raise ValueError(f"solver {self.solver!r}: expected one of {', '.join(SOLVERS)}")
        self.xyz: list[tuple[float, float, float]] = []
        self.fixed: set[int] = set()                      # nodes held in all six DOFs
        self.restraints: dict[int, tuple] = {}            # node -> 6 flags, True where that DOF is held
        self.springs: dict[int, np.ndarray] = {}          # node -> 6 stiffnesses (kN/m, kN.m/rad): soil or pile springs
        self.elements: list[Element] = []
        self.diaphragms: list[Diaphragm] = []
        self._T = None
        self._T_key = None
        self._member_cache: dict = {}

    # ------------------------------------------------------------------ build
    def node(self, x, y, z) -> int:
        self.xyz.append((float(x), float(y), float(z)))
        return len(self.xyz) - 1

    def add(self, el: Element) -> int:
        self.elements.append(el)
        self._member_cache.clear()
        return len(self.elements) - 1

    def restrain(self, n: int, dofs) -> None:
        """Hold some DOFs of a node (ux, uy, uz, rx, ry, rz); a node held in all six is the same as `fixed`."""
        flags = tuple(bool(x) for x in dofs)
        self.restraints[n] = tuple(a or b for a, b in zip(flags, self.restraints.get(n, (False,) * 6)))

    def spring(self, n: int, k) -> None:
        """An elastic support under a node: force = -k u on each DOF. Springs on a node add."""
        self.springs[n] = self.springs.get(n, np.zeros(6)) + np.asarray(k, float)

    def held(self, n: int) -> tuple:
        if n in self.fixed:
            return (True,) * 6
        return self.restraints.get(n, (False,) * 6)

    def reacting(self, n: int) -> tuple:
        """The DOFs of a node that carry a support force: held, or sprung (and not held)."""
        h = self.held(n)
        k = self.springs.get(n)
        return tuple(bool(h[i] or (k is not None and k[i] > 0.0)) for i in range(6))

    def is_support(self, n: int) -> bool:
        return n in self.fixed or n in self.restraints or n in self.springs

    def support_nodes(self) -> list[int]:
        """Every node that has a support of any kind, in order."""
        return sorted(set(self.fixed) | set(self.restraints) | set(self.springs))

    def length(self, e: int) -> float:
        el = self.elements[e]
        return float(np.linalg.norm(np.subtract(self.xyz[el.n2], self.xyz[el.n1])))

    def axes(self, e: int) -> np.ndarray:
        el = self.elements[e]
        d = np.subtract(self.xyz[el.n2], self.xyz[el.n1])
        x = d / np.linalg.norm(d)
        if abs(x[2]) > 0.999:                       # vertical member
            y = np.array([1.0, 0.0, 0.0])
            z = np.cross(x, y)
        else:
            z0 = np.array([0.0, 0.0, 1.0])
            y = np.cross(z0, x)
            y /= np.linalg.norm(y)
            z = np.cross(x, y)
        return np.vstack([x, y, z])

    def k_local(self, e: int, lateral: bool) -> np.ndarray:
        el = self.elements[e]
        L = self.length(e)
        s = el.sec
        f = el.cracked if lateral else 1.0
        E, G, A, Iy, Iz, J = el.E, el.G, s.A, s.Iy * f, s.Iz * f, s.J
        k = np.zeros((12, 12))
        k[0, 0] = k[6, 6] = E * A / L
        k[0, 6] = k[6, 0] = -E * A / L
        k[3, 3] = k[9, 9] = G * J / L
        k[3, 9] = k[9, 3] = -G * J / L
        a, b, c, d = 12 * E * Iz / L ** 3, 6 * E * Iz / L ** 2, 4 * E * Iz / L, 2 * E * Iz / L
        for (i, j, v) in [(1, 1, a), (1, 5, b), (1, 7, -a), (1, 11, b), (5, 5, c), (5, 7, -b), (5, 11, d),
                          (7, 7, a), (7, 11, -b), (11, 11, c)]:
            k[i, j] = k[j, i] = v
        a, b, c, d = 12 * E * Iy / L ** 3, 6 * E * Iy / L ** 2, 4 * E * Iy / L, 2 * E * Iy / L
        for (i, j, v) in [(2, 2, a), (2, 4, -b), (2, 8, -a), (2, 10, -b), (4, 4, c), (4, 8, b), (4, 10, d),
                          (8, 8, a), (8, 10, b), (10, 10, c)]:
            k[i, j] = k[j, i] = v
        return k

    def member(self, e: int, lateral: bool):
        """(k, rel): the local stiffness of element e with its end releases condensed out, and the
        condensation (released DOFs, K[:, r] inv(K_rr)) that member loads need; rel is None when the
        element has no releases."""
        key = (e, bool(lateral))
        hit = self._member_cache.get(key)
        if hit is not None:
            return hit
        k = self.k_local(e, lateral)
        rel = self.elements[e].releases
        if rel is None or not rel.any():
            out = (k, None)
        else:
            idx = [i for i, r in enumerate(rel.mask()) if r]
            krr = k[np.ix_(idx, idx)]
            scale = max(abs(k[i, i]) for i in range(12))
            if np.linalg.matrix_rank(krr, tol=1e-12 * scale) < len(idx):
                raise ValueError(f"the end releases of element {e} ({self.elements[e].tag or 'member'}) leave it "
                                 f"unstable (released DOFs {idx})")
            g = k[:, idx] @ np.linalg.inv(krr)
            kc = k - g @ k[idx, :]
            kc[idx, :] = 0.0
            kc[:, idx] = 0.0
            kc = (kc + kc.T) / 2
            out = (kc, (idx, g))
        self._member_cache[key] = out
        return out

    @staticmethod
    def _condense_load(f: np.ndarray, rel) -> np.ndarray:
        if rel is None:
            return f
        idx, g = rel
        out = f - g @ f[idx]
        out[idx] = 0.0
        return out

    def _rot(self, e: int) -> np.ndarray:
        R = self.axes(e)
        T = np.zeros((12, 12))
        for i in range(4):
            T[3 * i:3 * i + 3, 3 * i:3 * i + 3] = R
        return T

    # ------------------------------------------------------------------ assembly
    def stiffness(self, lateral: bool) -> sp.csr_matrix:
        n = 6 * len(self.xyz)
        rows, cols, vals = [], [], []
        for e, el in enumerate(self.elements):
            T = self._rot(e)
            kg = T.T @ self.member(e, lateral)[0] @ T
            idx = np.r_[6 * el.n1:6 * el.n1 + 6, 6 * el.n2:6 * el.n2 + 6]
            rows.append(np.repeat(idx, 12))
            cols.append(np.tile(idx, 12))
            vals.append(kg.ravel())
        for node, k in self.springs.items():
            held = self.held(node)
            for d in range(6):
                if k[d] > 0.0 and not held[d]:
                    rows.append(np.array([6 * node + d]))
                    cols.append(np.array([6 * node + d]))
                    vals.append(np.array([k[d]]))
        return sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n))

    def constraint(self) -> sp.csr_matrix:
        """T maps reduced DOFs (masters first, then free node DOFs) to full node DOFs."""
        key = (frozenset(self.fixed), tuple(sorted(self.restraints.items())), len(self.diaphragms), len(self.xyz))
        if self._T is not None and self._T_key == key:
            return self._T
        self._T_key = key
        slave = {}
        for k, d in enumerate(self.diaphragms):
            for n in d.nodes:
                slave[n] = k
        nm = 3 * len(self.diaphragms)
        rows, cols, vals = [], [], []
        nxt = nm
        self.red_of = {}
        for n, (x, y, _) in enumerate(self.xyz):
            if n in self.fixed:
                continue
            held = self.restraints.get(n)
            for dof in range(6):
                r = 6 * n + dof
                if held is not None and held[dof]:
                    continue
                if n in slave and dof in (0, 1, 5):
                    k = slave[n]
                    xm, ym = self.diaphragms[k].master
                    if dof == 0:
                        rows += [r, r]; cols += [3 * k, 3 * k + 2]; vals += [1.0, -(y - ym)]
                    elif dof == 1:
                        rows += [r, r]; cols += [3 * k + 1, 3 * k + 2]; vals += [1.0, x - xm]
                    else:
                        rows.append(r); cols.append(3 * k + 2); vals.append(1.0)
                else:
                    rows.append(r); cols.append(nxt); vals.append(1.0)
                    self.red_of[r] = nxt
                    nxt += 1
        self.n_master = nm
        self.n_red = nxt
        self._T = sp.csr_matrix((vals, (rows, cols)), shape=(6 * len(self.xyz), nxt))
        return self._T

    # ------------------------------------------------------------------ loads
    def _equiv_local(self, e: int, case: LoadCase, lateral: bool = False) -> np.ndarray:
        """Equivalent nodal loads (local) of the member loads of element e, condensed for its end releases."""
        return self._condense_load(self._equiv_raw(e, case), self.member(e, lateral)[1])

    def _equiv_raw(self, e: int, case: LoadCase) -> np.ndarray:
        L = self.length(e)
        f = np.zeros(12)
        for a, b, qa, qb in case.dist.get(e, ()):
            s = (a + b) / 2 + (b - a) / 2 * _GP
            w = (b - a) / 2 * _GW
            q = qa + (qb - qa) * (s - a) / (b - a)
            xi = s / L
            N1 = 1 - 3 * xi ** 2 + 2 * xi ** 3
            N2 = L * (xi - 2 * xi ** 2 + xi ** 3)
            N3 = 3 * xi ** 2 - 2 * xi ** 3
            N4 = L * (-xi ** 2 + xi ** 3)
            f[2] += np.sum(w * q * N1)
            f[4] += -np.sum(w * q * N2)
            f[8] += np.sum(w * q * N3)
            f[10] += -np.sum(w * q * N4)
        for a, b, ta, tb in case.torque.get(e, ()):
            s = (a + b) / 2 + (b - a) / 2 * _GP
            w = (b - a) / 2 * _GW
            t = ta + (tb - ta) * (s - a) / (b - a)
            f[3] += np.sum(w * t * (1 - s / L))
            f[9] += np.sum(w * t * s / L)
        return f

    def load_vector(self, case: LoadCase, lateral: bool = False) -> np.ndarray:
        F = np.zeros(6 * len(self.xyz))
        for n, v in case.nodal.items():
            F[6 * n:6 * n + 6] += v
        for e in set(case.dist) | set(case.torque):
            el = self.elements[e]
            fg = self._rot(e).T @ self._equiv_local(e, case, lateral)
            F[6 * el.n1:6 * el.n1 + 6] += fg[:6]
            F[6 * el.n2:6 * el.n2 + 6] += fg[6:]
        return F

    # ------------------------------------------------------------------ solve
    def solve(self, cases: list[LoadCase], lateral: bool) -> dict[str, np.ndarray]:
        if self.solver == "rust":
            return self._solve_rust(cases, lateral)
        T = self.constraint()
        K = (T.T @ self.stiffness(lateral) @ T).tocsc()
        lu = spla.splu(K)
        out = {}
        for c in cases:
            Fr = T.T @ self.load_vector(c, lateral)
            for k, v in c.master.items():
                Fr[3 * k:3 * k + 3] += v
            out[c.name] = T @ lu.solve(Fr)
        return out

    def _solve_rust(self, cases: list[LoadCase], lateral: bool) -> dict[str, np.ndarray]:
        from .frame_io import dumps
        out = rust_core().solve(dumps(self, [(c, lateral) for c in cases]))
        return {name: np.frombuffer(buf, "<f8").copy() for name, buf in out}

    def end_forces(self, u: np.ndarray, e: int, lateral: bool, case: LoadCase | None = None) -> np.ndarray:
        """Local end forces (forces the nodes exert on the element)."""
        el = self.elements[e]
        ue = np.r_[u[6 * el.n1:6 * el.n1 + 6], u[6 * el.n2:6 * el.n2 + 6]]
        f = self.member(e, lateral)[0] @ (self._rot(e) @ ue)
        if case is not None:
            f -= self._equiv_local(e, case, lateral)
        return f

    def stations(self, e: int, f: np.ndarray, xs: np.ndarray, case: LoadCase | None = None) -> dict[str, np.ndarray]:
        """Internal forces at stations xs along element e.

        Returns arrays: N (tension +), Vz, My_sag (sagging + for beams: tension at local -z),
        Vy, Mz, T. For columns, My_sag is the moment about local y and Mz about local z."""
        xs = np.asarray(xs, float)
        N = -f[0] + 0 * xs
        Vy = f[1] + 0 * xs
        Vz = f[2] + 0 * xs
        Tq = -(f[3] + 0 * xs)
        My = f[4] + xs * f[2]
        Mz = -(f[5] - xs * f[1])
        if case is not None:
            for a, b, qa, qb in case.dist.get(e, ()):
                for i, x in enumerate(xs):
                    if x <= a:
                        continue
                    hi = min(b, x)
                    s = (a + hi) / 2 + (hi - a) / 2 * _GP
                    w = (hi - a) / 2 * _GW
                    q = qa + (qb - qa) * (s - a) / (b - a)
                    Vz[i] += np.sum(w * q)
                    My[i] += np.sum(w * q * (x - s))
            for a, b, ta, tb in case.torque.get(e, ()):
                for i, x in enumerate(xs):
                    if x <= a:
                        continue
                    hi = min(b, x)
                    s = (a + hi) / 2 + (hi - a) / 2 * _GP
                    w = (hi - a) / 2 * _GW
                    Tq[i] -= np.sum(w * (ta + (tb - ta) * (s - a) / (b - a)))
        return {"N": N, "Vy": Vy, "Vz": Vz, "T": Tq, "My": My, "Mz": Mz}

    def reactions(self, u: np.ndarray, cases_by_elem: LoadCase | None, lateral: bool) -> dict[int, np.ndarray]:
        """Support reactions (global) at every supported node: the force the support (or spring) takes from the
        structure, at the DOFs that are held or sprung."""
        R = {n: np.zeros(6) for n in self.support_nodes()}
        for e, el in enumerate(self.elements):
            if el.n1 in R or el.n2 in R:
                fg = self._rot(e).T @ self.end_forces(u, e, lateral, cases_by_elem)
                if el.n1 in R:
                    R[el.n1] += fg[:6]
                if el.n2 in R:
                    R[el.n2] += fg[6:]
        if cases_by_elem is not None:
            for n, v in cases_by_elem.nodal.items():
                if n in R:
                    R[n] -= v
        for n, r in R.items():
            if n not in self.fixed:
                r[~np.array(self.reacting(n))] = 0.0
        return R

    # ------------------------------------------------------------------ dynamics
    def modal(self, n_modes: int | None = None):
        """Modes of the diaphragm masters with static condensation of all massless DOFs.

        Returns (omega, phi_master (nm x modes, mass-normalised), condensation operator)."""
        if self.solver == "rust":
            return self._modal_rust(n_modes)
        T = self.constraint()
        K = (T.T @ self.stiffness(True) @ T).tocsc()
        nm = self.n_master
        Kmm = K[:nm, :nm].toarray()
        Kms = K[:nm, nm:].toarray()
        Kss = K[nm:, nm:].tocsc()
        lu = spla.splu(Kss)
        X = lu.solve(Kms.T.copy())              # Kss^-1 Ksm
        Kc = Kmm - Kms @ X
        Kc = (Kc + Kc.T) / 2
        m = np.zeros(nm)
        for k, d in enumerate(self.diaphragms):
            m[3 * k] = m[3 * k + 1] = d.mass
            m[3 * k + 2] = d.inertia
        w2, phi = sla.eigh(Kc, np.diag(m))
        order = np.argsort(w2)
        w2, phi = w2[order], phi[:, order]
        if n_modes:
            w2, phi = w2[:n_modes], phi[:, :n_modes]
        self._cond = X
        self._mass = m
        return np.sqrt(np.maximum(w2, 1e-12)), phi, m

    def _modal_rust(self, n_modes: int | None):
        from .frame_io import dumps
        d = rust_core().modal(dumps(self, []))
        nm, ns = d["n_master"], d["n_slave"]
        self.constraint()
        if (nm, ns) != (self.n_master, self.n_red - self.n_master):
            raise RuntimeError(f"rust solver DOF layout ({nm}, {ns}) differs from Python "
                               f"({self.n_master}, {self.n_red - self.n_master})")
        w = np.frombuffer(d["omega"], "<f8").copy()
        phi = np.frombuffer(d["phi"], "<f8").reshape(nm, -1).copy()
        m = np.frombuffer(d["mass"], "<f8").copy()
        self._cond = np.frombuffer(d["condensation"], "<f8").reshape(ns, nm).copy()
        self._mass = m
        if n_modes:
            w, phi = w[:n_modes], phi[:, :n_modes]
        return w, phi, m

    def expand(self, q_master: np.ndarray) -> np.ndarray:
        """Full nodal displacements from master displacements (massless DOFs condensed)."""
        T = self.constraint()
        qs = -self._cond @ q_master
        return T @ np.r_[q_master, qs]
