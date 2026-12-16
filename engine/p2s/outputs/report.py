"""Self-contained HTML design report (prints to A4)."""
from __future__ import annotations

import html
import math
from collections import Counter, defaultdict

E = html.escape


def _f(v, nd=2):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:,.{nd}f}"
    return E(str(v))


def _status(s):
    ok = s in ("ok", True)
    return f'<span class="pill {"ok" if ok else "bad"}">{"OK" if ok else "FAIL"}</span>'


def _table(headers, rows, cls=""):
    h = "".join(f"<th>{E(str(x))}</th>" for x in headers)
    body = []
    for r in rows:
        attrs = ""
        if isinstance(r, dict):
            attrs = f' class="{r.get("_cls", "")}"'
            r = r["cells"]
        body.append(f"<tr{attrs}>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>")
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{"".join(body)}</tbody></table>'


# ---------------------------------------------------------------------- SVG plans
def _svg_plan(doc, level, mode="framing", px=34):
    cols = doc["columns"]
    xs = [c["x"] for c in cols] + [p["x0"] for p in doc["panels"]] + [p["x1"] for p in doc["panels"]]
    ys = [c["y"] for c in cols] + [p["y0"] for p in doc["panels"]] + [p["y1"] for p in doc["panels"]]
    if mode == "foundation":
        for f in doc["footings"]:
            for poly in f.get("outlines") or [[[f["x"] - f["Bx"] / 2, f["y"] - f["By"] / 2], [f["x"] + f["Bx"] / 2, f["y"] + f["By"] / 2]]]:
                xs += [p[0] for p in poly]
                ys += [p[1] for p in poly]
    pad = 1.6
    x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    W, H = (x1 - x0) * px, (y1 - y0) * px

    def X(x):
        return (x - x0) * px

    def Y(y):
        return (y1 - y) * px

    out = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" class="plan" role="img" aria-label="{E(level)} {mode} plan">']
    for name, pos in doc["grids"]["x"]:
        out.append(f'<line x1="{X(pos):.1f}" y1="{Y(y1 - 0.6):.1f}" x2="{X(pos):.1f}" y2="{Y(y0 + 0.6):.1f}" class="grid"/>')
        out.append(f'<circle cx="{X(pos):.1f}" cy="{Y(y1 - 0.35):.1f}" r="9" class="bubble"/>'
                   f'<text x="{X(pos):.1f}" y="{Y(y1 - 0.35) + 4:.1f}" class="gt">{E(name)}</text>')
    for name, pos in doc["grids"]["y"]:
        out.append(f'<line x1="{X(x0 + 0.6):.1f}" y1="{Y(pos):.1f}" x2="{X(x1 - 0.6):.1f}" y2="{Y(pos):.1f}" class="grid"/>')
        out.append(f'<circle cx="{X(x0 + 0.35):.1f}" cy="{Y(pos):.1f}" r="9" class="bubble"/>'
                   f'<text x="{X(x0 + 0.35):.1f}" y="{Y(pos) + 4:.1f}" class="gt">{E(name)}</text>')
    if mode == "foundation":
        for f in doc["footings"]:
            cls = "foot" + ("" if f["status"] == "ok" else " fail")
            s = f.get("strap")
            if s:       # the strap beam under the pads, drawn first so the pads sit over it
                dx, dy = s["x2"] - s["x1"], s["y2"] - s["y1"]
                n = math.hypot(dx, dy) or 1.0
                ox, oy = -dy / n * s["b"] / 2, dx / n * s["b"] / 2
                pts = [(s["x1"] + ox, s["y1"] + oy), (s["x2"] + ox, s["y2"] + oy), (s["x2"] - ox, s["y2"] - oy), (s["x1"] - ox, s["y1"] - oy)]
                out.append('<polygon points="' + " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in pts) + f'" class="{cls}"/>')
            for poly in f.get("outlines") or [[[f["x"] - f["Bx"] / 2, f["y"] - f["By"] / 2], [f["x"] + f["Bx"] / 2, f["y"] - f["By"] / 2],
                                              [f["x"] + f["Bx"] / 2, f["y"] + f["By"] / 2], [f["x"] - f["Bx"] / 2, f["y"] + f["By"] / 2]]]:
                out.append('<polygon points="' + " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in poly) + f'" class="{cls}"/>')
            ys_f = [p[1] for poly in (f.get("outlines") or []) for p in poly] or [f["y"] - f["By"] / 2]
            label = f'{f["Bx"] * 1000:.0f}x{f["By"] * 1000:.0f}x{f["D"]:.0f}' if f.get("type", "fdn.isolated.pad") in (
                "fdn.isolated.pad", "fdn.combined.rect") else {"fdn.strap": "strap", "fdn.combined.trapezoidal": "trapezoid", "fdn.raft.flat": "raft",
                                                       "fdn.strip.column": "strip", "fdn.pile.cap": "piles"}[f["type"]]
            out.append(f'<text x="{X(f["x"]):.1f}" y="{Y(min(ys_f)) - 4:.1f}" class="lbl">{E(f["id"])} {label}</text>')
    else:
        for s in doc["slabs"]:
            if s["level"] != level:
                continue
            cls = "slab" + (" cant" if s["kind"] == "cantilever" else "") + ("" if s["status"] == "ok" else " fail")
            out.append(f'<rect x="{X(s["x0"]):.1f}" y="{Y(s["y1"]):.1f}" width="{(s["x1"] - s["x0"]) * px:.1f}" '
                       f'height="{(s["y1"] - s["y0"]) * px:.1f}" class="{cls}"/>')
            out.append(f'<text x="{X((s["x0"] + s["x1"]) / 2):.1f}" y="{Y((s["y0"] + s["y1"]) / 2) + 3:.1f}" '
                       f'class="slt">{E(s["id"])} · {s["D"]:.0f}</text>')
        for b in doc["beams"]:
            lv = next((l for l in b["levels"] if l["level"] == level), None)
            if not lv:
                continue
            w = max(lv["b"] / 1000 * px, 2)
            u = lv.get("section_util") or 0.0
            cls = "beam fail" if lv["status"] != "ok" else ("beam hi" if u > 1.0 else "beam")
            out.append(f'<line x1="{X(b["x1"]):.1f}" y1="{Y(b["y1"]):.1f}" x2="{X(b["x2"]):.1f}" y2="{Y(b["y2"]):.1f}" '
                       f'class="{cls}" style="stroke-width:{w:.1f}"/>')
            mx, my = X((b["x1"] + b["x2"]) / 2), Y((b["y1"] + b["y2"]) / 2)
            horiz = abs(b["y1"] - b["y2"]) < 1e-6
            rot = "" if horiz else f' transform="rotate(-90 {mx - 7:.1f} {my:.1f})"'
            out.append(f'<text x="{mx if horiz else mx - 7:.1f}" y="{my - 6 if horiz else my:.1f}" class="bl"{rot}>'
                       f'{E(b["id"])} {lv["b"]:.0f}x{lv["D"]:.0f}</text>')
        for p in doc["panels"]:
            if p["kind"] in ("stair", "lift"):
                out.append(f'<text x="{X((p["x0"] + p["x1"]) / 2):.1f}" y="{Y((p["y0"] + p["y1"]) / 2) + 3:.1f}" '
                           f'class="slt muted">{E(p["label"] or p["kind"].upper())}</text>')
    for c in cols:
        st = next((s for s in c["storeys"] if s["level"] == level), c["storeys"][0] if c["storeys"] else None)
        bad = st and st["status"] != "ok"
        out.append(f'<rect x="{X(c["x"] - c["b"] / 2):.1f}" y="{Y(c["y"] + c["d"] / 2):.1f}" width="{c["b"] * px:.1f}" '
                   f'height="{c["d"] * px:.1f}" class="col{" fail" if bad else ""}"/>')
        out.append(f'<text x="{X(c["x"] + c["b"] / 2) + 2:.1f}" y="{Y(c["y"] + c["d"] / 2) - 2:.1f}" class="cl">{E(c["id"])}</text>')
    out.append("</svg>")
    return "".join(out)


def _bars(rows, key_label, key_val, limit=None, fmt="{:.4f}", unit=""):
    if not rows:
        return ""
    vmax = max([r[key_val] for r in rows] + ([limit] if limit else []))
    h = 22 * len(rows) + 10
    out = [f'<svg viewBox="0 0 520 {h}" class="chart" role="img">']
    for i, r in enumerate(rows):
        w = 340 * r[key_val] / vmax if vmax else 0
        y = 6 + 22 * i
        over = limit is not None and r[key_val] > limit
        out.append(f'<text x="118" y="{y + 12}" class="cl2">{E(str(r[key_label]))}</text>'
                   f'<rect x="124" y="{y}" width="{w:.1f}" height="15" class="bar{" over" if over else ""}"/>'
                   f'<text x="{128 + w:.1f}" y="{y + 12}" class="cl3">{fmt.format(r[key_val])}{unit}</text>')
    if limit:
        lx = 124 + 340 * limit / vmax
        out.append(f'<line x1="{lx:.1f}" y1="0" x2="{lx:.1f}" y2="{h}" class="limit"/>'
                   f'<text x="{lx + 3:.1f}" y="{h - 2}" class="cl3">limit {fmt.format(limit)}</text>')
    out.append("</svg>")
    return "".join(out)


def _checks(checks):
    li = []
    for c in checks:
        mark = "✓" if c["ok"] else ("!" if c.get("warn") else "✗")
        li.append(f'<li class="{"ok" if c["ok"] else "bad"}"><b>{mark}</b> {E(c["text"])}</li>')
    return f'<ul class="checks">{"".join(li)}</ul>'


CSS = """
:root{--ink:#1d2329;--mute:#5d6873;--line:#d8dde2;--soft:#f4f6f8;--acc:#1f5f8b;--ok:#1d7a46;--bad:#b3261e;--warn:#9a6700}
*{box-sizing:border-box}body{font:13px/1.45 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);margin:0;background:#fff}
main{max-width:1120px;margin:0 auto;padding:24px 28px 80px}
h1{font-size:24px;margin:8px 0 2px}h2{font-size:18px;margin:34px 0 10px;padding-top:10px;border-top:2px solid var(--ink)}
h3{font-size:14px;margin:20px 0 8px}p{margin:6px 0}.mute{color:var(--mute)}
.banner{background:#fff4d6;border:1px solid #e3c46a;color:#5a4300;padding:10px 14px;border-radius:6px;margin:14px 0;font-weight:600}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:14px 0}
.card{border:1px solid var(--line);border-radius:8px;padding:10px 12px}.card b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
.card span{color:var(--mute);font-size:12px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}th{background:var(--soft);font-weight:600;font-size:12px}
tr.bad td{background:#fdecea}tr.hi td{background:#fff8e1}
.pill{display:inline-block;padding:0 7px;border-radius:9px;font-size:11px;font-weight:700}.pill.ok{background:#e3f4ea;color:var(--ok)}.pill.bad{background:#fdecea;color:var(--bad)}
.sev-error{color:var(--bad);font-weight:700}.sev-warning{color:var(--warn);font-weight:700}.sev-info{color:var(--mute);font-weight:700}
details{border:1px solid var(--line);border-radius:6px;margin:6px 0;padding:4px 10px}summary{cursor:pointer;font-weight:600}
ul.checks{list-style:none;padding-left:4px;margin:4px 0}ul.checks li.bad{color:var(--bad)}ul.checks li.ok b{color:var(--ok)}
svg.plan{width:100%;height:auto;border:1px solid var(--line);border-radius:6px;background:#fcfdfd}
.grid{stroke:#c0392b;stroke-dasharray:6 3 1 3;stroke-width:.7}.bubble{fill:#fff;stroke:#c0392b}.gt{font-size:10px;text-anchor:middle;fill:#c0392b}
.col{fill:#3b4650}.col.fail{fill:var(--bad)}.cl{font-size:8px;fill:#3b4650}.beam{stroke:#7fa7c4;stroke-linecap:butt}.beam.hi{stroke:#d9a21b}.beam.fail{stroke:var(--bad)}
.bl{font-size:7.5px;fill:#1f4d6e;text-anchor:middle}.slab{fill:#eef4f8;stroke:none}.slab.cant{fill:#f3efe2}.slab.fail{fill:#fdecea}
.slt{font-size:9px;text-anchor:middle;fill:#4c5966}.slt.muted{fill:#9aa5ae}.foot{fill:#e7f2ea;stroke:#3c8d5a}.foot.fail{fill:#fdecea;stroke:var(--bad)}
.lbl{font-size:8px;text-anchor:middle;fill:#2d6a43}svg.chart{width:100%;max-width:640px}.bar{fill:#7fa7c4}.bar.over{fill:var(--bad)}
.limit{stroke:var(--bad);stroke-dasharray:3 2}.cl2{font-size:11px;text-anchor:end;fill:var(--ink)}.cl3{font-size:10px;fill:var(--mute)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}.sign td{height:34px}
.legend span{display:inline-block;margin-right:14px}.sw{display:inline-block;width:12px;height:8px;margin-right:4px;vertical-align:middle}
@media print{main{padding:0}h2{break-before:page}details{border:none}details>summary{display:none}.no-print{display:none}}
@media (max-width:760px){.two{grid-template-columns:1fr}}
"""


def build(doc: dict, sched: dict, boq: dict, bbs) -> str:
    p = doc["project"]
    sm = doc["summary"]
    basis = p["basis"]
    levels = p["levels"]
    an = doc["analysis"]
    seis = an["seismic"]
    fails = sm["fails"]
    nfail = sum(fails.values())
    framing_levels = [l["name"] for l in levels if any(any(x["level"] == l["name"] for x in b["levels"]) for b in doc["beams"])]
    typical = next((l for l in framing_levels if l not in ("Plinth",)), framing_levels[0])
    H = []
    a = H.append
    a(f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
      f"<title>Structural design report – {E(p['name'])}</title><style>{CSS}</style></head><body><main>")
    a(f"<p class='mute'>Stambh3D {E(doc['engine_version'])} · generated {E(doc['generated'])}</p>")
    a(f"<h1>Structural design report – {E(p['name'])}</h1>")
    a(f"<div class='banner'>DRAFT – computer-generated preliminary design. It must be checked, completed and signed by a "
      f"registered structural engineer before any use for construction. Code tables used by the engine are marked for "
      f"verification against licensed BIS copies.</div>")
    verdict = "All members pass" if nfail == 0 else f"{nfail} member designs fail"
    a("<div class='cards'>"
      f"<div class='card'><b>{E(verdict)}</b><span>{'converged' if sm['converged'] else 'not converged'} in {sm['iterations']} iterations</span></div>"
      f"<div class='card'><b>{sm['counts']['columns']}</b><span>columns · {sm['counts']['beam_spans']} beam spans</span></div>"
      f"<div class='card'><b>{sm['T1']:.2f} s</b><span>fundamental period T1</span></div>"
      f"<div class='card'><b>{sm['VB_X']:.0f} kN</b><span>design base shear (X) · W {sm['W']:.0f} kN</span></div>"
      f"<div class='card'><b>{sm['max_drift_ratio']:.4f}</b><span>max storey drift ratio (limit 0.004)</span></div>"
      f"<div class='card'><b>{boq['concrete_m3']:.0f} m³</b><span>RCC · steel {boq['steel_kg'] / 1000:.1f} t ({boq['kg_per_m3']:.0f} kg/m³)</span></div>"
      "</div>")

    # 1 basis -------------------------------------------------------------
    a("<h2>1 Design basis</h2>")
    rows = [
        ("Codes", "IS 456:2000, IS 13920:2016, IS 1893 (Part 1):2016, IS 875 (Parts 1–3), IS 2502"),
        ("Seismic", f"zone {basis['zone']}, soil type {basis['soil']}, I = {basis['importance']}, R = {basis['response_reduction']}, "
                    f"{basis['frame_type']} frame"),
        ("Wind", f"Vb = {basis['basic_wind_speed']} m/s, terrain category {basis['terrain']}, Cf = {basis['force_coefficient']}"),
        ("Concrete", f"columns M{basis['fck_column']:.0f}, beams M{basis['fck_beam']:.0f}, slabs M{basis['fck_slab']:.0f}, footings M{basis['fck_footing']:.0f}"),
        ("Steel", f"Fe{basis['fy']:.0f}D"),
        ("Clear cover (mm)", f"slab {basis['cover_slab']:.0f}, beam {basis['cover_beam']:.0f}, column {basis['cover_column']:.0f} (to main bars), footing {basis['cover_footing']:.0f}; exposure {basis['exposure']}"),
        ("Finishes", f"floor {basis['floor_finish']} kN/m², terrace {basis['terrace_finish']} kN/m², sunk fill {basis['sunk_fill']} kN/m², stair {basis['stair_dead']} kN/m²"),
        ("Foundation", f"net SBC {basis['sbc']:.0f} kN/m² (+{basis['sbc_seismic_increase'] * 100:.0f} % for seismic combinations), top of footing {basis['foundation_depth']} m below plinth"),
        ("Open storey", f"factor {basis['open_storey_factor']} on seismic forces of the open storey (IS 1893 cl 7.10)"),
        ("Slab thickness", ", ".join(f"{k} {v * 1000:.0f} mm" for k, v in p["slab_thickness"].items())),
    ]
    a(_table(["Item", "Value"], [[E(k), E(v)] for k, v in rows]))
    a("<h3>Levels</h3>")
    a(_table(["Level", "z (m)", "Kind", "Walls from sheet", "Storey height above (m)"],
             [[E(l["name"]), _f(l["z"]), E(l["kind"]), E(l["sheet"] or "-"), _f(l["storey_height"])] for l in levels]))

    # 2 drawings ----------------------------------------------------------
    a("<h2>2 Architectural input</h2>")
    rows = []
    for name, d in doc["drawings"].items():
        nop = sum(len(w["openings"]) for w in d["walls"])
        rows.append([E(name), str(len(d["walls"])), str(nop), str(len(d["labels"])),
                     E(", ".join(f"{k} ({len(v)})" for k, v in d["rects"].items()) or "-"),
                     E("; ".join(d["warnings"]) or "none")])
    a(_table(["Sheet", "Walls", "Openings", "Room labels", "Zones", "Reader warnings"], rows))

    # 3 scheme -------------------------------------------------------------
    a("<h2>3 Structural scheme</h2>")
    a(f"<p>{sm['counts']['columns']} columns on {len(doc['grids']['x'])} × {len(doc['grids']['y'])} grids; "
      f"beams on walls, frame-completion beams between aligned columns, secondary beams where walls meet beams. "
      f"Typical framing at <b>{E(typical)}</b> (beam width drawn to scale; amber = section working beyond Mu,lim "
      f"(doubly reinforced) or above 0.9 τc,max; red = fails):</p>")
    a(_svg_plan(doc, typical))
    sch = [n for n in doc["notes"] if n["code"].startswith("SCH")]
    if sch:
        a(_table(["Code", "Note"], [[E(n["code"]), E(n["message"])] for n in sch]))

    # 4 loads -------------------------------------------------------------
    a("<h2>4 Loads</h2>")
    gc = an["gravity_check"]
    a(f"<p>Gravity totals: DL {gc['DL']['applied']:,.0f} kN applied vs {gc['DL']['reactions']:,.0f} kN reactions; "
      f"LL {gc['LL']['applied']:,.0f} kN vs {gc['LL']['reactions']:,.0f} kN.</p>")
    pl = doc.get("panel_loads") or []
    if pl:
        agg = defaultdict(lambda: [0, 0.0, 0.0, set()])
        for r in pl:
            k = (r["level"], r["occupancy"], round(r["dead"], 2), round(r["live"], 2))
            agg[k][0] += 1
            agg[k][3].update(r.get("rooms") or [])
        rows = [[E(k[0]), E(k[1]), _f(k[2]), _f(k[3]), str(v[0]), E(", ".join(sorted(v[3]))[:90])]
                for k, v in sorted(agg.items(), key=lambda kv: ([l["name"] for l in levels].index(kv[0][0]), kv[0][1]))]
        a(_table(["Level", "Occupancy", "Dead incl. self-weight (kN/m²)", "Imposed (kN/m²)", "Panels", "Rooms"], rows))
    a("<p class='mute'>Walls are applied as line loads on beams (openings deducted, height to the soffit of the beam above); "
      "partitions thinner than 200 mm as an equivalent slab load; tank, stair and lift loads as listed in the notes. "
      "Load combinations: 1.5(DL+LL); 1.2(DL+LL±E); 1.5(DL±E); 0.9DL±1.5E with E = EX±0.3EY or 0.3EX±EY; wind likewise.</p>")

    # 5 analysis ----------------------------------------------------------
    a("<h2>5 Analysis</h2>")
    m3 = doc["model3d"]
    a(f"<p>3D frame, {len(m3['nodes'])} nodes and {len(m3['elements'])} elements; rigid floor diaphragms; columns fixed at the top of footing. "
      f"Cracked sections for lateral cases (beams 0.35 Ig, columns 0.70 Ig, IS 1893 cl 6.4.3.1); compatibility torsion in beams relieved (IS 456 cl 41.1).</p>")
    a("<h3>Modal analysis</h3>")
    a(_table(["Mode", "T (s)", "Mass X", "Mass Y", "Mass θz", "Cum. X", "Cum. Y", "Dominant"],
             [[str(md["mode"]), _f(md["T"], 3), _f(md["mx"], 3), _f(md["my"], 3), _f(md["mrz"], 3),
               _f(md["sum_x"], 3), _f(md["sum_y"], 3), E(md["dominant"])] for md in an["modal"]]))
    a("<h3>Seismic base shear (IS 1893)</h3>")
    rows = []
    for d in ("X", "Y"):
        s = seis[d]
        rows.append([d, _f(s["Ta"], 3), _f(s["Sa_g"], 3), _f(s["Ah"], 4), _f(s["VB_static"], 1), _f(s["VB_min"], 1),
                     _f(s["VB_rsa"], 1), _f(s["scale"], 3), _f(s["VB_design"], 1)])
    a(f"<p>Seismic weight W = {seis['W']:,.0f} kN (DL + 25/50 % LL), Z = {seis['Z']}, I = {seis['I']}, R = {seis['R']}.</p>")
    a(_table(["Dir", "Ta (s)", "Sa/g", "Ah", "VB static", "VB min (Table 7)", "VB RSA (CQC)", "RSA scale", "VB design (kN)"], rows))
    a("<div class='two'><div><h3>Storey shear (X)</h3>")
    a(_bars([{"l": r["level"], "v": r["V"]} for r in seis["X"]["storey_shear"]], "l", "v", fmt="{:.0f}", unit=" kN"))
    a("</div><div><h3>Storey drift ratio</h3>")
    a(_bars([{"l": d["storey"].split(" to ")[-1], "v": max(d["ratio_X"], d["ratio_Y"])} for d in an["drift"]], "l", "v",
            limit=0.004, fmt="{:.4f}"))
    a("</div></div>")
    a(_table(["Storey", "h (m)", "Drift X (mm)", "Ratio X", "Torsion ratio X", "Drift Y (mm)", "Ratio Y", "Torsion ratio Y", "Status"],
             [{"cells": [E(d["storey"]), _f(d["h"]), _f(d["drift_X"] * 1000, 1), _f(d["ratio_X"], 4), _f(d["torsion_X"], 2),
                         _f(d["drift_Y"] * 1000, 1), _f(d["ratio_Y"], 4), _f(d["torsion_Y"], 2), _status(d["ok"])],
               "_cls": "" if d["ok"] else "bad"} for d in an["drift"]]))
    w = an["wind"]
    a("<h3>Wind (IS 875-3, static)</h3>")
    a(_table(["Level", "h (m)", "pd X (kN/m²)", "pd Y (kN/m²)", "Fx (kN)", "Fy (kN)"],
             [[E(r["level"]), _f(r["h"]), _f(r["pd_x"], 3), _f(r["pd_y"], 3), _f(r["Fx"], 1), _f(r["Fy"], 1)] for r in w["rows"]]))
    a(f"<p>Wind base shear {w['Vx']:.0f} kN (X) and {w['Vy']:.0f} kN (Y) vs seismic {seis['X']['VB_design']:.0f} kN: "
      f"{'seismic governs' if seis['X']['VB_design'] > max(w['Vx'], w['Vy']) else 'wind governs'} the lateral design.</p>")
    if an.get("open_storey"):
        o = an["open_storey"]
        a(f"<p><b>Open storey.</b> The {E(o['storey'])} storey has {o['wall_ratio'] * 100:.0f} % of the infill of the storey above. "
          f"Its columns and the beams at {E(o['top'])} are designed for {basis['open_storey_factor']} × seismic forces (IS 1893 cl 7.10). "
          f"This drives the heavy stilt-storey columns; the engineer may adopt the alternative of the code clause "
          f"(e.g. stiff RC walls in the open storey) and re-run.</p>")

    # 6 design ------------------------------------------------------------
    a("<h2>6 Member design</h2>")
    a("<h3>6.1 Columns (IS 456 cl 39, IS 13920 cl 7)</h3>")
    a("<p>Biaxial check by the IS 456 cl 39.6 interaction at both ends of each storey, with minimum eccentricity and "
      "slenderness moments; capacity-design shear; confining hoops over lo; strong column / weak beam ΣMc ≥ 1.4 ΣMb.</p>")
    rows = []
    for t in sched["columns"]["types"]:
        for i, s in enumerate(t["storeys"]):
            rows.append({"cells": [E(t["type"]) if i == 0 else "", E(", ".join(t["columns"])) if i == 0 else "",
                                   E(s["storey"]), E(s["size"]), E(s["main"]), _f(s["p"]), E(s["ties"]), _f(s["util"]),
                                   _status(s["status"])],
                         "_cls": "bad" if s["status"] != "ok" else ("hi" if s["util"] > 0.95 else "")})
    a(_table(["Type", "Columns", "Storey", "Size (mm)", "Main bars", "p %", "Ties", "Util.", "Status"], rows))
    a("<details><summary>Column design checks, storey by storey</summary>")
    for c in doc["columns"]:
        a(f"<h3>{E(c['id'])} at ({c['x']:.2f}, {c['y']:.2f}) – {E(c['reason'])}</h3>")
        for s in c["storeys"]:
            g = s["governing"]
            gov = f"P {g['P']:.0f} kN, Mx {g['Mx']:.0f}, My {g['My']:.0f} kNm, {E(g['combo'])} ({E(g['end'])})" if g["P"] is not None else "-"
            size = f"Ø{s['b']:.0f}" if (c.get("shape") or {}).get("kind") == "circle" else f"{s['b']:.0f}×{s['d']:.0f}"
            a(f"<p><b>{E(s['storey'])}</b> {size}, {E(s['main'])}, ties {E(s['ties'])}; governing: {gov}</p>")
            a(_checks(s["checks"]))
    a("</details>")
    sc = doc.get("scwb") or []
    if sc:
        worst = sorted(sc, key=lambda s: s["ratio"])[:8]
        a("<p>Lowest strong-column/weak-beam ratios:</p>")
        a(_table(["Joint", "Dir", "ΣMc (kNm)", "ΣMb (kNm)", "Ratio", "Status"],
                 [[E(s["joint"]), E(s["dir"]), _f(s["Mc"], 0), _f(s["Mb"], 0), _f(s["ratio"]), _status(s["ok"])] for s in worst]))

    a("<h3>6.2 Beams (IS 456 Annex G, cl 40, 41; IS 13920 cl 6)</h3>")
    a("<p>Rectangular sections at the column faces and mid-span from the envelope of all combinations; torsion by equivalent moment and "
      "shear; IS 13920 steel limits and capacity-design shear 1.4(Mh,L+Mh,R)/Lc over each continuous beam line; deflection by L/d with kt.</p>")
    sec_u = {(lv["level"], b["id"]): lv.get("section_util") for b in doc["beams"] for lv in b["levels"]}
    a("<p class='mute'>Steel req/prov is the governing ratio of required to provided longitudinal steel. Section util. is "
      "max(Mu/Mu,lim, τv/0.9τc,max): above 1.0 the section is doubly reinforced or close to the shear ceiling "
      "(highlighted) – candidates for a deeper beam.</p>")
    for lvl in framing_levels:
        rows = []
        for r in sched["beams"]:
            if r["level"] != lvl:
                continue
            rows.append({"cells": [E(r["beam"]), E(r["size"]), str(r["clear_span"]), E(r["bottom"]), E(r["top_cont"]),
                                   E(r["top_left"]), E(r["top_right"]), E(r["stirrups_end"]), E(r["stirrups_mid"]),
                                   _f(r["util"]), _f(sec_u.get((lvl, r["beam"]))), _status(r["status"])],
                         "_cls": "bad" if r["status"] != "ok" else ("hi" if (sec_u.get((lvl, r["beam"])) or 0) > 1.0 else "")})
        nb = sum(1 for r in sched["beams"] if r["level"] == lvl and r["status"] != "ok")
        a(f"<details{' open' if nb else ''}><summary>{E(lvl)} – {len(rows)} beams{', ' + str(nb) + ' failing' if nb else ''}</summary>")
        a(_table(["Beam", "b × D", "Lc", "Bottom", "Top cont.", "Top L", "Top R", "Stirrups end", "Stirrups mid",
                  "Steel req/prov", "Section util.", "Status"], rows))
        a("</details>")
    a("<details><summary>Beam design checks</summary>")
    for b in doc["beams"]:
        for lv in b["levels"]:
            mu = lv["Mu"]
            a(f"<p><b>{E(lv['level'])}:{E(b['id'])}</b> {lv['b']:.0f}×{lv['D']:.0f}, Lc {lv['Lc']:.0f} mm – "
              f"Mu hog L/M/R {mu['L']['hog']:.0f}/{mu['M']['hog']:.0f}/{mu['R']['hog']:.0f}, sag {mu['L']['sag']:.0f}/{mu['M']['sag']:.0f}/{mu['R']['sag']:.0f} kNm; "
              f"Vu end {lv['Vu']['end']:.0f} kN (sway {lv['Vu']['sway']:.0f}); Tu {lv['Tu']:.1f} kNm</p>")
            a(_checks(lv["checks"]))
    a("</details>")

    a("<h3>6.3 Slabs (IS 456 Annex D, cl 24)</h3>")
    rows = [{"cells": [E(r["level"]), E(r["panel"]), E(r["label"]), str(r["lx"]), str(r["ly"]), str(r["thickness"]), E(r["case"]),
                       E(r["bottom_x"]), E(r["bottom_y"]), E(r["top_x"]), E(r["top_y"]), _status(r["status"])],
             "_cls": "bad" if r["status"] != "ok" else ""} for r in sched["slabs"]]
    a(f"<details><summary>{len(rows)} slab panels</summary>")
    a(_table(["Level", "Panel", "Room", "lx", "ly", "D", "Case", "Bottom X", "Bottom Y", "Top X", "Top Y", "Status"], rows))
    a("</details>")
    if any(s.get("rib") for s in doc["slabs"]):
        a("<p>Ribbed and waffle slabs (IS 456 cl 30): the moments and shears of the solid slab they replace, taken by each rib as its spacing's "
          "share; bars are given per rib (bottom bars in a T rib, top bars in the rib alone, or in a solid band over a support where the rib "
          "cannot carry the hogging moment), with the topping mesh in both directions. A waffle on columns takes its moments from the direct "
          "design method and has solid heads round the columns.</p>")
    if sched.get("punching"):
        a("<p>Flat slabs: direct design method (cl 31.4) with the column strip (CS) and middle strip (MS) shares of cl 31.5.5; "
          "punching shear (cl 31.6) with the moment transferred by eccentricity of shear. Every connection:</p>")
        prow = [{"cells": [E(r["level"]), E(r["column"]), E(r["position"]), E(r["support"]), str(r["drop"]), str(r["d"]), str(r["V_kN"]),
                           f"{r['stress']:.2f}", f"{r['allowed']:.2f}", E(r["shear_reinforcement"]), _status(r["status"])],
                 "_cls": "bad" if r["status"] != "ok" else ""} for r in sched["punching"]]
        a(f"<details><summary>{len(prow)} punching checks</summary>")
        a(_table(["Level", "Column", "Position", "Support (mm)", "Drop", "d", "V (kN)", "Stress (N/mm2)", "ks tau_c", "Shear reinforcement", "Status"], prow))
        a("</details>")

    a("<h3>6.4 Footings (IS 456 cl 34)</h3>")
    a(f"<p>Isolated pad footings for the service-load envelope; seismic combinations checked on the Meyerhof effective area at "
      f"{(1 + basis['sbc_seismic_increase']) * 100:.0f} % SBC; depth governed by punching, one-way shear and bending. "
      "Where pads overlap, stand under 0.3 m apart, or cross the plot line, the engine designs a combined (rectangular or trapezoidal) "
      "or strap footing and gives the reason with each; the schedule's size column says which.</p>")
    a(_svg_plan(doc, "Foundation", mode="foundation"))
    a(_table(["Type", "Footings", "Columns", "L × B × D (mm)", "Bars along X", "Bars along Y", "Status"],
             [[E(r["type"]), E(r["footings"]), E(r["columns"]), E(r["size"]), E(r["bars_x"]), E(r["bars_y"]), _status(r["status"])]
              for r in sched["footings"]["rows"]]))
    a("<details><summary>Footing checks</summary>")
    for f in doc["footings"]:
        kind = {"fdn.combined.rect": "combined footing", "fdn.combined.trapezoidal": "trapezoidal combined footing",
                "fdn.strap": "strap footing", "fdn.raft.flat": "raft", "fdn.strip.column": "strip footing on springs",
                "fdn.pile.cap": "pile cap on bored piles"}.get(f.get("type"), "")
        cols = ", ".join(f.get("columns") or [f["column"]])
        a(f"<p><b>{E(f['id'])}</b>{' (' + kind + ')' if kind else ''} under {E(cols)}: P service {f['P_service']:.0f} kN, Pu {f['Pu']:.0f} kN"
          + (f"; {E(f['type_reason'])}" if f.get("type_source") == "auto" and kind else "") + "</p>")
        a(_checks(f["checks"]))
    a("</details>")

    # 7 quantities ---------------------------------------------------------
    a("<h2>7 Quantities</h2>")
    a(_table(["No", "Section", "Item", "Unit", "Quantity", "Note"],
             [[str(r["no"]), E(r["section"]), E(r["item"]), E(r["unit"]), _f(r["qty"]), E(r["note"])] for r in boq["rows"]]))
    a(f"<p>Indicators: {boq['concrete_m3_per_m2']:.3f} m³ RCC and {boq['steel_kg_per_m2']:.1f} kg steel per m² of slab area "
      f"({boq['slab_area_m2']:.0f} m²); {boq['kg_per_m3']:.0f} kg steel per m³ RCC.</p>")
    dias = sorted(boq["steel_by_dia"])
    a("<h3>Steel by member and diameter (kg, from the BBS)</h3>")
    rows = []
    for typ, m in boq["steel_by_type"].items():
        rows.append([E(typ)] + [_f(m.get(d), 0) if m.get(d) else "" for d in dias] + [_f(sum(m.values()), 0)])
    rows.append(["<b>Total</b>"] + [f"<b>{boq['steel_by_dia'][d]:,.0f}</b>" for d in dias] + [f"<b>{boq['steel_kg']:,.0f}</b>"])
    a(_table(["Member"] + [f"{d} mm" for d in dias] + ["Total"], rows))
    a(f"<p class='mute'>Bar bending schedule: {len(bbs.rows)} bar marks in <code>bbs.csv</code>. Conventions: "
      + E(" ".join(l.strip("- ") for l in (bbs_conventions() or []))) + "</p>")
    a("<p class='mute'>BOQ conventions: " + E(" ".join(c.strip("- ") for c in boq["conventions"])) + "</p>")

    # 8 notes -------------------------------------------------------------
    a("<h2>8 Notes and warnings</h2>")
    sev = Counter(n["severity"] for n in doc["notes"])
    a(f"<p>{sev.get('error', 0)} errors, {sev.get('warning', 0)} warnings, {sev.get('info', 0)} information notes.</p>")
    order = {"error": 0, "warning": 1, "info": 2}
    a(_table(["Severity", "Code", "Message"],
             [[f"<span class='sev-{E(n['severity'])}'>{E(n['severity'].upper())}</span>", E(n["code"]), E(n["message"])]
              for n in sorted(doc["notes"], key=lambda n: order.get(n["severity"], 3))]))

    # 9 limitations -------------------------------------------------------
    a("<h2>9 Limitations and verification</h2>")
    a("<ol>" + "".join(f"<li>{E(x)}</li>" for x in doc["limitations"]) + "</ol>")
    a("<h3>Iteration history</h3>")
    a(_table(["Iteration", "T1 (s)", "W (kN)", "Fails (beams / columns / slabs)", "Changes"],
             [[str(h["iteration"]), _f(h["T1"], 3), _f(h["W"], 0),
               f"{h['fails']['beams']} / {h['fails']['columns']} / {h['fails']['slabs']}",
               E(", ".join(h["changes"][:14]) + (f" … (+{len(h['changes']) - 14})" if len(h["changes"]) > 14 else "") or "none")]
              for h in doc["history"]]))
    a("<h3>Engineer's review</h3>")
    a("<p>Checked against: architectural drawings, soil investigation report, load assumptions, analysis model, member design, detailing.</p>")
    a("<table class='sign'><tbody><tr><td>Name</td><td></td><td>Registration no.</td><td></td></tr>"
      "<tr><td>Signature</td><td></td><td>Date</td><td></td></tr></tbody></table>")
    a("</main></body></html>")
    return "".join(H)


def bbs_conventions():
    from . import bbs as _b
    doc = (_b.__doc__ or "").strip().splitlines()
    return [l for l in doc[3:] if l.strip()]
