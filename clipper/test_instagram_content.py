import unittest

from clipper import dashboard, instagram_content


class InstagramContentTests(unittest.TestCase):
    def test_analyze_returns_hook_script_and_caption_reports(self):
        result = instagram_content.analyze(
            hook="You can save $200 with this one simple change",
            script="You can save $200 with one simple change.\n"
            "Use the setting every Friday. Save this for later.",
            caption_text="Save $200 with this weekly setting. Save this for later.",
            target_seconds=15,
            keywords=["weekly setting"],
        )

        self.assertIn(result["hook"]["verdict"], {"STRONG", "OK", "WEAK"})
        self.assertGreater(result["script"]["total_seconds"], 0)
        self.assertEqual(result["script"]["target"], 15)
        self.assertEqual(result["caption"]["verdict"], "READY")
        self.assertEqual(result["caption"]["visible"], "Save $200 with this weekly setting. Save this for later.")

    def test_check_requires_at_least_one_text_input(self):
        with self.assertRaisesRegex(dashboard.BadRequest, "Enter a hook, script, or caption"):
            dashboard.instagram_content_check({})

    def test_check_rejects_text_over_limits_instead_of_truncating(self):
        with self.assertRaisesRegex(dashboard.BadRequest, "caption must be 5000 characters or fewer"):
            dashboard.instagram_content_check({"caption": "x" * 5001})

    def test_check_rejects_invalid_target_duration(self):
        with self.assertRaisesRegex(dashboard.BadRequest, "target_seconds must be between 5 and 180"):
            dashboard.instagram_content_check({"script": "A short script", "target_seconds": "4"})

    def test_check_rejects_non_string_text(self):
        with self.assertRaisesRegex(dashboard.BadRequest, "hook must be text"):
            dashboard.instagram_content_check({"hook": ["unexpected"]})


if __name__ == "__main__":
    unittest.main()
