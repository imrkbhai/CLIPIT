import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clipper import create
from clipper import hyperframes


class HyperFramesRendererTests(unittest.TestCase):
    def test_renders_timed_scenes_and_opening_hook(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            project_root = base / "clipit"
            bundled_node = project_root / ".tools" / "node-v24.19.0-win-x64" / "node.exe"
            bundled_node.parent.mkdir(parents=True)
            bundled_node.write_bytes(b"node")
            cli = project_root / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
            cli.parent.mkdir(parents=True)
            cli.write_text("", encoding="utf-8")
            gsap = project_root / "node_modules" / "gsap" / "dist" / "gsap.min.js"
            gsap.parent.mkdir(parents=True)
            gsap.write_text("window.gsap = {};", encoding="utf-8")
            job_dir = base / "job"
            work = job_dir / "work"
            work.mkdir(parents=True)
            clip = work / "scene_001.mp4"
            clip.write_bytes(b"scene")
            output = work / "track.mp4"
            captured = {}

            def fake_run(command, **kwargs):
                if command[1] == "--version":
                    return subprocess.CompletedProcess(command, 0, stdout="v24.19.0\n", stderr="")
                captured["composition"] = (Path(kwargs["cwd"]) / "index.html").read_text(encoding="utf-8")
                captured["gsap_exists"] = (Path(kwargs["cwd"]) / "gsap.min.js").is_file()
                captured["command"] = command
                Path(command[command.index("--output") + 1]).write_bytes(b"rendered")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with patch.object(hyperframes, "PROJECT_ROOT", project_root), \
                    patch.object(hyperframes, "HYPERFRAMES_CLI", cli), \
                    patch.object(hyperframes, "GSAP_RUNTIME", gsap), \
                    patch("clipper.hyperframes.subprocess.run", side_effect=fake_run):
                hyperframes.render_silent_video_track(
                    [
                        {"clip": str(clip), "start": 0.0, "end": 2.0,
                         "narration": "This is an anticipation hook. The rest explains why it works."},
                        {"clip": str(clip), "start": 2.0, "end": 3.5, "narration": "Continue the story."},
                    ],
                    work,
                    output,
                    (1080, 1920),
                    3.5,
                )

            self.assertTrue(output.is_file())
            self.assertIn('data-width="1080"', captured["composition"])
            self.assertIn('data-height="1920"', captured["composition"])
            self.assertIn('data-duration="3.5"', captured["composition"])
            self.assertIn('data-start="2" data-duration="1.5"', captured["composition"])
            self.assertIn('src="../work/scene_001.mp4"', captured["composition"])
            self.assertIn("This is an anticipation", captured["composition"])
            self.assertIn("src='gsap.min.js'", captured["composition"])
            self.assertTrue(captured["gsap_exists"])
            self.assertIn("window.__timelines['main']", captured["composition"])
            self.assertEqual(captured["command"][2:4], ["render", "--composition"])
            self.assertIn("--workers", captured["command"])
            self.assertIn("--low-memory-mode", captured["command"])

    def test_assemble_keeps_ffmpeg_audio_pipeline_with_hyperframes_video(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            job_dir = Path(temp_dir)
            work = job_dir / "work"
            work.mkdir()
            output = job_dir / "short_01.mp4"
            ass = job_dir / "captions.ass"
            scenes = [
                {
                    "clip": str(work / "scene_001.mp4"),
                    "audio": str(work / "voice_001.wav"),
                    "start": 0.0,
                    "end": 2.0,
                }
            ]

            with patch.dict(os.environ, {"CLIPPER_VIDEO_RENDERER": "hyperframes"}), \
                    patch("clipper.create.render_silent_video_track") as render_track, \
                    patch("clipper.create.subprocess.run") as run:
                create.assemble(job_dir, work, scenes, ass, output, (1080, 1920), 2.0)

            render_track.assert_called_once_with(scenes, work, work / "track.mp4", (1080, 1920), 2.0)
            self.assertEqual(run.call_count, 3)
            self.assertTrue(all(call.args[0][0] == "ffmpeg" for call in run.call_args_list))

    def test_assemble_defaults_to_existing_ffmpeg_video_concat(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            job_dir = Path(temp_dir)
            work = job_dir / "work"
            work.mkdir()
            scenes = [
                {
                    "clip": str(work / "scene_001.mp4"),
                    "audio": str(work / "voice_001.wav"),
                    "start": 0.0,
                    "end": 2.0,
                }
            ]

            with patch.dict(os.environ, {}, clear=True), \
                    patch("clipper.create.render_silent_video_track") as render_track, \
                    patch("clipper.create.subprocess.run") as run:
                create.assemble(job_dir, work, scenes, job_dir / "captions.ass", job_dir / "short_01.mp4")

            render_track.assert_not_called()
            self.assertEqual(run.call_count, 4)
            self.assertEqual(run.call_args_list[0].args[0][0:4], ["ffmpeg", "-y", "-v", "error"])
            self.assertEqual(run.call_args_list[0].args[0][-1], "track.mp4")
            self.assertEqual(run.call_args_list[0].kwargs["cwd"], work)

    def test_render_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            project_root = base / "clipit"
            bundled_node = project_root / ".tools" / "node-v24.19.0-win-x64" / "node.exe"
            bundled_node.parent.mkdir(parents=True)
            bundled_node.write_bytes(b"node")
            cli = project_root / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
            cli.parent.mkdir(parents=True)
            cli.write_text("", encoding="utf-8")
            gsap = project_root / "node_modules" / "gsap" / "dist" / "gsap.min.js"
            gsap.parent.mkdir(parents=True)
            gsap.write_text("window.gsap = {};", encoding="utf-8")
            work = base / "job" / "work"
            work.mkdir(parents=True)
            clip = work / "scene_001.mp4"
            clip.write_bytes(b"scene")

            def failed_run(command, **kwargs):
                if command[1] == "--version":
                    return subprocess.CompletedProcess(command, 0, stdout="v24.19.0\n", stderr="")
                raise subprocess.CalledProcessError(1, command, stderr="render error")

            with patch.object(hyperframes, "PROJECT_ROOT", project_root), \
                    patch.object(hyperframes, "HYPERFRAMES_CLI", cli), \
                    patch.object(hyperframes, "GSAP_RUNTIME", gsap), \
                    patch("clipper.hyperframes.subprocess.run", side_effect=failed_run):
                with self.assertRaisesRegex(RuntimeError, "render error"):
                    hyperframes.render_silent_video_track(
                        [{"clip": str(clip), "start": 0.0, "end": 2.0}],
                        work,
                        work / "track.mp4",
                        (1080, 1920),
                        2.0,
                    )


if __name__ == "__main__":
    unittest.main()
