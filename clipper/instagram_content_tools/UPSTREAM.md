# Instagram content tools

These selected local review tools are adapted from the MIT-licensed
[instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill)
repository by Jake Schinariol:

- `hookscore.py` — text-only checks for Reel opening hooks.
- `beats.py` — estimated script timing and beat notes.
- `caption.py` — caption preview, length, CTA, hashtag, and search-term checks.

CLIPIT runs these checks locally and does not send draft text to a model or
platform. Scores are editorial heuristics, not reach predictions or a guarantee
of platform compliance. The caption hashtag count is a CLIPIT recommendation,
not a hard publishing limit. The upstream humanization/AI-detection tools and
browser automation are not included.
