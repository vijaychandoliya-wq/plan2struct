"""Saved projects with a revision history.

Each project is a folder ``projects/<id>/`` holding one file per save, ``rev-0001.json``,
``rev-0002.json``, ... Nothing is overwritten. A save names the revision it was based on; if
someone saved since, it is refused with a conflict, so two editors never silently undo each other.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .doc import SCHEMA, ProjectDoc

PROJECT_ID = re.compile(r"^[0-9a-f]{12}$")
REV_FILE = re.compile(r"^rev-(\d{4,})\.json$")
MAX_DOC = 5 * 1024 * 1024


class NotFound(LookupError):
    pass


class Invalid(ValueError):
    pass


class Conflict(Exception):
    def __init__(self, latest: int, base: int):
        super().__init__(f"the project was saved as revision {latest} since revision {base} was opened")
        self.latest = latest
        self.base = base


def _stamp(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")


def check_doc(doc: object) -> dict:
    """Validate a project@2 document; returns it unchanged (the stored file is what the client sent)."""
    if not isinstance(doc, dict):
        raise Invalid("send a project document (a JSON object)")
    if doc.get("schema") != SCHEMA:
        raise Invalid(f"only {SCHEMA} documents can be saved; got {doc.get('schema')!r}")
    if len(json.dumps(doc)) > MAX_DOC:
        raise Invalid(f"the document is larger than {MAX_DOC // 2 ** 20} MB")
    try:
        ProjectDoc.model_validate(doc)
    except ValueError as exc:
        raise Invalid(f"not a valid {SCHEMA} document: {exc}") from exc
    return doc


class ProjectStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._lock = threading.Lock()

    # ---- paths -------------------------------------------------------------------------------
    def _dir(self, pid: str) -> Path:
        if not PROJECT_ID.match(pid or ""):
            raise NotFound("unknown project")
        d = self.root / pid
        if not d.is_dir():
            raise NotFound("unknown project")
        return d

    @staticmethod
    def _revs(d: Path) -> list[tuple[int, Path]]:
        out = []
        for p in d.iterdir():
            m = REV_FILE.match(p.name)
            if m:
                out.append((int(m.group(1)), p))
        return sorted(out)

    def _latest(self, d: Path) -> tuple[int, Path]:
        revs = self._revs(d)
        if not revs:
            raise NotFound("the project has no saved revision")
        return revs[-1]

    @staticmethod
    def _write(d: Path, rev: int, doc: dict) -> Path:
        p = d / f"rev-{rev:04d}.json"
        tmp = d / f".rev-{rev:04d}.{uuid.uuid4().hex[:6]}.tmp"
        tmp.write_text(json.dumps(doc, indent=1))
        try:
            # never replace an existing revision
            os.link(tmp, p)
        except FileExistsError as exc:
            raise Conflict(rev, rev - 1) from exc
        finally:
            tmp.unlink(missing_ok=True)
        return p

    # ---- operations --------------------------------------------------------------------------
    def create(self, doc: object) -> dict:
        doc = dict(check_doc(doc))
        pid = uuid.uuid4().hex[:12]
        d = self.root / pid
        d.mkdir(parents=True)
        doc.update(id=pid, revision=1)
        p = self._write(d, 1, doc)
        return {"id": pid, "revision": 1, "name": doc["name"], "saved_at": _stamp(p)}

    def save(self, pid: str, doc: object) -> dict:
        """Save a new revision. ``doc['revision']`` is the revision the edit started from."""
        d = self._dir(pid)
        doc = dict(check_doc(doc))
        if doc.get("id") not in (None, pid):
            raise Invalid(f"the document belongs to project {doc.get('id')}, not {pid}")
        base = int(doc.get("revision") or 0)
        with self._lock:
            latest, _ = self._latest(d)
            if base != latest:
                raise Conflict(latest, base)
            doc.update(id=pid, revision=latest + 1)
            p = self._write(d, latest + 1, doc)
        return {"id": pid, "revision": latest + 1, "name": doc["name"], "saved_at": _stamp(p)}

    def get(self, pid: str, rev: int | None = None) -> dict:
        d = self._dir(pid)
        if rev is None:
            _, p = self._latest(d)
        else:
            p = d / f"rev-{rev:04d}.json"
            if rev < 1 or not p.is_file():
                raise NotFound(f"project {pid} has no revision {rev}")
        return json.loads(p.read_text())

    def revisions(self, pid: str) -> list[dict]:
        d = self._dir(pid)
        out = []
        for rev, p in self._revs(d):
            try:
                name = json.loads(p.read_text()).get("name", "")
            except (OSError, ValueError):
                name = ""
            out.append({"revision": rev, "name": name, "saved_at": _stamp(p), "bytes": p.stat().st_size})
        return out

    def list(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        out = []
        for d in self.root.iterdir():
            if not (d.is_dir() and PROJECT_ID.match(d.name)):
                continue
            revs = self._revs(d)
            if not revs:
                continue
            rev, p = revs[-1]
            try:
                name = json.loads(p.read_text()).get("name", "")
            except (OSError, ValueError):
                continue
            out.append({"id": d.name, "name": name, "revision": rev, "saved_at": _stamp(p)})
        return sorted(out, key=lambda r: r["saved_at"], reverse=True)
