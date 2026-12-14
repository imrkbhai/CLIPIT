"""CLI handlers for the content studio, creator text tools and the approval inbox."""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from . import clips, creator
from .studio import (
    FORMATS,
    PLATFORMS,
    STAGES,
    Episode,
    approve,
    list_episodes,
    new_episode,
    pending_approvals,
    reject,
    run_episode,
    stage_status,
)
from .trends import research_trends
from .workspace import WorkspaceError


def add_parsers(commands, model_args: Callable, workspace_arg: Callable) -> None:
    studio = commands.add_parser("studio", help="make short videos: research, script, voice, video, SEO, approval")
    sub = studio.add_subparsers(dest="studio_command", required=True)

    def episode_options(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("topic")
        parser.add_argument("--format", choices=sorted(FORMATS), default="shorts")
        parser.add_argument("--duration", type=int, default=45, help="target seconds")
        parser.add_argument("--platforms", default=",".join(PLATFORMS), help="comma-separated")
        parser.add_argument("--voice", default="", help="edge:<voice> (e.g. edge:en-US-AriaNeural) or sapi[:<voice>]")
        parser.add_argument("--notes", default="", help="extra direction for this episode")
        parser.add_argument("--music", default="", help="royalty-free music file to duck under the narration")
        parser.add_argument("--music-volume", type=float, default=0.15)
        parser.add_argument("--no-captions", action="store_true")
        parser.add_argument("--no-trends", action="store_true", help="skip the trend research")

    new = sub.add_parser("new", help="create an episode")
    episode_options(new)
    workspace_arg(new)

    make = sub.add_parser("make", help="create an episode and run it to the approval step")
    episode_options(make)
    model_args(make, persona=None, limit=False)

    run = sub.add_parser("run", help="run (or resume) an episode's stages")
    run.add_argument("episode")
    run.add_argument("--from", dest="start_from", default="", help="redo from this stage, e.g. 05_video")
    model_args(run, persona=None, limit=False)

    status = sub.add_parser("status", help="list episodes, or show one episode's stages")
    status.add_argument("episode", nargs="?")
    workspace_arg(status)

    approve_parser = sub.add_parser("approve", help="approve an episode for publishing")
    approve_parser.add_argument("episode")
    workspace_arg(approve_parser)

    reject_parser = sub.add_parser("reject", help="reject an episode; the reason becomes a lesson")
    reject_parser.add_argument("episode")
    reject_parser.add_argument("--reason", required=True)
    workspace_arg(reject_parser)

    clip = sub.add_parser("clip", help="send a long video (file or link) to CLIPIT's ClipStudio for vertical clips")
    clip.add_argument("source", help="video file, or a YouTube/Twitch/Kick link (only content you may reuse)")
    clip.add_argument("--count", type=int, default=5, help="number of Shorts, 5-10")
    clip.add_argument("--notes", default="", help="what kind of moments you want")
    clip.add_argument("--full", action="store_true", help="download the whole source instead of audio-first fast mode")
    workspace_arg(clip)

    trends = sub.add_parser("trends", help="what is getting engagement on a topic in the last 30 days")
    trends.add_argument("topic")
    trends.add_argument("--sources", default="youtube,hackernews,reddit")
    workspace_arg(trends)

    tools = commands.add_parser("creator", help="Instagram-agent text tools: humanize, detect, hook, caption, beats")
    tools.add_argument("tool", choices=["humanize", "detect", "hook", "caption", "beats"])
    tools.add_argument("text", nargs="?", help="text to check (or use --file, or pipe it on stdin)")
    tools.add_argument("--file", type=Path)
    tools.add_argument("--target", type=float, default=45, help="beats: target seconds")
    tools.add_argument("--json", action="store_true")

    workspace_arg(commands.add_parser("inbox", help="everything waiting on you: approvals and failed stages"))

    clip_app = commands.add_parser("clipit", help="CLIPIT bridge: job status, failure diagnosis, learning")
    clip_app.add_argument("action", choices=["status", "learn", "env"], nargs="?", default="status")
    clip_app.add_argument("--dir", help="CLIPIT folder (else AGENTBHAI_CLIPIT_DIR or clipit_dir in config)")
    workspace_arg(clip_app)


def handle_clipit(args: argparse.Namespace, root: Path) -> int:
    from . import clipit as cm
    if args.action == "env":
        print(cm.env_snippet())
        return 0
    home = cm.find_clipit(root, args.dir)
    if home is None:
        print('No CLIPIT folder found. Pass --dir, or add "clipit_dir" to agentbhai.json.', file=sys.stderr)
        return 1
    if args.action == "learn":
        count, added = cm.learn(root, home)
        print(f"Read {count} CLIPIT job(s); saved {added} new lesson(s) to LESSONS.md.")
        return 0
    jobs = cm.load_jobs(home)
    nodes, sota = cm.trace(jobs)
    wired = cm.uses_agentbhai(cm.read_env(home)[0])
    print(f"CLIPIT: {home} ({'running' if cm.is_running() else 'stopped'})")
    print(f"AI through AgentBhai: {', '.join(wired) if wired else 'no (see: agentbhai clipit env)'}")
    for node in nodes:
        job = node["job"]
        print(f"- {job.id} [{job.state}] {job.title[:60]}")
        print(f"    tried: {node['hypothesis']}")
        print(f"    result: {node['feedback']}" + (f"  (retry of {node['parent']})" if node["parent"] else ""))
        if node["next"]:
            print(f"    next: {node['next']}")
    print(f"Best so far: {sota.id}: {sota.hypothesis()}" if sota else "Best so far: none (no successful job yet)")
    return 0


def _read_text(args: argparse.Namespace) -> str:
    if args.file:
        return args.file.read_text(encoding="utf-8")
    if args.text:
        return args.text
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise WorkspaceError("Give the text as an argument, with --file, or on stdin.")


def handle_creator(args: argparse.Namespace) -> int:
    text = _read_text(args)
    if args.tool == "humanize":
        cleaned, report = creator.humanize(text)
        print(json.dumps({"text": cleaned, "report": report}, indent=2, default=str) if args.json else cleaned)
        return 0
    if args.tool == "detect":
        score, verdict, results = creator.ai_tell_score(text)
        payload = {"score": score, "verdict": verdict, "checks": {k: list(v) for k, v in results.items()}}
    elif args.tool == "hook":
        rows = []
        for line in [l.strip() for l in text.splitlines() if l.strip()]:
            score, verdict, flags = creator.hook_score(line)
            rows.append({"hook": line, "score": score, "verdict": verdict, "flags": flags})
        rows.sort(key=lambda r: -r["score"])
        if not args.json:
            for row in rows:
                print(f"{row['score']:5.1f}  {row['verdict']:<8} {row['hook']}"
                      + (f"\n        flags: {'; '.join(map(str, row['flags']))}" if row["flags"] else ""))
            return 0
        payload = rows
    elif args.tool == "caption":
        payload = creator.lint_caption(text)
        if not args.json:
            print(f"Feed shows: {payload['visible']!r}{' ... more' if payload['truncated'] else ''}")
            for check in payload["checks"]:
                print(f"  {check['status']:<4} {check['check']}: {check['detail']}")
            return 0 if all(c["status"] != "FAIL" for c in payload["checks"]) else 1
    else:
        payload = creator.beat_sheet(text, args.target)
        if not args.json:
            for beat in payload["beats"]:
                print(f"{beat['start']:6.2f}s +{beat['dur']:.2f}s {beat.get('label') or '':<6} {beat['text']}"
                      + (f"   <- {', '.join(map(str, beat['flags']))}" if beat.get("flags") else ""))
            print(f"total {payload['total_seconds']}s for a {payload['target']}s target")
            return 0
    if args.tool == "detect" and not args.json:
        print(f"{payload['score']}/100 {payload['verdict']} (higher reads more human)")
        for name, (score, detail) in payload["checks"].items():
            print(f"  {score:5.1f} {name}: {detail}")
        return 0
    print(json.dumps(payload, indent=2, default=str))
    return 0


def _print_episode(ep: Episode) -> None:
    print(f"{ep.slug}: {ep.config['topic']} ({ep.config['format']}, {ep.config['duration']}s, "
          f"{', '.join(ep.config['platforms'])}, voice {ep.config.get('voice') or '-'})")
    for stage in STAGES:
        print(f"  {stage:<13} {stage_status(ep.stage(stage))}")


def handle_studio(args: argparse.Namespace, root: Path, router_factory: Callable, embedder_factory: Callable) -> int:
    command = args.studio_command
    events = lambda e: print(f"  {e}", file=sys.stderr, flush=True)  # noqa: E731
    if command == "trends":
        report = research_trends(args.topic, tuple(s.strip() for s in args.sources.split(",") if s.strip()))
        print(report.markdown(limit=10))
        return 0
    if command == "status":
        if args.episode:
            _print_episode(Episode(root, args.episode))
            return 0
        episodes = list_episodes(root)
        for ep in episodes:
            current = next((s for s in STAGES if stage_status(ep.stage(s)) != "pass"), None)
            print(f"video  {ep.slug:<55} {current + ': ' + stage_status(ep.stage(current)) if current else 'approved'}")
        if not episodes:
            print('Nothing yet. Try: agentbhai studio make "<topic>"  (long videos: agentbhai studio clip <video or link>)')
        return 0
    if command == "approve":
        approve(Episode(root, args.episode))
        print(f"Approved {args.episode}. It is ready to publish.")
        return 0
    if command == "reject":
        added = reject(Episode(root, args.episode), args.reason)
        print(f"Rejected {args.episode}. Saved {added} lesson(s) for future runs.")
        return 0

    if command == "clip":
        job = clips.submit(args.source, args.count, args.notes, fast=not args.full)
        print(f"Sent to CLIPIT ClipStudio as job {job.get('id', '?')}.\n"
              "Watch it in CLIPIT > All Videos, approve clips in the Review queue, "
              "or check it with: agentbhai clipit status")
        return 0

    if command in ("new", "make"):
        ep = new_episode(root, args.topic, args.format, args.duration,
                         [p.strip() for p in args.platforms.split(",") if p.strip()], args.voice, args.notes,
                         args.music, args.music_volume, not args.no_captions, not args.no_trends)
        print(f"Created episode {ep.slug} (edit studio/CHANNEL.md to describe your channel)")
        if command == "new":
            return 0
    else:
        ep = Episode(root, args.episode)

    results = run_episode(ep, router_factory(), embedder_factory(), getattr(args, "start_from", ""), events)
    _print_episode(ep)
    status = stage_status(ep.stage("07_approval"))
    if status == "pending: human approval":
        print(f"\nReady for review: studio/{ep.slug}/07_approval/APPROVAL.md\n"
              f"Watch studio/{ep.slug}/05_video/video.mp4, then approve or reject.")
        return 0
    failed = [r for r in results if not r.passed]
    return 1 if failed else 0


def handle_inbox(root: Path) -> int:
    pending = pending_approvals(root)
    failed = [(ep, stage) for ep in list_episodes(root) for stage in STAGES
              if stage_status(ep.stage(stage)).startswith("fail:") and not stage_status(ep.stage(stage)).startswith("fail: rejected")]
    for ep in pending:
        print(f"APPROVE  {ep.slug}: {ep.config['topic']}  ->  studio/{ep.slug}/07_approval/APPROVAL.md")
    for ep, stage in failed:
        print(f"FAILED   {ep.slug} {stage}: {stage_status(ep.stage(stage))[6:]}  ->  "
              f"agentbhai studio run {ep.slug} --from {stage}")
    if not pending and not failed:
        print("Nothing is waiting on you.")
    return 0
