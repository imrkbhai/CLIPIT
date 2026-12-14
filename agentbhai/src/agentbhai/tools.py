from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .graph import explain, load_graph
from .providers import ProviderConfig
from .semantic import find_evidence
from .snapshots import Snapshot

_PROTECTED = {".agentbhai", ".git"}
_SHELL_META = ("&", "|", ";", ">", "<", "`", "$(", "\n", "\r")
_MAX_READ_LINES = 400


class ToolError(Exception):
    """A tool call was invalid or refused; the message goes back to the model."""


def compress(text: str, limit: int = 6000) -> str:
    """Keep the head and tail of large tool output so it stays useful without flooding context."""
    if len(text) <= limit:
        return text
    head, tail = text[: limit * 3 // 5], text[-(limit * 2 // 5):]
    return f"{head}\n... [{len(text) - len(head) - len(tail)} characters omitted] ...\n{tail}"


@dataclass
class ToolContext:
    root: Path
    approve: Callable[[str], bool]
    snapshot: Snapshot
    allowed_commands: list[str] = field(default_factory=list)
    auto_approve_writes: bool = False
    command_timeout: int = 120
    embedder: ProviderConfig | None = None

    def path(self, relative: str, for_write: bool = False) -> Path:
        if not isinstance(relative, str) or not relative.strip():
            raise ToolError("path must be a non-empty string relative to the workspace")
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root):
            raise ToolError(f"path escapes the workspace: {relative}")
        if for_write and _PROTECTED.intersection(target.relative_to(self.root).parts):
            raise ToolError(f"writing inside {', '.join(sorted(_PROTECTED))} is not allowed")
        return target

    def command_allowed(self, command: str) -> bool:
        if any(token in command for token in _SHELL_META):
            return False
        return any(command == prefix or command.startswith(prefix + " ") for prefix in self.allowed_commands)


def _search(ctx: ToolContext, query: str, limit: int = 5) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ToolError("query must be a non-empty string")
    hits = find_evidence(ctx.root, query, max(1, min(int(limit), 20)), ctx.embedder)
    return "\n".join(f"[{h.path}:L{h.line}] {h.text}" for h in hits) or "No matches."


def _list_files(ctx: ToolContext, path: str = ".", pattern: str = "*") -> str:
    base = ctx.path(path)
    if not base.is_dir():
        raise ToolError(f"not a directory: {path}")
    entries = []
    for item in sorted(base.rglob(pattern)):
        relative = item.relative_to(ctx.root)
        if _PROTECTED.intersection(relative.parts) or "__pycache__" in relative.parts:
            continue
        entries.append(relative.as_posix() + ("/" if item.is_dir() else ""))
        if len(entries) >= 200:
            entries.append("... (truncated at 200 entries)")
            break
    return "\n".join(entries) or "No files."


def _read_file(ctx: ToolContext, path: str, start: int = 1, end: int | None = None) -> str:
    target = ctx.path(path)
    if not target.is_file():
        raise ToolError(f"not a file: {path}")
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as error:
        raise ToolError(f"not a UTF-8 text file: {path}") from error
    start = max(1, int(start))
    end = min(len(lines), int(end) if end else start + _MAX_READ_LINES - 1, start + _MAX_READ_LINES - 1)
    numbered = "\n".join(f"{n}: {lines[n - 1]}" for n in range(start, end + 1))
    more = f"\n(file has {len(lines)} lines; showing {start}-{end})" if end < len(lines) or start > 1 else ""
    return (numbered or "(empty file)") + more


def _approve_write(ctx: ToolContext, description: str) -> None:
    if not ctx.auto_approve_writes and not ctx.approve(description):
        raise ToolError("the user declined this change")


def _write_file(ctx: ToolContext, path: str, content: str) -> str:
    if not isinstance(content, str):
        raise ToolError("content must be a string")
    target = ctx.path(path, for_write=True)
    action = "overwrite" if target.exists() else "create"
    _approve_write(ctx, f"{action} {path} ({len(content.splitlines())} lines)")
    ctx.snapshot.save(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"{action}d {path} (undo with `agentbhai undo {ctx.snapshot.id}`)"


def _replace_in_file(ctx: ToolContext, path: str, old: str, new: str) -> str:
    target = ctx.path(path, for_write=True)
    if not target.is_file():
        raise ToolError(f"not a file: {path}")
    text = target.read_text(encoding="utf-8")
    count = text.count(old) if old else 0
    if count != 1:
        raise ToolError(f"'old' must match exactly once; it matched {count} times")
    _approve_write(ctx, f"edit {path}:\n--- old\n{compress(old, 800)}\n+++ new\n{compress(new, 800)}")
    ctx.snapshot.save(target)
    target.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"edited {path} (undo with `agentbhai undo {ctx.snapshot.id}`)"


def _run_command(ctx: ToolContext, command: str) -> str:
    if not isinstance(command, str) or not command.strip():
        raise ToolError("command must be a non-empty string")
    if not ctx.command_allowed(command) and not ctx.approve(f"run command: {command}"):
        raise ToolError("the user declined this command")
    try:
        # Runs only after allowlist match (no shell metacharacters) or explicit user approval.
        result = subprocess.run(command, shell=True, cwd=ctx.root, capture_output=True, text=True,  # agentbhai: ignore
                                encoding="utf-8", errors="replace", timeout=ctx.command_timeout)
    except subprocess.TimeoutExpired:
        return f"command timed out after {ctx.command_timeout}s"
    return compress(f"exit code {result.returncode}\n{(result.stdout + result.stderr).strip()}")


def _graph(ctx: ToolContext, name: str) -> str:
    return explain(load_graph(ctx.root), name)


TOOLS: dict[str, tuple[str, dict[str, str], Callable[..., str]]] = {
    "search": ("Find workspace lines matching words", {"query": "str", "limit": "int?"}, _search),
    "list_files": ("List files under a folder", {"path": "str?", "pattern": "str? glob"}, _list_files),
    "read_file": ("Read numbered lines of a text file", {"path": "str", "start": "int?", "end": "int?"},
                  _read_file),
    "write_file": ("Create or overwrite a file (user approves; snapshotted)", {"path": "str", "content": "str"},
                   _write_file),
    "replace_in_file": ("Replace one exact occurrence of text (user approves; snapshotted)",
                        {"path": "str", "old": "str", "new": "str"}, _replace_in_file),
    "run_command": ("Run a shell command in the workspace (allowlisted or user-approved)", {"command": "str"},
                    _run_command),
    "code_graph": ("Explain a Python symbol: definition, callers, callees, imports", {"name": "str"}, _graph),
}
READ_ONLY_TOOLS = {"search", "list_files", "read_file", "code_graph"}


def describe_tools() -> str:
    return "\n".join(
        f"- {name}({', '.join(f'{k}: {v}' for k, v in args.items())}): {summary}"
        for name, (summary, args, _) in TOOLS.items()
    )


def input_schema(spec: dict[str, str]) -> dict:
    """JSON Schema for a tool's arguments; '?' marks optional, 'int' maps to integer."""
    properties = {}
    for key, kind in spec.items():
        entry = {"type": "integer" if kind.startswith("int") else "string"}
        hint = kind.replace("?", "").split(maxsplit=1)
        if len(hint) > 1:
            entry["description"] = hint[1]
        properties[key] = entry
    return {"type": "object", "properties": properties,
            "required": [k for k, v in spec.items() if "?" not in v], "additionalProperties": False}


def tool_schemas() -> list[dict]:
    """OpenAI/Ollama function-calling definitions for every tool."""
    return [{"type": "function", "function": {"name": name, "description": summary,
                                              "parameters": input_schema(spec)}}
            for name, (summary, spec, _) in TOOLS.items()]


def run_tool(ctx: ToolContext, name: str, args: object) -> tuple[bool, str]:
    """Return (ok, result). Errors are reported as text so the model can recover."""
    if name not in TOOLS:
        return False, f"error: unknown tool '{name}'. Tools: {', '.join(TOOLS)}"
    if not isinstance(args, dict):
        return False, "error: args must be a JSON object"
    _, spec, func = TOOLS[name]
    unknown = set(args) - set(spec)
    missing = [k for k, v in spec.items() if "?" not in v and k not in args]
    if unknown or missing:
        return False, f"error: expected args {json.dumps(spec)}; unknown={sorted(unknown)} missing={missing}"
    try:
        return True, func(ctx, **args)
    except ToolError as error:
        return False, f"error: {error}"
    except (ValueError, TypeError) as error:
        return False, f"error: invalid arguments: {error}"
    except OSError as error:
        return False, f"error: {error}"
