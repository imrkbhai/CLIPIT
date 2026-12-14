import io
import json
import os
import sys
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agentbhai.dashboard import ACTION_TOKEN, render_dashboard, render_episode, render_run
from agentbhai.lessons import add_lessons
from agentbhai.mcp import McpServer
from agentbhai.personas import BUILT_IN
from agentbhai.studio import stage_status as studio_status
from agentbhai.providers import (
    ChatResult,
    ProviderConfig,
    ProviderError,
    ToolCall,
    _request,
    chat_result,
    delete_ollama_model,
    pull_ollama_model,
)
from agentbhai.router import Completion, load_providers, with_reasoning
from agentbhai.runner import run_agent
from agentbhai.schedule import add_job, parse_interval, run_due
from agentbhai.semantic import build_index, find_evidence
from agentbhai.server import make_server
from agentbhai.snapshots import Snapshot
from agentbhai.teams import run_team
from agentbhai.tools import ToolContext
from agentbhai.workspace import WorkspaceError, initialize

OLLAMA = ProviderConfig("o", "ollama", "http://ollama", "m")
OPENAI = ProviderConfig("p", "openai", "http://api/v1", "m")
_VOCAB = [("cat", "kitten", "feline"), ("dog", "puppy"), ("invoice", "billing")]


def fake_embed(_provider, texts):
    """Words in the same synonym group share a dimension, so 'kitten' finds 'cat'."""
    return [[float(sum(w in t.casefold() for w in group)) + 0.01 for group in _VOCAB] for t in texts]


class _Response:
    def __init__(self, payload=None, lines=None):
        self.payload, self.lines = payload, lines or []

    def __iter__(self):
        return iter(self.lines)

    def read(self):
        return json.dumps(self.payload).encode()

    def close(self):
        return None


class _Router:
    """Scripted completer; items are strings, Completions, or exceptions to raise."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def complete(self, messages, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, Completion) else Completion(reply, "fake")

    def stream(self, messages):
        self.calls.append({"messages": messages, "tools": None})
        return "fake", iter(["Hi ", "there"])


class PortedFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = initialize(Path(self.temp.name) / "ws")
        self.denied = []

    def tearDown(self):
        self.temp.cleanup()

    def _ctx(self, approve=True, embedder=None):
        def approver(description):
            if not approve:
                self.denied.append(description)
            return approve
        return ToolContext(self.root, approver, Snapshot(self.root, "test"), embedder=embedder)

    # 1. MCP server
    def test_mcp_lists_and_calls_tools_and_respects_approval(self):
        (self.root / "notes" / "a.md").write_text("hello\n", encoding="utf-8")
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "read_file", "arguments": {"path": "notes/a.md"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "write_file", "arguments": {"path": "notes/b.md", "content": "x"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "nope"},
        ]
        stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\nnot json\n")
        stdout = io.StringIO()

        McpServer(self._ctx(approve=False), log=io.StringIO()).serve(stdin, stdout)
        replies = {r["id"]: r for r in map(json.loads, stdout.getvalue().splitlines())}

        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-03-26")
        tools = {t["name"]: t for t in replies[2]["result"]["tools"]}
        self.assertTrue(tools["read_file"]["annotations"]["readOnlyHint"])
        self.assertEqual(tools["read_file"]["inputSchema"]["required"], ["path"])
        self.assertEqual(replies[3]["result"]["content"][0]["text"], "1: hello")
        self.assertTrue(replies[4]["result"]["isError"])
        self.assertFalse((self.root / "notes" / "b.md").exists())
        self.assertEqual(replies[5]["error"]["code"], -32601)
        self.assertEqual(replies[None]["error"]["code"], -32700)
        self.assertEqual(len(replies), 6)  # the notification got no reply

    # 2. Semantic search
    @patch("agentbhai.semantic.embed", side_effect=fake_embed)
    def test_semantic_index_is_incremental_and_finds_synonyms(self, embed_mock):
        (self.root / "sources" / "pets.md").write_text("The cat sat on the mat.\n", encoding="utf-8")
        (self.root / "sources" / "money.md").write_text("Send the invoice monthly.\n", encoding="utf-8")

        first = build_index(self.root, OLLAMA)
        second = build_index(self.root, OLLAMA)
        (self.root / "sources" / "money.md").unlink()
        third = build_index(self.root, OLLAMA)

        self.assertEqual((first.embedded, second.embedded, third.removed), (2, 0, 1))
        hits = find_evidence(self.root, "kitten", 3, OLLAMA)
        self.assertEqual(hits[0].path, "sources/pets.md")
        self.assertEqual(find_evidence(self.root, "kitten", 3, None), [])

    # 3. Agent teams
    def test_team_reviews_until_approved_and_passes_feedback_to_builder(self):
        router = _Router([
            "1. Create notes/out.md",
            '{"tool": "write_file", "args": {"path": "notes/out.md", "content": "v1"}}',
            '{"final": "Wrote v1"}',
            "Missing a title.\nVERDICT: CHANGES",
            '{"tool": "write_file", "args": {"path": "notes/out.md", "content": "# Title\\nv2"}}',
            '{"final": "Added a title"}',
            "Looks right.\nVERDICT: APPROVE",
        ])
        ctx = self._ctx()

        result = run_team(self.root, "write the note", router, BUILT_IN["researcher"], BUILT_IN["lean-engineer"],
                          BUILT_IN["reviewer"], ctx, max_rounds=3, learn=False)

        self.assertTrue(result.approved)
        self.assertEqual(len(result.rounds), 2)
        self.assertIn("Missing a title.", router.calls[4]["messages"][1]["content"])
        self.assertIn("v1", router.calls[3]["messages"][1]["content"])
        self.assertTrue((result.run_dir / "round-02" / "review.md").is_file())
        self.assertEqual((self.root / "notes" / "out.md").read_text(encoding="utf-8"), "# Title\nv2")

    # 4. Anthropic + embeddings endpoints, 8. dashboard route
    def test_server_speaks_anthropic_embeddings_and_dashboard(self):
        router = _Router([Completion("Grounded answer", "fake")])
        server = make_server(self.root, router, port=0, api_key="k", embedder=OLLAMA)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def post(path, body):
            request = Request(base + path, json.dumps(body).encode(),
                              {"x-api-key": "k", "Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=10) as response:
                return response.read().decode()

        try:
            reply = json.loads(post("/v1/messages", {"model": "agentbhai", "max_tokens": 50,
                                                     "system": "Be brief",
                                                     "messages": [{"role": "user", "content": "hi"}]}))
            self.assertEqual(reply["content"], [{"type": "text", "text": "Grounded answer"}])
            self.assertIn("Client instructions:\nBe brief", router.calls[0]["messages"][0]["content"])

            events = post("/v1/messages", {"model": "agentbhai", "max_tokens": 50, "stream": True,
                                           "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]})
            names = [line[7:] for line in events.splitlines() if line.startswith("event: ")]
            self.assertEqual(names[0], "message_start")
            self.assertEqual(names[-1], "message_stop")
            self.assertIn('"text": "there"', events)

            with patch("agentbhai.server.embed", return_value=[[0.1, 0.2], [0.3, 0.4]]):
                vectors = json.loads(post("/v1/embeddings", {"model": "x", "input": ["a", "b"]}))
            self.assertEqual([d["index"] for d in vectors["data"]], [0, 1])

            with self.assertRaises(HTTPError) as denied:
                urlopen(base + "/dashboard", timeout=10)
            self.assertEqual(denied.exception.code, 401)
            with urlopen(base + "/dashboard?key=k", timeout=10) as response:
                self.assertIn("Provider requests", response.read().decode())
        finally:
            server.shutdown()
            server.server_close()

    # 5. Native tool calling
    @patch("agentbhai.providers.urlopen")
    def test_native_tool_calls_parse_for_both_apis_and_history_round_trips(self, open_url):
        open_url.return_value = _Response({"message": {"content": "", "tool_calls": [
            {"function": {"name": "read_file", "arguments": {"path": "a.md"}}}]}})
        ollama = chat_result(OLLAMA, [{"role": "user", "content": "q"}], tools=[{"type": "function"}])
        self.assertEqual(ollama.tool_calls, (ToolCall("call_0", "read_file", {"path": "a.md"}),))

        open_url.return_value = _Response({"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "search", "arguments": '{"query": "x"}'}}]}}]})
        openai = chat_result(OPENAI, [{"role": "user", "content": "q"}])
        self.assertEqual(openai.tool_calls, (ToolCall("c1", "search", {"query": "x"}),))

        history = [{"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "search",
                                                                       "arguments": {"query": "x"}}]},
                   {"role": "tool", "tool_call_id": "c1", "name": "search", "content": "result"}]
        _, wire_openai, _ = _request(OPENAI, history, stream=False)
        _, wire_ollama, _ = _request(OLLAMA, history, stream=False)
        self.assertEqual(wire_openai["messages"][0]["tool_calls"][0]["function"]["arguments"], '{"query": "x"}')
        self.assertEqual(wire_openai["messages"][1], {"role": "tool", "tool_call_id": "c1", "content": "result"})
        self.assertEqual(wire_ollama["messages"][1], {"role": "tool", "content": "result", "tool_name": "search"})

    def test_agent_uses_native_tools_and_falls_back_to_json(self):
        (self.root / "notes" / "a.md").write_text("alpha\n", encoding="utf-8")
        router = _Router([Completion("", "fake", (ToolCall("c1", "read_file", {"path": "notes/a.md"}),)),
                          Completion("It says alpha.", "fake")])
        result = run_agent(self.root, "read a", router, BUILT_IN["assistant"], self._ctx(), learn=False,
                           native_tools=True)
        self.assertEqual(result.final, "It says alpha.")
        self.assertEqual(router.calls[1]["messages"][-1]["role"], "tool")
        self.assertTrue(router.calls[0]["tools"])

        fallback = _Router([ProviderError("HTTP 400: model does not support tools"), '{"final": "done"}'])
        result = run_agent(self.root, "x", fallback, BUILT_IN["assistant"], self._ctx(), learn=False,
                           native_tools=True)
        self.assertEqual(result.final, "done")
        self.assertIsNone(fallback.calls[1]["tools"])
        self.assertIn('"final"', fallback.calls[1]["messages"][0]["content"])

    def test_agent_is_nudged_once_when_it_describes_instead_of_acting(self):
        router = _Router(["I will create notes/c.md now. Would you like me to proceed?",
                          '{"tool": "write_file", "args": {"path": "notes/c.md", "content": "done"}}',
                          '{"final": "Created notes/c.md"}'])
        result = run_agent(self.root, "create notes/c.md", router, BUILT_IN["assistant"], self._ctx(), learn=False)

        self.assertEqual(result.final, "Created notes/c.md")
        self.assertTrue((self.root / "notes" / "c.md").exists())
        self.assertIn("nobody can answer questions", router.calls[1]["messages"][-1]["content"])

        plain = _Router(["Would you like more detail?", "Would you like more detail?"])
        result = run_agent(self.root, "what is x", plain, BUILT_IN["assistant"], self._ctx(), learn=False)
        self.assertEqual((result.final, len(plain.calls)), ("Would you like more detail?", 2))

    @patch("agentbhai.router.chat_result")
    def test_router_cools_down_overloaded_provider(self, fake_chat):
        from agentbhai.router import Router

        fake_chat.side_effect = [ProviderError("HTTP 503: overloaded"), ChatResult("a"), ChatResult("b")]
        router = Router([OPENAI, OLLAMA], self.root / ".agentbhai" / "usage.json")

        self.assertEqual(router.complete([]).provider, "o")
        self.assertEqual(router.complete([]).provider, "o")
        self.assertEqual([c.args[0].name for c in fake_chat.call_args_list], ["p", "o", "o"])

    # 6. Reasoning effort
    def test_reasoning_effort_maps_per_api_and_is_validated(self):
        off = with_reasoning([OLLAMA, OPENAI], "off")
        high = with_reasoning([OLLAMA, OPENAI], "high")
        self.assertIs(_request(off[0], [], False)[1]["think"], False)
        self.assertNotIn("reasoning_effort", _request(off[1], [], False)[1])
        self.assertIs(_request(high[0], [], False)[1]["think"], True)
        self.assertEqual(_request(high[1], [], False)[1]["reasoning_effort"], "high")
        with self.assertRaises(ProviderError):
            with_reasoning([OLLAMA], "max")
        (self.root / "agentbhai.json").write_text(json.dumps({"providers": [
            {"name": "x", "kind": "openai", "base_url": "u", "model": "m", "reasoning_effort": "extreme"}]}),
            encoding="utf-8")
        with self.assertRaisesRegex(ProviderError, "reasoning_effort"):
            load_providers(self.root)

    # 7. Encrypted key store
    def test_key_store_encrypts_and_providers_use_it(self):
        if sys.platform != "win32":
            try:
                import cryptography  # noqa: F401
            except ImportError:
                self.skipTest("needs the cryptography package outside Windows")
        from agentbhai import keystore

        home = Path(self.temp.name) / "home"
        env = {"AGENTBHAI_HOME": str(home), "AGENTBHAI_KEYSTORE_PASSPHRASE": "test-pass"}
        with patch.dict(os.environ, env):
            os.environ.pop("CF_STORED_KEY", None)
            keystore.set_key("CF_STORED_KEY", "sk-secret-value-123")
            self.assertNotIn("sk-secret-value-123", (home / "keys.json").read_text(encoding="utf-8"))
            self.assertEqual(keystore.get_key("CF_STORED_KEY"), "sk-secret-value-123")
            self.assertEqual(keystore.list_keys(), ["CF_STORED_KEY"])
            provider = ProviderConfig("p", "openai", "http://api/v1", "m", api_key_env="CF_STORED_KEY")
            self.assertEqual(_request(provider, [], False)[2]["Authorization"], "Bearer sk-secret-value-123")
            self.assertTrue(keystore.delete_key("CF_STORED_KEY"))
            self.assertIsNone(keystore.get_key("CF_STORED_KEY"))
            with self.assertRaises(keystore.KeyStoreError):
                keystore.set_key("bad name", "x")

    # 8. Dashboard rendering
    def test_dashboard_escapes_content_and_rejects_bad_run_names(self):
        add_lessons(self.root, "run-1", ["<script>alert(1)</script> lesson"])
        (self.root / "runs" / "20260101-000000-agent-x").mkdir()
        (self.root / "runs" / "20260101-000000-agent-x" / "trace.md").write_text("Check: pass\n", encoding="utf-8")

        page = render_dashboard(self.root)

        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("class='pass'", page)
        self.assertIsNotNone(render_run(self.root, "20260101-000000-agent-x"))
        self.assertIsNone(render_run(self.root, ".."))
        self.assertIsNone(render_run(self.root, "missing"))

    def test_dashboard_studio_pages_media_and_token_protected_actions(self):
        ep = self.root / "studio" / "20260101-demo"
        (ep / "07_approval").mkdir(parents=True)
        (ep / "05_video").mkdir()
        (ep / "episode.json").write_text(json.dumps({"topic": "<b>Demo</b>", "format": "shorts"}), encoding="utf-8")
        (ep / "07_approval" / "check.md").write_text("pending: human approval\n", encoding="utf-8")
        (ep / "05_video" / "video.mp4").write_bytes(b"0123456789")
        (self.root / "secret.txt").write_text("nope", encoding="utf-8")

        page = render_dashboard(self.root)
        self.assertIn("/dashboard/episode/20260101-demo", page)
        self.assertIn("&lt;b&gt;Demo&lt;/b&gt;", page)
        self.assertIn("Approve", render_episode(self.root, "20260101-demo"))
        self.assertIsNone(render_episode(self.root, "../x"))

        server = make_server(self.root, None, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            ranged = urlopen(Request(base + "/dashboard/media/20260101-demo/05_video/video.mp4",
                                     headers={"Range": "bytes=2-5"}))
            self.assertEqual((ranged.status, ranged.read()), (206, b"2345"))
            for bad in ("/dashboard/media/..%2Fsecret.txt", "/dashboard/media/20260101-demo/episode.json"):
                with self.assertRaises(HTTPError):
                    urlopen(base + bad)

            action = base + "/dashboard/episode/20260101-demo/action"
            urlopen(Request(action, data=b"action=approve&token=forged", method="POST")).read()
            self.assertTrue(studio_status(ep / "07_approval").startswith("pending"))
            urlopen(Request(action, data=f"action=reject&reason=too+slow&token={ACTION_TOKEN}".encode(),
                            method="POST")).read()
            self.assertEqual(studio_status(ep / "07_approval"), "fail: rejected: too slow")
            self.assertIn("too slow", (self.root / "LESSONS.md").read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()

    # 9. Ollama model management
    @patch("agentbhai.providers.urlopen")
    def test_model_pull_reports_progress_and_delete_uses_delete(self, open_url):
        open_url.return_value = _Response(lines=[b'{"status":"pulling manifest"}\n',
                                                 b'{"status":"downloading","total":100,"completed":50}\n',
                                                 b'{"status":"success"}\n'])
        progress = []
        pull_ollama_model("http://o", "llama3.2", progress.append)
        self.assertEqual(progress, ["pulling manifest", "downloading 50%", "success"])

        open_url.return_value = _Response(lines=[b'{"error":"model not found"}\n'])
        with self.assertRaisesRegex(ProviderError, "model not found"):
            pull_ollama_model("http://o", "nope", progress.append)

        open_url.return_value = _Response({})
        delete_ollama_model("http://o", "llama3.2")
        request = open_url.call_args.args[0]
        self.assertEqual((request.get_method(), request.full_url), ("DELETE", "http://o/api/delete"))

    # 10. Scheduler
    def test_schedule_validates_jobs_and_runs_due_ones_once(self):
        self.assertEqual(parse_interval("2h"), 7200)
        for bad in ("10s", "soon"):
            with self.assertRaises(WorkspaceError):
                parse_interval(bad)
        with self.assertRaisesRegex(WorkspaceError, "one AgentBhai command"):
            add_job(self.root, "x", "1h", ["serve"])
        with self.assertRaisesRegex(WorkspaceError, "--workspace"):
            add_job(self.root, "x", "1h", ["index", "--workspace", "elsewhere"])
        add_job(self.root, "reindex", "1h", ["index"])

        env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        with patch.dict(os.environ, env):
            now = datetime.now()
            first = run_due(self.root, now)
            again = run_due(self.root, now + timedelta(minutes=5))
            later = run_due(self.root, now + timedelta(hours=2))

        self.assertEqual([(r.name, r.exit_code) for r in first], [("reindex", 0)])
        self.assertEqual((again, len(later)), ([], 1))
        self.assertIn("Rebuilt index", first[0].log.read_text(encoding="utf-8"))
        jobs = json.loads((self.root / "schedules.json").read_text(encoding="utf-8"))["jobs"]
        self.assertEqual(jobs[0]["last_status"], "pass")

    def test_cli_schedule_add_parses_quoted_command(self):
        from agentbhai.cli import main

        code = main(["schedule", "add", "nightly", "--every", "1d", "--run", 'ask "what changed?" --limit 3',
                     "--workspace", str(self.root)])

        self.assertEqual(code, 0)
        job = json.loads((self.root / "schedules.json").read_text(encoding="utf-8"))["jobs"][0]
        self.assertEqual(job["args"], ["ask", "what changed?", "--limit", "3"])

    def test_cli_mcp_ignores_auto_approve_writes_without_allow_writes(self):
        import subprocess

        (self.root / "agentbhai.json").write_text(json.dumps({"auto_approve_writes": True}), encoding="utf-8")
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "write_file", "arguments": {"path": "x.md", "content": "x"}}}
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}

        result = subprocess.run([sys.executable, "-m", "agentbhai.cli", "mcp", "--workspace", str(self.root)],
                                input=json.dumps(call) + "\n", capture_output=True, text=True, env=env, timeout=60)

        self.assertTrue(json.loads(result.stdout)["result"]["isError"])
        self.assertFalse((self.root / "x.md").exists())


if __name__ == "__main__":
    unittest.main()
