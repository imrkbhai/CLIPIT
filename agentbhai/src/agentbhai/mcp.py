"""Model Context Protocol server over stdio: exposes AgentBhai tools to MCP clients
(VS Code Copilot, Claude Code, Cursor and others)."""
from __future__ import annotations

import json
import sys
from typing import IO

from . import __version__
from .agent import build_messages, read_memory
from .lessons import relevant_lessons
from .personas import Persona
from .providers import ProviderError
from .semantic import find_evidence
from .tools import READ_ONLY_TOOLS, TOOLS, ToolContext, input_schema, run_tool

SUPPORTED_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
ASK_TOOL = "ask_workspace"


class McpServer:
    def __init__(self, ctx: ToolContext, router=None, persona: Persona | None = None,
                 log: IO[str] = sys.stderr) -> None:
        self.ctx = ctx
        self.router = router
        self.persona = persona
        self.log = log

    def _tools(self) -> list[dict]:
        tools = [{"name": name, "description": summary, "inputSchema": input_schema(spec),
                  "annotations": {"readOnlyHint": name in READ_ONLY_TOOLS,
                                  "destructiveHint": name in ("write_file", "replace_in_file", "run_command")}}
                 for name, (summary, spec, _) in TOOLS.items()]
        if self.router is not None and self.persona is not None:
            tools.append({"name": ASK_TOOL,
                          "description": "Answer a question from the workspace's documents with [path:Lline] citations",
                          "inputSchema": {"type": "object", "properties": {"question": {"type": "string"}},
                                          "required": ["question"], "additionalProperties": False},
                          "annotations": {"readOnlyHint": True}})
        return tools

    def _ask(self, arguments: dict) -> tuple[bool, str]:
        question = arguments.get("question")
        if not isinstance(question, str) or not question.strip():
            return False, "error: question must be a non-empty string"
        root = self.ctx.root
        messages = build_messages(self.persona, read_memory(root), f"Question:\n{question}",
                                  find_evidence(root, question, 5, self.ctx.embedder),
                                  relevant_lessons(root, question))
        try:
            completion = self.router.complete(messages)
        except ProviderError as error:
            return False, f"error: {error}"
        return True, completion.text

    def handle(self, message: object) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid Request")
        method, msg_id, params = message.get("method"), message.get("id"), message.get("params") or {}
        if msg_id is None:
            return None  # notifications (initialized, cancelled) need no reply
        if method == "initialize":
            requested = params.get("protocolVersion") if isinstance(params, dict) else None
            version = requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
            return _result(msg_id, {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "agentbhai", "version": __version__},
                "instructions": "Tools act on one AgentBhai workspace. Paths are relative to its root. "
                                "Writes are snapshotted; `agentbhai undo` reverts them.",
            })
        if method == "ping":
            return _result(msg_id, {})
        if method == "tools/list":
            return _result(msg_id, {"tools": self._tools()})
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _error(msg_id, -32602, "params.name is required")
            name, arguments = params["name"], params.get("arguments") or {}
            if name == ASK_TOOL and self.router is not None:
                ok, output = self._ask(arguments if isinstance(arguments, dict) else {})
            elif name in TOOLS:
                ok, output = run_tool(self.ctx, name, arguments)
            else:
                return _error(msg_id, -32602, f"Unknown tool: {name}")
            print(f"[agentbhai mcp] {name}: {'ok' if ok else 'error'}", file=self.log, flush=True)
            return _result(msg_id, {"content": [{"type": "text", "text": output}], "isError": not ok})
        return _error(msg_id, -32601, f"Method not found: {method}")

    def serve(self, stdin: IO[str] = sys.stdin, stdout: IO[str] = sys.stdout) -> None:
        for line in stdin:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                replies = [_error(None, -32700, "Parse error")]
            else:
                batch = message if isinstance(message, list) else [message]
                replies = [r for r in (self.handle(m) for m in batch) if r is not None]
            for reply in replies:
                stdout.write(json.dumps(reply) + "\n")
            stdout.flush()


def _result(msg_id: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: object, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}
