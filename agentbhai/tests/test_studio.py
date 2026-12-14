import json
import shutil
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agentbhai import creator, trends
from agentbhai.catalog import catalog, install_personas
from agentbhai.cli import main
from agentbhai.lessons import all_lessons
from agentbhai.router import Completion
from agentbhai.schedule import add_job
from agentbhai.studio import (
    Episode,
    apply_lexicon,
    approve,
    kinetic_ass,
    load_lexicon,
    measure_lufs,
    new_episode,
    pending_approvals,
    reject,
    run_episode,
    stage_status,
)
from agentbhai.workspace import WorkspaceError, initialize

RESEARCH = "## Angle\nInvoices eat time.\n\n## Hooks\n- a\n\n## Key points\n" + "- point about invoices\n" * 20
WEAK_SCRIPT = {"hook_options": ["Things", "Stuff here", "Hello"],
               "scenes": [{"narration": "Invoices take time to write.", "on_screen_text": "Invoices", "visual": "desk"}] * 3,
               "cta": "Follow"}
GOOD_SCRIPT = {
    "hook_options": ["Stop losing 3 hours a week on invoices", "Invoices are annoying", "Here is a tip"],
    "scenes": [
        {"narration": "Most freelancers type every invoice by hand, line by line.", "on_screen_text": "Typing by hand",
         "visual": "laptop desk"},
        {"narration": "Save one template, then copy it for each client in seconds.", "on_screen_text": "One template",
         "visual": "spreadsheet"},
        {"narration": "Follow for one tiny time saver every day.", "on_screen_text": "Follow for more",
         "visual": "phone"},
    ],
    "cta": "Follow for more"}
SEO = {"youtube": {"title": "Invoice template trick for freelancers", "description": "Stop typing invoices.\n#freelance",
                   "tags": ["invoices", "freelance"]},
       "instagram": {"caption": "Stop losing 3 hours a week on invoices. Save this and try it on your next client. "
                                "Comment TEMPLATE and tell me what you bill for.", "hashtags": ["freelance", "invoices"]},
       "facebook": {"caption": "One template, every invoice."}}


class _Router:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def complete(self, messages, tools=None):
        self.prompts.append(messages[-1]["content"])
        return Completion(self.replies.pop(0), "fake")


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = initialize(Path(self.temp.name) / "ws")

    def tearDown(self):
        self.temp.cleanup()

    def test_creator_tools_clean_score_and_lint(self):
        cleaned, _ = creator.humanize("Let\u2019s delve into this game-changing tool \u2014 truly a testament.")
        self.assertNotIn("\u2014", cleaned)
        self.assertNotIn("delve", cleaned.casefold())
        self.assertGreater(creator.hook_score("Stop losing 3 hours a week on invoices")[0],
                           creator.hook_score("Things")[0])
        lint = creator.lint_caption("x" * 300)
        self.assertTrue(lint["truncated"])
        self.assertLess(creator.ai_tell_score("We delve into a game-changing tapestry \u2014 a testament.")[0], 50)

    def test_trend_research_uses_clipit_last30days_engine(self):
        data = {"results": [{"source": "hackernews", "title": "HN story", "url": "https://news.ycombinator.com/item?id=1",
                             "engagement": 70, "relevance": 0.9},
                            {"source": "youtube", "title": "viral", "url": "https://youtu.be/v",
                             "engagement": 5000, "relevance": 0.8}],
                "sources": {"hackernews": "ok", "youtube": "ok", "reddit": "error: HTTP 403"}}
        engine = types.SimpleNamespace(research=lambda topic, sources: data)
        with patch.object(trends, "_engine", return_value=engine):
            report = trends.research_trends("invoices")
        self.assertEqual([i.title for i in report.items], ["HN story", "viral"])
        self.assertEqual(report.items[1].engagement, "5,000 engagement")
        self.assertIn("reddit", report.unavailable)
        self.assertIn("## youtube", report.markdown())
        with patch.object(trends, "_engine", side_effect=RuntimeError("engine missing")):
            self.assertIn("last30days", trends.research_trends("invoices").unavailable)

    def test_kinetic_captions_and_lexicon(self):
        ass = kinetic_ass([{"narration": "one two {three}"}], [3.0], (1080, 1920))
        self.assertIn("{\\k", ass)
        self.assertIn("(three)", ass)
        self.assertIn("PlayResY: 1920", ass)
        (self.root / "studio").mkdir()
        (self.root / "studio" / "LEXICON.md").write_text("- SQL = sequel\n", encoding="utf-8")
        self.assertEqual(apply_lexicon("Learn SQL fast, not SQLite", load_lexicon(self.root)),
                         "Learn sequel fast, not SQLite")

    def test_script_stage_retries_weak_hooks_with_feedback(self):
        ep = new_episode(self.root, "invoice templates", duration=20, voice="sapi", trends=False)
        router = _Router([RESEARCH, json.dumps(WEAK_SCRIPT), json.dumps(GOOD_SCRIPT)])
        with patch("agentbhai.studio._narration", side_effect=RuntimeError("stop after script")):
            with self.assertRaises(RuntimeError):
                run_episode(ep, router)
        self.assertIn("best hook scored", router.prompts[2])
        script = ep.script()
        self.assertEqual(script["hook"], "Stop losing 3 hours a week on invoices")
        self.assertEqual(script["scenes"][0]["narration"], script["hook"])
        self.assertEqual(stage_status(ep.stage("02_script")), "pass")

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("ffmpeg"), "needs Windows speech and ffmpeg")
    def test_full_pipeline_renders_mastered_video_and_waits_for_approval(self):
        ep = new_episode(self.root, "invoice templates", duration=20, voice="sapi", trends=False)
        router = _Router([RESEARCH, json.dumps(GOOD_SCRIPT), json.dumps(SEO)])

        results = run_episode(ep, router)

        self.assertEqual([r.passed for r in results], [True] * 6 + [False])
        video = ep.stage("05_video") / "video.mp4"
        self.assertTrue(video.is_file())
        self.assertAlmostEqual(measure_lufs(video), -14.0, delta=2.5)
        self.assertTrue((ep.stage("05_video") / "captions.ass").is_file())
        self.assertEqual([e.slug for e in pending_approvals(self.root)], [ep.slug])

        self.assertEqual(reject(ep, "Hook needs a number in the first two words"), 1)
        self.assertIn("Hook needs a number", all_lessons(self.root)[-1])
        with self.assertRaises(WorkspaceError):
            approve(ep)
        run_episode(ep, None, start_from="07_approval")
        approve(ep)
        self.assertEqual(stage_status(ep.stage("07_approval")), "pass")
        self.assertEqual(pending_approvals(self.root), [])

    def test_scheduler_cannot_approve_studio_episodes(self):
        with self.assertRaisesRegex(WorkspaceError, "human decision"):
            add_job(self.root, "auto-approve", "1d", ["studio", "approve", "x"])
        add_job(self.root, "daily-draft", "1d", ["studio", "make", "invoice tips"])

    def test_instagram_skills_are_installable_personas(self):
        ids = [e.id for e in catalog("ig")]
        self.assertIn("ig/ig-reel", ids)
        self.assertNotIn(">-", next(e for e in catalog("ig") if e.id == "ig/ig-reel").persona.description)
        self.assertEqual(install_personas(self.root, ["ig/ig-caption"]), ["ig-caption"])
        self.assertEqual(main(["personas", "list", "--workspace", str(self.root)]), 0)

    def test_cli_creator_hook_ranks_lines(self):
        self.assertEqual(main(["creator", "hook", "Hello\nStop losing 3 hours a week on invoices"]), 0)

    def test_episode_names_cannot_escape_the_studio(self):
        with self.assertRaises(WorkspaceError):
            Episode(self.root, "../outside")


if __name__ == "__main__":
    unittest.main()
