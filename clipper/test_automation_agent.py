import unittest
from unittest.mock import patch

from clipper import automation_agent


def workflow_result(name):
    return {
        "title": name,
        "summary": f"{name} summary",
        "sections": [
            {"heading": "Opening", "content": f"Spoken words for {name}."},
            {"heading": "Main point", "content": f"More spoken words for {name}."},
        ],
        "checklist": [f"Review {name}"],
    }


class AutomationAgentTests(unittest.TestCase):
    def test_pipeline_chains_all_draft_roles_and_returns_renderable_narration(self):
        order = []

        def generate(workflow_id, brief, audience, platform, tone):
            order.append(workflow_id)
            if workflow_id == "topic-research":
                self.assertIn("not independently verified", brief)
                self.assertIn("Trend observation supplied by creator", brief)
            if workflow_id == "scriptwriter":
                self.assertIn("Research angles and fact-check notes", brief)
                self.assertIn("spoken words only", brief)
            return workflow_result(workflow_id)

        progress = []
        saved = []
        with patch.object(automation_agent, "generate_workflow", side_effect=generate):
            result = automation_agent.run_pipeline(
                {
                    "topic": "Urban gardening for beginners",
                    "audience": "New gardeners",
                    "platform": "youtube",
                    "tone": "friendly",
                    "trend_notes": "Trend observation supplied by creator",
                },
                progress.append,
                lambda key, value: saved.append(key),
            )

        self.assertEqual(order, ["topic-research", "scriptwriter", "seo-pack", "campaign-planner", "publishing-assistant"])
        self.assertEqual(len(progress), 5)
        self.assertEqual(saved, ["research", "script", "seo", "campaign", "publishing"])
        self.assertIn("Spoken words for scriptwriter.", result["narration"])
        self.assertEqual(len(result["checklist"]), 5)

    def test_pipeline_fails_when_generated_script_is_not_renderable(self):
        invalid_script = {
            "title": "Short",
            "summary": "Too short.",
            "sections": [{"heading": "Line", "content": "Tiny"}],
            "checklist": ["Check it", "Review it"],
        }
        with patch.object(automation_agent, "generate_workflow", return_value=invalid_script):
            with self.assertRaisesRegex(RuntimeError, "enough narration"):
                automation_agent.run_pipeline({"topic": "A test topic"})


if __name__ == "__main__":
    unittest.main()
