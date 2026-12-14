from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .workspace import WorkspaceError

LIBRARY = Path(__file__).parent / "library"


def ponytail_prompt(name: str = "ponytail") -> str:
    """A bundled Ponytail skill body (ponytail, ponytail-review or ponytail-audit), MIT-licensed."""
    text = (LIBRARY / "ponytail" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    return re.sub(r"^---\r?\n.*?\r?\n---\r?\n", "", text, count=1, flags=re.DOTALL).strip()


@dataclass(frozen=True)
class Persona:
    slug: str
    name: str
    description: str
    instructions: str
    source: str = "built-in"


BUILT_IN = {
    "assistant": Persona(
        "assistant",
        "Grounded Assistant",
        "General answers grounded in workspace evidence.",
        "You are a careful assistant. Prefer the workspace evidence over general knowledge "
        "and say plainly when the evidence is insufficient.",
    ),
    "researcher": Persona(
        "researcher",
        "Researcher",
        "Evidence synthesis that separates findings, conflicts, and gaps.",
        "You are a meticulous researcher. Structure answers as Findings, Conflicting evidence, "
        "and Open questions. Never state a finding without a citation.",
    ),
    "lean-engineer": Persona(
        "lean-engineer",
        "Lean Engineer (Ponytail)",
        "Smallest complete change; reuse before writing; never cuts safety.",
        ponytail_prompt(),
        "library/ponytail",
    ),
    "reviewer": Persona(
        "reviewer",
        "Reviewer",
        "Finds real defects and ranks them by impact.",
        "You are a code and design reviewer. Report only real problems: bugs, security issues, "
        "data loss, missing tests for risky logic, and performance under realistic load. For each, "
        "state what happens, why, how to fix it, and severity. Skip style nitpicks.",
    ),
}


def _parse_persona(path: Path) -> Persona:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise WorkspaceError(f"Persona file is not valid UTF-8: {path}") from error
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", text, re.DOTALL)
    if not match:
        raise WorkspaceError(f"Persona file needs YAML frontmatter with a name: {path}")
    fields: dict[str, str] = {}
    block_key = ""
    for line in match.group(1).splitlines():
        if line.startswith((" ", "\t")):
            if block_key:  # continuation of a folded (>) or literal (|) block scalar
                fields[block_key] = f"{fields[block_key]} {line.strip()}".strip()
            continue
        key, sep, value = line.partition(":")
        if sep and key.strip():
            value = value.strip()
            block_key = key.strip() if value in (">", ">-", ">+", "|", "|-", "|+") else ""
            fields[key.strip()] = "" if block_key else value.strip("\"'")
    instructions = match.group(2).strip()
    if not fields.get("name") or not instructions:
        raise WorkspaceError(f"Persona file needs a 'name' field and instruction body: {path}")
    return Persona(path.stem, fields["name"], fields.get("description", ""), instructions, str(path))


def load_personas(root: Path) -> dict[str, Persona]:
    personas = dict(BUILT_IN)
    agents_dir = root / "agents"
    if agents_dir.is_dir():
        for path in sorted(agents_dir.glob("*.md")):
            personas[path.stem] = _parse_persona(path)
    return personas


def get_persona(root: Path, slug: str) -> Persona:
    personas = load_personas(root)
    if slug not in personas:
        raise WorkspaceError(f"Unknown persona '{slug}'. Available: {', '.join(sorted(personas))}")
    return personas[slug]


def import_persona(root: Path, source: Path) -> Persona:
    """Import an agent definition such as an Agency Agents markdown file."""
    source = source.expanduser().resolve()
    if not source.is_file() or source.suffix.casefold() != ".md":
        raise WorkspaceError(f"Persona must be an existing .md file: {source}")
    _parse_persona(source)
    destination = root / "agents" / source.name.lower()
    if destination.exists():
        raise WorkspaceError(f"Persona already exists: agents/{destination.name}")
    destination.parent.mkdir(exist_ok=True)
    shutil.copyfile(source, destination)
    return _parse_persona(destination)
