from __future__ import annotations

import argparse
import getpass
import json
import os
import shlex
import sys
from pathlib import Path

from . import __version__, cli_studio
from .agent import build_messages, read_memory
from .catalog import (
    add_reference,
    catalog,
    install_icm_tools,
    install_personas,
    list_references,
    run_icm_script,
)
from .graph import build_graph, explain, load_graph, save_graph, shortest_path
from .keystore import KeyStoreError, delete_key, list_keys, set_key, store_path
from .lessons import all_lessons, relevant_lessons
from .loop import run_loop
from .mcp import McpServer
from .personas import get_persona, import_persona, load_personas
from .providers import (
    REASONING_LEVELS,
    ProviderError,
    delete_ollama_model,
    list_ollama_models,
    pull_ollama_model,
    show_ollama_model,
)
from .review import audit, format_findings, review
from .router import Router, load_embedder, load_providers, load_settings, with_reasoning
from .runner import list_recipes, run_agent, run_recipe, save_recipe
from .schedule import add_job, list_jobs, remove_job, run_due, run_forever
from .semantic import build_index, find_evidence
from .server import make_server
from .snapshots import Snapshot, list_snapshots, undo
from .teams import run_team
from .tools import TOOLS, ToolContext, run_tool
from .workspace import (
    WorkspaceError,
    add_source,
    create_note,
    initialize,
    rebuild_index,
    remember,
    require_workspace,
    search,
)

_DEFAULT_OLLAMA = "http://localhost:11434"


def _workspace_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", type=Path, default=Path.cwd())


def _ollama_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ollama-url", default=os.environ.get("AGENTBHAI_OLLAMA_URL", _DEFAULT_OLLAMA))


def _model_args(parser: argparse.ArgumentParser, persona: str | None = "assistant", limit: bool = True) -> None:
    parser.add_argument("--model", default=os.environ.get("AGENTBHAI_MODEL", ""),
                        help="use one local Ollama model instead of agentbhai.json providers")
    _ollama_arg(parser)
    parser.add_argument("--reasoning", choices=REASONING_LEVELS, default="",
                        help="reasoning effort for every provider (overrides agentbhai.json)")
    parser.add_argument("--embed-model", default=os.environ.get("AGENTBHAI_EMBED_MODEL", ""),
                        help="local Ollama embedding model for semantic search")
    if persona is not None:
        parser.add_argument("--persona", default=persona)
    if limit:
        parser.add_argument("--limit", type=int, default=5, help="number of evidence passages")
    _workspace_arg(parser)


def _agent_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--check", default="", help="verification command; on failure the agent keeps fixing")
    parser.add_argument("--check-timeout", type=int, default=300)
    parser.add_argument("--native-tools", action="store_true",
                        help="use the model's native tool calling (falls back to the JSON protocol)")
    parser.add_argument("--no-learn", action="store_true", help="do not record lessons from this run")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentbhai",
        description="A local-first agent over a plain-file knowledge workspace.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="create a workspace").add_argument("path", type=Path)

    add_parser = commands.add_parser("add", help="copy a text source into the workspace")
    add_parser.add_argument("file", type=Path)
    _workspace_arg(add_parser)

    note_parser = commands.add_parser("note", help="create a structured knowledge note")
    note_parser.add_argument("title")
    note_parser.add_argument("--body", default="")
    _workspace_arg(note_parser)

    _workspace_arg(commands.add_parser("index", help="rebuild the generated knowledge catalog"))

    search_parser = commands.add_parser("search", help="find matching passages (keyword, plus semantic if indexed)")
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=int, default=5)
    search_parser.add_argument("--embed-model", default=os.environ.get("AGENTBHAI_EMBED_MODEL", ""))
    _ollama_arg(search_parser)
    _workspace_arg(search_parser)

    embed_parser = commands.add_parser("embed", help="build or refresh the semantic search index")
    embed_parser.add_argument("--embed-model", default=os.environ.get("AGENTBHAI_EMBED_MODEL", ""))
    _ollama_arg(embed_parser)
    _workspace_arg(embed_parser)

    ask_parser = commands.add_parser("ask", help="answer a question from workspace evidence")
    ask_parser.add_argument("question")
    mode = ask_parser.add_mutually_exclusive_group()
    mode.add_argument("--fusion", action="store_true",
                      help="draft with every available provider, then synthesize one answer")
    mode.add_argument("--stream", action="store_true", help="print the answer as it is generated")
    _model_args(ask_parser)

    agent_parser = commands.add_parser("agent", help="let the agent use tools step by step to do a task")
    agent_parser.add_argument("task")
    _agent_args(agent_parser)
    agent_parser.add_argument("--save-recipe", default="", metavar="NAME",
                              help="save the successful changes and commands as a replayable recipe")
    _model_args(agent_parser, persona="lean-engineer", limit=False)

    team_parser = commands.add_parser("team", help="planner, builder and reviewer personas work a task together")
    team_parser.add_argument("task")
    team_parser.add_argument("--planner", default="researcher")
    team_parser.add_argument("--builder", default="lean-engineer")
    team_parser.add_argument("--reviewer", default="reviewer")
    team_parser.add_argument("--rounds", type=int, default=2, help="maximum build-review rounds")
    _agent_args(team_parser)
    _model_args(team_parser, persona=None, limit=False)

    loop_parser = commands.add_parser("loop", help="iterate hypothesis -> attempt -> check toward a goal")
    loop_parser.add_argument("goal")
    loop_parser.add_argument("--check", default="",
                             help="shell command run from the workspace root; exit code 0 means pass")
    loop_parser.add_argument("--max-iterations", type=int, default=3)
    loop_parser.add_argument("--check-timeout", type=int, default=300)
    loop_parser.add_argument("--no-learn", action="store_true", help="do not record lessons from this run")
    _model_args(loop_parser)

    review_parser = commands.add_parser("review", help="review files or uncommitted changes")
    review_parser.add_argument("paths", nargs="*")
    review_parser.add_argument("--git", action="store_true", help="review `git diff` against --base")
    review_parser.add_argument("--base", default="HEAD")
    review_parser.add_argument("--no-model", action="store_true", help="only run the security scanner")
    _model_args(review_parser, persona="reviewer", limit=False)

    audit_parser = commands.add_parser("audit", help="map and audit the whole workspace codebase")
    audit_parser.add_argument("--no-model", action="store_true", help="structure map and scanner only")
    _model_args(audit_parser, persona="reviewer", limit=False)

    graph_parser = commands.add_parser("graph", help="build or query the Python code graph")
    graph_parser.add_argument("action", choices=["build", "explain", "path"])
    graph_parser.add_argument("names", nargs="*")
    _workspace_arg(graph_parser)

    _workspace_arg(commands.add_parser("snapshots", help="list file snapshots taken before agent edits"))
    undo_parser = commands.add_parser("undo", help="restore files from the latest (or given) snapshot")
    undo_parser.add_argument("snapshot", nargs="?")
    _workspace_arg(undo_parser)

    lessons_parser = commands.add_parser("lessons", help="list lessons learned from runs")
    lessons_parser.add_argument("query", nargs="?", default="")
    _workspace_arg(lessons_parser)

    recipe_parser = commands.add_parser("recipe", help="list or replay saved recipes (no model needed)")
    recipe_parser.add_argument("action", choices=["list", "run"])
    recipe_parser.add_argument("name", nargs="?")
    _workspace_arg(recipe_parser)

    tool_parser = commands.add_parser("tool", help="call one agent tool directly")
    tool_parser.add_argument("name", choices=sorted(TOOLS))
    tool_parser.add_argument("--args", default="{}", help='JSON object, e.g. \'{"path": "README.md"}\'')
    _workspace_arg(tool_parser)

    serve_parser = commands.add_parser("serve", help="OpenAI- and Anthropic-compatible API plus dashboard")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8765)
    _model_args(serve_parser, limit=False)

    dashboard_parser = commands.add_parser("dashboard", help="local web dashboard (no model needed)")
    dashboard_parser.add_argument("--host", default="127.0.0.1")
    dashboard_parser.add_argument("--port", type=int, default=8766)
    _workspace_arg(dashboard_parser)

    mcp_parser = commands.add_parser("mcp", help="MCP server over stdio for Copilot, Claude Code, Cursor")
    mcp_parser.add_argument("--allow-writes", action="store_true", help="let MCP clients write and edit files")
    mcp_parser.add_argument("--allow-commands", action="store_true",
                            help="let MCP clients run any command (otherwise only allowed_commands)")
    _model_args(mcp_parser, limit=False)

    remember_parser = commands.add_parser("remember", help="add a standing instruction for every persona")
    remember_parser.add_argument("instruction")
    _workspace_arg(remember_parser)

    personas_parser = commands.add_parser(
        "personas", help="list, import, browse (catalog) or install bundled personas")
    personas_parser.add_argument("action", choices=["list", "add", "catalog", "install"])
    personas_parser.add_argument("items", nargs="*",
                                 help="add: a .md file; install: ids like agency/engineering-frontend-developer "
                                      "or ecc/architect; catalog: search words")
    personas_parser.add_argument("--source", default="", help="catalog: agency or ecc")
    personas_parser.add_argument("--division", default="", help="agency division, e.g. engineering")
    _workspace_arg(personas_parser)

    icm_parser = commands.add_parser("icm", help="run an icm-architect script: links, index, viz, quotes")
    icm_parser.add_argument("script")
    icm_parser.add_argument("script_args", nargs=argparse.REMAINDER)
    _workspace_arg(icm_parser)

    references_parser = commands.add_parser(
        "references", help="list or add bundled reference lists (free-for-dev, build-your-own-x)")
    references_parser.add_argument("action", choices=["list", "add"])
    references_parser.add_argument("names", nargs="*")
    _workspace_arg(references_parser)

    models_parser = commands.add_parser("models", help="manage local Ollama models: list, pull, show, delete")
    models_parser.add_argument("action", nargs="?", choices=["list", "pull", "show", "delete"], default="list")
    models_parser.add_argument("name", nargs="?")
    _ollama_arg(models_parser)

    keys_parser = commands.add_parser("keys", help="encrypted API key store: set, list, delete")
    keys_parser.add_argument("action", choices=["set", "list", "delete"])
    keys_parser.add_argument("name", nargs="?")

    schedule_parser = commands.add_parser("schedule", help="run AgentBhai commands on an interval")
    schedule_parser.add_argument("action", choices=["add", "list", "remove", "run"])
    schedule_parser.add_argument("name", nargs="?")
    schedule_parser.add_argument("--every", default="", help="interval such as 30m, 2h or 1d")
    schedule_parser.add_argument("--run", default="", dest="job_command",
                                 help='add: the AgentBhai command to run, e.g. "audit --no-model"')
    schedule_parser.add_argument("--forever", action="store_true", help="run: keep running due jobs")
    _workspace_arg(schedule_parser)

    _workspace_arg(commands.add_parser("usage", help="show today's provider usage"))
    cli_studio.add_parsers(commands, _model_args, _workspace_arg)
    return parser


def _router(root: Path, args: argparse.Namespace) -> Router:
    providers = with_reasoning(load_providers(root, args.model, args.ollama_url), args.reasoning)
    return Router(providers, root / ".agentbhai" / "usage.json")


def _embedder(root: Path, args: argparse.Namespace):
    return load_embedder(root, getattr(args, "embed_model", ""), getattr(args, "ollama_url", _DEFAULT_OLLAMA))


def _approve(description: str) -> bool:
    if not sys.stdin.isatty():
        print(f"[denied, no interactive terminal] {description}", file=sys.stderr)
        return False
    print(f"\nThe agent wants to {description}", file=sys.stderr)
    try:
        return input("Allow? [y/N] ").strip().casefold() in ("y", "yes")
    except EOFError:
        return False


def _tool_context(root: Path, label: str, embedder=None, approve=_approve) -> ToolContext:
    settings = load_settings(root)
    return ToolContext(root, approve, Snapshot(root, label), settings["allowed_commands"],
                       settings["auto_approve_writes"], embedder=embedder)


def _print_steps(steps: list) -> None:
    for number, step in enumerate(steps, 1):
        print(f"step {number}: {step.tool} -> {'ok' if step.ok else 'error'}")
        print("  " + step.result.replace("\n", "\n  ")[:2000])


def _save_report(root: Path, kind: str, text: str) -> Path:
    from .loop import new_run_dir

    path = new_run_dir(root, kind, kind) / "report.md"
    path.write_text(text, encoding="utf-8")
    return path


def _serve(server, banner: str) -> None:
    print(banner, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _report_run_end(root: Path, ctx: ToolContext, lessons_added: int) -> None:
    if ctx.snapshot.entries:
        print(f"Changed files are snapshotted; undo with: agentbhai undo {ctx.snapshot.id}", file=sys.stderr)
    if lessons_added:
        print(f"Learned {lessons_added} lesson(s); see LESSONS.md", file=sys.stderr)


def _no_workspace_commands(args: argparse.Namespace) -> int | None:
    if args.command == "creator":
        return cli_studio.handle_creator(args)
    if args.command == "init":
        root = initialize(args.path)
        install_icm_tools(root)
        print(f"Initialized workspace: {root}")
        return 0
    if args.command == "models":
        if args.action != "list" and not args.name:
            raise WorkspaceError(f"models {args.action} needs a model name.")
        if args.action == "list":
            for model in list_ollama_models(args.ollama_url):
                size = model.get("size") or 0
                print(f"{model['name']:<40} {size / 1e9:6.1f} GB")
        elif args.action == "pull":
            pull_ollama_model(args.ollama_url, args.name, lambda status: print(status, file=sys.stderr))
            print(f"Pulled {args.name}")
        elif args.action == "show":
            info = show_ollama_model(args.ollama_url, args.name)
            details = info.get("details", {}) if isinstance(info.get("details"), dict) else {}
            for key in ("family", "parameter_size", "quantization_level", "format"):
                if details.get(key):
                    print(f"{key:<20} {details[key]}")
            if info.get("capabilities"):
                print(f"{'capabilities':<20} {', '.join(map(str, info['capabilities']))}")
        else:
            delete_ollama_model(args.ollama_url, args.name)
            print(f"Deleted {args.name}")
        return 0
    if args.command == "keys":
        if args.action == "list":
            names = list_keys()
            print("\n".join(names) if names else "No keys stored.")
            print(f"(store: {store_path()})", file=sys.stderr)
            return 0
        if not args.name:
            raise WorkspaceError(f"keys {args.action} needs a key name, e.g. GROQ_API_KEY.")
        if args.action == "delete":
            print("Deleted." if delete_key(args.name) else f"No key named {args.name}.")
            return 0
        value = getpass.getpass(f"Value for {args.name}: ") if sys.stdin.isatty() else sys.stdin.readline().strip()
        set_key(args.name, value)
        print(f"Stored {args.name} encrypted in {store_path()}")
        return 0
    return None


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    for remainder in ("script_args",):
        values = getattr(args, remainder, None)
        if values and "--workspace" in values:
            # REMAINDER also captures our own --workspace when it follows the trailing arguments.
            index = values.index("--workspace")
            if index + 1 < len(values):
                args.workspace = Path(values[index + 1])
                del values[index:index + 2]
    try:
        handled = _no_workspace_commands(args)
        if handled is not None:
            return handled

        root = require_workspace(args.workspace)
        if args.command == "studio":
            def router_or_none():
                try:
                    return _router(root, args)
                except ProviderError:
                    return None

            return cli_studio.handle_studio(args, root, router_or_none,
                                            lambda: _embedder(root, args) if hasattr(args, "embed_model") else None)
        if args.command == "inbox":
            return cli_studio.handle_inbox(root)
        if args.command == "clipit":
            return cli_studio.handle_clipit(args, root)
        if args.command == "add":
            print(f"Added source: {add_source(root, args.file).relative_to(root)}")
        elif args.command == "note":
            print(f"Created note: {create_note(root, args.title, args.body).relative_to(root)}")
        elif args.command == "index":
            print(f"Rebuilt index: {rebuild_index(root).relative_to(root)}")
        elif args.command == "search":
            hits = find_evidence(root, args.query, args.limit, _embedder(root, args))
            if not hits:
                search(root, args.query, 1)  # surfaces "query must contain a word" errors
                print("No matching passages found.")
            for hit in hits:
                print(f"[{hit.path}:L{hit.line}] {hit.text}")
        elif args.command == "embed":
            embedder = _embedder(root, args)
            if embedder is None:
                raise WorkspaceError('No embedding model. Pass --embed-model (e.g. nomic-embed-text) or add '
                                     '"embedding" to agentbhai.json.')
            stats = build_index(root, embedder)
            print(f"Indexed {stats.files} file(s), {stats.chunks} chunk(s); embedded {stats.embedded} new or "
                  f"changed chunk(s); dropped {stats.removed} deleted file(s).")
        elif args.command == "remember":
            remember(root, args.instruction)
            print("Saved to MEMORY.md")
        elif args.command == "personas":
            if args.action == "add":
                if len(args.items) != 1:
                    raise WorkspaceError("personas add takes one markdown file.")
                persona = import_persona(root, Path(args.items[0]))
                print(f"Imported persona '{persona.slug}' ({persona.name})")
            elif args.action == "catalog":
                entries = catalog(args.source, " ".join(args.items), args.division)
                for entry in entries:
                    print(f"{entry.id:<55} {entry.persona.description[:70]}")
                print(f"\n{len(entries)} persona(s). Install with: agentbhai personas install <id>",
                      file=sys.stderr)
            elif args.action == "install":
                installed = install_personas(root, args.items, args.division)
                print(f"Installed {len(installed)} persona(s): {', '.join(installed) or 'none new'}")
            else:
                for persona in load_personas(root).values():
                    print(f"{persona.slug:<24} {persona.name} - {persona.description[:80]}")
        elif args.command == "icm":
            return run_icm_script(root, args.script, args.script_args)
        elif args.command == "references":
            if args.action == "list":
                for name, size in list_references():
                    print(f"{name:<20} {size // 1024} KB")
            else:
                if not args.names:
                    raise WorkspaceError("references add takes one or more names.")
                for name in args.names:
                    print(f"Added source: {add_reference(root, name).relative_to(root)}")
        elif args.command == "usage":
            router = Router(load_providers(root), root / ".agentbhai" / "usage.json")
            for provider in router.providers:
                limit = provider.daily_request_limit or "unlimited"
                print(f"{provider.name:<20} {router.requests_today(provider.name)}/{limit} requests today")
        elif args.command == "ask":
            persona = get_persona(root, args.persona)
            router = _router(root, args)
            messages = build_messages(persona, read_memory(root), f"Question:\n{args.question}",
                                      find_evidence(root, args.question, args.limit, _embedder(root, args)),
                                      relevant_lessons(root, args.question))
            if args.stream:
                provider, chunks = router.stream(messages)
                for chunk in chunks:
                    print(chunk, end="", flush=True)
                print()
            else:
                completion = router.fuse(messages) if args.fusion else router.complete(messages)
                provider = completion.provider
                print(completion.text)
            print(f"\n(provider: {provider})", file=sys.stderr)
        elif args.command == "agent":
            persona = get_persona(root, args.persona)
            ctx = _tool_context(root, f"agent: {args.task[:80]}", _embedder(root, args))
            native = args.native_tools or load_settings(root)["native_tools"]
            result = run_agent(root, args.task, _router(root, args), persona, ctx, args.max_steps, args.check,
                               args.check_timeout, on_event=lambda e: print(f"  {e}", file=sys.stderr),
                               learn=not args.no_learn, native_tools=native)
            print(result.final)
            print(f"\nTrace: {result.run_dir.relative_to(root)}", file=sys.stderr)
            _report_run_end(root, ctx, result.lessons_added)
            if args.save_recipe:
                print(f"Saved recipe: {save_recipe(root, args.save_recipe, args.task, result.steps).relative_to(root)}",
                      file=sys.stderr)
            return 1 if result.check_passed is False else 0
        elif args.command == "team":
            planner, builder, reviewer = (get_persona(root, p) for p in (args.planner, args.builder, args.reviewer))
            ctx = _tool_context(root, f"team: {args.task[:80]}", _embedder(root, args))
            native = args.native_tools or load_settings(root)["native_tools"]
            result = run_team(root, args.task, _router(root, args), planner, builder, reviewer, ctx, args.rounds,
                              args.max_steps, args.check, args.check_timeout,
                              on_event=lambda e: print(f"  {e}", file=sys.stderr), learn=not args.no_learn,
                              native_tools=native)
            last = result.rounds[-1]
            print(last.builder.final)
            print(f"\n--- Review (round {last.number}) ---\n{last.review}")
            print(f"\nTrace: {result.run_dir.relative_to(root)}", file=sys.stderr)
            _report_run_end(root, ctx, result.lessons_added)
            return 0 if result.approved else 1
        elif args.command == "loop":
            persona = get_persona(root, args.persona)
            result = run_loop(root, args.goal, _router(root, args), persona, read_memory(root),
                              find_evidence(root, args.goal, args.limit, _embedder(root, args)), args.check,
                              args.max_iterations, args.check_timeout, learn=not args.no_learn)
            for iteration in result.iterations:
                print(f"iteration {iteration.number}: {iteration.status} (provider: {iteration.provider})")
            print(f"Trace: {result.run_dir.relative_to(root)}")
            if result.lessons_added:
                print(f"Learned {result.lessons_added} lesson(s); see LESSONS.md")
            return 0 if result.passed is not False else 1
        elif args.command == "review":
            router = None if args.no_model else _router(root, args)
            findings, text = review(root, router, get_persona(root, args.persona), args.paths, args.git, args.base)
            report = f"# Review\n\n## Security scanner\n\n{format_findings(findings)}\n"
            if text:
                report += f"\n## Review\n\n{text}\n"
            print(report)
            print(f"Saved: {_save_report(root, 'review', report).relative_to(root)}", file=sys.stderr)
            return 1 if any(f.severity == "high" for f in findings) else 0
        elif args.command == "audit":
            router = None if args.no_model else _router(root, args)
            structure, findings, text = audit(root, router, get_persona(root, args.persona))
            report = (f"# Audit\n\n## Structure\n\n{structure}\n\n## Security scanner\n\n"
                      f"{format_findings(findings)}\n")
            if text:
                report += f"\n## Ranked findings\n\n{text}\n"
            print(report)
            print(f"Saved: {_save_report(root, 'audit', report).relative_to(root)}", file=sys.stderr)
        elif args.command == "graph":
            if args.action == "build":
                graph = build_graph(root)
                path = save_graph(root, graph)
                print(f"Graph: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges -> {path.relative_to(root)}")
                for error in graph["errors"]:
                    print(f"  skipped {error}", file=sys.stderr)
            elif args.action == "explain":
                if len(args.names) != 1:
                    raise WorkspaceError("graph explain takes one name.")
                print(explain(load_graph(root), args.names[0]))
            else:
                if len(args.names) != 2:
                    raise WorkspaceError("graph path takes two names.")
                print(shortest_path(load_graph(root), *args.names))
        elif args.command == "snapshots":
            snapshots = list_snapshots(root)
            if not snapshots:
                print("No snapshots.")
            for manifest in snapshots:
                state = "restored" if manifest.get("restored") else "active"
                print(f"{manifest['id']}  {state:<8} {len(manifest['files'])} file(s)  {manifest.get('label', '')}")
        elif args.command == "undo":
            snapshot_id, paths = undo(root, args.snapshot)
            print(f"Restored snapshot {snapshot_id}:")
            for path in paths:
                print(f"  {path}")
        elif args.command == "lessons":
            lessons = relevant_lessons(root, args.query, 20) if args.query else all_lessons(root)
            print("\n".join(f"- {l}" for l in lessons) or "No lessons yet.")
        elif args.command == "recipe":
            if args.action == "list":
                recipes = list_recipes(root)
                print("\n".join(f"{n:<24} {s} step(s)  {t[:70]}" for n, t, s in recipes) or "No recipes.")
            else:
                if not args.name:
                    raise WorkspaceError("recipe run requires a name.")
                ctx = _tool_context(root, f"recipe: {args.name}")
                steps = run_recipe(root, args.name, ctx)
                _print_steps(steps)
                if ctx.snapshot.entries:
                    print(f"Undo with: agentbhai undo {ctx.snapshot.id}", file=sys.stderr)
                return 0 if all(s.ok for s in steps) else 1
        elif args.command == "tool":
            try:
                tool_args = json.loads(args.args)
            except json.JSONDecodeError as error:
                raise WorkspaceError(f"--args must be a JSON object: {error}") from error
            ctx = _tool_context(root, f"tool: {args.name}", _embedder(root, args))
            ok, output = run_tool(ctx, args.name, tool_args)
            print(output)
            return 0 if ok else 1
        elif args.command == "serve":
            get_persona(root, args.persona)
            key = os.environ.get("AGENTBHAI_SERVER_KEY", "")
            server = make_server(root, _router(root, args), args.host, args.port, key, args.persona,
                                 _embedder(root, args))
            host, port = server.server_address[:2]
            _serve(server, f"Serving at http://{host}:{port}: OpenAI /v1/chat/completions, Anthropic /v1/messages, "
                           f"/v1/embeddings, dashboard at /dashboard "
                           f"({'API key required' if key else 'no API key; loopback only'}). Ctrl+C to stop.")
        elif args.command == "dashboard":
            key = os.environ.get("AGENTBHAI_SERVER_KEY", "")
            server = make_server(root, None, args.host, args.port, key)
            host, port = server.server_address[:2]
            _serve(server, f"Dashboard at http://{host}:{port}/dashboard"
                           f"{'?key=<AGENTBHAI_SERVER_KEY>' if key else ''}. Ctrl+C to stop.")
        elif args.command == "mcp":
            persona = get_persona(root, args.persona)
            try:
                router = _router(root, args)
            except ProviderError:
                router = None  # file tools still work; ask_workspace needs a model
            allow_writes, allow_commands = args.allow_writes, args.allow_commands

            def approve(description: str) -> bool:
                allowed = allow_commands if description.startswith("run command") else allow_writes
                if not allowed:
                    print(f"[agentbhai mcp] denied (start with --allow-writes / --allow-commands): "
                          f"{description.splitlines()[0]}", file=sys.stderr)
                return allowed

            ctx = _tool_context(root, "mcp session", _embedder(root, args), approve)
            ctx.auto_approve_writes = False  # only --allow-writes lets external MCP clients write
            print(f"[agentbhai mcp] serving {root} over stdio", file=sys.stderr)
            McpServer(ctx, router, persona).serve()
            if ctx.snapshot.entries:
                print(f"[agentbhai mcp] undo this session with: agentbhai undo {ctx.snapshot.id}",
                      file=sys.stderr)
        elif args.command == "schedule":
            if args.action == "add":
                if not args.name or not args.every or not args.job_command:
                    raise WorkspaceError('Usage: schedule add NAME --every 1h --run "<command> [args...]"')
                try:
                    job_args = shlex.split(args.job_command)
                except ValueError as error:
                    raise WorkspaceError(f"--run could not be parsed: {error}") from error
                job = add_job(root, args.name, args.every, job_args)
                print(f"Added job '{job['name']}': every {job['every']}: agentbhai {' '.join(job['args'])}")
            elif args.action == "remove":
                if not args.name:
                    raise WorkspaceError("schedule remove needs a job name.")
                remove_job(root, args.name)
                print(f"Removed job '{args.name}'.")
            elif args.action == "list":
                jobs = list_jobs(root)
                for job in jobs:
                    print(f"{job['name']:<20} every {job['every']:<6} last: {job.get('last_run') or 'never'} "
                          f"({job.get('last_status') or '-'})  agentbhai {' '.join(job['args'])}")
                if not jobs:
                    print("No scheduled jobs.")
            elif args.forever:
                run_forever(root)
            else:
                runs = run_due(root)
                for run in runs:
                    print(f"{run.name}: exit {run.exit_code} -> {run.log.relative_to(root)}")
                if not runs:
                    print("No jobs due.")
                return 0 if all(r.exit_code == 0 for r in runs) else 1
        return 0
    except KeyboardInterrupt:
        return 130
    except (WorkspaceError, ProviderError, KeyStoreError, OSError, ValueError) as error:
        print(f"agentbhai: error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
