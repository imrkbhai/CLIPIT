#!/usr/bin/env python3
"""Turn a Reel script into an estimated, locally computed beat sheet."""

import re

WORD_RE = re.compile(r"[A-Za-z0-9$%'’-]+")
SENT_RE = re.compile(r"[^.!?]+[.!?]*")
CONCRETE_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\b|(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "for",
    "with", "that", "this", "it", "is", "are", "was", "were", "be", "been",
    "you", "your", "i", "my", "me", "we", "our", "they", "them", "he", "she",
    "so", "just", "not", "no", "do", "did", "does", "have", "has", "had",
    "will", "can", "at", "as", "by", "from", "out", "up", "off", "one", "all",
}
HOOK_WINDOW = 3.0
MAX_BEAT = 4.0
ABSTRACT_RUN = 3


def words(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def pretty(token):
    return re.sub(r"(\d)(?=(\d{3})+$)", r"\1,", token)


def split_beats(raw, words_per_second):
    beats = []
    for line in (line.strip() for line in raw.splitlines()):
        if not line:
            continue
        if len(words(line)) / words_per_second <= MAX_BEAT * 1.5:
            beats.append(line)
            continue
        parts = [part.strip() for part in SENT_RE.findall(line) if part.strip()]
        buffer = ""
        for part in parts:
            candidate = (buffer + " " + part).strip()
            if buffer and len(words(candidate)) / words_per_second > MAX_BEAT:
                beats.append(buffer)
                buffer = part
            else:
                buffer = candidate
        if buffer:
            beats.append(buffer)
    return beats


def analyse(raw, wpm=165, target=None):
    if not isinstance(wpm, (int, float)) or wpm <= 0:
        raise ValueError("wpm must be positive")
    if target is not None and (not isinstance(target, (int, float)) or target <= 0):
        raise ValueError("target must be positive")
    words_per_second = wpm / 60.0
    beat_texts = split_beats(raw, words_per_second)
    if not beat_texts:
        return None

    rows, clock = [], 0.0
    for index, text in enumerate(beat_texts):
        count = len(words(text))
        duration = count / words_per_second
        rows.append({
            "n": index + 1,
            "start": round(clock, 2),
            "dur": round(duration, 2),
            "words": count,
            "text": text,
            "concrete": len(CONCRETE_RE.findall(text)),
            "label": "",
            "flags": [],
        })
        clock += duration
    total = clock

    for row in rows:
        if row["n"] == 1 or row["start"] + row["dur"] <= HOOK_WINDOW:
            row["label"] = "HOOK"
    rows[-1]["label"] = "CTA" if rows[-1]["label"] != "HOOK" else "HOOK/CTA"
    half = total / 2
    for row in rows:
        if not row["label"] and row["start"] <= half < row["start"] + row["dur"]:
            row["label"] = "MID"

    notes = []
    if rows[0]["dur"] > HOOK_WINDOW:
        rows[0]["flags"].append(f"hook runs {rows[0]['dur']:.1f}s, past the {HOOK_WINDOW:.0f}s mark")
        notes.append(
            f"Beat 1 takes {rows[0]['dur']:.1f}s to say. Cut it to "
            f"{int(HOOK_WINDOW * words_per_second)} words or fewer, or the hook lands after "
            "the decision has been made."
        )
    if rows[0]["concrete"] == 0:
        notes.append("Beat 1 has no number and no name in it. Hooks without something checkable are the ones that get scrolled.")

    for row in rows:
        if row["dur"] > MAX_BEAT:
            row["flags"].append(f"{row['dur']:.1f}s on one beat")
    long_beats = [row["n"] for row in rows if row["dur"] > MAX_BEAT]
    if long_beats:
        notes.append(
            f"Beat(s) {', '.join(map(str, long_beats))} run past {MAX_BEAT:.0f}s. "
            "Either split the line or change what is on screen inside it."
        )

    run_length, run_start = 0, None
    for row in rows:
        if row["concrete"] == 0:
            run_length += 1
            run_start = run_start if run_start is not None else row["n"]
            if run_length == ABSTRACT_RUN:
                notes.append(
                    f"Beats {run_start}-{row['n']} have nothing concrete in them. "
                    "Put a number, a name or a price in one of them."
                )
        else:
            run_length, run_start = 0, None

    first = {word.lower() for word in words(rows[0]["text"]) if word.lower() not in STOPWORDS}
    last = {word.lower() for word in words(rows[-1]["text"]) if word.lower() not in STOPWORDS}
    loop = sorted(pretty(word) for word in first & last)
    if loop:
        notes.append(f"Loops: the last beat repeats {', '.join(loop[:3])} from the hook.")
    else:
        notes.append("No loop: the last beat shares no word with the hook.")

    if target:
        delta = total - target
        if abs(delta) <= target * 0.1:
            notes.append(f"Length is on target ({total:.1f}s against {target}s).")
        elif delta > 0:
            notes.append(f"{delta:.1f}s over target. Cut about {int(delta * words_per_second)} words.")
        else:
            notes.append(f"{-delta:.1f}s under target. Add about {int(-delta * words_per_second)} words, or keep it short.")

    return {
        "wpm": wpm,
        "target": target,
        "total_seconds": round(total, 2),
        "total_words": sum(row["words"] for row in rows),
        "beats": rows,
        "notes": notes,
    }
