"""Load a project: a project@2 JSON file, a folder whose project.json is project@2, or a v1 folder
(project.json naming one DXF per architectural sheet).

Every route goes through the project document (p2s.doc), so the engine runs the same code from
there on whatever the input was.
"""
from __future__ import annotations

import json
from pathlib import Path

from .doc import SCHEMA, ProjectDoc, doc_from_v1, project_from_doc
from .model import Project


def read_doc(path: str | Path) -> ProjectDoc:
    """The project document for a JSON file or a project folder."""
    path = Path(path)
    cfg_path = path if path.is_file() else path / "project.json"
    try:
        cfg = json.loads(cfg_path.read_text())
    except json.JSONDecodeError as exc:
        raise ValueError(f"{cfg_path.name} is not valid JSON: {exc}") from exc
    if not isinstance(cfg, dict):
        raise ValueError(f"{cfg_path.name} must be a JSON object")
    if cfg.get("schema") == SCHEMA:
        return ProjectDoc.model_validate(cfg)
    if "schema" in cfg:
        raise ValueError(f"{cfg_path.name}: unknown schema {cfg['schema']!r}; expected {SCHEMA!r} or a v1 project.json")
    if path.is_file():
        raise ValueError(f"{path.name} is a v1 project.json; pass its folder, which holds the DXF sheets it names")
    return doc_from_v1(path, cfg)


def load(path: str | Path) -> tuple[ProjectDoc, Project]:
    doc = read_doc(path)
    return doc, project_from_doc(doc)


def load_project(path: str | Path) -> Project:
    return load(path)[1]
