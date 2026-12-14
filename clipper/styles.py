"""Reusable caption and layout presets; each job stores its own style snapshot."""
import re
from copy import deepcopy


BUILTIN_TEMPLATES = [
    {
        "id": "classic",
        "name": "Classic",
        "font": "Arial",
        "font_size": 78,
        "caption_color": "#FFFFFF",
        "highlight_color": "#00E5FF",
        "outline_color": "#000000",
        "caption_position": "bottom",
        "hook_position": "top",
        "animation": "karaoke",
        "layout": "face-center",
    },
    {
        "id": "neon",
        "name": "Neon",
        "font": "Arial",
        "font_size": 82,
        "caption_color": "#FFFFFF",
        "highlight_color": "#69F5FF",
        "outline_color": "#17112B",
        "caption_position": "middle",
        "hook_position": "top",
        "animation": "karaoke",
        "layout": "face-center",
    },
    {
        "id": "clean",
        "name": "Clean",
        "font": "Segoe UI",
        "font_size": 70,
        "caption_color": "#FFFFFF",
        "highlight_color": "#FFFFFF",
        "outline_color": "#111111",
        "caption_position": "bottom",
        "hook_position": "top",
        "animation": "clean",
        "layout": "face-center",
    },
    {
        "id": "gaming",
        "name": "Gameplay + facecam",
        "font": "Arial",
        "font_size": 78,
        "caption_color": "#FFFFFF",
        "highlight_color": "#C4F16A",
        "outline_color": "#000000",
        "caption_position": "bottom",
        "hook_position": "top",
        "animation": "karaoke",
        "layout": "gameplay-facecam",
    },
]

_TEMPLATE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_POSITIONS = {"top", "middle", "bottom"}
_ANIMATIONS = {"karaoke", "clean"}
_LAYOUTS = {"face-center", "gameplay-facecam"}


def template_by_id(template_id: str, custom_templates: list[dict] | None = None) -> dict:
    templates = BUILTIN_TEMPLATES + (custom_templates or [])
    for template in templates:
        if template.get("id") == template_id:
            return deepcopy(template)
    raise ValueError(f"Unknown clip style template: {template_id}")


def validate_custom_template(body: dict) -> dict:
    template_id = str(body.get("id") or "").strip().lower()
    if not _TEMPLATE_ID.fullmatch(template_id) or template_id in {t["id"] for t in BUILTIN_TEMPLATES}:
        raise ValueError("Use a unique lowercase ID for a custom style")
    name = str(body.get("name") or "").strip()[:60]
    font = str(body.get("font") or "Arial").strip()[:60]
    if not name or not font or any(ord(char) < 32 for char in font):
        raise ValueError("A style name and font are required")
    colors = {}
    for key in ("caption_color", "highlight_color", "outline_color"):
        value = str(body.get(key) or "").strip()
        if not _COLOR.fullmatch(value):
            raise ValueError(f"{key} must be a #RRGGBB color")
        colors[key] = value.upper()
    try:
        font_size = int(body.get("font_size", 78))
    except (TypeError, ValueError) as error:
        raise ValueError("font_size must be between 28 and 110") from error
    if not 28 <= font_size <= 110:
        raise ValueError("font_size must be between 28 and 110")
    caption_position = str(body.get("caption_position") or "bottom")
    hook_position = str(body.get("hook_position") or "top")
    animation = str(body.get("animation") or "karaoke")
    layout = str(body.get("layout") or "face-center")
    if caption_position not in _POSITIONS or hook_position not in _POSITIONS:
        raise ValueError("Caption and hook positions must be top, middle, or bottom")
    if animation not in _ANIMATIONS:
        raise ValueError("animation must be karaoke or clean")
    if layout not in _LAYOUTS:
        raise ValueError("layout must be face-center or gameplay-facecam")
    return {
        "id": template_id,
        "name": name,
        "font": font,
        "font_size": font_size,
        **colors,
        "caption_position": caption_position,
        "hook_position": hook_position,
        "animation": animation,
        "layout": layout,
        "custom": True,
    }
