import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agentbhai.agent import build_messages, read_memory
from agentbhai.loop import run_loop
from agentbhai.personas import BUILT_IN, get_persona, import_persona
from agentbhai.providers import ChatResult, ProviderConfig, ProviderError, chat
from agentbhai.router import Completion, Router, load_providers
from agentbhai.workspace import WorkspaceError, initialize, remember


class _Response:
    def __init__(self, payload: object = None, lines: list[bytes] | None = None) -> None:
        self.payload = payload
        self.lines = lines or []

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def __iter__(self):
        return iter(self.lines)

    def close(self) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class _ScriptedRouter:
    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.requests: list[str] = []
        self.systems: list[str] = []

    def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.requests.append(messages[-1]["content"])
        self.systems.append(messages[0]["content"])
        return Completion(self.replies[len(self.requests) - 1], "fake")


class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.root = initialize(Path(self.temp.name) / "ws")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _providers(self, limit: int | None = None) -> list[ProviderConfig]:
        return [
            ProviderConfig("primary", "ollama", "http://primary", "m"),
            ProviderConfig("backup", "ollama", "http://backup", "m", daily_request_limit=limit),
        ]

    @patch("agentbhai.router.chat_result")
    def test_router_fails_over_and_tracks_usage(self, fake_chat: object) -> None:
        fake_chat.side_effect = [ProviderError("HTTP 429"), ChatResult("answer")]
        router = Router(self._providers(), self.root / ".agentbhai" / "usage.json")

        completion = router.complete([{"role": "user", "content": "q"}])

        self.assertEqual(completion, Completion("answer", "backup"))
        self.assertEqual((router.requests_today("primary"), router.requests_today("backup")), (1, 1))

    @patch("agentbhai.router.chat_result")
    def test_router_skips_provider_at_daily_limit(self, fake_chat: object) -> None:
        fake_chat.side_effect = ProviderError("down")
        router = Router(self._providers(limit=1), self.root / ".agentbhai" / "usage.json")
        with self.assertRaises(ProviderError):
            router.complete([{"role": "user", "content": "q"}])
        with self.assertRaisesRegex(ProviderError, "All providers failed:\n  primary"):
            router.complete([{"role": "user", "content": "q"}])
        self.assertEqual(fake_chat.call_count, 3)

    def test_config_rejects_inline_api_keys(self) -> None:
        (self.root / "agentbhai.json").write_text(json.dumps({"providers": [
            {"name": "x", "kind": "openai", "base_url": "u", "model": "m", "api_key": "secret"}]}),
            encoding="utf-8")
        with self.assertRaisesRegex(ProviderError, "api_key_env"):
            load_providers(self.root)

    @patch("agentbhai.providers.urlopen")
    def test_openai_provider_sends_key_from_environment(self, open_url: object) -> None:
        open_url.return_value = _Response({"choices": [{"message": {"content": "hi"}}]})
        provider = ProviderConfig("p", "openai", "https://api.test/v1", "m", api_key_env="CF_TEST_KEY")

        with patch.dict(os.environ, {"CF_TEST_KEY": "k"}):
            self.assertEqual(chat(provider, []), "hi")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.test/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer k")
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ProviderError, "CF_TEST_KEY"):
            chat(provider, [])

    def test_imported_agency_style_persona_and_memory_shape_prompt(self) -> None:
        source = Path(self.temp.name) / "Data-Engineer.md"
        source.write_text('---\nname: Data Engineer\ndescription: "Pipelines"\ncolor: green\n---\n\n'
                          "# Data Engineer\nYou build reliable pipelines.\n", encoding="utf-8")
        import_persona(self.root, source)
        remember(self.root, "Answer in British English.")

        messages = build_messages(get_persona(self.root, "data-engineer"), read_memory(self.root), "Q", [])

        self.assertIn("You build reliable pipelines.", messages[0]["content"])
        self.assertIn("- Answer in British English.", messages[0]["content"])
        with self.assertRaisesRegex(WorkspaceError, "Unknown persona"):
            get_persona(self.root, "missing")

    def test_loop_feeds_check_failure_back_until_pass_and_learns(self) -> None:
        router = _ScriptedRouter(["## Attempt\n```python\nprint('v1')\n```",
                                  "## Attempt\n```python\nprint('ok')\n```",
                                  "Lessons:\n- Printing ok satisfies the print check\n- none"])
        check = (f'"{sys.executable}" -c "import os,sys; '
                 "t=open(os.environ['AGENTBHAI_CANDIDATE']).read(); print('saw', t.strip()); "
                 "sys.exit(0 if 'ok' in t else 1)\"")

        result = run_loop(self.root, "print ok", router, BUILT_IN["lean-engineer"], "", [], check, 3)

        self.assertTrue(result.passed)
        self.assertEqual([i.status for i in result.iterations], ["fail", "pass"])
        self.assertIn("saw print('v1')", router.requests[1])
        self.assertTrue((result.run_dir / "iteration-02" / "candidate.py").is_file())
        first_line = (result.run_dir / "iteration-01" / "check.md").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "fail: exit code 1")
        self.assertEqual(result.lessons_added, 1)

        next_router = _ScriptedRouter(["attempt"])
        run_loop(self.root, "print ok again", next_router, BUILT_IN["assistant"], "", [])
        self.assertIn("Printing ok satisfies the print check", next_router.systems[0])

    def test_loop_without_check_stops_for_human_review(self) -> None:
        result = run_loop(self.root, "draft plan", _ScriptedRouter(["plan"]), BUILT_IN["assistant"], "", [])

        self.assertIsNone(result.passed)
        self.assertEqual(len(result.iterations), 1)
        self.assertIn("pending", (result.run_dir / "iteration-01" / "check.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
