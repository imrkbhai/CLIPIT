"""Access to third-party assets bundled under library/ (see THIRD_PARTY_NOTICES.md)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .personas import LIBRARY, Persona, _parse_persona
from .workspace import WorkspaceError

PERSONA_SOURCES = {"agency": LIBRARY / "agency", "ecc": LIBRARY / "ecc" / "agents",
                   "ig": LIBRARY / "igskill" / "skills", "mp": LIBRARY / "mpskills" / "skills"}
SKILL_SOURCES = {"ig", "mp"}
ICM_SCRIPTS = LIBRARY / "icm" / "scripts"
ICM_TEMPLATES = LIBRARY / "icm" / "assets" / "templates"
REFERENCES = LIBRARY / "references"


def list_references() -> list[tuple[str, int]]:
    return [(p.stem, p.stat().st_size) for p in sorted(REFERENCES.glob("*.md"))]


def add_reference(root: Path, name: str) -> Path:
    """Copy a bundled reference list into sources/ so search, ask and agent can use it."""
    source = REFERENCES / f"{name}.md"
    if not source.is_file():
        names = ", ".join(n for n, _ in list_references())
        raise WorkspaceError(f"Unknown reference '{name}'. References: {names}")
    target = root / "sources" / source.name
    if target.exists():
        raise WorkspaceError(f"Already in the workspace: sources/{source.name}")
    shutil.copyfile(source, target)
    return target


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    source: str
    division: str
    persona: Persona
    path: Path

    @property
    def stem(self) -> str:
        """Skill folders (ig/ig-reel/SKILL.md) are named by their folder, persona files by their file."""
        return self.path.parent.name if self.path.name == "SKILL.md" else self.path.stem


def catalog(source: str = "", query: str = "", division: str = "") -> list[CatalogEntry]:
    if source and source not in PERSONA_SOURCES:
        raise WorkspaceError(f"Unknown source '{source}'. Sources: {', '.join(PERSONA_SOURCES)}")
    terms = query.casefold().split()
    entries = []
    for name, base in PERSONA_SOURCES.items():
        if source and name != source:
            continue
        for path in sorted(base.rglob("SKILL.md" if name in SKILL_SOURCES else "*.md")):
            relative = path.relative_to(base).parts
            if name == "mp" and relative[0] == "in-progress":
                continue
            group = (path.parent.name if name == "agency" else relative[0] if name == "mp"
                     else "skills" if name == "ig" else "agents")
            if division and group != division:
                continue
            try:
                persona = _parse_persona(path)
            except WorkspaceError:
                continue
            stem = path.parent.name if path.name == "SKILL.md" else path.stem
            haystack = f"{stem} {persona.name} {persona.description}".casefold()
            if all(term in haystack for term in terms):
                entries.append(CatalogEntry(f"{name}/{stem}", name, group, persona, path))
    return entries


def install_personas(root: Path, ids: list[str], division: str = "") -> list[str]:
    """Copy catalog personas into the workspace's agents/ folder; returns the installed slugs."""
    chosen: list[CatalogEntry] = []
    if division:
        chosen = [e for e in catalog() if e.division == division]
        if not chosen:
            raise WorkspaceError(f"No division '{division}'. Run `agentbhai personas catalog`.")
    for item in ids:
        source, _, stem = item.partition("/")
        matches = [e for e in catalog(source if stem else "") if e.stem == (stem or source)]
        if not matches:
            raise WorkspaceError(f"No catalog persona '{item}'. Search with `agentbhai personas catalog <words>`.")
        chosen.extend(matches[:1])
    if not chosen:
        raise WorkspaceError("Name personas to install, or use --division.")

    agents = root / "agents"
    agents.mkdir(exist_ok=True)
    installed = []
    for entry in chosen:
        target = agents / f"{entry.stem.lower()}.md"
        if target.exists():
            continue
        shutil.copyfile(entry.path, target)
        installed.append(target.stem)
    return installed


def install_icm_tools(root: Path) -> list[str]:
    """Copy icm-architect's scripts into _tools/ and its templates into _templates/icm/ (existing files kept)."""
    copied = []
    for source, folder in ((ICM_SCRIPTS, root / "_tools"), (ICM_TEMPLATES, root / "_templates" / "icm")):
        folder.mkdir(parents=True, exist_ok=True)
        for path in sorted(source.iterdir()):
            target = folder / path.name
            if path.is_file() and not target.exists():
                shutil.copyfile(path, target)
                copied.append(target.relative_to(root).as_posix())
    return copied


def run_icm_script(root: Path, script: str, args: list[str]) -> int:
    names = sorted(p.stem for p in ICM_SCRIPTS.glob("*.py"))
    if script not in names:
        raise WorkspaceError(f"Unknown ICM script '{script}'. Scripts: {', '.join(names)}")
    install_icm_tools(root)
    # The scripts locate the workspace from their own folder, so run the copy inside _tools/.
    return subprocess.call([sys.executable, "-I", str(root / "_tools" / f"{script}.py"), *args], cwd=root)
