import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from clipper import trend_research


class TrendResearchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = mock.patch.object(trend_research, "STATE_DIR", Path(temp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_mock_run_returns_ranked_linked_results(self):
        report = trend_research.research("ai video editing", ["reddit", "hackernews"], mock=True)
        self.assertEqual(report["query"], "ai video editing")
        self.assertTrue(report["results"])
        relevance = [item["relevance"] for item in report["results"]]
        self.assertEqual(relevance, sorted(relevance, reverse=True))
        self.assertTrue(all(item["url"].startswith("http") or item["url"] == "" for item in report["results"]))
        self.assertIn("reddit", report["sources"])

    def test_summarize_totals_engagement_and_drops_unsafe_links(self):
        report = trend_research.summarize({"results": [
            {"title": "a", "url": "javascript:alert(1)", "engagement": {"upvotes": 10, "comments": 5},
             "relevance_score": 0.2},
            {"title": "b", "url": "https://example.com", "engagement": 7, "relevance_score": 0.9},
        ]})
        self.assertEqual([item["title"] for item in report["results"]], ["b", "a"])
        self.assertEqual(report["results"][1]["engagement"], 15)
        self.assertEqual(report["results"][1]["url"], "")

    def test_rejects_bad_topic_and_unknown_sources(self):
        with self.assertRaises(trend_research.TrendResearchError):
            trend_research.research("ai")
        with self.assertRaises(trend_research.TrendResearchError):
            trend_research.research("ai video editing", ["not-a-source"])

    def test_agent_reach_youtube_search_normalizes_results_and_omits_non_youtube_urls(self):
        response = {
            "ok": True,
            "channel": "youtube",
            "action": "search",
            "backend": "yt-dlp",
            "items": [
                {"title": "Good video", "url": "https://www.youtube.com/watch?v=abc",
                 "author": "Channel", "text": "Description", "raw": {"duration": 120, "view_count": 42}},
                {"title": "Unsafe link", "url": "https://example.com/video"},
            ],
        }
        with (
            mock.patch.object(trend_research, "_agent_reach_executable", return_value="agent-reach.exe"),
            mock.patch("clipper.trend_research.subprocess.run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(response), stderr=""
            )) as run,
        ):
            result = trend_research.agent_reach_youtube_search("  AI   video editing ", 5)

        self.assertEqual(result["query"], "AI video editing")
        self.assertEqual(result["backend"], "yt-dlp")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["view_count"], 42)
        self.assertEqual(result["results"][0]["duration"], 120)
        self.assertEqual(run.call_args.args[0], [
            "agent-reach.exe", "youtube", "search", "AI video editing", "--limit", "5",
        ])
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_agent_reach_youtube_search_reports_setup_and_upstream_errors(self):
        with mock.patch.object(
            trend_research, "_agent_reach_executable",
            side_effect=trend_research.TrendResearchError("Agent-Reach CLI not found."),
        ):
            with self.assertRaisesRegex(trend_research.TrendResearchError, "CLI not found"):
                trend_research.agent_reach_youtube_search("AI video editing")

        response = {"ok": False, "error": {"code": "RATE_LIMITED", "message": "Too many requests"}}
        with (
            mock.patch.object(trend_research, "_agent_reach_executable", return_value="agent-reach.exe"),
            mock.patch("clipper.trend_research.subprocess.run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps(response), stderr=""
            )),
        ):
            with self.assertRaisesRegex(trend_research.TrendResearchError, "RATE_LIMITED"):
                trend_research.agent_reach_youtube_search("AI video editing")

    def test_agent_reach_youtube_search_validates_topic_and_limit(self):
        with mock.patch("clipper.trend_research.subprocess.run") as run:
            with self.assertRaisesRegex(trend_research.TrendResearchError, "query"):
                trend_research.agent_reach_youtube_search("AI")
            with self.assertRaisesRegex(trend_research.TrendResearchError, "1 and 10"):
                trend_research.agent_reach_youtube_search("AI video editing", 11)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
