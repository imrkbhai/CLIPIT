#!/usr/bin/env python3
"""Lint an Instagram caption and show its approximate first-feed window."""

import re

LIMIT = 2200
TRUNCATE = 125
HASHTAG_LIMIT = 5
HASHTAG_RE = re.compile(r"(?:^|\s)(#[A-Za-z0-9_]+)")
MENTION_RE = re.compile(r"(?:^|\s)(@[A-Za-z0-9_.]+)")
LINK_RE = re.compile(
    r"https?://\S+|\bwww\.\S+|\b[a-z0-9-]+\.(?:com|co|io|net|org|ai|app)/\S*",
    re.IGNORECASE,
)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿←-⇿️]")
CONCRETE_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\b|(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)
ASKS = [
    (re.compile(r"(?i)\bcomment (?:the word |\")?[A-Z0-9]{2,}\b"), "comment a keyword"),
    (re.compile(r"(?i)\b(?:dm|message) me\b"), "DM me"),
    (re.compile(r"(?i)\bsave (?:this|it)\b"), "save this"),
    (re.compile(r"(?i)\bshare (?:this|it)\b"), "share this"),
    (re.compile(r"(?i)\bfollow (?:me|for)\b"), "follow"),
    (re.compile(r"(?i)\blink in (?:my )?bio\b"), "link in bio"),
    (re.compile(r"(?i)\b(?:swipe|tap) (?:through|left|right|for|to)\b"), "swipe or tap"),
    (re.compile(r"(?i)\btell me\b|\bwhat would you\b|\bwhich one\b"), "answer a question"),
]
FILLER_TAGS = {
    "#viral", "#fyp", "#explore", "#explorepage", "#foryou", "#foryoupage",
    "#trending", "#instagood", "#love", "#follow", "#like4like", "#reels",
    "#reelsinstagram", "#viralreels", "#instadaily",
}


def visible_window(text, cut):
    flat = text.strip()
    return flat if len(flat) <= cut else flat[:cut]


def analyse(text, cut=TRUNCATE, keywords=None):
    text = text.rstrip()
    stripped = text.strip()
    chars = len(stripped)
    lines = stripped.split("\n")
    first_line = lines[0].strip() if lines else ""
    tags = HASHTAG_RE.findall(stripped)
    mentions = MENTION_RE.findall(stripped)
    links = LINK_RE.findall(stripped)
    emoji = EMOJI_RE.findall(stripped)
    window = visible_window(stripped, cut)
    asks = [name for pattern, name in ASKS if pattern.search(stripped)]
    filler = [tag for tag in tags if tag.lower() in FILLER_TAGS]
    keyword_list = [keyword.strip() for keyword in (keywords or []) if keyword.strip()]
    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    add("LENGTH", "FAIL" if chars > LIMIT else "PASS",
        f"{chars} / {LIMIT} characters" + (f", {chars - LIMIT} over the limit" if chars > LIMIT else ""))
    if not first_line:
        add("FIRST LINE", "FAIL", "the caption opens on a blank line")
    elif first_line.startswith("#") or first_line.startswith("@"):
        add("FIRST LINE", "FAIL", "opens on a hashtag or a mention")
    elif len(first_line) > cut:
        add("FIRST LINE", "WARN", f"{len(first_line)} characters; it is cut near {cut} characters")
    else:
        add("FIRST LINE", "PASS", f"{len(first_line)} characters, lands whole")

    concrete_count = len(CONCRETE_RE.findall(window))
    add("HOOK IS CONCRETE", "PASS" if concrete_count else "WARN",
        f"{concrete_count} number(s) or name(s) in the visible window"
        + ("" if concrete_count else " - nothing checkable before the tap"))

    if len(tags) > HASHTAG_LIMIT:
        add("HASHTAGS", "WARN",
            f"{len(tags)} tags; CLIPIT recommends no more than {HASHTAG_LIMIT}, but this is advisory")
    elif len(tags) == HASHTAG_LIMIT and filler:
        add("HASHTAGS", "WARN", f"{len(tags)} tags, {len(filler)} generic ({', '.join(filler[:3])})")
    elif filler:
        add("HASHTAGS", "WARN", f"{len(tags)} tags, {len(filler)} generic ({', '.join(filler[:3])})")
    else:
        add("HASHTAGS", "PASS", f"{len(tags)} tag(s)" + (f": {' '.join(tags)}" if tags else ""))

    if not tags:
        add("TAG PLACEMENT", "PASS", "no tags to place")
    elif any(re.search(r"(?:^|\s)" + re.escape(tag) + r"\b", window) for tag in tags):
        add("TAG PLACEMENT", "WARN", "a hashtag is inside the approximate visible window")
    else:
        add("TAG PLACEMENT", "PASS", "tags are below the approximate fold")

    add("LINKS", "WARN" if links else "PASS",
        f"{len(links)} link(s); caption links may not be clickable" if links else "no links in the body")
    if len(asks) == 1:
        add("ONE ASK", "PASS", f"one call to action: {asks[0]}")
    elif not asks:
        add("ONE ASK", "WARN", "no call to action detected")
    else:
        add("ONE ASK", "WARN", f"{len(asks)} calls to action ({', '.join(asks)})")
    density = len(emoji) * 100 / max(chars, 1)
    add("EMOJI", "WARN" if density > 4 else "PASS",
        f"{len(emoji)} emoji, {density:.1f} per 100 characters")

    if keyword_list:
        low = stripped.lower()
        found = [keyword for keyword in keyword_list if keyword.lower() in low]
        missing = [keyword for keyword in keyword_list if keyword.lower() not in low]
        in_window = [keyword for keyword in found if keyword.lower() in window.lower()]
        status = "PASS" if not missing else ("WARN" if found else "FAIL")
        add("SEARCH TERMS", status,
            f"{len(found)}/{len(keyword_list)} present"
            + (f", {len(in_window)} in the visible window" if found else "")
            + (f". Missing: {', '.join(missing)}" if missing else ""))

    failures = sum(check["status"] == "FAIL" for check in checks)
    warnings = sum(check["status"] == "WARN" for check in checks)
    verdict = "FIX" if failures else ("REVIEW" if warnings else "READY")
    return {
        "characters": chars,
        "limit": LIMIT,
        "truncate_at": cut,
        "visible": window,
        "truncated": chars > cut,
        "first_line_chars": len(first_line),
        "hashtags": tags,
        "mentions": mentions,
        "links": links,
        "emoji": len(emoji),
        "asks": asks,
        "checks": checks,
        "verdict": verdict,
    }
