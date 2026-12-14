from __future__ import annotations

import html
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HYPERFRAMES_CLI = PROJECT_ROOT / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
GSAP_RUNTIME = PROJECT_ROOT / "node_modules" / "gsap" / "dist" / "gsap.min.js"
RENDER_TIMEOUT_SECONDS = 1800


def _node_executable() -> Path:
    bundled_node = PROJECT_ROOT / ".tools" / "node-v24.19.0-win-x64" / "node.exe"
    if bundled_node.is_file():
        return bundled_node

    node = shutil.which("node")
    if node is None:
        raise RuntimeError("HyperFrames requires Node.js 22 or newer, but Node.js was not found.")
    return Path(node)


def _check_node_version(node: Path) -> None:
    try:
        result = subprocess.run(
            [str(node), "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Could not run Node.js for HyperFrames: {exc}") from exc

    match = re.match(r"v?(\d+)\.", result.stdout.strip())
    if match is None or int(match.group(1)) < 22:
        version = result.stdout.strip() or "unknown"
        raise RuntimeError(f"HyperFrames requires Node.js 22 or newer; found {version}.")


def _scene_clip(scene: dict, work: Path) -> Path:
    clip = Path(scene["clip"])
    candidates = [clip] if clip.is_absolute() else [work / clip, work.parent / clip]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"VideoStudio scene clip does not exist: {clip}")


def _opening_hook(scenes: list) -> str:
    narration = str(scenes[0].get("narration", "")).strip()
    if not narration:
        return ""
    first_sentence = re.split(r"(?<=[.!?])\s+", narration, maxsplit=1)[0]
    return textwrap.shorten(first_sentence, width=58, placeholder="…")


@contextmanager
def _temporary_project(parent: Path) -> Iterator[Path]:
    project_dir = Path(tempfile.mkdtemp(prefix=".hyperframes-", dir=parent))
    try:
        yield project_dir
    finally:
        cleanup_error = None
        for attempt in range(10):
            try:
                shutil.rmtree(project_dir)
                cleanup_error = None
                break
            except FileNotFoundError:
                cleanup_error = None
                break
            except PermissionError as exc:
                cleanup_error = exc
                if attempt < 9:
                    time.sleep(0.5)
            except OSError as exc:
                cleanup_error = exc
                break
        if cleanup_error is not None:
            logging.getLogger(__name__).warning(
                "Could not remove temporary HyperFrames project %s: %s",
                project_dir,
                cleanup_error,
            )


def render_silent_video_track(
    scenes: list,
    work: Path,
    output: Path,
    size: tuple[int, int],
    total: float,
) -> None:
    if not HYPERFRAMES_CLI.is_file():
        raise RuntimeError("HyperFrames is not installed. Run npm install in the CLIPIT project.")
    if not GSAP_RUNTIME.is_file():
        raise RuntimeError("The local GSAP runtime is missing. Run npm install in the CLIPIT project.")
    if not scenes:
        raise ValueError("HyperFrames cannot render an empty VideoStudio scene list.")
    width, height = size
    if width <= 0 or height <= 0 or not math.isfinite(total) or total <= 0:
        raise ValueError("HyperFrames requires a positive canvas size and video duration.")

    node = _node_executable()
    _check_node_version(node)
    output.parent.mkdir(parents=True, exist_ok=True)

    with _temporary_project(work.parent) as project_dir:
        shutil.copyfile(GSAP_RUNTIME, project_dir / "gsap.min.js")
        clips = []
        for index, scene in enumerate(scenes):
            start = float(scene["start"])
            end = float(scene["end"])
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                raise ValueError(f"Invalid timing for VideoStudio scene {index + 1}.")

            source = _scene_clip(scene, work)
            source_path = os.path.relpath(source, project_dir).replace(os.sep, "/")
            clips.append(
                f'<video id="scene-{index + 1}" class="clip" '
                f'src="{html.escape(source_path, quote=True)}" '
                f'data-start="{start:g}" data-duration="{end - start:g}" '
                'data-track-index="0" muted playsinline></video>'
            )

        hook = _opening_hook(scenes)
        hook_markup = ""
        timeline_markup = '<div id="root" data-no-timeline'
        if hook:
            parts = hook.rsplit(" ", 1)
            lead = html.escape(parts[0], quote=False)
            emphasis = html.escape(parts[1] if len(parts) == 2 else parts[0], quote=False)
            hook_duration = min(3.2, total)
            hook_markup = (
                f'<div id="hook-overlay" class="clip" data-start="0" '
                f'data-duration="{hook_duration:g}" data-track-index="1">'
                '<div id="hook-shade"></div>'
                f'<div id="hook-title"><span>{lead}</span> <strong>{emphasis}</strong></div>'
                '</div>'
            )
            timeline_markup = '<div id="root"'

        composition = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; background: #000; }}
    #root {{ position: relative; width: 100%; height: 100%; overflow: hidden; }}
    .clip {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
    #hook-overlay {{ z-index: 2; display: flex; align-items: flex-start; justify-content: center; }}
    #hook-shade {{ position: absolute; inset: 0; background: rgba(0, 0, 0, 0.38); }}
    #hook-title {{ position: relative; top: 17%; width: 86%; color: #fff; font: 900 clamp(48px, 8vw, 112px)/1.02 Arial, sans-serif; text-align: center; text-transform: uppercase; text-shadow: 0 4px 16px rgba(0, 0, 0, 0.7); }}
    #hook-title strong {{ color: #ff6a1a; }}
  </style>
</head>
<body>
  {timeline_markup} data-composition-id="main" data-start="0" data-duration="{total:g}"
       data-width="{width}" data-height="{height}">
    {"".join(clips)}
    {hook_markup}
  </div>
  {"<script src='gsap.min.js'></script>" if hook else ""}
  {"<script>const tl = gsap.timeline({ paused: true }); tl.fromTo('#hook-shade', { opacity: 0 }, { opacity: 1, duration: 0.2 }, 0); tl.fromTo('#hook-title', { opacity: 0, y: 64, scale: 0.92 }, { opacity: 1, y: 0, scale: 1, duration: 0.45, ease: 'back.out(1.6)' }, 0.08); window.__timelines['main'] = tl;</script>" if hook else ""}
</body>
</html>
"""
        (project_dir / "index.html").write_text(composition, encoding="utf-8")
        command = [
            str(node),
            str(HYPERFRAMES_CLI),
            "render",
            "--composition",
            "index.html",
            "--output",
            str(output.resolve()),
            "--format",
            "mp4",
            "--fps",
            "30",
            "--quality",
            "standard",
            "--workers",
            "1",
            "--low-memory-mode",
        ]
        try:
            subprocess.run(
                command,
                cwd=project_dir,
                check=True,
                capture_output=True,
                text=True,
                timeout=RENDER_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("HyperFrames rendering exceeded the 30-minute time limit.") from exc
        except subprocess.CalledProcessError as exc:
            details = (exc.stderr or exc.stdout or "").strip()
            if details:
                details = details[-4000:]
            raise RuntimeError(f"HyperFrames render failed: {details or 'no details returned'}") from exc

    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("HyperFrames reported success but did not produce the scene video track.")
