#!/usr/bin/env python3
"""Score the first line of a Reel against five text-only hook heuristics."""

import argparse
import json
import re
import statistics
import sys

WORD_RE = re.compile(r"[A-Za-z0-9$%'’-]+")
NUMBER_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?"
    r"(?:%|k\b|x\b|hrs?\b|hours?\b|mins?\b|minutes?\b"
    r"|days?\b|weeks?\b|months?\b|years?\b)?",
    re.IGNORECASE,
)
PROPER_RE = re.compile(r"(?<!^)\b[A-Z][a-z]{2,}\b")
HASHTAG_RE = re.compile(r"(?:^|\s)#\w+")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
SPOKEN_NUMBERS = {
    "zero", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "fifteen", "twenty", "thirty", "forty", "fifty",
    "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
    "billion", "dozen", "half", "twice", "triple",
}
MONEY_WORDS = {
    "dollars", "dollar", "bucks", "grand", "percent", "cents",
    "millionaire", "billionaire", "revenue", "profit", "salary", "rent",
}
STAKES = {
    "stop", "never", "wrong", "mistake", "mistakes", "lost", "lose", "losing",
    "cost", "costs", "broke", "broken", "failed", "failure", "fail", "nobody",
    "no", "not", "don't", "dont", "doesn't", "didn't", "can't", "won't",
    "quit", "quitting", "fired", "deleted", "delete", "killed", "kills", "kill",
    "replaced", "replaces", "cut", "beat", "free", "paid", "charged", "hired",
    "saved", "first", "banned", "illegal", "worst", "hate", "hated", "wasted",
    "waste", "scam", "lie", "lied", "lying", "truth", "secret", "hidden",
    "stole", "stolen", "before", "until", "instead", "but", "except", "unless",
    "problem", "risk", "danger", "warning", "regret", "wish", "should",
    "shouldn't", "still", "already", "only", "without", "versus", "vs",
    "actually",
}
WEAK_OPENERS = [
    "so", "ok", "okay", "hey", "hi", "hello", "guys", "yo", "alright",
    "welcome", "today", "basically", "honestly", "look", "listen", "um",
    "just", "let", "lets", "let's", "i wanted", "i want", "one of",
    "have you", "did you", "do you", "are you", "in this", "in today",
    "the thing", "a lot", "there is", "there are", "this is", "it is",
    "as a", "when it", "if you've", "you know",
]
IMPERATIVES = {
    "stop", "steal", "copy", "delete", "try", "watch", "read", "save",
    "use", "build", "make", "write", "send", "take", "start", "quit",
    "never", "always", "don't", "dont", "do", "put", "run", "check",
}
DEALBREAKERS = [
    (re.compile(r"(?i)^\s*(?:stop scrolling|don'?t scroll)"),
     'Opens with "stop scrolling". Asking for attention proves you have not earned it.'),
    (re.compile(r"(?i)\b(?:in (?:this|today'?s) (?:video|reel)|i'?m going to show you|i'?ll show you how)\b"),
     "Video preamble. Delete it and open on the payoff."),
    (re.compile(r"(?i)^\s*(?:hey |hi |what'?s up |welcome )"),
     "Greeting. Nobody came to the feed to be greeted."),
    (HASHTAG_RE, "Hashtag in the hook. Hashtags belong at the bottom of the caption, if anywhere."),
    (EMOJI_RE, "Emoji in the hook. On-screen text at hook size has room for words or for an emoji, not both."),
]
CHECKS = ["LENGTH", "SPECIFICITY", "STAKES", "FRONTLOAD", "ADDRESS"]


def clamp(number):
    return max(0.0, min(100.0, number))


def words(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def check_length(text):
    word_list = words(text)
    count = len(word_list)
    seconds = count / 2.75
    chars = len(text.strip())
    score = 100.0 if 5 <= count <= 12 else (
        clamp(100 - (5 - count) * 20) if count < 5
        else clamp(100 - (count - 12) * 11)
    )
    if chars > 60:
        score -= 12
    return clamp(score), f"{count} words, {chars} chars, ~{seconds:.1f}s spoken (want 5-12 words)"


def check_specificity(text):
    numbers = [number.strip() for number in NUMBER_RE.findall(text) if number.strip()]
    proper_names = set(PROPER_RE.findall(text))
    low = [word.lower().strip("'’") for word in words(text)]
    spoken = [word for word in low if word in SPOKEN_NUMBERS or word in MONEY_WORDS]
    hits = len(numbers) + len(proper_names) + len(spoken)
    score = 15.0 if hits == 0 else clamp(45 + hits * 30)
    found = ", ".join(numbers[:2] + sorted(proper_names)[:2] + spoken[:2])
    return score, f"{hits} concrete marker(s)" + (
        f": {found}" if found else " - no number, no name, nothing checkable"
    )


def check_stakes(text):
    word_list = [word.lower().strip("'’") for word in words(text)]
    markers = sorted(set(word for word in word_list if word in STAKES))
    if re.search(r"\$\s?\d", text):
        markers.append("a price")
    count = len(markers)
    score = {0: 20.0, 1: 70.0}.get(count, 100.0)
    detail = f"{count} tension marker(s)" + (
        f": {', '.join(markers[:4])}" if markers else " - nothing is at stake in this line"
    )
    return clamp(score), detail


def check_frontload(text):
    word_list = words(text)
    if not word_list:
        return 0.0, "empty"
    low = [word.lower().strip("'’") for word in word_list]
    opener = " ".join(low[:2])
    penalty, weak_opener = 0, None
    for weak in WEAK_OPENERS:
        if opener.startswith(weak) or low[0] == weak:
            penalty, weak_opener = 30, weak
            break
    payload = None
    for index, token in enumerate(low):
        if (
            token in STAKES or token in SPOKEN_NUMBERS or token in MONEY_WORDS
            or NUMBER_RE.match(word_list[index])
            or (index and PROPER_RE.match(word_list[index]))
        ):
            payload = index
            break
    if payload is None:
        base, where = 30.0, "no payload word anywhere in the line"
    elif payload <= 3:
        base, where = 100.0, f"payload at word {payload + 1}"
    elif payload <= 6:
        base, where = 70.0, f"payload at word {payload + 1}, could move forward"
    else:
        base, where = 40.0, f"payload at word {payload + 1}, too late"
    detail = where + (f'; weak opener "{weak_opener}"' if weak_opener else "")
    return clamp(base - penalty), detail


def check_address(text):
    low = text.lower()
    word_list = [word.lower().strip("'’") for word in words(text)]
    if re.search(r"\b(you|your|you're|youre|yourself)\b", low):
        return 100.0, "speaks to the viewer"
    if word_list and word_list[0] in IMPERATIVES:
        return 90.0, f'imperative opener ("{word_list[0]}")'
    if re.search(r"\b(i|my|me|we|our)\b", low):
        return 70.0, "first person, no viewer named"
    return 35.0, "third person, nobody in the room"


def run(text):
    results = {
        "LENGTH": check_length(text),
        "SPECIFICITY": check_specificity(text),
        "STAKES": check_stakes(text),
        "FRONTLOAD": check_frontload(text),
        "ADDRESS": check_address(text),
    }
    flags = [message for pattern, message in DEALBREAKERS if pattern.search(text)]
    scores = [results[name][0] for name in CHECKS]
    overall = clamp(statistics.mean(scores) * 0.6 + min(scores) * 0.4 - len(flags) * 15)
    verdict = "STRONG" if overall >= 70 and min(scores) >= 55 and not flags else (
        "OK" if overall >= 50 else "WEAK"
    )
    return results, overall, verdict, flags


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score a Reel hook on five text heuristics.")
    parser.add_argument("--hook", required=True)
    args = parser.parse_args()
    results, score, verdict, flags = run(args.hook)
    print(json.dumps({
        "checks": {name: {"score": value[0], "detail": value[1]} for name, value in results.items()},
        "score": score,
        "verdict": verdict,
        "flags": flags,
    }, ensure_ascii=False))
