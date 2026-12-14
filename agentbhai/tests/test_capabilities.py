import json
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agentbhai.graph import build_graph, explain, shortest_path
from agentbhai.personas import BUILT_IN
from agentbhai.providers import ProviderConfig, ProviderError, stream_chat
from agentbhai.review import scan_files
from agentbhai.router import Completion, Router
from agentbhai.runner import parse_action, run_agent, run_recipe, save_recipe
from agentbhai.server import make_server
from agentbhai.snapshots import Snapshot, undo
from agentbhai.tools import ToolContext, compress, run_tool
from agentbhai.workspace import WorkspaceError, initialize


class _Lines:
    def __init__(self, lines: list[bytes]) -> None:
        self.lines = lines

    def __iter__(self):
        return iter(self.lines)

    def close(self) -> None:
        return None


class _Scripted:
    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.seen: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.seen.append([dict(m) for m in messages])
        return Completion(self.replies[len(self.seen) - 1], "fake")

    def stream(self, messages: list[dict[str, str]]):
        self.seen.append(messages)
        return "fake", iter(["Hel", "lo"])


class CapabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.root = initialize(Path(self.temp.name) / "ws")
        self.approvals: list[str] = []

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ctx(self, approve: bool = True, allowed: list[str] | None = None) -> ToolContext:
        def approver(description: str) -> bool:
            self.approvals.append(description)
            return approve
        return ToolContext(self.root, approver, Snapshot(self.root, "test"), allowed or [])

    # Streaming
    @patch("agentbhai.providers.urlopen")
    def test_streams_ollama_ndjson_and_openai_sse(self, open_url: object) -> None:
        open_url.return_value = _Lines([b'{"message":{"content":"Hel"}}\n', b'{"message":{"content":""}}\n',
                                        b'{"message":{"content":"lo"},"done":true}\n'])
        self.assertEqual(list(stream_chat(ProviderConfig("o", "ollama", "http://x", "m"), [])), ["Hel", "lo"])

        open_url.return_value = _Lines([b": keepalive\n", b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n',
                                        b"data: [DONE]\n"])
        self.assertEqual(list(stream_chat(ProviderConfig("p", "openai", "http://x/v1", "m"), [])), ["Hi"])

    @patch("agentbhai.router.stream_chat")
    def test_stream_fails_over_only_before_first_chunk(self, fake_stream: object) -> None:
        def broken(*_):
            raise ProviderError("HTTP 503")
            yield  # pragma: no cover

        fake_stream.side_effect = [broken(), iter(["a", "b"])]
        router = Router([ProviderConfig("one", "ollama", "u", "m"), ProviderConfig("two", "ollama", "u", "m")],
                        self.root / ".agentbhai" / "usage.json")

        provider, chunks = router.stream([])

        self.assertEqual((provider, "".join(chunks)), ("two", "ab"))
        self.assertEqual(router.requests_today("one"), 1)

    # Tools, approvals, snapshots
    def test_tools_stay_inside_workspace_and_protect_internal_folders(self) -> None:
        ctx = self._ctx()
        self.assertIn("escapes the workspace", run_tool(ctx, "read_file", {"path": "../outside.txt"})[1])
        self.assertIn("not allowed", run_tool(ctx, "write_file", {"path": ".agentbhai/x", "content": ""})[1])
        self.assertIn("missing=['path']", run_tool(ctx, "read_file", {})[1])

    def test_write_requires_approval_and_undo_restores_every_file(self) -> None:
        (self.root / "notes" / "a.md").write_text("original\n", encoding="utf-8")
        declined = self._ctx(approve=False)
        ok, message = run_tool(declined, "write_file", {"path": "notes/a.md", "content": "x"})
        self.assertEqual((ok, "declined" in message), (False, True))

        ctx = self._ctx()
        self.assertTrue(run_tool(ctx, "replace_in_file", {"path": "notes/a.md", "old": "original", "new": "edited"})[0])
        self.assertTrue(run_tool(ctx, "write_file", {"path": "notes/new.md", "content": "new"})[0])
        self.assertEqual((self.root / "notes" / "a.md").read_text(encoding="utf-8"), "edited\n")

        snapshot_id, restored = undo(self.root)

        self.assertEqual(snapshot_id, ctx.snapshot.id)
        self.assertEqual(sorted(restored), ["notes/a.md", "notes/new.md"])
        self.assertEqual((self.root / "notes" / "a.md").read_text(encoding="utf-8"), "original\n")
        self.assertFalse((self.root / "notes" / "new.md").exists())
        with self.assertRaisesRegex(WorkspaceError, "No snapshot"):
            undo(self.root)

    def test_allowlisted_command_runs_but_chained_command_needs_approval(self) -> None:
        python = f'"{sys.executable}"'
        ctx = self._ctx(approve=False, allowed=[python])
        ok, output = run_tool(ctx, "run_command", {"command": f'{python} -c "print(42)"'})
        self.assertTrue(ok)
        self.assertIn("42", output)
        self.assertEqual(self.approvals, [])

        ok, output = run_tool(ctx, "run_command", {"command": f'{python} -c "print(1)" && echo hacked'})
        self.assertFalse(ok)
        self.assertEqual(len(self.approvals), 1)

    def test_compress_keeps_head_and_tail(self) -> None:
        text = "HEAD" + "x" * 10000 + "TAIL"
        compressed = compress(text, 1000)
        self.assertTrue(compressed.startswith("HEAD") and compressed.endswith("TAIL"))
        self.assertLess(len(compressed), 1100)

    # Agent loop and recipes
    def test_agent_uses_tools_then_answers_and_recipe_replays_without_model(self) -> None:
        router = _Scripted([
            'Let me look.\n```json\n{"thought": "read it", "tool": "read_file", "args": {"path": "notes/plan.md"}}\n```',
            '{"tool": "replace_in_file", "args": {"path": "notes/plan.md", "old": "draft", "new": "final"}}',
            '{"final": "Marked the plan final."}',
        ])
        (self.root / "notes" / "plan.md").write_text("status: draft\n", encoding="utf-8")

        result = run_agent(self.root, "mark the plan final", router, BUILT_IN["lean-engineer"], self._ctx(),
                           learn=False)

        self.assertEqual(result.final, "Marked the plan final.")
        self.assertEqual([s.tool for s in result.steps], ["read_file", "replace_in_file"])
        self.assertIn("1: status: draft", router.seen[1][-1]["content"])
        self.assertTrue((result.run_dir / "trace.md").is_file())

        save_recipe(self.root, "Finalize plan", "mark the plan final", result.steps)
        (self.root / "notes" / "plan.md").write_text("status: draft\n", encoding="utf-8")
        steps = run_recipe(self.root, "finalize-plan", self._ctx())
        self.assertEqual([(s.tool, s.ok) for s in steps], [("replace_in_file", True)])
        self.assertEqual((self.root / "notes" / "plan.md").read_text(encoding="utf-8"), "status: final\n")

    def test_agent_keeps_working_until_check_passes(self) -> None:
        marker = self.root / "done.txt"
        check = f'"{sys.executable}" -c "import pathlib,sys; sys.exit(0 if pathlib.Path(\'done.txt\').exists() else 1)"'
        router = _Scripted(['{"final": "done"}',
                            '{"tool": "write_file", "args": {"path": "done.txt", "content": "y"}}',
                            '{"final": "really done"}'])

        result = run_agent(self.root, "create done", router, BUILT_IN["assistant"], self._ctx(),
                           check_command=check, learn=False)

        self.assertTrue(result.check_passed)
        self.assertEqual(result.final, "really done")
        self.assertTrue(marker.exists())
        self.assertIn("verification check failed", router.seen[1][-1]["content"])

    def test_parse_action_handles_prose_and_embedded_json(self) -> None:
        self.assertIsNone(parse_action("Just a plain answer."))
        self.assertEqual(parse_action('Sure: {"final": "x"} trailing')["final"], "x")

    # Code graph
    def test_graph_links_calls_imports_and_inheritance(self) -> None:
        pkg = self.root / "pkg"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "base.py").write_text("class Base:\n    pass\n\ndef helper():\n    return 1\n", encoding="utf-8")
        (pkg / "app.py").write_text("from .base import Base, helper\n\nclass App(Base):\n"
                                    "    def run(self):\n        return helper()\n", encoding="utf-8")

        graph = build_graph(self.root)
        edges = {(e["source"], e["relation"], e["target"], e["confidence"]) for e in graph["edges"]}

        self.assertIn(("mod:pkg.app", "imports", "mod:pkg.base", "EXTRACTED"), edges)
        self.assertIn(("pkg.app:App.run", "calls", "pkg.base:helper", "INFERRED"), edges)
        self.assertIn(("pkg.app:App", "inherits", "pkg.base:Base", "INFERRED"), edges)
        self.assertIn("<-- calls    pkg.app:App.run", explain(graph, "helper"))
        self.assertIn("pkg.base:helper", shortest_path(graph, "App", "helper"))

    # Security scanner
    def test_scanner_flags_and_masks_secrets_and_honours_ignore(self) -> None:
        code = self.root / "app.py"
        code.write_text('API_KEY = "sk-live-1234567890abcdef"\nsubprocess.run(cmd, shell=True)\n'
                        "run(cmd, shell=True)  # agentbhai: ignore\n", encoding="utf-8")

        findings = scan_files(self.root, [code])

        self.assertEqual([(f.rule, f.line) for f in findings], [("hardcoded-secret", 1), ("shell-injection-risk", 2)])
        self.assertNotIn("1234567890abcdef", findings[0].snippet)

    # OpenAI-compatible server
    def test_server_serves_models_completions_streaming_and_auth(self) -> None:
        (self.root / "sources" / "guide.md").write_text("Deploy after tests pass.\n", encoding="utf-8")
        router = _Scripted(["Answer [sources/guide.md:L1]"])
        server = make_server(self.root, router, port=0, api_key="secret")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/v1"
        auth = {"Authorization": "Bearer secret", "Content-Type": "application/json"}

        def post(body: dict) -> bytes:
            request = Request(f"{base}/chat/completions", json.dumps(body).encode(), auth, method="POST")
            with urlopen(request, timeout=10) as response:
                return response.read()

        try:
            with self.assertRaises(HTTPError) as denied:
                urlopen(f"{base}/models", timeout=10)
            self.assertEqual(denied.exception.code, 401)

            with urlopen(Request(f"{base}/models", headers=auth), timeout=10) as response:
                ids = [m["id"] for m in json.loads(response.read())["data"]]
            self.assertIn("agentbhai:reviewer", ids)

            reply = json.loads(post({"model": "agentbhai", "messages": [{"role": "user", "content": "deploy when"}]}))
            self.assertEqual(reply["choices"][0]["message"]["content"], "Answer [sources/guide.md:L1]")
            self.assertIn("[sources/guide.md:L1] Deploy after tests pass.", router.seen[0][-1]["content"])

            events = post({"model": "agentbhai:researcher", "stream": True,
                           "messages": [{"role": "user", "content": "hi"}]}).decode().split("\n\n")
            deltas = [json.loads(e[6:])["choices"][0]["delta"].get("content", "") for e in events
                      if e.startswith("data: {")]
            self.assertEqual("".join(deltas), "Hello")
            self.assertIn("data: [DONE]", events)
            self.assertIn("meticulous researcher", router.seen[1][0]["content"])
        finally:
            server.shutdown()
            server.server_close()

    def test_server_refuses_public_bind_without_key(self) -> None:
        with self.assertRaisesRegex(WorkspaceError, "API key"):
            make_server(self.root, _Scripted([]), host="0.0.0.0", port=0)


if __name__ == "__main__":
    unittest.main()
