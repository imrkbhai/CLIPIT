"""Clip Studio CLI.

Usage:
  python -m clipper <url-or-file> --permission "how you got permission" [--shorts 5] [--long 1]
  python -m clipper <live-or-channel-url> --live --permission "..." [--live-shorts 1]
"""
import argparse
import os
import sys
import traceback
from pathlib import Path

from dotenv import load_dotenv

from clipper.clone import run_clone
from clipper.create import LOOKS, run_create
from clipper.download import ROOT, extract, fetch, fetch_audio, fetch_captions, fetch_section, source_info
from clipper.gaming import enrich_game_clips, recognize_game
from clipper.jobs import JOB_ID, new_job_id, new_manifest, now, read_json, render_clip, update_job, write_json
from clipper.live import run_live
from clipper.moments import LONG_MAX, LONG_MIN, SHORTS_MAX_COUNT, SHORTS_MIN_COUNT, select_moments
from clipper.styles import BUILTIN_TEMPLATES
from clipper.transcribe import transcribe
from yt_dlp.utils import DownloadError

CLIPS_DIR = Path(os.getenv("CLIPPER_DATA_DIR", str(ROOT / "data" / "clips"))).expanduser().resolve()


def _step(job_dir: Path, text: str) -> None:
    print(f"\n== {text}", flush=True)
    update_job(job_dir, stage=text)


def run_video(args, job_dir: Path) -> None:
    saved_job = read_json(job_dir / "job.json", {})
    template = saved_job.get("template") or BUILTIN_TEMPLATES[0]
    _step(job_dir, "Getting the video")
    local = Path(args.source)
    if local.is_file():
        source = {"path": str(local.resolve()), "title": saved_job.get("title") or local.stem,
                  "creator": args.creator or saved_job.get("creator") or "unknown",
                  "url": None, "channel_url": None, "license": None, "id": None, "duration": None}
        is_local = True
        info = None
    elif args.fast:
        info = extract(args.source)
        source = {"path": None, **source_info(info, args.source)}
        is_local = False
    else:
        source = fetch(args.source, job_dir, args.max_height)
        is_local = False
        info = None
    source["creator"] = args.creator or source.get("creator") or "unknown"
    source["game"] = recognize_game(source.get("title", ""))
    print(f"   {source['title']} by {source['creator']}")
    update_job(job_dir, title=source["title"], creator=source["creator"])
    manifest = new_manifest(job_dir, source, args.permission, template)

    if args.fast and not is_local:
        try:
            transcript = fetch_captions(args.source, job_dir, info, args.language)
        except DownloadError as error:
            print(f"   ! YouTube captions unavailable ({str(error)[:160]}); using local Whisper.")
            transcript = None
        if transcript:
            print(f"   Using available YouTube captions ({transcript['language']}).")
        _step(job_dir, "Downloading audio only for local analysis")
        analysis_path = fetch_audio(args.source, job_dir)
        source["path"] = analysis_path
        if transcript is None:
            _step(job_dir, f"Transcribing on this computer (whisper '{args.model}')")
            transcript = transcribe(analysis_path, args.model, args.language)
    else:
        _step(job_dir, f"Transcribing on this computer (whisper '{args.model}')")
        analysis_path = source["path"]
        transcript = transcribe(analysis_path, args.model, args.language)
    write_json(job_dir / "transcript.json", transcript)
    print(f"   {len(transcript['words'])} words, language: {transcript['language']}")
    if not transcript["segments"]:
        raise RuntimeError("No speech found in the video, so there is nothing to clip.")

    _step(job_dir, "Picking moments")
    niche = args.niche or (f"{source['game']} gaming" if source["game"] else "")
    plan = select_moments(analysis_path, transcript, args.shorts, args.long, niche,
                          source_title=source["title"], creator=source["creator"],
                          minimum_shorts=SHORTS_MIN_COUNT, use_ai=not args.fast,
                          ai_provider=getattr(args, "ai_provider", "auto"))
    enrich_game_clips(plan["shorts"] + plan["long"], source["game"])
    usable_duration = max(0.0, transcript["segments"][-1]["end"] - transcript["segments"][0]["start"])
    if len(plan["shorts"]) < SHORTS_MIN_COUNT:
        raise RuntimeError(
            f"Only {len(plan['shorts'])} Shorts could be selected; at least {SHORTS_MIN_COUNT} "
            "non-overlapping Shorts need enough usable footage."
        )
    if args.long and usable_duration >= LONG_MIN and not plan["long"]:
        raise RuntimeError(
            f"A {LONG_MIN / 60:.0f}-{LONG_MAX / 60:.0f} minute landscape clip could not be selected "
            "from the available footage."
        )
    print(f"   {len(plan['shorts'])} Shorts and {len(plan['long'])} long clips (picked by {plan['selector']})")

    if args.fast and not is_local:
        section_number = 0
        total_sections = len(plan["shorts"]) + len(plan["long"])
        for kind in ("shorts", "long"):
            for clip in plan[kind]:
                section_number += 1
                _step(
                    job_dir,
                    f"Downloading only the selected video sections ({section_number}/{total_sections})",
                )
                path = fetch_section(
                    args.source, job_dir, clip["start"], clip["end"],
                    args.max_height, section_number,
                )
                clip["source_file"] = Path(path).name
                clip["source_offset"] = clip["start"]

    _step(job_dir, "Rendering")
    for kind, vertical in (("shorts", True), ("long", False)):
        for clip in plan[kind]:
            source_file = clip.get("source_file")
            video_path = str(job_dir / source_file) if source_file else source["path"]
            render_clip(
                job_dir, manifest, source, video_path, transcript["words"], clip, vertical,
                plan["selector"], args.captions, args.caption_style,
                source_offset=float(clip.get("source_offset", 0)), source_file=source_file,
                template=template,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Turn a long video or live stream into review-ready clips.")
    parser.add_argument("source", help="Video URL, live stream / channel URL (with --live), or a local video file")
    parser.add_argument("--permission", default="",
                        help='Record of the creator\'s permission, e.g. "email from @creator 2026-11-19" or "CC BY licence"')
    parser.add_argument("--creator", help="Creator name, if it can't be read from the source")
    parser.add_argument("--shorts", type=int, default=SHORTS_MAX_COUNT,
                        help=f"Number of 9:16 Shorts ({SHORTS_MIN_COUNT}-{SHORTS_MAX_COUNT})")
    parser.add_argument("--long", type=int, default=1,
                        help=f"Number of 16:9 clips ({LONG_MIN / 60:.0f}-{LONG_MAX / 60:.0f} min)")
    parser.add_argument("--max-height", type=int, default=1080,
                        help="Maximum source video resolution in pixels (144-4320)")
    parser.add_argument("--fast", action="store_true",
                        help="Use local audio-first analysis, source captions, and selected-section downloads")
    parser.add_argument("--captions", action=argparse.BooleanOptionalAction, default=True,
                        help="Burn in word-level captions (use --no-captions to disable)")
    parser.add_argument("--caption-style", choices=("karaoke", "clean"), default="karaoke",
                        help="Highlight each spoken word or use clean, unhighlighted captions")
    parser.add_argument("--niche", default="", help="Audience to optimise for, e.g. 'trading'")
    parser.add_argument("--model", default=None, help="Whisper model size or local folder (default: small, base for live)")
    parser.add_argument("--language", default=None, help="Spoken language code; auto-detected if omitted")
    parser.add_argument("--ai-provider", choices=("auto", "local", "gemini", "ollama", "openai-compatible"),
                        default="auto", help="Moment selection provider; unavailable AI falls back to local loudness")
    parser.add_argument("--live", action="store_true", help="Record a live stream and clip while it plays")
    parser.add_argument("--live-shorts", type=int, default=1,
                        help="Shorts to cut per window during the stream; 0 = only clip after it ends")
    parser.add_argument("--window", type=float, default=300, help="Seconds of stream per live analysis window")
    parser.add_argument("--clone-topic", default="",
                        help="Analyse a reference video and write variants about this topic")
    parser.add_argument("--clone-direction", default="",
                        help="Optional direction for adapting the reference structure to the new video")
    parser.add_argument("--variant-mode", choices=("full", "hook_test"), default="full",
                        help="Generate full scripts or many hooks sharing one body")
    parser.add_argument("--variants", type=int, default=3, help="Number of script or hook variants for --clone-topic")
    parser.add_argument("--create", choices=("script", "idea", "clone"),
                        help="Create an original video: source is a text file (script/idea) or a clone job id")
    parser.add_argument("--variant", type=int, default=1, help="Which clone variant to render (1-based)")
    parser.add_argument("--match-reference-style", action="store_true",
                        help="Match a clone reference's format, color palette and visual motion")
    parser.add_argument("--format", choices=("short", "long"), default="short", help="9:16 Short or 16:9 video")
    parser.add_argument("--look", choices=sorted(LOOKS), default="documentary", help="Visual look")
    parser.add_argument("--voice", default="en-US-AndrewNeural",
                        help="Edge voice (e.g. en-US-AriaNeural) or offline Windows voice name (David, Zira)")
    parser.add_argument("--out", default=str(CLIPS_DIR), help="Output folder")
    parser.add_argument("--job-id", help=argparse.SUPPRESS)
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    if not args.live and not args.clone_topic and not args.create:
        if not SHORTS_MIN_COUNT <= args.shorts <= SHORTS_MAX_COUNT:
            parser.error(f"--shorts must be between {SHORTS_MIN_COUNT} and {SHORTS_MAX_COUNT} for video jobs")
        if args.long != 1:
            parser.error("--long must be 1 for video jobs")
    args.permission = args.permission.strip()
    args.clone_topic = args.clone_topic.strip()
    args.clone_direction = args.clone_direction.strip()
    # Clips reuse the creator's footage; clones and created videos reuse nothing.
    if not args.permission and not args.clone_topic and not args.create:
        parser.error("--permission must describe how you have the right to clip this video.")
    # The smaller model keeps transcription close to real time on a CPU.
    args.model = args.model or os.getenv("CLIPPER_TRANSCRIPTION_MODEL") or ("base" if args.live else "small")

    job_id = args.job_id or new_job_id()
    job_dir = Path(args.out) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    saved_job = read_json(job_dir / "job.json", {})
    if not saved_job:
        write_json(job_dir / "job.json", {"id": job_id, "created_at": now()})
    kind = "create" if args.create else "clone" if args.clone_topic else "live" if args.live else "video"
    update_job(job_dir, kind=kind, source_url=saved_job.get("source_url") or args.source, creator=args.creator,
               permission=args.permission, niche=args.niche, state="running", pid=os.getpid(),
               options={"shorts": args.shorts, "long": args.long, "live_shorts": args.live_shorts,
                        "model": args.model, "window": args.window, "variant_mode": args.variant_mode,
                        "max_height": args.max_height, "captions": args.captions,
                        "caption_style": args.caption_style,
                        "processing_mode": "fast" if args.fast else "full"})

    try:
        if args.create:
            clone_job, text = None, ""
            if args.create == "clone":
                clone_job = Path(args.out) / args.source
                if not JOB_ID.match(args.source) or not (clone_job / "blueprint.json").exists():
                    raise RuntimeError("Unknown clone job.")
            else:
                text = Path(args.source).read_text(encoding="utf-8-sig").strip()
            run_create(job_dir, args.create, text, args.format, args.look, args.voice, args.niche,
                       args.language, clone_job, args.variant - 1, args.match_reference_style)
            update_job(job_dir, state="finished")
            print(f"\nDone. Video saved for review in:\n   {job_dir}")
            return
        if args.clone_topic:
            minimum, maximum = (2, 100) if args.variant_mode == "hook_test" else (1, 10)
            run_clone(args.source, job_dir, args.clone_topic, args.niche,
                      max(minimum, min(args.variants, maximum)), args.model, args.language,
                      args.variant_mode, args.clone_direction)
            update_job(job_dir, state="finished")
            print(f"\nDone. Blueprint and variants saved in:\n   {job_dir / 'blueprint.json'}")
            return
        if args.live:
            saved_job = read_json(job_dir / "job.json", {})
            run_live(args.source, job_dir, args.permission, args.creator, args.live_shorts, args.shorts,
                     args.long, args.niche, args.model, args.language, args.window,
                     args.captions, args.caption_style, saved_job.get("template") or BUILTIN_TEMPLATES[0],
                     args.ai_provider)
        else:
            run_video(args, job_dir)
        if not read_json(job_dir / "manifest.json", {}).get("clips"):
            raise RuntimeError(
                "No clips were generated. Try a source with audible speech; landscape highlights "
                f"need at least {LONG_MIN / 60:.0f} minutes of usable footage."
            )
    except Exception as error:
        traceback.print_exc()
        update_job(job_dir, state="failed", stage="Failed", error=str(error)[:500])
        sys.exit(1)

    clips = len(read_json(job_dir / "manifest.json", {}).get("clips", []))
    update_job(job_dir, state="finished", stage=f"Done: {clips} clips ready for review")
    print(f"\nDone. {clips} clips saved for review in:\n   {job_dir}")
    print("Nothing was uploaded. Review the clips before publishing.")
