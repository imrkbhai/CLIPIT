"""Local Instagram draft checks backed by selected upstream skill tools."""

from clipper.instagram_content_tools import beats, caption, hookscore


def analyze(
    hook: str = "",
    script: str = "",
    caption_text: str = "",
    target_seconds: int | None = None,
    keywords: list[str] | None = None,
) -> dict:
    report = {}
    if hook.strip():
        checks, score, verdict, flags = hookscore.run(hook.strip())
        report["hook"] = {
            "checks": {
                name: {"score": round(value[0], 1), "detail": value[1]}
                for name, value in checks.items()
            },
            "score": round(score, 1),
            "verdict": verdict,
            "weakest": min(checks, key=lambda name: checks[name][0]),
            "flags": flags,
        }
    if script.strip():
        report["script"] = beats.analyse(script, target=target_seconds)
    if caption_text.strip():
        report["caption"] = caption.analyse(caption_text, keywords=keywords)
    if not report:
        raise ValueError("Enter a hook, script, or caption to review")
    return report
