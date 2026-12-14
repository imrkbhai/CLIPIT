"""Local game-name recognition and clip metadata helpers."""
import re


KNOWN_GAMES = {
    "Grand Theft Auto V": (r"\bgta\s?v\b", r"\bgrand theft auto v\b"),
    "Grand Theft Auto VI": (r"\bgta\s?vi\b", r"\bgrand theft auto vi\b"),
    "Minecraft": (r"\bminecraft\b",),
    "Fortnite": (r"\bfortnite\b",),
    "Call of Duty": (r"\bcall of duty\b", r"\bcod\s?(?:warzone|mw|black ops)?\b"),
    "League of Legends": (r"\bleague of legends\b", r"\blol\b"),
    "Valorant": (r"\bvalorant\b",),
    "Counter-Strike 2": (r"\bcounter[- ]strike\s?2\b", r"\bcs2\b"),
    "Apex Legends": (r"\bapex legends\b",),
    "Red Dead Redemption 2": (r"\bred dead redemption(?: 2)?\b", r"\brdr2\b"),
    "Elden Ring": (r"\belden ring\b",),
    "Roblox": (r"\broblox\b",),
    "Among Us": (r"\bamong us\b",),
    "Overwatch 2": (r"\boverwatch\s?2\b",),
    "Fall Guys": (r"\bfall guys\b",),
}


def recognize_game(text: str) -> str | None:
    normalized = str(text or "").casefold()
    for name, patterns in KNOWN_GAMES.items():
        if any(re.search(pattern, normalized, re.IGNORECASE) for pattern in patterns):
            return name
    return None


def enrich_game_clips(clips: list[dict], game: str | None) -> None:
    if not game:
        return
    clean_game = game.strip()
    for clip in clips:
        tags = clip.get("tags")
        tags = [str(tag).strip().lstrip("#") for tag in tags if str(tag).strip()] if isinstance(tags, list) else []
        for tag in (clean_game, f"{clean_game} gameplay", "gaming highlights"):
            if tag.casefold() not in {existing.casefold() for existing in tags}:
                tags.append(tag)
        clip["tags"] = tags[:12]
        clip["game"] = clean_game
