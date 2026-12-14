from __future__ import annotations

import ast
import json
from collections import deque
from pathlib import Path

GRAPH_FILE = Path(".agentbhai") / "graph.json"
SKIP_DIRS = {".git", ".agentbhai", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", "runs",
             "_tools"}


def iter_files(root: Path, suffixes: set[str]) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in suffixes and not SKIP_DIRS.intersection(path.relative_to(root).parts):
            files.append(path)
    return files


def _module_name(relative: Path) -> str:
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1] or ["__init__"]
    return ".".join(parts)


class _Collector(ast.NodeVisitor):
    def __init__(self, module: str, path: str) -> None:
        self.module, self.path = module, path
        self.scope: list[str] = []
        self.symbols: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.bases: list[tuple[str, str]] = []

    def _define(self, node: ast.AST, kind: str) -> str:
        qualname = ".".join([*self.scope, node.name])  # type: ignore[attr-defined]
        node_id = f"{self.module}:{qualname}"
        self.symbols.append({"id": node_id, "name": node.name, "kind": kind,  # type: ignore[attr-defined]
                             "file": self.path, "line": node.lineno,  # type: ignore[attr-defined]
                             "parent": f"{self.module}:{'.'.join(self.scope)}" if self.scope else f"mod:{self.module}"})
        return node_id

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        node_id = self._define(node, "class")
        for base in node.bases:
            name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", None)
            if name:
                self.bases.append((node_id, name))
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        node_id = self._define(node, "function")
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name:
                    self.calls.append((node_id, name))
        self.scope.append(node.name)
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.visit(child)
        self.scope.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function


def build_graph(root: Path) -> dict:
    """Map Python modules, classes and functions. EXTRACTED edges are explicit in source;
    INFERRED edges resolve a called or inherited name to the single definition with that name."""
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    collectors: list[_Collector] = []
    imports: list[tuple[str, str, int]] = []
    errors = []

    for path in iter_files(root, {".py"}):
        relative = path.relative_to(root)
        module = _module_name(relative)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(relative))
        except (SyntaxError, UnicodeDecodeError) as error:
            errors.append(f"{relative.as_posix()}: {error}")
            continue
        nodes[f"mod:{module}"] = {"id": f"mod:{module}", "name": module, "kind": "module",
                                  "file": relative.as_posix(), "line": 1}
        package = module.split(".")[:-1] if relative.name != "__init__.py" else module.split(".")
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend((module, alias.name, node.lineno) for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = package[: len(package) - node.level + 1] if node.level else []
                target = ".".join([*base, node.module] if node.module else base)
                if target:
                    imports.append((module, target, node.lineno))
        collector = _Collector(module, relative.as_posix())
        for statement in tree.body:
            collector.visit(statement)
        collectors.append(collector)

    by_name: dict[str, list[str]] = {}
    for collector in collectors:
        for symbol in collector.symbols:
            nodes[symbol["id"]] = {k: v for k, v in symbol.items() if k != "parent"}
            edges.append({"source": symbol["parent"], "target": symbol["id"], "relation": "contains",
                          "confidence": "EXTRACTED"})
            by_name.setdefault(symbol["name"], []).append(symbol["id"])

    modules = [n["name"] for n in nodes.values() if n["kind"] == "module"]
    for source, target, line in imports:
        local = next((m for m in modules if m == target or m.endswith("." + target)), None)
        if local:
            edges.append({"source": f"mod:{source}", "target": f"mod:{local}", "relation": "imports",
                          "confidence": "EXTRACTED", "line": line})

    seen = set()
    for collector in collectors:
        for relation, pairs in (("calls", collector.calls), ("inherits", collector.bases)):
            for source, name in pairs:
                targets = by_name.get(name, [])
                if len(targets) == 1 and targets[0] != source and (source, targets[0], relation) not in seen:
                    seen.add((source, targets[0], relation))
                    edges.append({"source": source, "target": targets[0], "relation": relation,
                                  "confidence": "INFERRED"})
    return {"schema_version": 1, "nodes": list(nodes.values()), "edges": edges, "errors": errors}


def save_graph(root: Path, graph: dict) -> Path:
    path = root / GRAPH_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(graph, indent=1), encoding="utf-8")
    return path


def load_graph(root: Path, rebuild_if_missing: bool = True) -> dict:
    path = root / GRAPH_FILE
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    if not rebuild_if_missing:
        return {"nodes": [], "edges": []}
    graph = build_graph(root)
    save_graph(root, graph)
    return graph


def find_nodes(graph: dict, query: str) -> list[dict]:
    q = query.casefold()
    exact = [n for n in graph["nodes"] if q in (n["name"].casefold(), n["id"].casefold())]
    return exact or [n for n in graph["nodes"] if q in n["id"].casefold()]


def explain(graph: dict, query: str, limit: int = 40) -> str:
    matches = find_nodes(graph, query)
    if not matches:
        return f"No graph node matches '{query}'."
    names = {n["id"]: n for n in graph["nodes"]}
    blocks = []
    for node in matches[:3]:
        out = [e for e in graph["edges"] if e["source"] == node["id"]]
        incoming = [e for e in graph["edges"] if e["target"] == node["id"]]
        lines = [f"Node: {node['id']} ({node['kind']})", f"  Source: {node['file']} L{node['line']}",
                 f"  Degree: {len(out) + len(incoming)}"]
        for edge in (out + incoming)[:limit]:
            arrow, other = ("-->", edge["target"]) if edge["source"] == node["id"] else ("<--", edge["source"])
            where = names.get(other, {})
            lines.append(f"  {arrow} {edge['relation']:<8} {other} [{edge['confidence']}]"
                         + (f" {where['file']} L{where['line']}" if where else ""))
        blocks.append("\n".join(lines))
    if len(matches) > 3:
        blocks.append(f"(+{len(matches) - 3} more matches; use a more specific name)")
    return "\n\n".join(blocks)


def shortest_path(graph: dict, start_query: str, end_query: str) -> str:
    starts, ends = find_nodes(graph, start_query), find_nodes(graph, end_query)
    if not starts or not ends:
        return "No path: one of the names has no graph node."
    adjacency: dict[str, list[tuple[str, dict]]] = {}
    for edge in graph["edges"]:
        adjacency.setdefault(edge["source"], []).append((edge["target"], edge))
        adjacency.setdefault(edge["target"], []).append((edge["source"], edge))
    goal_ids = {n["id"] for n in ends}
    queue = deque([starts[0]["id"]])
    previous: dict[str, tuple[str, dict] | None] = {starts[0]["id"]: None}
    while queue:
        current = queue.popleft()
        if current in goal_ids:
            hops = []
            while previous[current] is not None:
                parent, edge = previous[current]  # type: ignore[misc]
                hops.append(f"{edge['source']} --{edge['relation']} [{edge['confidence']}]--> {edge['target']}")
                current = parent
            return "\n".join(reversed(hops)) or "Same node."
        for neighbor, edge in adjacency.get(current, []):
            if neighbor not in previous:
                previous[neighbor] = (current, edge)
                queue.append(neighbor)
    return f"No path between '{start_query}' and '{end_query}'."
