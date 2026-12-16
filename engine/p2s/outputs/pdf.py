"""PDF sheets (phase H3): the DXF drawings as one PDF with a page per sheet, through ezdxf's drawing add-on and matplotlib.

Matplotlib's backend is used, not PyMuPDF (AGPL). The PDF is vector, A3 landscape, black on white. It is slow (about two
seconds a sheet) and large (about a megabyte a sheet, the text is drawn as outlines), so it is made on request:
`p2s run --pdf`, `p2s pdf <folder>`, or `write_all(job, out, pdf=True)`. matplotlib is an optional dependency."""
from __future__ import annotations

import glob
import os

try:
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    AVAILABLE = True
except ImportError:                                            # pragma: no cover - only where matplotlib is not installed
    AVAILABLE = False

A3 = (16.54, 11.69)                                            # inches, landscape


def require():
    if not AVAILABLE:
        raise RuntimeError("PDF sheets need matplotlib: pip install matplotlib")


def _page(path: str):
    """One DXF file drawn on an A3 landscape figure, black on white."""
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    doc = ezdxf.readfile(path)
    fig = Figure(figsize=A3)
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.98])
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=True)
    return fig


def write(dxf_paths: list[str], pdf_path: str, title: str = "Structural drawings") -> dict:
    """One PDF with a page per DXF, in the order given; returns {path, pages}."""
    require()
    paths = [p for p in dxf_paths if p.lower().endswith(".dxf")]
    if not paths:
        raise ValueError("no DXF drawings to put in a PDF")
    os.makedirs(os.path.dirname(os.path.abspath(pdf_path)), exist_ok=True)
    with PdfPages(pdf_path, metadata={"Title": title, "Creator": "Stambh3D", "Subject": "DRAFT - not for construction"}) as pdf:
        for p in paths:
            pdf.savefig(_page(p))
    return {"path": pdf_path, "pages": len(paths)}


def sheets_in(folder: str) -> list[str]:
    """The DXF drawings of a folder (a run's drawings folder, or the out folder that holds one), by sheet number."""
    inner = os.path.join(folder, "drawings")
    return sorted(glob.glob(os.path.join(inner if os.path.isdir(inner) else folder, "*.dxf")))
