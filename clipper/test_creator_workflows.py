import unittest
from unittest.mock import patch

from clipper import creator_workflows


class CreatorWorkflowTests(unittest.TestCase):
    def test_build_prompt_uses_selected_role_and_review_safeguards(self):
        prompt = creator_workflows.build_prompt(
            "topic-research", "A sufficiently detailed creator brief.", "New creators", "youtube", "clear"
        )

        self.assertIn("Topic Researcher", prompt)
        self.assertIn("Do not claim to have browsed the web", prompt)
        self.assertIn("claims the creator should verify before publishing", prompt)

    def test_generate_workflow_validates_model_result(self):
        result = {
            "title": "A useful draft",
            "summary": "A concise summary.",
            "sections": [
                {"heading": "Opening", "content": "Start with a clear question."},
                {"heading": "Key points", "content": "Explain the core ideas."},
            ],
            "checklist": ["Verify factual claims.", "Review the final wording."],
        }
        with patch.object(creator_workflows, "_ask_model", return_value=result) as ask_model:
            output = creator_workflows.generate_workflow("scriptwriter", "A sufficiently detailed creator brief.")

        self.assertEqual(output, result)
        ask_model.assert_called_once()

    def test_generate_workflow_rejects_malformed_model_result(self):
        with patch.object(creator_workflows, "_ask_model", return_value={"title": "Incomplete"}):
            with self.assertRaisesRegex(RuntimeError, "summary"):
                creator_workflows.generate_workflow("scriptwriter", "A sufficiently detailed creator brief.")


if __name__ == "__main__":
    unittest.main()
