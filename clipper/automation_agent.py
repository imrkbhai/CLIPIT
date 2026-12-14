"""CLIPIT's review-first topic-to-video creator workflow."""

from collections.abc import Callable

from clipper.creator_workflows import generate_workflow

ProgressCallback = Callable[[str], None]
ResultCallback = Callable[[str, dict], None]


def _sections_text(result: dict, limit: int = 3000) -> str:
    parts = [result["summary"]]
    parts.extend(
        f"{section['heading']}: {section['content'][:700]}"
        for section in result["sections"][:4]
    )
    text = "\n".join(parts)
    if len(text) > limit:
        return text[:limit]
    return text


def _narration(script: dict) -> str:
    narration = "\n\n".join(section["content"].strip() for section in script["sections"])
    if len(narration) < 20:
        raise RuntimeError("The script draft did not contain enough narration to render.")
    if len(narration) > 60_000:
        raise RuntimeError("The script draft is too long to send to VideoStudio.")
    return narration


def run_pipeline(
    inputs: dict,
    on_progress: ProgressCallback | None = None,
    on_result: ResultCallback | None = None,
) -> dict:
    topic = str(inputs.get("topic") or "").strip()
    audience = str(inputs.get("audience") or "").strip()
    platform = str(inputs.get("platform") or "youtube").strip()
    tone = str(inputs.get("tone") or "clear and engaging").strip()
    notes = str(inputs.get("trend_notes") or "").strip()
    base_brief = (
        f"Topic: {topic}\nAudience: {audience or 'General'}\n"
        f"Platform: {platform}\nTone: {tone}\n"
        "Create original content. Treat trend observations and links supplied below as unverified. "
        "Do not claim to have opened links or checked current platform trends."
    )
    if notes:
        base_brief += f"\nUser-provided trend/source notes (not independently verified):\n{notes}"

    stages = (
        ("research", "Topic research and fact-check plan", "topic-research"),
        ("script", "Original script", "scriptwriter"),
        ("seo", "SEO metadata", "seo-pack"),
        ("campaign", "Campaign plan", "campaign-planner"),
        ("publishing", "Publishing copy", "publishing-assistant"),
    )
    results = {}
    for key, label, workflow_id in stages:
        if on_progress:
            on_progress(label)
        if key == "research":
            brief = base_brief
        elif key == "script":
            brief = (
                f"{base_brief}\n\nResearch angles and fact-check notes:\n"
                f"{_sections_text(results['research'])}\n\n"
                "Write a complete, original spoken narration for the requested format. "
                "Use the section heading for each beat and put spoken words only in section content. "
                "Do not include camera directions, invented facts, or imitation of a named creator."
            )
        else:
            related_drafts = ""
            if key in {"campaign", "publishing"}:
                related_drafts += f"\nSEO draft:\n{_sections_text(results['seo'], 1000)}"
            if key == "publishing":
                related_drafts += f"\nCampaign plan:\n{_sections_text(results['campaign'], 1000)}"
            brief = (
                f"{base_brief}\n\nOriginal script draft:\n"
                f"{_sections_text(results['script'], 2000)}{related_drafts}\n\n"
                "Keep all claims consistent with the draft and clearly flag anything needing verification."
            )
        results[key] = generate_workflow(workflow_id, brief, audience, platform, tone)
        if on_result:
            on_result(key, results[key])

    return {
        "title": topic,
        "summary": results["research"]["summary"],
        **results,
        "narration": _narration(results["script"]),
        "checklist": list(dict.fromkeys(
            item
            for key, _, _ in stages
            for item in results[key]["checklist"]
        )),
    }
