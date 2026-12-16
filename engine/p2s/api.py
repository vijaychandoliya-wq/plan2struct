"""Local web app: run a design from a bundled sample, from uploaded DXF sheets with a project.json, or from
uploaded DXF sheets plus a short setup form when there is no project.json. Serves the deliverables and the
viewer. Meant to run on the engineer's own machine (default bind 127.0.0.1); the desktop wrapper starts this
server and opens its page."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from pathlib import Path

from fastapi.concurrency import run_in_threadpool
from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .doc import SCHEMA as PROJECT_SCHEMA
from .doc import ProjectDoc
from .frame import check, frame
from .outputs import plan_dxf, write_all
from .pipeline import StructureProblems, run
from .projects import MAX_DOC, Conflict, Invalid, NotFound, ProjectStore, check_doc
from .setup_project import build_config, inspect_sheets
from .types import catalog
from .underlay import dxf_underlay, ifc_underlay

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
JOBS = ROOT / "jobs"
PROJECTS = Path(os.environ.get("P2S_PROJECTS") or ROOT / "projects")   # saved projects and their revisions
VIEWER = ROOT / "viewer" / "dist"
MAX_FILE = 20 * 1024 * 1024
MAX_IFC = 100 * 1024 * 1024        # an architect's IFC is bigger than a DXF plan
MAX_FILES = 20
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
JOB_ID = re.compile(r"^[0-9a-f]{12}$")
_lock = threading.Lock()          # one design at a time; the solver is CPU bound

app = FastAPI(title="Stambh3D", version=__version__)


def _samples():
    return sorted(p.name for p in SAMPLES.iterdir() if (p / "project.json").is_file()) if SAMPLES.is_dir() else []


def _job_dir(job_id: str) -> Path:
    if not JOB_ID.match(job_id):
        raise HTTPException(404, "unknown job")
    d = JOBS / job_id
    if not d.is_dir():
        raise HTTPException(404, "unknown job")
    return d


def _new_job() -> tuple[str, Path]:
    job_id = uuid.uuid4().hex[:12]
    d = JOBS / job_id / "input"
    d.mkdir(parents=True)
    return job_id, d


def _check_count(files: list[UploadFile]):
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, f"send 1-{MAX_FILES} files")


async def _store(files: list[UploadFile], d: Path, allow_project_json: bool) -> set[str]:
    """Save uploaded files into d. Only DXF sheets (and project.json when allowed) are accepted."""
    names = set()
    for f in files:
        name = Path(f.filename or "").name
        ok_ext = name.lower().endswith(".dxf") or (allow_project_json and name == "project.json")
        if not SAFE_NAME.match(name) or not ok_ext:
            kinds = " and project.json" if allow_project_json else ""
            raise HTTPException(400, f"not accepted: {name or '(no name)'}; only .dxf sheets{kinds}")
        data = await f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise HTTPException(413, f"{name} is larger than {MAX_FILE // 2 ** 20} MB")
        (d / name).write_bytes(data)
        names.add(name)
    return names


def _design(input_dir: Path, job_id: str):
    out = input_dir.parent / "out"
    log = []
    with _lock:
        try:
            job = run(str(input_dir), log=log.append)
        except StructureProblems as exc:
            raise HTTPException(400, {"message": str(exc), "errors": exc.notes}) from exc
        except (KeyError, ValueError, FileNotFoundError, OSError) as exc:
            raise HTTPException(400, f"could not read the project: {exc}") from exc
        man = write_all(job, str(out))
    (input_dir.parent / "log.txt").write_text("\n".join(map(str, log)))
    return {"job": job_id, "summary": man["summary"], "files": man["files"],
            "results": f"/api/jobs/{job_id}/files/results.json",
            "report": f"/api/jobs/{job_id}/files/report.html",
            "viewer": f"/viewer/?results=/api/jobs/{job_id}/files/results.json" if VIEWER.is_dir() else None}


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "viewer": VIEWER.is_dir()}


@app.get("/api/samples")
def samples():
    return {"samples": _samples()}


@app.post("/api/run-sample/{name}")
def run_sample(name: str):
    if name not in _samples():
        raise HTTPException(404, "unknown sample")
    job_id = uuid.uuid4().hex[:12]
    d = JOBS / job_id / "input"
    shutil.copytree(SAMPLES / name, d, ignore=shutil.ignore_patterns("out", "*.py"))
    return _design(d, job_id)


@app.get("/api/catalog")
def member_catalog():
    """Every member type, designed or not, with its parameters, status and codes."""
    return catalog()


@app.post("/api/run")
async def run_upload(files: list[UploadFile] = File(...)):
    """Run a project that comes with its own project.json: a v1 file naming uploaded DXF sheets, or a
    project@2 document that holds its sheets as wall graphs (no DXF needed)."""
    _check_count(files)
    job_id, d = _new_job()
    try:
        names = await _store(files, d, allow_project_json=True)
        if "project.json" not in names:
            raise HTTPException(400, "project.json is required (levels, sheets and design basis). "
                                     "No project.json? Use the setup form to build one from the DXF sheets.")
        try:
            spec = json.loads((d / "project.json").read_text())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(400, f"project.json is not valid JSON: {exc}") from exc
        if not isinstance(spec, dict):
            raise HTTPException(400, "project.json must be a JSON object")
        if spec.get("schema") == PROJECT_SCHEMA:
            try:
                ProjectDoc.model_validate(spec)
            except ValueError as exc:
                raise HTTPException(400, f"project.json is not a valid {PROJECT_SCHEMA} document: {exc}") from exc
        else:
            missing = [str(s) for s in spec.get("sheets", {}).values() if str(s) not in names]
            if missing:
                raise HTTPException(400, f"project.json names sheets that were not uploaded: {', '.join(missing)}")
    except HTTPException:
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        raise
    return _design(d, job_id)


@app.post("/api/setup/sheets")
async def setup_sheets(files: list[UploadFile] = File(...)):
    """Step 1 of the setup form: read the DXF sheets and suggest which sheet is which level."""
    _check_count(files)
    job_id, d = _new_job()
    try:
        await _store(files, d, allow_project_json=False)
        info = inspect_sheets(str(d))
    except HTTPException:
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        raise
    except ValueError as exc:
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        raise HTTPException(400, str(exc)) from exc
    return {"job": job_id, **info}


@app.post("/api/setup/run")
def setup_run(payload: dict = Body(...)):
    """Step 2 of the setup form: build project.json from the answers and run the design."""
    if not isinstance(payload, dict):
        raise HTTPException(400, "send {job, answers}")
    d = _job_dir(str(payload.get("job", ""))) / "input"
    try:
        cfg = build_config(payload.get("answers") or {}, str(d))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    (d / "project.json").write_text(json.dumps(cfg, indent=2))
    return _design(d, str(payload["job"]))


@app.get("/api/jobs/{job_id}")
def job_info(job_id: str):
    d = _job_dir(job_id)
    man = d / "out" / "manifest.json"
    if not man.is_file():
        raise HTTPException(404, "job has no results")
    return JSONResponse(json.loads(man.read_text()))


@app.get("/api/jobs/{job_id}/files/{path:path}")
def job_file(job_id: str, path: str):
    out = (_job_dir(job_id) / "out").resolve()
    target = (out / path).resolve()
    if out not in target.parents or not target.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(target)


@app.post("/api/underlay/dxf")
async def underlay_dxf(file: UploadFile = File(...), units: str | None = None):
    """A DXF's line work and text in metres, to trace over; plus its walls as a plan graph when its
    layers follow the plan convention."""
    name = Path(file.filename or "").name
    if not SAFE_NAME.match(name) or not name.lower().endswith(".dxf"):
        raise HTTPException(400, f"not accepted: {name or '(no name)'}; send one .dxf file")
    data = await file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, f"{name} is larger than {MAX_FILE // 2 ** 20} MB")
    try:
        return dxf_underlay(data, Path(name).stem, units)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/underlay/ifc")
async def underlay_ifc(file: UploadFile = File(...), storey: str | None = None):
    """An architect's IFC as an underlay: one storey's walls, openings, room names and zones, as line work and as a plan
    graph. `storey` picks the storey by name; the default is the one with the most walls."""
    name = Path(file.filename or "").name
    if not SAFE_NAME.match(name) or not name.lower().endswith(".ifc"):
        raise HTTPException(400, f"not accepted: {name or '(no name)'}; send one .ifc file")
    data = await file.read(MAX_IFC + 1)
    if len(data) > MAX_IFC:
        raise HTTPException(413, f"{name} is larger than {MAX_IFC // 2 ** 20} MB")
    try:
        return await run_in_threadpool(ifc_underlay, data, Path(name).stem, storey)
    except RuntimeError as exc:                                 # ifcopenshell is not installed
        raise HTTPException(501, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---- saved projects -------------------------------------------------------------------------------
_stores: dict[Path, ProjectStore] = {}


def _projects() -> ProjectStore:
    root = Path(PROJECTS)          # read at call time so tests can point it elsewhere
    if root not in _stores:
        _stores[root] = ProjectStore(root)
    return _stores[root]


async def _doc_body(request: Request) -> object:
    raw = await request.body()
    if len(raw) > MAX_DOC:
        raise HTTPException(413, f"the document is larger than {MAX_DOC // 2 ** 20} MB")
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(400, f"not valid JSON: {exc}") from exc


def _project_call(fn, *args):
    try:
        return fn(*args)
    except NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except Invalid as exc:
        raise HTTPException(400, str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(409, {"message": str(exc), "latest": exc.latest, "base": exc.base}) from exc


@app.get("/api/projects")
def projects_list():
    """Saved projects, most recently saved first."""
    return {"projects": _projects().list()}


@app.post("/api/projects", status_code=201)
async def project_create(request: Request):
    """Save a project@2 document as a new project; it gets an id and revision 1."""
    return _project_call(_projects().create, await _doc_body(request))


@app.get("/api/projects/{pid}")
def project_get(pid: str):
    """The latest revision of a project."""
    return JSONResponse(_project_call(_projects().get, pid))


@app.put("/api/projects/{pid}")
async def project_save(pid: str, request: Request):
    """Save a new revision. The document's ``revision`` names the revision the edit started from;
    if the project was saved since, the answer is 409 with the latest revision number."""
    return _project_call(_projects().save, pid, await _doc_body(request))


@app.get("/api/projects/{pid}/revisions")
def project_revisions(pid: str):
    return {"id": pid, "revisions": _project_call(_projects().revisions, pid)}


@app.get("/api/projects/{pid}/revisions/{rev}")
def project_revision(pid: str, rev: int):
    return JSONResponse(_project_call(_projects().get, pid, rev))


def _as_doc(raw: object) -> ProjectDoc:
    return ProjectDoc.model_validate(_project_call(check_doc, raw))


def _framed(doc: ProjectDoc) -> dict:
    try:
        st, notes = frame(doc)
    except ValueError as exc:
        raise HTTPException(400, f"could not frame the structure: {exc}") from exc
    return {"structure": st.model_dump(mode="json"), "notes": notes}


def _checked(doc: ProjectDoc) -> dict:
    notes = check(doc)
    return {"notes": notes, "errors": sum(n["severity"] == "error" for n in notes),
            "warnings": sum(n["severity"] == "warning" for n in notes)}


@app.post("/api/plan-dxf")
async def plan_dxf_export(request: Request, sheet: str | None = None):
    """One sheet of a project@2 document (saved or not) as an architectural DXF the engine reads back: walls, openings,
    room names and zones. `sheet` defaults to the first; the file is returned as a download."""
    doc = _as_doc(await _doc_body(request))
    name = sheet or next(iter(doc.sheets))
    if name not in doc.sheets:
        raise HTTPException(400, f"no sheet named {name!r}; the sheets are {', '.join(doc.sheets)}")
    drawing, notes = plan_dxf.from_graph(doc.sheets[name], name)
    import io
    buf = io.StringIO()
    drawing.write(buf)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{doc.name}-{name}").strip("-") or "plan"
    headers = {"Content-Disposition": f'attachment; filename="{safe}.dxf"'}
    if notes:
        headers["X-Plan-Notes"] = "; ".join(notes)[:500].encode("ascii", "replace").decode()
    return Response(buf.getvalue(), media_type="application/dxf", headers=headers)


@app.post("/api/frame")
async def frame_doc(request: Request):
    """Frame the structure sheet of a project@2 document (saved or not) without designing: columns, beams,
    slabs and footings as a StructureDoc. Locked members of the document's structure are kept."""
    return _framed(_as_doc(await _doc_body(request)))


@app.post("/api/check")
async def check_structure(request: Request):
    """Member types, parameters and geometry of a document's structure, without designing. Notes with
    severity "error" would stop a design run."""
    return _checked(_as_doc(await _doc_body(request)))


@app.post("/api/projects/{pid}/frame")
def project_frame(pid: str, revision: int | None = None):
    return _framed(_as_doc(_project_call(_projects().get, pid, revision)))


@app.post("/api/projects/{pid}/check")
def project_check(pid: str, revision: int | None = None):
    return _checked(_as_doc(_project_call(_projects().get, pid, revision)))


@app.post("/api/projects/{pid}/design")
def project_design(pid: str, revision: int | None = None):
    """Design a saved revision (the latest by default): the job, as /api/run returns it."""
    return project_run(pid, revision)


@app.post("/api/projects/{pid}/run")
def project_run(pid: str, revision: int | None = None):
    """Design a saved revision (the latest by default) and return the job, as /api/run does."""
    doc = _project_call(_projects().get, pid, revision)
    job_id, d = _new_job()
    (d / "project.json").write_text(json.dumps(doc, indent=1))
    try:
        return {**_design(d, job_id), "project": pid, "revision": doc.get("revision")}
    except HTTPException:
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        raise


if VIEWER.is_dir():
    app.mount("/viewer", StaticFiles(directory=VIEWER, html=True), name="viewer")


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Stambh3D</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">
<script>(function(){var m;try{m=localStorage.getItem('plan2struct-theme')}catch(e){}var d=m==='dark'||((!m||m==='system')&&matchMedia('(prefers-color-scheme: dark)').matches);document.documentElement.dataset.theme=d?'dark':'light';})();</script><style>
/* Colours mirror viewer/src/theme/palette.ts (light: C-Raksha design system; dark: Ant Design + Vercel Geist). Keep the two in step. */
:root{--page:#F5F5F5;--surface:#FFFFFF;--subtle:#F5F5F5;--ring:transparent;--border:#E0E0E0;--border-strong:#9E9E9E;--text:#1A1A1A;--text-muted:#424242;--text-subtle:#616161;--accent:#2E7D32;--accent-hover:#1B5E20;--accent-text:#2E7D32;--on-accent:#FFFFFF;--appbar:#1B5E20;--appbar-text:#FFFFFF;--appbar-muted:#C8E6C9;--warn-surface:#FFF3E0;--warn-text:#E65100;--font:-apple-system,BlinkMacSystemFont,'Segoe UI','Inter',Roboto,'Helvetica Neue',Arial,sans-serif}
html[data-theme=dark]{--page:#000000;--surface:#141414;--subtle:#0a0a0a;--ring:#303030;--border:#303030;--border-strong:#424242;--text:#ededed;--text-muted:#a1a1a1;--text-subtle:#7d7d7d;--accent:#1668dc;--accent-hover:#3c89e8;--accent-text:#52a8ff;--on-accent:#ffffff;--appbar:#0a0a0a;--appbar-text:#ededed;--appbar-muted:#a1a1a1;--warn-surface:#2b2111;--warn-text:#ffb224}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--text);font:400 14px/1.5 var(--font)}
.bar{background:var(--appbar);color:var(--appbar-text);padding:20px 0;border-bottom:1px solid var(--border)}
.bar-inner,.page{max-width:880px;margin:0 auto;padding:0 20px}
.bar-inner{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.bar h1{margin:0;font-size:24px;font-weight:800;letter-spacing:-0.3px}
.bar .sub{margin:4px 0 0;color:var(--appbar-muted)}
.page{padding-top:24px;padding-bottom:40px}
.theme-switch{display:inline-flex;border:1px solid var(--border-strong);border-radius:999px;overflow:hidden;background:var(--surface)}
.theme-switch button{background:var(--surface);color:var(--text-muted);border:0;border-radius:0;padding:6px 12px;font:600 12px/1.3 var(--font);border-right:1px solid var(--border)}
.theme-switch button:last-child{border-right:0}
.theme-switch button:hover{background:var(--subtle)}
.theme-switch button[aria-pressed=true]{background:var(--accent);color:var(--on-accent)}
.banner{background:var(--warn-surface);color:var(--warn-text);border-radius:12px;padding:12px 16px;margin:0 0 16px;font-weight:600}
fieldset{background:var(--surface);border:0;border-radius:20px;box-shadow:0 2px 8px rgba(0,0,0,.08),0 0 0 1px var(--ring);margin:0 0 16px;padding:20px 24px;color:var(--text)}
legend{font-size:16px;font-weight:600;padding:0 0 4px}
h3{font-size:16px;font-weight:600;margin:20px 0 6px}
.mute{color:var(--text-subtle)}
small{display:block;color:var(--text-subtle);font-size:12px}
.warn{color:var(--warn-text)}
button{background:var(--accent);color:var(--on-accent);border:0;border-radius:16px;padding:8px 16px;font:600 14px/1.3 var(--font);cursor:pointer}
button:hover{background:var(--accent-hover)}
button:disabled{opacity:.5;cursor:default}
input,select{font:400 14px var(--font);border:1px solid var(--border-strong);border-radius:12px;padding:8px 12px;background:var(--surface);color:var(--text);max-width:340px}
input:focus,select:focus{outline:none;border-color:var(--accent-text);box-shadow:0 0 0 1px var(--accent-text)}
input[type=checkbox]{width:auto;max-width:none;padding:0;margin:0 6px 0 0;accent-color:var(--accent)}
.row{display:grid;gap:4px;margin:12px 0}.row>span{font-weight:600}
.tank{display:flex;flex-wrap:wrap;gap:8px}.tank input{max-width:110px}
#out{margin-top:8px}
#out a{display:inline-block;margin:0 12px 6px 0;color:var(--accent-text);font-weight:600}
pre{white-space:pre-wrap;background:var(--subtle);padding:12px;border-radius:12px;font-size:12px}
table{border-collapse:collapse;width:100%;margin:8px 0;background:var(--surface)}
th,td{border-bottom:1px solid var(--border);padding:6px 8px;text-align:left;font-size:12px;vertical-align:top}
th{background:var(--subtle);color:var(--text-muted);font-weight:600}
</style></head><body>
<header class="bar"><div class="bar-inner"><div><h1>Stambh3D</h1><p class="sub">Architectural DXF plans → IS 456 / IS 13920 / IS 1893 structural design · v__VERSION__</p></div><div class="theme-switch" role="group" aria-label="Colour theme"><button type="button" data-theme-choice="light" aria-pressed="false">Light</button><button type="button" data-theme-choice="dark" aria-pressed="false">Dark</button><button type="button" data-theme-choice="system" aria-pressed="true">System</button></div></div></header>
<main class="page">
<p class="banner">Draft design for review and signature by a registered structural engineer.</p>

<fieldset><legend>Run a bundled sample</legend><select id="s">__SAMPLES__</select> <button id="rs">Design</button></fieldset>

<fieldset><legend>Run your project (you have a project.json)</legend>
<p class="mute">Select project.json and the DXF sheets it names.</p>
<input type="file" id="f" multiple accept=".dxf,.json"> <button id="ru">Design</button></fieldset>

<fieldset><legend>No project.json? Set it up from your DXF sheets</legend>
<p class="mute"><b>project.json</b> tells the engine which drawing is which floor, the storey heights and the design
inputs such as bearing capacity and seismic zone. If you don't have one, choose your DXF sheets here and the form
below will build it for you.</p>
<input type="file" id="sf" multiple accept=".dxf"> <button id="sc">Check sheets</button></fieldset>

<div id="setup"></div>
<div id="out"></div>
</main>
<script>
// Colour theme: Light / Dark / System. The choice is shared with the viewer (same origin, same key).
const THEME_KEY = 'plan2struct-theme';
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
function applyPageTheme() {
  let pref = 'system';
  try { pref = localStorage.getItem(THEME_KEY) || 'system'; } catch (e) { /* storage blocked */ }
  const mode = pref === 'system' ? (systemDark.matches ? 'dark' : 'light') : pref;
  document.documentElement.dataset.theme = mode;
  document.documentElement.style.colorScheme = mode;
  document.querySelectorAll('[data-theme-choice]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeChoice === pref)));
}
document.querySelectorAll('[data-theme-choice]').forEach(b => b.onclick = () => {
  try { localStorage.setItem(THEME_KEY, b.dataset.themeChoice); } catch (e) { /* storage blocked */ }
  applyPageTheme();
});
systemDark.addEventListener('change', applyPageTheme);
applyPageTheme();
const $ = (id) => document.getElementById(id);
const out = $('out'), setupBox = $('setup');
let current = null;

// Build elements with textContent so labels read from the drawings are never run as HTML.
function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === 'text') n.textContent = v;
    else if (k === 'checked') n.checked = v;
    else n.setAttribute(k, v);
  }
  n.append(...kids);
  return n;
}
// min/max attributes for a numeric input, from the limits the server enforces
function bounds(j, key) {
  const [min, max] = j.limits[key];
  return {min, max};
}
function row(label, node, hint) {
  return el('label', {class: 'row'}, el('span', {text: label}), node, ...(hint ? [el('small', {text: hint})] : []));
}
function busy(on, msg) {
  document.querySelectorAll('button').forEach(b => b.disabled = on);
  if (on) out.replaceChildren(el('p', {text: msg || 'Working…'}));
}
async function call(url, opts, msg) {
  busy(true, msg);
  try {
    const r = await fetch(url, opts);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail || r.status));
    return j;
  } catch (e) {
    out.replaceChildren(el('pre', {text: e.message}));
    return null;
  } finally {
    busy(false);
  }
}
function show(r) {
  const s = r.summary;
  const links = [];
  if (r.viewer) links.push(el('a', {href: r.viewer, text: 'Open viewer'}));
  links.push(el('a', {href: r.report, text: 'Design report'}), el('a', {href: r.results, text: 'results.json'}));
  out.replaceChildren(
    el('h3', {text: s.all_pass ? 'All members pass' : 'Failures: ' + JSON.stringify(s.fails)}),
    el('p', {text: `T1 ${s.T1.toFixed(2)} s · base shear ${s.VB_X.toFixed(0)} kN · max drift ${s.max_drift_ratio.toFixed(4)} · ${s.iterations} iterations`}),
    el('p', {}, ...links),
    el('p', {}, ...r.files.map(f => el('a', {href: `/api/jobs/${r.job}/files/${f}`, text: f}))));
}

$('rs').onclick = async () => {
  const j = await call('/api/run-sample/' + encodeURIComponent($('s').value), {method: 'POST'}, 'Designing… (about 10–20 s)');
  if (j) show(j);
};
$('ru').onclick = async () => {
  const fd = new FormData();
  for (const f of $('f').files) fd.append('files', f);
  const j = await call('/api/run', {method: 'POST', body: fd}, 'Designing… (about 10–20 s)');
  if (j) show(j);
};
$('sc').onclick = async () => {
  const files = $('sf').files;
  if (!files.length) { out.replaceChildren(el('p', {text: 'Choose one or more DXF sheets first.'})); return; }
  const fd = new FormData();
  for (const f of files) fd.append('files', f);
  const j = await call('/api/setup/sheets', {method: 'POST', body: fd}, 'Reading the sheets…');
  if (j) { out.replaceChildren(); renderSetup(j); }
};

function renderSetup(j) {
  current = j;
  const d = j.defaults;
  const sheetSelect = (id, value) => {
    const s = el('select', {id});
    for (const sh of j.sheets) s.append(el('option', {value: sh.name, text: `${sh.name} · ${sh.file} · ${sh.walls} walls`}));
    s.value = value;
    return s;
  };
  const zone = el('select', {id: 's-zone'});
  for (const z of j.zones) zone.append(el('option', {value: z, text: 'Zone ' + z}));
  zone.value = d.zone;
  const soil = el('select', {id: 's-soil'});
  const soilNames = {1: 'Type I (rock or hard soil)', 2: 'Type II (medium soil)', 3: 'Type III (soft soil)'};
  for (const t of j.soils) soil.append(el('option', {value: t, text: soilNames[t]}));
  soil.value = d.soil;
  const unitsSel = el('select', {id: 's-units'});
  for (const [code, name] of Object.entries(j.units.names)) unitsSel.append(el('option', {value: code, text: name}));
  unitsSel.value = j.units.value;
  const tankOn = el('input', {type: 'checkbox', id: 's-tank-on'});
  const tankBox = el('div', {id: 's-tank', class: 'tank', hidden: ''},
    el('label', {}, 'x0 (m) ', el('input', {id: 't-x0', type: 'number', step: '0.01'})),
    el('label', {}, 'y0 (m) ', el('input', {id: 't-y0', type: 'number', step: '0.01'})),
    el('label', {}, 'x1 (m) ', el('input', {id: 't-x1', type: 'number', step: '0.01'})),
    el('label', {}, 'y1 (m) ', el('input', {id: 't-y1', type: 'number', step: '0.01'})),
    el('label', {}, 'load (kN/m²) ', el('input', {id: 't-load', type: 'number', step: '0.5', value: d.tank_load})));
  tankOn.onchange = () => { tankBox.hidden = !tankOn.checked; };

  const table = el('table', {},
    el('tr', {}, ...['Sheet', 'File', 'Guessed as', 'Walls', 'Room labels'].map(h => el('th', {text: h}))),
    ...j.sheets.map(s => el('tr', {},
      el('td', {text: s.name}), el('td', {text: s.file}), el('td', {text: s.role}),
      el('td', {text: String(s.walls)}), el('td', {text: s.labels.join(', ')}))));

  setupBox.replaceChildren(el('fieldset', {},
    el('legend', {text: 'Set up the project'}),
    ...j.warnings.map(w => el('p', {class: 'warn', text: w})),
    table,
    el('h3', {text: 'Drawing units'}),
    row('Units the DXF sheets are drawn in', unitsSel,
        `Detected: ${j.units.reason}. If room sizes or wall lengths look wrong, change this.`),
    el('h3', {text: 'Which sheet is which level'}),
    row('Plinth level (ground / stilt plan)', sheetSelect('s-plinth', j.suggested.plinth_sheet)),
    row('Typical floor plan (repeats above the plinth)', sheetSelect('s-floor', j.suggested.floor_sheet)),
    row('Roof / terrace plan', sheetSelect('s-roof', j.suggested.roof_sheet),
        'If you have only one plan, use it for all three.'),
    el('h3', {text: 'Building'}),
    row('Project name', el('input', {id: 's-name', value: 'My project'})),
    row('Typical floors above the plinth', el('input', {id: 's-floors', type: 'number', ...bounds(j, 'floors'), step: 1, value: d.floors}),
        'Not in the drawings. G+4 means 4; 0 means a single storey (plinth and terrace only).'),
    row('Storey height (m)', el('input', {id: 's-storey', type: 'number', ...bounds(j, 'storey'), step: 0.05, value: d.storey})),
    row('Parapet height (m)', el('input', {id: 's-parapet', type: 'number', ...bounds(j, 'parapet'), step: 0.05, value: d.parapet})),
    el('h3', {text: 'Design inputs'}),
    row('Seismic zone', zone),
    row('Soil type', soil),
    row('Safe bearing capacity (kN/m²)', el('input', {id: 's-sbc', type: 'number', ...bounds(j, 'sbc'), step: 5, value: d.sbc}),
        'From the soil report. 150 is the code default; lower values make footings larger.'),
    el('h3', {text: 'Rooftop water tank (optional)'}),
    el('label', {class: 'row'}, tankOn, ' There is a rooftop tank; give its footprint in metres.'),
    tankBox,
    el('p', {}, el('button', {id: 's-go', text: 'Design this project'}))));
  $('s-go').onclick = runSetup;
}
async function runSetup() {
  const num = (id) => Number($(id).value);
  const answers = {
    name: $('s-name').value, units: $('s-units').value,
    plinth_sheet: $('s-plinth').value, floor_sheet: $('s-floor').value, roof_sheet: $('s-roof').value,
    floors: num('s-floors'), storey: num('s-storey'), parapet: num('s-parapet'),
    zone: $('s-zone').value, soil: num('s-soil'), sbc: num('s-sbc'),
    tank: $('s-tank-on').checked ? {rect: ['t-x0', 't-y0', 't-x1', 't-y1'].map(num), load: num('t-load')} : null,
  };
  const j = await call('/api/setup/run', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({job: current.job, answers})}, 'Designing… (about 10–20 s)');
  if (j) show(j);
}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home():
    opts = "".join(f"<option>{s}</option>" for s in _samples())
    return PAGE.replace("__VERSION__", __version__).replace("__SAMPLES__", opts)
