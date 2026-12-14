from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from .workspace import WorkspaceError

SNAPSHOT_DIR = Path(".agentbhai") / "snapshots"


class Snapshot:
    """Saves each file's original state the first time an agent run touches it."""

    def __init__(self, root: Path, label: str) -> None:
        self.root = root
        self.id = f"{datetime.now():%Y%m%d-%H%M%S-%f}"
        self.dir = root / SNAPSHOT_DIR / self.id
        self.label = label
        self.entries: list[dict] = []

    def save(self, path: Path) -> None:
        relative = path.relative_to(self.root).as_posix()
        if any(entry["path"] == relative for entry in self.entries):
            return
        entry = {"path": relative, "existed": path.is_file()}
        if entry["existed"]:
            backup = self.dir / "files" / str(len(self.entries))
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup)
            entry["backup"] = backup.relative_to(self.dir).as_posix()
        self.entries.append(entry)
        self.dir.mkdir(parents=True, exist_ok=True)
        manifest = {"id": self.id, "label": self.label, "created": datetime.now().isoformat(timespec="seconds"),
                    "restored": False, "files": self.entries}
        (self.dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _manifests(root: Path) -> list[dict]:
    base = root / SNAPSHOT_DIR
    if not base.is_dir():
        return []
    manifests = []
    for path in sorted(base.glob("*/manifest.json")):
        try:
            manifests.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return manifests


def list_snapshots(root: Path) -> list[dict]:
    return _manifests(root)


def undo(root: Path, snapshot_id: str | None = None) -> tuple[str, list[str]]:
    """Restore the newest unrestored snapshot (or a named one); returns its id and restored paths."""
    candidates = [m for m in _manifests(root) if not m.get("restored")]
    if snapshot_id:
        candidates = [m for m in candidates if m.get("id") == snapshot_id]
    if not candidates:
        raise WorkspaceError("No snapshot to undo." if not snapshot_id else f"No unrestored snapshot '{snapshot_id}'.")
    manifest = candidates[-1]
    snapshot_dir = root / SNAPSHOT_DIR / manifest["id"]
    restored = []
    for entry in reversed(manifest["files"]):
        target = (root / entry["path"]).resolve()
        if not target.is_relative_to(root):
            raise WorkspaceError(f"Snapshot path escapes the workspace: {entry['path']}")
        if entry["existed"]:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snapshot_dir / entry["backup"], target)
        elif target.exists():
            target.unlink()
        restored.append(entry["path"])
    manifest["restored"] = True
    (snapshot_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest["id"], restored
