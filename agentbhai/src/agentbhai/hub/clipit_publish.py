"""Run CLIPIT's publish_video inside CLIPIT's own virtual environment.

Reads one JSON object on stdin: {"platform", "video", "title", "caption", "privacy", "scheduled_at"}.
Writes {"ok": true, "result": {...}} or {"ok": false, "error": "..."} on stdout.
Tokens and OAuth secrets are the ones CLIPIT already stores (data/clips/.publishing, CLIPPER_* env vars).
"""
import json
import os
import sys
from pathlib import Path

# CLIPIT/agentbhai/src/agentbhai/hub/clipit_publish.py -> CLIPIT
CLIPIT = Path(__file__).resolve().parents[4]


def main() -> int:
    request = json.loads(sys.stdin.read())
    os.chdir(CLIPIT)
    sys.path.insert(0, str(CLIPIT))
    try:
        from dotenv import load_dotenv

        load_dotenv(CLIPIT / ".env")
        from clipper.publishing import publish_video

        result = publish_video(request["platform"], Path(request["video"]), request["title"],
                               request["caption"], request.get("privacy", "private"),
                               request.get("scheduled_at"))
        print(json.dumps({"ok": True, "result": result}))
        return 0
    except Exception as error:  # reported back to the hub
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
