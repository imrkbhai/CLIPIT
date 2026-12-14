"""CLI: `python -m agentbhai.hub serve|up|down|status|make|approve|reject|publish|collect|autopilot`."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentbhai.hub", description="AgentBhai Hub")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the hub API, dashboard and scheduler (http://127.0.0.1:9000)")
    sub.add_parser("up", help="start every installed module service")
    sub.add_parser("down", help="stop module services started by `up`")
    sub.add_parser("status", help="health of the hub's module services")
    make = sub.add_parser("make", help="create and run an episode")
    make.add_argument("topic")
    make.add_argument("--format", default="shorts", choices=["shorts", "landscape", "square"])
    make.add_argument("--duration", type=int, default=45)
    make.add_argument("--platforms", default="youtube,instagram,facebook")
    make.add_argument("--notes", default="")
    approve = sub.add_parser("approve", help="approve an episode")
    approve.add_argument("slug")
    reject = sub.add_parser("reject", help="reject an episode; the reason becomes a lesson")
    reject.add_argument("slug")
    reject.add_argument("--reason", required=True)
    publish = sub.add_parser("publish", help="schedule an approved episode")
    publish.add_argument("slug")
    publish.add_argument("--platforms", default="youtube,instagram")
    publish.add_argument("--at", default=None, help="ISO time; default now")
    publish.add_argument("--next-slot", action="store_true")
    sub.add_parser("collect", help="collect due analytics and propose lessons")
    sub.add_parser("autopilot", help="run the autopilot cadence once")
    args = parser.parse_args(argv)

    if args.cmd == "serve":
        from .server import main as serve

        serve()
        return 0
    from . import analytics, autopilot, learning, publisher, services, studio

    if args.cmd == "up":
        result = services.start_all()
    elif args.cmd == "down":
        result = services.stop_all()
    elif args.cmd == "status":
        result = services.health()
    elif args.cmd == "make":
        info = studio.create(args.topic, fmt=args.format, duration=args.duration,
                             platforms=args.platforms.split(","), notes=args.notes, run=False)
        studio._run(info["slug"], "")
        result = studio.get_episode(info["slug"])
    elif args.cmd == "approve":
        result = studio.approve(args.slug)
    elif args.cmd == "reject":
        result = studio.reject(args.slug, args.reason)
    elif args.cmd == "publish":
        result = publisher.schedule(args.slug, args.platforms.split(","), args.at, args.next_slot)
        result = {"scheduled": result, "published": publisher.run_due()}
    elif args.cmd == "collect":
        result = {"collected": analytics.collect(), "proposed": learning.propose()}
    else:
        result = autopilot.run_once()
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
