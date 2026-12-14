from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .graph import build_graph, iter_files
from .loop import Completer
from .personas import Persona, ponytail_prompt
from .tools import compress
from .workspace import WorkspaceError

CODE_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".cs", ".rb", ".php", ".sh",
                 ".ps1", ".yml", ".yaml", ".json", ".toml", ".env", ".cfg", ".ini"}

_RULES = [
    ("private-key", "high", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("aws-access-key", "high", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", "high", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("hardcoded-secret", "high", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|token|access[_-]?key)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]")),
    ("shell-injection-risk", "medium", re.compile(r"shell\s*=\s*True")),
    ("dynamic-eval", "medium", re.compile(r"(?<![\w.])(?:eval|exec)\s*\(")),
    ("unsafe-deserialization", "medium", re.compile(r"pickle\.loads?\(|yaml\.load\((?![^)]*Loader)")),
    ("tls-verification-off", "medium", re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false")),
    ("pipe-to-shell", "medium", re.compile(r"(?:curl|wget|irm|iwr)\b[^\n|]*\|\s*(?:sh|bash|iex)\b")),
    ("sql-string-format", "medium", re.compile(
        r"(?i)execute\(\s*f?['\"][^'\"]*\b(?:select|insert|update|delete)\b[^'\"]*(?:\{|%s?['\"]\s*%)")),
]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    severity: str
    snippet: str


def _mask(text: str) -> str:
    return re.sub(r"(['\"])([^'\"]{4})[^'\"]{4,}(['\"])", r"\1\2****\3", text)


def scan_files(root: Path, files: list[Path]) -> list[Finding]:
    findings = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        relative = path.relative_to(root).as_posix()
        for number, line in enumerate(lines, 1):
            if "agentbhai: ignore" in line:
                continue
            for rule, severity, pattern in _RULES:
                if pattern.search(line):
                    findings.append(Finding(relative, number, rule, severity, _mask(line.strip())[:160]))
    order = {"high": 0, "medium": 1}
    return sorted(findings, key=lambda f: (order[f.severity], f.path, f.line))


def format_findings(findings: list[Finding]) -> str:
    return "\n".join(f"[{f.severity}] {f.path}:L{f.line} {f.rule}: {f.snippet}" for f in findings) or "None."


def git_diff(root: Path, base: str = "HEAD") -> tuple[str, list[Path]]:
    try:
        diff = subprocess.run(["git", "diff", base, "--"], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        names = subprocess.run(["git", "diff", "--name-only", base, "--"], cwd=root, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise WorkspaceError(f"git diff failed: {error}") from error
    if diff.returncode != 0:
        raise WorkspaceError(f"git diff failed: {diff.stderr.strip() or 'not a git repository?'}")
    files = [root / n for n in names.stdout.splitlines() if n.strip() and (root / n).is_file()]
    return diff.stdout, files


def _dependents(root: Path, files: list[Path]) -> str:
    """Code outside the change that calls into it: the part a diff-only review misses."""
    graph = build_graph(root)
    touched = {f.relative_to(root).as_posix() for f in files}
    nodes = {n["id"]: n for n in graph["nodes"]}
    lines = set()
    for edge in graph["edges"]:
        source, target = nodes.get(edge["source"]), nodes.get(edge["target"])
        if source and target and target["file"] in touched and source["file"] not in touched \
                and edge["relation"] in ("calls", "imports", "inherits"):
            lines.add(f"{source['id']} ({source['file']} L{source['line']}) {edge['relation']} {target['id']}")
    return "\n".join(sorted(lines)[:60]) or "None found."


REVIEW_INSTRUCTIONS = ponytail_prompt("ponytail-review") + (
    "\n\nAgentBhai supplies the change, the callers and importers outside it (from the code graph), "
    "and a regex security scanner's findings. Confirm or dismiss each scanner finding."
)


def review(root: Path, router: Completer | None, persona: Persona, paths: list[str], use_git: bool,
           base: str = "HEAD") -> tuple[list[Finding], str | None]:
    if use_git:
        diff, files = git_diff(root, base)
        if not diff.strip():
            raise WorkspaceError(f"No changes against {base} to review.")
        body = f"Diff against {base}:\n```diff\n{compress(diff, 24000)}\n```"
    else:
        if not paths:
            raise WorkspaceError("Give files to review, or use --git to review uncommitted changes.")
        files = []
        for relative in paths:
            target = (root / relative).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise WorkspaceError(f"Not a file inside the workspace: {relative}")
            files.append(target)
        body = "\n\n".join(
            f"File {f.relative_to(root).as_posix()}:\n```\n{compress(f.read_text(encoding='utf-8', errors='replace'), 12000)}\n```"
            for f in files)
    findings = scan_files(root, files)
    if router is None:
        return findings, None
    messages = [
        {"role": "system", "content": f"{persona.instructions}\n\n{REVIEW_INSTRUCTIONS}"},
        {"role": "user", "content": f"{body}\n\nCallers and importers outside the change:\n"
                                    f"{_dependents(root, files)}\n\nSecurity scanner findings:\n"
                                    f"{format_findings(findings)}"},
    ]
    return findings, router.complete(messages).text


def audit_map(root: Path) -> tuple[str, list[Finding]]:
    graph = build_graph(root)
    code_files = iter_files(root, CODE_SUFFIXES)
    findings = scan_files(root, code_files)
    degree: dict[str, int] = {}
    imported = set()
    for edge in graph["edges"]:
        if edge["relation"] != "contains":
            degree[edge["source"]] = degree.get(edge["source"], 0) + 1
            degree[edge["target"]] = degree.get(edge["target"], 0) + 1
        if edge["relation"] == "imports":
            imported.add(edge["target"])
    modules = [n for n in graph["nodes"] if n["kind"] == "module"]
    entry_points = [m["file"] for m in modules if m["id"] not in imported and not m["file"].startswith("test")]
    hubs = sorted(degree.items(), key=lambda kv: -kv[1])[:15]
    by_suffix: dict[str, int] = {}
    for f in code_files:
        by_suffix[f.suffix] = by_suffix.get(f.suffix, 0) + 1
    tests = [f for f in code_files if "test" in f.name.casefold()]
    text = (
        f"Files by type: {', '.join(f'{k} {v}' for k, v in sorted(by_suffix.items())) or 'none'}\n"
        f"Test files: {len(tests)}\n"
        f"Python modules: {len(modules)}; definitions: {len(graph['nodes']) - len(modules)}\n"
        f"Likely entry points (not imported by other modules): {', '.join(entry_points[:20]) or 'none'}\n"
        "Most connected symbols (change these carefully):\n"
        + ("\n".join(f"  {node} ({count} links)" for node, count in hubs) or "  none")
        + (f"\nParse errors: {'; '.join(graph['errors'][:10])}" if graph["errors"] else "")
    )
    return text, findings


AUDIT_INSTRUCTIONS = ponytail_prompt("ponytail-audit") + (
    "\n\nIn this run you cannot open files: you get a structure map built from the code graph and a regex "
    "security scanner's findings. Rank from that evidence, and list under 'Not checked' what would need "
    "reading the code to confirm."
)


def audit(root: Path, router: Completer | None, persona: Persona) -> tuple[str, list[Finding], str | None]:
    structure, findings = audit_map(root)
    if router is None:
        return structure, findings, None
    messages = [
        {"role": "system", "content": f"{persona.instructions}\n\n{AUDIT_INSTRUCTIONS}"},
        {"role": "user", "content": f"Structure map:\n{structure}\n\nScanner findings:\n"
                                    f"{compress(format_findings(findings), 12000)}"},
    ]
    return structure, findings, router.complete(messages).text
