"""Download source media and captions with yt-dlp."""
import html
import json
import os
import re
import shutil
import subprocess
from threading import Lock
from pathlib import Path
from urllib.parse import urlparse

from yt_dlp import YoutubeDL
from yt_dlp.downloader import external as ydl_external
from yt_dlp.utils import Popen, download_range_func

ROOT = Path(__file__).resolve().parent.parent
BUNDLED_NODE = ROOT / ".tools" / "node-v24.19.0-win-x64" / "node.exe"
SECTION_SOCKET_TIMEOUT_SECONDS = 60
SECTION_FFMPEG_RW_TIMEOUT_MICROSECONDS = SECTION_SOCKET_TIMEOUT_SECONDS * 1_000_000
SECTION_DOWNLOAD_TIMEOUT_SECONDS = 600
_SECTION_DOWNLOADER_LOCK = Lock()


class _TimedSectionPopen(Popen):
    def wait(self, timeout=None):
        timeout = SECTION_DOWNLOAD_TIMEOUT_SECONDS if timeout is None else timeout
        try:
            return super().wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            self.kill(timeout=None)
            raise TimeoutError(
                "FFmpeg exceeded the "
                f"{SECTION_DOWNLOAD_TIMEOUT_SECONDS}-second selected-section download limit."
            ) from error


def _node_path() -> str | None:
    if os.getenv("CLIPPER_NODE"):
        return os.getenv("CLIPPER_NODE")
    if BUNDLED_NODE.exists():
        return str(BUNDLED_NODE)
    return shutil.which("node")


def check_url(url: str) -> None:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Only http(s) video links are supported.")


def ydl_options(**extra) -> dict:
    options = {"noplaylist": True, "quiet": True, "no_warnings": True, **extra}
    node = _node_path()
    if node:
        # YouTube needs a JavaScript runtime to resolve its stream URLs.
        options["js_runtimes"] = {"node": {"path": node}}
    return options


def extract(url: str, fmt: str | None = None) -> dict:
    check_url(url)
    with YoutubeDL(ydl_options(**({"format": fmt} if fmt else {}))) as ydl:
        return ydl.extract_info(url, download=False)


def source_info(info: dict, url: str) -> dict:
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "creator": info.get("uploader") or info.get("channel"),
        "channel_url": info.get("channel_url") or info.get("uploader_url"),
        "url": info.get("webpage_url") or url,
        "license": info.get("license"),
        "duration": info.get("duration"),
    }


def _downloaded_path(info: dict) -> str:
    candidates = [info.get("filepath")]
    candidates.extend(item.get("filepath") for item in info.get("requested_downloads", []))
    path = next((str(candidate) for candidate in candidates if candidate), None)
    if path is None:
        raise RuntimeError("yt-dlp completed without reporting the downloaded file path.")
    return path


def fetch(url: str, job_dir: Path, max_height: int = 1080) -> dict:
    check_url(url)
    if not isinstance(max_height, int) or not 144 <= max_height <= 4320:
        raise ValueError("Maximum video height must be between 144 and 4320 pixels.")
    options = ydl_options(
        outtmpl=str(job_dir / "source.%(ext)s"),
        format=f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
        merge_output_format="mp4",
    )
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    return {"path": info["requested_downloads"][0]["filepath"], **source_info(info, url)}


def fetch_audio(url: str, job_dir: Path) -> str:
    """Download only the source audio for local analysis."""
    check_url(url)
    options = ydl_options(
        outtmpl=str(job_dir / "audio.%(ext)s"),
        format="bestaudio/best",
    )
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    return _downloaded_path(info)


def download_media(url: str, job_dir: Path, media_type: str = "video",
                   max_height: int = 1080, progress_hook=None) -> dict:
    """Download one permitted video or audio source and report yt-dlp progress."""
    check_url(url)
    if media_type not in {"video", "audio"}:
        raise ValueError("Media type must be video or audio.")
    if media_type == "video" and (
        not isinstance(max_height, int) or not 144 <= max_height <= 4320
    ):
        raise ValueError("Maximum video height must be between 144 and 4320 pixels.")

    extra = {
        "outtmpl": str(job_dir / "media.%(ext)s"),
        "format": (f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b"
                   if media_type == "video" else "bestaudio/best"),
    }
    if media_type == "video":
        extra["merge_output_format"] = "mp4"
    if progress_hook is not None:
        extra["progress_hooks"] = [progress_hook]
    with YoutubeDL(ydl_options(**extra)) as ydl:
        info = ydl.extract_info(url, download=True)
    return {
        "path": _downloaded_path(info),
        **source_info(info, url),
        "ext": info.get("ext"),
    }


def fetch_section(url: str, job_dir: Path, start: float, end: float,
                  max_height: int = 1080, section_number: int = 1) -> str:
    """Download one selected video range instead of the full source."""
    check_url(url)
    if not isinstance(max_height, int) or not 144 <= max_height <= 4320:
        raise ValueError("Maximum video height must be between 144 and 4320 pixels.")
    if not (0 <= start < end):
        raise ValueError("A video section must have a non-negative start before its end.")
    if not isinstance(section_number, int) or section_number < 1:
        raise ValueError("Section number must be a positive integer.")
    options = ydl_options(
        outtmpl=str(job_dir / f"section_{section_number:03d}.%(ext)s"),
        format=f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
        merge_output_format="mp4",
        download_ranges=download_range_func(None, [(start, end)]),
        force_keyframes_at_cuts=True,
        socket_timeout=SECTION_SOCKET_TIMEOUT_SECONDS,
        external_downloader_args={
            "ffmpeg_i": ["-rw_timeout", str(SECTION_FFMPEG_RW_TIMEOUT_MICROSECONDS)],
        },
    )
    # yt-dlp selects FFmpegFD directly for ranged downloads.
    with _SECTION_DOWNLOADER_LOCK:
        original_popen = ydl_external.Popen
        ydl_external.Popen = _TimedSectionPopen
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
        finally:
            ydl_external.Popen = original_popen
    return _downloaded_path(info)


def _caption_language(info: dict, requested: str | None) -> str | None:
    available = dict(info.get("automatic_captions") or {})
    available.update(info.get("subtitles") or {})
    if requested:
        requested = requested.lower()
        return next((code for code in available
                     if code.lower() == requested or code.lower().startswith(requested + "-")), None)
    preferred = ("en", "en-orig", "en-US", "en-GB")
    return next((code for code in preferred if code in available), next(iter(available), None))


def _timestamp_seconds(value: str) -> float:
    parts = value.strip().replace(",", ".").split(":")
    if len(parts) == 2:
        hours, minutes, seconds = 0, int(parts[0]), float(parts[1])
    elif len(parts) == 3:
        hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
    else:
        raise ValueError(f"Unsupported caption timestamp: {value}")
    return hours * 3600 + minutes * 60 + seconds


def _transcript_from_entries(entries: list[tuple[float, float, str]], language: str) -> dict | None:
    segments, words = [], []
    for start, end, raw_text in entries:
        text = html.unescape(re.sub(r"<[^>]*>", "", raw_text))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        end = max(end, start + 0.05)
        segments.append({"start": round(start, 2), "end": round(end, 2), "text": text})
        tokens = re.findall(r"\S+", text)
        step = (end - start) / max(1, len(tokens))
        for index, token in enumerate(tokens):
            words.append({
                "start": round(start + step * index, 2),
                "end": round(start + step * (index + 1), 2),
                "word": token,
            })
    if not segments:
        return None
    return {"language": language.split("-")[0], "segments": segments, "words": words}


def _parse_json3(path: Path, language: str) -> dict | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    events = [event for event in data.get("events", []) if event.get("segs")]
    segments, words = [], []
    for index, event in enumerate(events):
        start = float(event.get("tStartMs", 0)) / 1000
        duration = float(event.get("dDurationMs", 0)) / 1000
        parts = event["segs"]
        text = html.unescape(re.sub(
            r"<[^>]*>", "", "".join(str(part.get("utf8", "")) for part in parts),
        ))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if duration <= 0:
            next_start = (float(events[index + 1].get("tStartMs", 0)) / 1000
                          if index + 1 < len(events) else start + 1.0)
            duration = max(0.05, next_start - start)
        end = max(start + 0.05, start + duration)
        segments.append({"start": round(start, 2), "end": round(end, 2), "text": text})
        has_offsets = any("tOffsetMs" in part for part in parts)
        if not has_offsets:
            tokens = re.findall(r"\S+", text)
            step = (end - start) / max(1, len(tokens))
            for token_index, token in enumerate(tokens):
                words.append({
                    "start": round(start + step * token_index, 2),
                    "end": round(start + step * (token_index + 1), 2),
                    "word": token,
                })
            continue
        offsets = [
            start + float(part.get("tOffsetMs", 0)) / 1000
            for part in parts
        ]
        for part_index, part in enumerate(parts):
            part_text = html.unescape(re.sub(r"<[^>]*>", "", str(part.get("utf8", ""))))
            tokens = re.findall(r"\S+", part_text)
            if not tokens:
                continue
            word_start = max(start, offsets[part_index])
            word_end = next((offset for offset in offsets[part_index + 1:]
                             if offset > word_start), end)
            word_end = min(end, max(word_start + 0.05, word_end))
            step = (word_end - word_start) / len(tokens)
            for token_index, token in enumerate(tokens):
                words.append({
                    "start": round(word_start + step * token_index, 2),
                    "end": round(word_start + step * (token_index + 1), 2),
                    "word": token,
                })
    if not segments:
        return None
    words.sort(key=lambda word: word["start"])
    return {"language": language.split("-")[0], "segments": segments, "words": words}


def _parse_vtt(path: Path, language: str) -> dict | None:
    content = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    entries = []
    for block in re.split(r"\n\s*\n", content):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        timing_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing_index is None:
            continue
        start_text, end_text = lines[timing_index].split("-->", 1)
        end_text = end_text.strip().split()[0]
        start, end = _timestamp_seconds(start_text), _timestamp_seconds(end_text)
        entries.append((start, end, " ".join(lines[timing_index + 1:])))
    return _transcript_from_entries(entries, language)


def parse_captions(path: Path, language: str) -> dict | None:
    """Parse downloaded YouTube JSON3, WebVTT, or SRT captions."""
    if path.suffix.lower() == ".json3":
        return _parse_json3(path, language)
    if path.suffix.lower() in {".vtt", ".srt"}:
        return _parse_vtt(path, language)
    return None


def fetch_captions(url: str, job_dir: Path, info: dict, language: str | None = None) -> dict | None:
    """Download available source captions; return None when the source has none."""
    check_url(url)
    selected_language = _caption_language(info, language)
    if not selected_language:
        return None
    options = ydl_options(
        outtmpl=str(job_dir / "captions.%(ext)s"),
        skip_download=True,
        writesubtitles=True,
        writeautomaticsub=True,
        subtitleslangs=[selected_language],
        subtitlesformat="json3/vtt/best",
    )
    with YoutubeDL(options) as ydl:
        ydl.extract_info(url, download=True)
    caption_files = sorted(
        path for path in job_dir.glob("captions*")
        if path.suffix.lower() in {".json3", ".vtt", ".srt"}
    )
    for caption_file in caption_files:
        transcript = parse_captions(caption_file, selected_language)
        if transcript:
            return transcript
    return None
