import unittest
from pathlib import Path

from clipper.gaming import enrich_game_clips, recognize_game
from clipper.live_chat import TwitchChatMonitor, twitch_channel
from clipper.styles import BUILTIN_TEMPLATES, template_by_id, validate_custom_template


class PeakCutFeatureTests(unittest.TestCase):
    def test_custom_style_validation_and_builtin_snapshot(self):
        style = validate_custom_template({
            "id": "creator_neon",
            "name": "Creator Neon",
            "font": "Arial",
            "font_size": 80,
            "caption_color": "#ffffff",
            "highlight_color": "#00e5ff",
            "outline_color": "#000000",
            "layout": "gameplay-facecam",
        })
        self.assertEqual(style["caption_color"], "#FFFFFF")
        self.assertEqual(style["layout"], "gameplay-facecam")
        with self.assertRaisesRegex(ValueError, "unique lowercase ID"):
            validate_custom_template({"id": "classic", "name": "Overwrite built-in"})

        snapshot = template_by_id("classic")
        snapshot["name"] = "Changed copy"
        self.assertEqual(BUILTIN_TEMPLATES[0]["name"], "Classic")

    def test_game_recognition_and_tags_are_repeatable(self):
        self.assertEqual(recognize_game("Fortnite ranked highlights"), "Fortnite")
        self.assertIsNone(recognize_game("A cooking tutorial"))

        clips = [{"tags": ["Fortnite"]}, {"tags": ["#Gaming"]}]
        enrich_game_clips(clips, "Fortnite")
        first_tags = [clip["tags"][:] for clip in clips]
        enrich_game_clips(clips, "Fortnite")
        self.assertEqual([clip["tags"] for clip in clips], first_tags)
        self.assertEqual(clips[0]["tags"].count("Fortnite"), 1)

    def test_twitch_chat_counts_distinct_non_bot_chatters_by_window(self):
        monitor = TwitchChatMonitor("https://www.twitch.tv/SomeChannel", Path("unused.log"))
        start = monitor.started_at
        monitor.add_message("Viewer", at=start + 1)
        monitor.add_message("viewer", at=start + 2)
        monitor.add_message("AnotherViewer", at=start + 3)
        monitor.add_message("Nightbot", at=start + 4)
        monitor.add_message("LaterViewer", at=start + 11)

        self.assertTrue(monitor.supported)
        self.assertEqual(monitor.activity(), {0: 2, 10: 1})
        self.assertEqual(twitch_channel("https://twitch.tv/SomeChannel"), "somechannel")
        self.assertIsNone(twitch_channel("https://youtube.com/watch?v=abc"))


if __name__ == "__main__":
    unittest.main()
